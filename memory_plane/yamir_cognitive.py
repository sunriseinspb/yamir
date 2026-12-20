"""Pure stdlib Cognitive Studio Backend for YAMIR Screen 3 («Лаборатория», Slice Y2.5).

Strict scientific & architectural separation:
1. `mode == "state_check"` (Objective state micro-tests -> `cognitive_assessments` table via
   `POST /api/v1/actions/assessments`):
   - `pvt_60s` (Psychomotor Vigilance Task 60s — alertness / reaction speed, C4)
   - `go_no_go_60s` (Go/No-Go 60s — impulse inhibition / commission errors, C3)
   - `dsst_60s` (Digit-Symbol Substitution 60s — processing speed, C4)
   These are eligible for 30-day personal N-of-1 medians, Timeline Layer 5 («Мозг»), and Day Synthesis.
2. `mode == "warmup_training"` (Short attention warmup / task-switching drills -> separate
   `cognitive_warmup_sessions` table via `POST /api/v1/actions/cognitive-warmup`):
   - `stroop_60s` (Color-word interference 60s — task switching)
   - `n_back_2_90s` (2-Back 90s — working memory activation warmup)
   - `schulte_5x5` (Schulte 5x5 grid — visual scanning warmup)
   Honest boundary: NEVER written to `cognitive_assessments`, NEVER mixed into A-033 baselines or
   Day Synthesis health correlations, and explicitly disclaims "IQ/hemisphere neurohacking" claims.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
from typing import Any, Mapping, Sequence

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_activity import validate_no_symlink_health_db_path
from .yamir_environment import validate_civil_date_str
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_probe import validate_safe_health_db_path

COGNITIVE_STUDIO_SCHEMA_VERSION = "yamir.cognitive_studio.v1"

STATE_CHECK_KINDS: frozenset[str] = frozenset({"pvt_60s", "go_no_go_60s", "dsst_60s"})
DIAGNOSTIC_TIMELINE_KINDS: frozenset[str] = frozenset(
    {"pvt_60s", "go_no_go_60s", "dsst_60s", "kss_clarity", "breath_hrr"}
)
WARMUP_TRAINING_KINDS: frozenset[str] = frozenset({"stroop_60s", "n_back_2_90s", "schulte_5x5"})

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,95}$")
_SAFE_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,47}$")

HONEST_SCIENCE_NOTE_RU = (
    "Два отдельных контура без маркетинга «нейрохакинга»: "
    "«Проверка состояния» (PVT, Go/No-Go, DSST) замеряет твою текущую бдительность, тормозной контроль "
    "и скорость обработки относительно личной 30-дневной нормы и ложится на Линию дня. "
    "«Разминка внимания» (Строп, 2-Back, Шульте 5×5) помогает мягко переключиться перед задачей, "
    "не претендует на рост IQ и хранится строго отдельно от диагностических метрик."
)


@dataclass(frozen=True)
class CognitiveProtocolSpec:
    kind: str
    mode: str  # "state_check" | "warmup_training"
    title_ru: str
    short_title_ru: str
    duration_sec: int
    evidence_level: str  # "C2" | "C3" | "C4"
    primary_metric_key: str
    primary_metric_label_ru: str
    primary_unit: str
    lower_is_better: bool
    submit_endpoint: str
    protocol_version: str
    instruction_ru: str
    scientific_basis_ru: str
    when_to_use_ru: str
    payload_example: Mapping[str, Any]


COGNITIVE_STUDIO_CATALOG: tuple[CognitiveProtocolSpec, ...] = (
    # --- Mode 1: state_check (objective diagnostic checks) ---
    CognitiveProtocolSpec(
        kind="pvt_60s",
        mode="state_check",
        title_ru="PVT 60 с · Бдительность и реакция",
        short_title_ru="PVT 60 с",
        duration_sec=60,
        evidence_level="C4",
        primary_metric_key="median_rt_ms",
        primary_metric_label_ru="Медиана реакции",
        primary_unit="ms",
        lower_is_better=True,
        submit_endpoint="/api/v1/actions/assessments",
        protocol_version="pvt_lite_v1",
        instruction_ru="Нажимай как можно быстрее, как только загорается сигнал. Не нажимай заранее (фальстарт).",
        scientific_basis_ru="Золотой стандарт чувствительности к недосыпу и накопленной усталости без эффекта «заучивания» (C4).",
        when_to_use_ru="Утром после сна, до/после кофе или после сессии Muse для объективной точки состояния.",
        payload_example={
            "kind": "pvt_60s",
            "primary_score": 268.0,
            "completed": True,
            "metrics": {
                "protocol_version": "pvt_lite_v1",
                "median_rt_ms": 268.0,
                "lapses_count": 0,
                "false_starts": 0,
                "trials_count": 12,
                "duration_sec": 60,
            },
        },
    ),
    CognitiveProtocolSpec(
        kind="go_no_go_60s",
        mode="state_check",
        title_ru="Go / No-Go 60 с · Тормозной контроль",
        short_title_ru="Go/No-Go",
        duration_sec=60,
        evidence_level="C3",
        primary_metric_key="accuracy_pct",
        primary_metric_label_ru="Точность контроля",
        primary_unit="%",
        lower_is_better=False,
        submit_endpoint="/api/v1/actions/assessments",
        protocol_version="go_no_go_v1",
        instruction_ru="На сигнал Go нажимай быстро; на редкий сигнал No-Go (~25%) удерживайся и не нажимай.",
        scientific_basis_ru="Фиксирует импульсивность и истощение исполнительного контроля (ложные срабатывания) при перегрузке (C3).",
        when_to_use_ru="После плотной серии встреч, перед сложным решением или в N-of-1 эксперименте на режим отдыха.",
        payload_example={
            "kind": "go_no_go_60s",
            "primary_score": 92.0,
            "completed": True,
            "metrics": {
                "protocol_version": "go_no_go_v1",
                "trials_count": 25,
                "correct_count": 23,
                "false_alarms": 1,
                "misses": 1,
                "median_rt_ms": 335.0,
                "duration_sec": 60,
            },
        },
    ),
    CognitiveProtocolSpec(
        kind="dsst_60s",
        mode="state_check",
        title_ru="DSST 60 с · Скорость обработки",
        short_title_ru="DSST 60 с",
        duration_sec=60,
        evidence_level="C4",
        primary_metric_key="correct_count",
        primary_metric_label_ru="Верных пар за 60 с",
        primary_unit="верно",
        lower_is_better=False,
        submit_endpoint="/api/v1/actions/assessments",
        protocol_version="dsst_lite_v1",
        instruction_ru="Сверяй символ с ключом сверху и выбирай соответствующую цифру 1–9. Ключ перемешивается в каждой сессии.",
        scientific_basis_ru="Чувствительный маркер скорости обработки и рабочего тонуса; рандомизация ключа убирает заучивание (C4).",
        when_to_use_ru="Для сравнения ясных и «ватных» дней на Линии и в N-of-1 экспериментах.",
        payload_example={
            "kind": "dsst_60s",
            "primary_score": 36,
            "completed": True,
            "metrics": {
                "protocol_version": "dsst_lite_v1",
                "correct_count": 36,
                "errors_count": 1,
                "trials_count": 37,
                "accuracy_pct": 97.3,
                "duration_sec": 60,
            },
        },
    ),
    # --- Mode 2: warmup_training (short cognitive warmup, isolated from diagnostics) ---
    CognitiveProtocolSpec(
        kind="stroop_60s",
        mode="warmup_training",
        title_ru="Строп 60 с · Переключение внимания",
        short_title_ru="Строп",
        duration_sec=60,
        evidence_level="C3",
        primary_metric_key="interference_ms",
        primary_metric_label_ru="Цена интерференции",
        primary_unit="ms",
        lower_is_better=True,
        submit_endpoint="/api/v1/actions/cognitive-warmup",
        protocol_version="stroop_60s_v1",
        instruction_ru="Выбирай ЦВЕТ чернил, игнорируя написанное слово. Это короткая разминка переключения, а не медицинский тест.",
        scientific_basis_ru="Тренирует включение внимания и подавление автоматического чтения в моменте; эффект локальный (без претензии на рост IQ).",
        when_to_use_ru="Когда нужно переключиться из переписок/созвонов в глубокую текстовую или аналитическую работу.",
        payload_example={
            "kind": "stroop_60s",
            "completed": True,
            "duration_sec": 60,
            "metrics": {
                "congruent_rt_ms": 620.0,
                "incongruent_rt_ms": 745.0,
                "interference_ms": 125.0,
                "accuracy_pct": 94.0,
                "trials_count": 32,
            },
        },
    ),
    CognitiveProtocolSpec(
        kind="n_back_2_90s",
        mode="warmup_training",
        title_ru="2-Back 90 с · Разогрев рабочей памяти",
        short_title_ru="2-Back",
        duration_sec=90,
        evidence_level="C2",
        primary_metric_key="accuracy_pct",
        primary_metric_label_ru="Точность совпадений",
        primary_unit="%",
        lower_is_better=False,
        submit_endpoint="/api/v1/actions/cognitive-warmup",
        protocol_version="n_back_2_90s_v1",
        instruction_ru="Отмечай совпадение, если текущий стимул совпадает с тем, что был 2 шага назад.",
        scientific_basis_ru="Помогает активно «прогреть» рабочую память перед сложной задачей; крупные мета-анализы не подтверждают перенос на общий IQ (честный C2).",
        when_to_use_ru="Короткий 90-секундный разогрев перед проектированием, сложным чтением или разбором архитектуры.",
        payload_example={
            "kind": "n_back_2_90s",
            "completed": True,
            "duration_sec": 90,
            "metrics": {
                "hits": 9,
                "false_alarms": 1,
                "misses": 2,
                "accuracy_pct": 88.0,
                "d_prime": 2.1,
                "trials_count": 25,
            },
        },
    ),
    CognitiveProtocolSpec(
        kind="schulte_5x5",
        mode="warmup_training",
        title_ru="Таблица Шульте 5×5 · Периферический поиск",
        short_title_ru="Шульте 5×5",
        duration_sec=45,
        evidence_level="C2",
        primary_metric_key="completion_sec",
        primary_metric_label_ru="Время прохождения",
        primary_unit="сек",
        lower_is_better=True,
        submit_endpoint="/api/v1/actions/cognitive-warmup",
        protocol_version="schulte_5x5_v1",
        instruction_ru="Удерживай взгляд ближе к центру сетки 5×5 и последовательно находи числа от 1 до 25.",
        scientific_basis_ru="Классическая разминка визуального сканирования и концентрации темпа; честная оговорка: не «прокачивает полушария» и не измеряет интеллект (C2).",
        when_to_use_ru="Короткая перезагрузка глаз и фокуса перед чтением документов или после длинного перерыва.",
        payload_example={
            "kind": "schulte_5x5",
            "completed": True,
            "duration_sec": 34.2,
            "metrics": {
                "completion_sec": 34.2,
                "errors_count": 1,
                "grid_size": 5,
            },
        },
    ),
)

_CATALOG_BY_KIND: dict[str, CognitiveProtocolSpec] = {s.kind: s for s in COGNITIVE_STUDIO_CATALOG}


def _safe_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return val if math.isfinite(val) else None


def _require_optional_float(mapping: Mapping[str, Any], key: str, *, field_label: str) -> float | None:
    """Return None only if key is absent or explicitly None; fail closed on bool/NaN/non-numeric."""
    if key not in mapping or mapping[key] is None:
        return None
    val = _safe_float(mapping[key])
    if val is None:
        raise ValidationError(f"{field_label} must be a finite number")
    return val


def _require_optional_int(mapping: Mapping[str, Any], key: str, *, field_label: str) -> int | None:
    """Return None only if key is absent or explicitly None; fail closed on bool/float/str."""
    if key not in mapping or mapping[key] is None:
        return None
    raw = mapping[key]
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValidationError(f"{field_label} must be an integer")
    return int(raw)


def _parse_iso_utc(raw: Any, tz_offset_minutes: int = 180) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    txt = raw.strip()
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(minutes=tz_offset_minutes)))
    return dt.astimezone(timezone.utc)


def _today_local_date(tz_offset_minutes: int = 180) -> date:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    return datetime.now(timezone.utc).astimezone(tz).date()


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _ensure_warmup_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cognitive_warmup_sessions (
            session_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            kind TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            duration_sec REAL NOT NULL,
            primary_score REAL NOT NULL,
            primary_unit TEXT NOT NULL,
            metrics_json TEXT NOT NULL DEFAULT '{}',
            source_id TEXT NOT NULL DEFAULT 'yamir_hub',
            recorded_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cog_warmup_date_kind ON cognitive_warmup_sessions(date, kind)"
    )


def _open_rw_db(live_db_path: Path | str) -> tuple[sqlite3.Connection, Path]:
    validate_no_symlink_health_db_path(live_db_path)
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _chmod_0600_best_effort(resolved)
    return conn, resolved


def _open_ro_db(live_db_path: Path | str) -> sqlite3.Connection | None:
    validate_no_symlink_health_db_path(live_db_path)
    resolved = validate_safe_health_db_path(live_db_path)
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(float(n - 1), q * (n - 1)))
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo]) + frac * (float(sorted_vals[hi]) - float(sorted_vals[lo]))


def record_cognitive_warmup_session(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Persist a completed `warmup_training` session strictly into `cognitive_warmup_sessions`.

    NEVER touches `cognitive_assessments` (diagnostic state_check table).
    """
    if not isinstance(payload, Mapping):
        raise ValidationError("Warmup session payload must be a JSON object")

    kind = str(payload.get("kind") or "").strip().lower()
    if kind not in WARMUP_TRAINING_KINDS:
        raise ValidationError(f"kind must be one of {sorted(WARMUP_TRAINING_KINDS)}")
    spec = _CATALOG_BY_KIND[kind]

    if "completed" in payload and payload["completed"] is not None:
        if not isinstance(payload["completed"], bool):
            raise ValidationError("completed must be a boolean")
        if payload["completed"] is False:
            raise ValidationError("Only completed warmup sessions may be recorded")
    if str(payload.get("status") or "").strip().lower() in (
        "aborted",
        "cancelled",
        "incomplete",
    ):
        raise ValidationError("Only completed warmup sessions may be recorded")

    completed_raw = payload.get("completed_at") or payload.get("measured_at") or utc_now_iso()
    completed_utc = _parse_iso_utc(completed_raw, tz_offset_minutes=tz_offset_minutes)
    if completed_utc is None:
        raise ValidationError("completed_at must be a valid ISO timestamp")
    completed_iso = completed_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    local_date = (completed_utc + timedelta(minutes=tz_offset_minutes)).strftime("%Y-%m-%d")

    if "metrics" in payload and payload["metrics"] is not None:
        if not isinstance(payload["metrics"], Mapping):
            raise ValidationError("metrics must be a JSON object")
        raw_m: Mapping[str, Any] = payload["metrics"]
    else:
        raw_m = payload
    metrics: dict[str, Any] = {"protocol_version": spec.protocol_version}

    duration_sec = _require_optional_float(payload, "duration_sec", field_label="duration_sec")
    if duration_sec is None and raw_m is not payload:
        duration_sec = _require_optional_float(raw_m, "duration_sec", field_label="duration_sec")

    primary_score: float
    if kind == "stroop_60s":
        cong = _require_optional_float(raw_m, "congruent_rt_ms", field_label="congruent_rt_ms")
        incong = _require_optional_float(raw_m, "incongruent_rt_ms", field_label="incongruent_rt_ms")
        interf = _require_optional_float(raw_m, "interference_ms", field_label="interference_ms")
        acc = _require_optional_float(raw_m, "accuracy_pct", field_label="accuracy_pct")
        trials = _require_optional_int(raw_m, "trials_count", field_label="trials_count")

        if cong is None or not (80.0 <= cong <= 4000.0):
            raise ValidationError("stroop_60s requires congruent_rt_ms in [80, 4000]")
        if incong is None or not (80.0 <= incong <= 4000.0):
            raise ValidationError("stroop_60s requires incongruent_rt_ms in [80, 4000]")
        if interf is None:
            interf = round(incong - cong, 1)
        if not (-1000.0 <= interf <= 2500.0):
            raise ValidationError("stroop_60s interference_ms out of bounds [-1000, 2500]")
        if acc is None or not (0.0 <= acc <= 100.0):
            raise ValidationError("stroop_60s requires accuracy_pct in [0, 100]")
        if trials is None or not (5 <= trials <= 300):
            raise ValidationError("stroop_60s requires trials_count in [5, 300]")
        if duration_sec is None:
            duration_sec = 60.0
        if not (15.0 <= duration_sec <= 300.0):
            raise ValidationError("stroop_60s duration_sec must be in [15, 300]")

        metrics.update(
            {
                "congruent_rt_ms": round(cong, 1),
                "incongruent_rt_ms": round(incong, 1),
                "interference_ms": round(interf, 1),
                "accuracy_pct": round(acc, 1),
                "trials_count": int(trials),
            }
        )
        primary_score = round(interf, 1)

    elif kind == "n_back_2_90s":
        hits = _require_optional_int(raw_m, "hits", field_label="hits")
        fa = _require_optional_int(raw_m, "false_alarms", field_label="false_alarms")
        misses = _require_optional_int(raw_m, "misses", field_label="misses")
        acc = _require_optional_float(raw_m, "accuracy_pct", field_label="accuracy_pct")
        trials = _require_optional_int(raw_m, "trials_count", field_label="trials_count")
        d_prime = _require_optional_float(raw_m, "d_prime", field_label="d_prime")

        if hits is None or not (0 <= hits <= 200):
            raise ValidationError("n_back_2_90s requires hits in [0, 200]")
        if fa is None or not (0 <= fa <= 200):
            raise ValidationError("n_back_2_90s requires false_alarms in [0, 200]")
        if misses is None or not (0 <= misses <= 200):
            raise ValidationError("n_back_2_90s requires misses in [0, 200]")
        if trials is None or not (5 <= trials <= 300):
            raise ValidationError("n_back_2_90s requires trials_count in [5, 300]")
        if hits + misses > trials or fa > trials:
            raise ValidationError("n_back_2_90s hits+misses and false_alarms must not exceed trials_count")
        if acc is None or not (0.0 <= acc <= 100.0):
            raise ValidationError("n_back_2_90s requires accuracy_pct in [0, 100]")
        if d_prime is not None and not (-5.0 <= d_prime <= 5.0):
            raise ValidationError("n_back_2_90s d_prime must be in [-5, 5]")
        if duration_sec is None:
            duration_sec = 90.0
        if not (20.0 <= duration_sec <= 300.0):
            raise ValidationError("n_back_2_90s duration_sec must be in [20, 300]")

        metrics.update(
            {
                "hits": int(hits),
                "false_alarms": int(fa),
                "misses": int(misses),
                "accuracy_pct": round(acc, 1),
                "trials_count": int(trials),
            }
        )
        if d_prime is not None:
            metrics["d_prime"] = round(d_prime, 2)
        primary_score = round(acc, 1)

    else:  # schulte_5x5
        comp_sec = _require_optional_float(raw_m, "completion_sec", field_label="completion_sec")
        if comp_sec is None:
            comp_sec = duration_sec
        errors = _require_optional_int(raw_m, "errors_count", field_label="errors_count")
        if errors is None:
            errors = 0
        grid_size = _require_optional_int(raw_m, "grid_size", field_label="grid_size")
        if grid_size is None:
            grid_size = 5

        if comp_sec is None or not (5.0 <= comp_sec <= 300.0):
            raise ValidationError("schulte_5x5 requires completion_sec in [5, 300]")
        if not (0 <= errors <= 100):
            raise ValidationError("schulte_5x5 errors_count must be in [0, 100]")
        if grid_size != 5:
            raise ValidationError("schulte_5x5 only supports grid_size == 5")
        duration_sec = comp_sec

        metrics.update(
            {
                "completion_sec": round(comp_sec, 1),
                "errors_count": int(errors),
                "grid_size": 5,
            }
        )
        primary_score = round(comp_sec, 1)

    raw_sid = str(payload.get("session_id") or payload.get("client_event_id") or "").strip()
    if raw_sid:
        if ".." in raw_sid or not _SAFE_ID_RE.fullmatch(raw_sid):
            raise ValidationError("Invalid session_id / client_event_id format")
        session_id = raw_sid[:96]
    else:
        digest = hashlib.sha256(f"{kind}|{completed_iso}|{primary_score}".encode("utf-8")).hexdigest()[:16]
        session_id = f"warm-{kind}-{digest}"

    raw_src = str(payload.get("source_id") or "yamir_hub").strip().lower()
    source_id = raw_src if _SAFE_SOURCE_RE.fullmatch(raw_src) else "yamir_hub"
    now_iso = utc_now_iso()

    conn, resolved_db = _open_rw_db(live_db_path)
    try:
        _ensure_warmup_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            """
            SELECT session_id, date, kind, completed_at, duration_sec,
                   primary_score, primary_unit, metrics_json, source_id
            FROM cognitive_warmup_sessions
            WHERE session_id = ?
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        deduplicated = existing is not None
        if existing is None:
            conn.execute(
                """
                INSERT INTO cognitive_warmup_sessions (
                    session_id, date, kind, completed_at, duration_sec,
                    primary_score, primary_unit, metrics_json, source_id, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    local_date,
                    kind,
                    completed_iso,
                    round(float(duration_sec), 1),
                    primary_score,
                    spec.primary_unit,
                    json.dumps(metrics, ensure_ascii=False, sort_keys=True),
                    source_id,
                    now_iso,
                ),
            )
            stored_session = {
                "session_id": session_id,
                "date": local_date,
                "kind": kind,
                "completed_at": completed_iso,
                "duration_sec": round(float(duration_sec), 1),
                "primary_score": primary_score,
                "primary_unit": spec.primary_unit,
                "metrics": metrics,
                "source_id": source_id,
            }
        else:
            try:
                ex_m = json.loads(existing["metrics_json"]) if existing["metrics_json"] else {}
            except ValueError:
                ex_m = {}
            stored_session = {
                "session_id": str(existing["session_id"]),
                "date": str(existing["date"])[:10],
                "kind": str(existing["kind"]),
                "completed_at": str(existing["completed_at"]),
                "duration_sec": round(float(existing["duration_sec"]), 1),
                "primary_score": round(float(existing["primary_score"]), 2),
                "primary_unit": str(existing["primary_unit"]),
                "metrics": ex_m if isinstance(ex_m, dict) else {},
                "source_id": str(existing["source_id"]),
            }
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
        _chmod_0600_best_effort(resolved_db)

    return {
        "ok": True,
        "not_a_diagnosis": True,
        "mode": "warmup_training",
        "isolated_from_diagnostics": True,
        "deduplicated": deduplicated,
        "session": stored_session,
    }


def _compute_state_check_baseline(
    spec: CognitiveProtocolSpec,
    rows_30d: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    scores = [float(r["primary_score"]) for r in rows_30d if _safe_float(r.get("primary_score")) is not None]
    latest = dict(rows_30d[0]) if rows_30d else None
    n = len(scores)
    if n < 3:
        return {
            "kind": spec.kind,
            "eligible": False,
            "count_30d": n,
            "min_required": 3,
            "median_30d": round(float(median(scores)), 1) if n > 0 else None,
            "p25_30d": None,
            "p75_30d": None,
            "unit": spec.primary_unit,
            "latest": latest,
            "status": "insufficient_data",
            "summary_ru": (
                f"Собрано {n} из 3 замеров за 30 дней — личный коридор появится после 3 завершённых проверок."
                if n > 0
                else "Замеров за 30 дней пока нет."
            ),
        }

    s_sorted = sorted(scores)
    med = round(float(median(s_sorted)), 1)
    p25 = round(_percentile(s_sorted, 0.25), 1)
    p75 = round(_percentile(s_sorted, 0.75), 1)
    latest_score = float(latest["primary_score"]) if latest is not None else med

    if p25 <= latest_score <= p75:
        status = "in_personal_norm"
        summary_ru = f"Последний замер ({latest_score:g} {spec.primary_unit}) в твоём обычном коридоре ({p25:g}–{p75:g})."
    elif (spec.lower_is_better and latest_score < p25) or ((not spec.lower_is_better) and latest_score > p75):
        status = "better_than_norm"
        summary_ru = f"Последний замер ({latest_score:g} {spec.primary_unit}) бодрее твоей 30-дневной медианы ({med:g})."
    else:
        status = "slower_than_norm"
        summary_ru = (
            f"Последний замер ({latest_score:g} {spec.primary_unit}) просел относительно личной медианы ({med:g}) — "
            "сигнал сверять сон, нагрузку или сделать паузу."
        )

    return {
        "kind": spec.kind,
        "eligible": True,
        "count_30d": n,
        "min_required": 3,
        "median_30d": med,
        "p25_30d": p25,
        "p75_30d": p75,
        "unit": spec.primary_unit,
        "latest": latest,
        "status": status,
        "summary_ru": summary_ru,
    }


def _spec_to_public_dict(spec: CognitiveProtocolSpec) -> dict[str, Any]:
    return {
        "kind": spec.kind,
        "mode": spec.mode,
        "title_ru": spec.title_ru,
        "short_title_ru": spec.short_title_ru,
        "duration_sec": spec.duration_sec,
        "evidence_level": spec.evidence_level,
        "primary_metric_key": spec.primary_metric_key,
        "primary_metric_label_ru": spec.primary_metric_label_ru,
        "primary_unit": spec.primary_unit,
        "lower_is_better": spec.lower_is_better,
        "submit_endpoint": spec.submit_endpoint,
        "protocol_version": spec.protocol_version,
        "instruction_ru": spec.instruction_ru,
        "scientific_basis_ru": spec.scientific_basis_ru,
        "when_to_use_ru": spec.when_to_use_ru,
        "payload_example": dict(spec.payload_example),
        "not_a_diagnosis": True,
    }


def get_cognitive_studio_payload_ro(
    live_db_path: Path | str,
    *,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
    history_limit: int = 20,
) -> dict[str, Any]:
    """Read-only Cognitive Studio payload with strict `state_check` vs `warmup_training` separation."""
    ref_day = (
        validate_civil_date_str(target_date)
        if target_date and str(target_date).strip()
        else _today_local_date(tz_offset_minutes)
    )
    ref_iso = ref_day.isoformat()
    cutoff_30d = (ref_day - timedelta(days=29)).isoformat()
    cutoff_7d = (ref_day - timedelta(days=6)).isoformat()
    if isinstance(history_limit, bool) or not isinstance(history_limit, int) or history_limit < 1:
        raise ValidationError("limit must be a positive integer")
    cap = min(50, int(history_limit))

    state_rows_by_kind: dict[str, list[dict[str, Any]]] = {k: [] for k in STATE_CHECK_KINDS}
    state_recent: list[dict[str, Any]] = []
    warmup_recent: list[dict[str, Any]] = []
    warmup_7d_count = 0
    muse_today = False

    conn = _open_ro_db(live_db_path)
    try:
        if conn is not None:
            if _table_exists(conn, "cognitive_assessments"):
                # Query per kind so high-frequency runs of one test never evict another test's 30d baseline
                all_state_items: list[dict[str, Any]] = []
                for k_name in sorted(STATE_CHECK_KINDS):
                    for r in conn.execute(
                        """
                        SELECT assessment_id, date, kind, measured_at, linked_session_id,
                               linked_trial_id, primary_score, primary_unit, metrics_json, source_id
                        FROM cognitive_assessments
                        WHERE kind = ?
                          AND date >= ? AND date <= ?
                        ORDER BY measured_at DESC
                        LIMIT 200
                        """,
                        (k_name, cutoff_30d, ref_iso),
                    ).fetchall():
                        try:
                            am = json.loads(r["metrics_json"]) if r["metrics_json"] else {}
                        except ValueError:
                            am = {}
                        item = {
                            "assessment_id": str(r["assessment_id"]),
                            "date": str(r["date"])[:10],
                            "kind": str(r["kind"]),
                            "mode": "state_check",
                            "measured_at": str(r["measured_at"]),
                            "linked_session_id": str(r["linked_session_id"]) if r["linked_session_id"] else None,
                            "linked_trial_id": str(r["linked_trial_id"]) if r["linked_trial_id"] else None,
                            "primary_score": round(float(r["primary_score"]), 2),
                            "primary_unit": str(r["primary_unit"]),
                            "metrics": am if isinstance(am, dict) else {},
                            "source_id": str(r["source_id"]),
                        }
                        state_rows_by_kind[k_name].append(item)
                        all_state_items.append(item)
                all_state_items.sort(key=lambda x: str(x.get("measured_at") or ""), reverse=True)
                state_recent = all_state_items[:cap]

            if _table_exists(conn, "cognitive_warmup_sessions"):
                for r in conn.execute(
                    """
                    SELECT session_id, date, kind, completed_at, duration_sec,
                           primary_score, primary_unit, metrics_json, source_id
                    FROM cognitive_warmup_sessions
                    WHERE date <= ?
                    ORDER BY completed_at DESC
                    LIMIT ?
                    """,
                    (ref_iso, cap),
                ).fetchall():
                    try:
                        wm = json.loads(r["metrics_json"]) if r["metrics_json"] else {}
                    except ValueError:
                        wm = {}
                    d_str = str(r["date"])[:10]
                    warmup_recent.append(
                        {
                            "session_id": str(r["session_id"]),
                            "date": d_str,
                            "kind": str(r["kind"]),
                            "mode": "warmup_training",
                            "completed_at": str(r["completed_at"]),
                            "duration_sec": round(float(r["duration_sec"]), 1),
                            "primary_score": round(float(r["primary_score"]), 2),
                            "primary_unit": str(r["primary_unit"]),
                            "metrics": wm if isinstance(wm, dict) else {},
                            "source_id": str(r["source_id"]),
                        }
                    )
                warmup_7d_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM cognitive_warmup_sessions WHERE date >= ? AND date <= ?",
                        (cutoff_7d, ref_iso),
                    ).fetchone()[0]
                )

            if _table_exists(conn, "muse_sessions"):
                row_m = conn.execute(
                    "SELECT 1 FROM muse_sessions WHERE date = ? LIMIT 1",
                    (ref_iso,),
                ).fetchone()
                muse_today = row_m is not None
    finally:
        if conn is not None:
            conn.close()

    state_specs = [s for s in COGNITIVE_STUDIO_CATALOG if s.mode == "state_check"]
    warmup_specs = [s for s in COGNITIVE_STUDIO_CATALOG if s.mode == "warmup_training"]

    baselines_by_kind = {
        s.kind: _compute_state_check_baseline(s, state_rows_by_kind.get(s.kind) or [])
        for s in state_specs
    }

    state_catalog = [
        {
            **_spec_to_public_dict(s),
            "baseline_30d": baselines_by_kind[s.kind],
        }
        for s in state_specs
    ]
    warmup_catalog = [
        {
            **_spec_to_public_dict(s),
            "latest": next((w for w in warmup_recent if w["kind"] == s.kind), None),
            "runs_in_history": sum(1 for w in warmup_recent if w["kind"] == s.kind),
        }
        for s in warmup_specs
    ]

    post_muse_tip = (
        "Сегодня уже есть сессия Muse — после неё лучше всего подходит PVT 60 с или Go/No-Go 60 с для привязки объективной реакции."
        if muse_today
        else None
    )

    return {
        "ok": True,
        "schema_version": COGNITIVE_STUDIO_SCHEMA_VERSION,
        "generated_at": utc_now_iso(),
        "target_date": ref_iso,
        "not_a_diagnosis": True,
        "honest_science_note_ru": HONEST_SCIENCE_NOTE_RU,
        "post_muse_recommendation_ru": post_muse_tip,
        "isolation_policy": {
            "state_check_table": "cognitive_assessments",
            "warmup_training_table": "cognitive_warmup_sessions",
            "warmup_excluded_from_baselines_and_synthesis": True,
        },
        "counts": {
            "state_check_protocols": len(state_catalog),
            "warmup_training_protocols": len(warmup_catalog),
            "state_check_runs_30d": sum(len(v) for v in state_rows_by_kind.values()),
            "warmup_runs_7d": warmup_7d_count,
        },
        "modes": {
            "state_check": {
                "title_ru": "Проверка состояния",
                "subtitle_ru": "Объективные 60-секундные замеры · идут в личную норму и Линию дня",
                "protocols": state_catalog,
                "recent": state_recent,
            },
            "warmup_training": {
                "title_ru": "Разминка внимания",
                "subtitle_ru": "Короткое переключение перед задачей · хранится отдельно от диагностики",
                "protocols": warmup_catalog,
                "recent": warmup_recent,
            },
        },
    }
