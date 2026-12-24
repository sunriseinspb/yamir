"""Pure stdlib Yamir Lab Engine: Russian Science Radar, Triage, Data-Driven Hypotheses, R-01Q Trials, and Day Events (T2-M4).

Security & epistemic invariants:
- Strictly stdlib (zero third-party deps, 0 LLM tokens).
- Read-only queries use `mode=ro` + `PRAGMA query_only=ON`.
- All writes use atomic `BEGIN IMMEDIATE` + `0600` file permissions and check red flags
  (`detect_text_red_flags`) immediately on user-supplied text.
- Never fabricates causal claims; every external study and personal hypothesis carries
  honest `C1`–`C4` grading, explicit limitations, and `not_a_diagnosis=True`.
- External URLs strictly filtered to `https://` / `http://`; HTML/control chars stripped.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from statistics import median
from typing import Any, Mapping

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_activity import get_yamir_user_prefs_ro, list_recent_activity_ro
from .yamir_body import compute_personal_baselines
from .yamir_calendar import CALENDAR_SOURCES, ensure_calendar_events_schema
from .yamir_cognitive import get_cognitive_studio_payload_ro
from .yamir_environment import validate_civil_date_str
try:
    from .yamir_i18n import localize_api_payload, resolve_yamir_locale
except ImportError:  # pragma: no cover
    resolve_yamir_locale = lambda q=None, a=None, p=None: "ru"  # type: ignore[assignment]
    localize_api_payload = lambda payload, loc="ru": ({**payload, "locale": loc} if isinstance(payload, dict) else payload)  # type: ignore[assignment]
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_probe import RED_FLAG_GUIDANCE, detect_text_red_flags, validate_safe_health_db_path
from .yamir_research import (
    RESEARCH_CONTRACT_ID,
    _count_ab_switches,
    _ensure_research_schema,
    _import_n1_statespace,
    _safe_float,
    create_research_trial,
    log_trial_case,
    read_lab_annotations,
    review_research_trial,
    stop_research_trial,
)
from .yamir_runtime_config import get_yamir_host_profile
from .yamir_science_radar import get_radar_runs_status_ro
from .yamir_solar import compute_solar_day

CURATED_RADAR_PATH = Path(__file__).resolve().parent / "yamir_radar_curated_ru.json"
CURATED_RADAR_EN_PATH = Path(__file__).resolve().parent / "yamir_radar_curated_en.json"

TRIAGE_STATUSES: frozenset[str] = frozenset({"new", "saved", "reviewed", "dismissed", "accepted"})
REMINDER_CADENCES: frozenset[str] = frozenset(
    {
        "none",
        "daily_morning",
        "daily_evening",
        "custom_time",
        "after_session",
        "on_session_start",
        "calendar_window",
        "interval_timer",
    }
)
TRIAL_TRIGGER_MODES: frozenset[str] = frozenset(
    {"muse_session", "calendar_window", "interval_timer", "fixed_time", "daily_checkin"}
)
TIMER_KINDS: frozenset[str] = frozenset({"session_break", "day_experiment", "snooze_followup"})
ALLOWED_SNOOZE_MINUTES: frozenset[int] = frozenset({0, 15, 30, 60})
PING_CHANNELS: tuple[str, ...] = ("voice", "push", "telegram")
DEFAULT_PING_CHANNELS: tuple[str, ...] = ("voice", "push", "telegram")
DAY_EVENT_CATEGORIES: frozenset[str] = frozenset({"meeting", "focus", "health", "personal", "habit"})

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TAG_RE = re.compile(r"<[^>]+>")
_ITEM_ID_RE = re.compile(r"^[A-Za-z0-9:._/-]{2,180}$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

_TOPIC_RU_MAP: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (
        ("circadian", "melatonin", "light", "chronotype"),
        "Свет и циркадный ритм",
        "Влияние утреннего и вечернего освещения на циркадный ритм, сон и дневную бодрость.",
        "Сравнить 5–7 дней с тёплым приглушённым светом за 90 мин до сна против обычного вечера (оценка засыпания и ясности утром 1–5).",
    ),
    (
        ("co2", "indoor", "air", "ventilation", "temperature", "humidity"),
        "Среда и воздух",
        "Влияние микроклимата помещения (CO₂, PM2.5, влажности и температуры) на когнитивную ясность и восстановление.",
        "Сопоставить показания датчиков Home Assistant (CO₂ / PM2.5 / влажность) с утренней ясностью и вечерним фокусом в серии из 7–10 дней.",
    ),
    (
        ("eeg", "muse", "alpha", "theta", "brain", "fnirs", "staging"),
        "ЭЭГ и внимание",
        "Носимый ЭЭГ и объективные маркеры фокуса, когнитивной усталости и фаз сна.",
        "Проверить на 3–5 рабочих или ночных сессиях Muse S Athena (NeuroLab), сравнивая объективный ритм с субъективной ясностью 1–5.",
    ),
    (
        ("hrv", "autonomic", "heart rate", "recovery", "stress", "vagal", "respir"),
        "HRV и восстановление",
        "Реакция вариабельности сердечного ритма (HRV) и вегетативной нервной системы на стресс, дыхание и отдых.",
        "Проверить сдвиг пульса/HRV и субъективного напряжения до и после короткой 5-минутной дыхательной паузы или прогулки.",
    ),
    (
        ("sleep", "insomnia", "nap", "rem", "deep sleep"),
        "Сон и архитектура",
        "Структура сна, глубина восстановления и факторы, влияющие на качество ночного отдыха.",
        "Отследить длительность сна и утреннее ощущение ресурса (1–5) в 10-дневном эксперименте с одной контролируемой привычкой перед сном.",
    ),
)

_DESIGN_RU: dict[str, str] = {
    "systematic_review_or_meta": "Систематический обзор / мета-анализ",
    "randomized_controlled_trial": "РКИ (рандомизированное исследование)",
    "observational_or_cohort": "Когортное / наблюдательное исследование",
    "narrative_review_or_other": "Обзор / пилот",
}

_SOURCE_DB_RU: dict[str, str] = {
    "pubmed": "PubMed",
    "europe_pmc": "Europe PMC",
    "openalex": "OpenAlex",
    "biorxiv": "bioRxiv (препринт)",
    "medrxiv": "medRxiv (препринт)",
    "curated_yamir": "Редакция ЯМИР",
}


def _clean_text(raw: Any, *, max_len: int = 400) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = _CTRL_RE.sub("", _TAG_RE.sub("", raw)).strip()
    return cleaned[:max_len]


def _safe_url(raw: Any) -> str:
    from .yamir_science_radar import _sanitize_paper_url

    return _sanitize_paper_url(raw) or ""


def _open_ro(live_db_path: Path | str | None) -> sqlite3.Connection | None:
    if live_db_path is None:
        return None
    raw_p = Path(str(live_db_path)).expanduser()
    if raw_p.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_p)
    if resolved.is_symlink() or not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
    except Exception:
        conn.close()
        raise
    return conn


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        is not None
    )


def _ensure_lab_hub_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_radar_triage (
            item_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            linked_trial_id TEXT,
            reminder_cadence TEXT NOT NULL DEFAULT 'none',
            note TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_trial_ping_prefs (
            trial_id TEXT PRIMARY KEY,
            reminder_cadence TEXT NOT NULL DEFAULT 'daily_evening',
            channels_json TEXT NOT NULL DEFAULT '["voice","push","telegram"]',
            session_break_min INTEGER NOT NULL DEFAULT 25,
            reminder_time_local TEXT,
            snooze_minutes INTEGER NOT NULL DEFAULT 0,
            trigger_mode TEXT NOT NULL DEFAULT 'daily_checkin',
            action_delay_min INTEGER NOT NULL DEFAULT 60,
            muse_relevant INTEGER NOT NULL DEFAULT 0,
            calendar_aware INTEGER NOT NULL DEFAULT 1,
            day_window_start TEXT DEFAULT '09:30',
            day_window_end TEXT DEFAULT '19:00',
            prompt_action_short_ru TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    existing_pref_cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(yamir_trial_ping_prefs)").fetchall()
    }
    if "reminder_time_local" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN reminder_time_local TEXT")
    if "snooze_minutes" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN snooze_minutes INTEGER NOT NULL DEFAULT 0")
    if "trigger_mode" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN trigger_mode TEXT NOT NULL DEFAULT 'daily_checkin'")
    if "action_delay_min" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN action_delay_min INTEGER NOT NULL DEFAULT 60")
    if "muse_relevant" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN muse_relevant INTEGER NOT NULL DEFAULT 0")
    if "calendar_aware" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN calendar_aware INTEGER NOT NULL DEFAULT 1")
    if "day_window_start" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN day_window_start TEXT DEFAULT '09:30'")
    if "day_window_end" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN day_window_end TEXT DEFAULT '19:00'")
    if "prompt_action_short_ru" not in existing_pref_cols:
        conn.execute("ALTER TABLE yamir_trial_ping_prefs ADD COLUMN prompt_action_short_ru TEXT DEFAULT ''")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_trial_timers (
            timer_id TEXT PRIMARY KEY,
            trial_id TEXT NOT NULL,
            civil_date TEXT NOT NULL,
            kind TEXT NOT NULL,
            action_label_ru TEXT NOT NULL,
            delay_min INTEGER NOT NULL,
            armed_at_utc TEXT NOT NULL,
            fire_at_utc TEXT NOT NULL,
            linked_session_id TEXT,
            status TEXT NOT NULL DEFAULT 'armed',
            channels_json TEXT NOT NULL DEFAULT '["push","telegram"]',
            updated_at_utc TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ytt_date_status ON yamir_trial_timers(civil_date, status, fire_at_utc)"
    )
    ensure_calendar_events_schema(conn)


def _normalize_ping_channels(raw: Any) -> list[str]:
    if raw is None:
        return list(DEFAULT_PING_CHANNELS)
    if not isinstance(raw, (list, tuple, set)):
        raise ValidationError("ping_channels must be a list of channel names")
    seen: list[str] = []
    for item in raw:
        ch = str(item or "").strip().lower()
        if ch not in PING_CHANNELS:
            raise ValidationError(f"Unsupported ping channel: {ch!r}")
        if ch not in seen:
            seen.append(ch)
    return seen


def _parse_session_break_min(raw: Any, *, default: int = 25) -> int:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise ValidationError("session_break_min must be an integer between 0 and 180")
    try:
        val = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError("session_break_min must be an integer between 0 and 180") from exc
    if not (0 <= val <= 180):
        raise ValidationError("session_break_min must be between 0 and 180")
    return val


def _parse_action_delay_min(raw: Any, *, default: int = 60) -> int:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise ValidationError("action_delay_min must be an integer between 5 and 240")
    try:
        val = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError("action_delay_min must be an integer between 5 and 240") from exc
    if not (5 <= val <= 240):
        raise ValidationError("action_delay_min must be between 5 and 240")
    return val


_DELAY_MIN_RE = re.compile(r"(?:через|кажды[ех]|на|после|раз\s+в)?\s*(\d{1,3})\s*(?:мин(?:ут[уы]?)?|m\b)", re.IGNORECASE)
_DELAY_HOUR_RE = re.compile(r"(?:через|кажд\w+|раз\s+в)\s*(\d)?\s*(?:час\w*)", re.IGNORECASE)


def infer_trial_execution_profile(
    question: str,
    planned_action: str,
    primary_outcome: str = "",
) -> dict[str, Any]:
    """Deterministically infer adaptive trigger_mode, delay, Muse relevance, and short Zero-PHI action label."""
    combined = f"{question} {planned_action} {primary_outcome}".strip().lower()

    # 1. Extract explicit delay in minutes if mentioned ("встать через 60 минут", "каждый час", "на 25 мин сессии")
    inferred_delay: int | None = None
    for m_min in _DELAY_MIN_RE.finditer(combined):
        cand = int(m_min.group(1))
        if 5 <= cand <= 240:
            inferred_delay = cand
            break
    if inferred_delay is None and _DELAY_HOUR_RE.search(combined):
        m_hr = _DELAY_HOUR_RE.search(combined)
        hrs = int(m_hr.group(1)) if (m_hr and m_hr.group(1)) else 1
        inferred_delay = max(15, min(240, hrs * 60))

    muse_tokens = ("muse", "мьюз", "мусе", "ээг", "eeg", "нейролаб", "neurolab", "фокус", "перегруз", "дыхан", "dmn", "вниман", "медитац")
    explicit_muse_tokens = ("muse", "мьюз", "мусе", "ээг", "eeg", "нейролаб", "neurolab", "во время сессии", "сессии muse")
    daytime_window_tokens = (
        "встать",
        "вставать",
        "размин",
        "прогул",
        "перерыв",
        "пауза",
        "паузу",
        "буфер",
        "созвон",
        "встреч",
        "проветр",
        "вод",
        "дневной свет",
        "глаз",
        "спин",
        "сиден",
    )
    evening_fixed_tokens = ("перед сном", "до сна", "вечер", "кофе до", "после 13", "после 14", "тёплый свет", "теплый свет")

    muse_relevant = any(tok in combined for tok in muse_tokens)
    explicit_muse = any(tok in combined for tok in explicit_muse_tokens)
    is_daytime_window = any(tok in combined for tok in daytime_window_tokens)
    is_evening_fixed = any(tok in combined for tok in evening_fixed_tokens)

    if explicit_muse:
        trigger_mode = "muse_session"
        delay_min = inferred_delay or 30
        calendar_aware = False
    elif is_evening_fixed:
        trigger_mode = "fixed_time"
        delay_min = inferred_delay or 60
        calendar_aware = False
    elif is_daytime_window:
        trigger_mode = "calendar_window"
        delay_min = inferred_delay or 60
        calendar_aware = True
    elif inferred_delay is not None:
        trigger_mode = "interval_timer"
        delay_min = inferred_delay
        calendar_aware = True
    else:
        trigger_mode = "daily_checkin"
        delay_min = inferred_delay or 60
        calendar_aware = True

    # Build safe short Russian label (Zero-PHI)
    if "вста" in combined or "размин" in combined or "сиден" in combined:
        short_ru = "Встать и размяться"
    elif "дыхан" in combined:
        short_ru = "Дыхательная пауза"
    elif "проветр" in combined or "co2" in combined or "воздух" in combined:
        short_ru = "Проветрить комнату"
    elif "прогул" in combined or "дневной свет" in combined:
        short_ru = "Короткая прогулка / свет"
    elif "буфер" in combined or "встреч" in combined or "созвон" in combined:
        short_ru = "Тихий буфер после встречи"
    elif "пауз" in combined or "перерыв" in combined:
        short_ru = "Короткий перерыв без экрана"
    elif "вод" in combined:
        short_ru = "Выпить стакан воды"
    elif "свет" in combined:
        short_ru = "Приглушить свет перед сном"
    elif "кофе" in combined:
        short_ru = "Отсечка кофеина"
    else:
        short_ru = "Шаг активного эксперимента"

    return {
        "trigger_mode": trigger_mode,
        "action_delay_min": int(delay_min),
        "muse_relevant": bool(muse_relevant),
        "calendar_aware": bool(calendar_aware),
        "day_window_start": "09:30",
        "day_window_end": "19:00",
        "prompt_action_short_ru": short_ru,
    }


def _load_trial_ping_prefs_ro(conn: sqlite3.Connection | None) -> dict[str, dict[str, Any]]:
    if conn is None or not _table_exists(conn, "yamir_trial_ping_prefs"):
        return {}
    cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(yamir_trial_ping_prefs)").fetchall()
    }
    opt_cols = (
        "reminder_time_local",
        "snooze_minutes",
        "trigger_mode",
        "action_delay_min",
        "muse_relevant",
        "calendar_aware",
        "day_window_start",
        "day_window_end",
        "prompt_action_short_ru",
    )
    extra = "".join(f", {c}" for c in opt_cols if c in cols)
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        f"SELECT trial_id, reminder_cadence, channels_json, session_break_min{extra} FROM yamir_trial_ping_prefs"
    ).fetchall():
        try:
            chs = json.loads(str(r["channels_json"] or "[]"))
            channels = [str(c) for c in chs if str(c) in PING_CHANNELS]
        except ValueError:
            channels = list(DEFAULT_PING_CHANNELS)
        item: dict[str, Any] = {
            "reminder_cadence": str(r["reminder_cadence"] or "daily_evening"),
            "ping_channels": channels,
            "session_break_min": int(r["session_break_min"]) if r["session_break_min"] is not None else 25,
            "reminder_time_local": str(r["reminder_time_local"]) if ("reminder_time_local" in cols and r["reminder_time_local"]) else None,
            "snooze_minutes": int(r["snooze_minutes"]) if ("snooze_minutes" in cols and r["snooze_minutes"] is not None) else 0,
            "has_explicit_profile": "trigger_mode" in cols,
        }
        if "trigger_mode" in cols and r["trigger_mode"]:
            item["trigger_mode"] = str(r["trigger_mode"])
        if "action_delay_min" in cols and r["action_delay_min"] is not None:
            item["action_delay_min"] = int(r["action_delay_min"])
        if "muse_relevant" in cols and r["muse_relevant"] is not None:
            item["muse_relevant"] = bool(int(r["muse_relevant"]))
        if "calendar_aware" in cols and r["calendar_aware"] is not None:
            item["calendar_aware"] = bool(int(r["calendar_aware"]))
        if "day_window_start" in cols and r["day_window_start"]:
            item["day_window_start"] = str(r["day_window_start"])
        if "day_window_end" in cols and r["day_window_end"]:
            item["day_window_end"] = str(r["day_window_end"])
        if "prompt_action_short_ru" in cols and r["prompt_action_short_ru"]:
            item["prompt_action_short_ru"] = str(r["prompt_action_short_ru"])
        out[str(r["trial_id"])] = item
    return out


def _timer_dates(civil_date: str, tz: timezone) -> tuple[str, str, str]:
    """The maximum delay is four hours. Only yesterday can carry into today."""
    midnight = datetime.fromisoformat(civil_date).replace(tzinfo=tz)
    yesterday = (midnight - timedelta(days=1)).date().isoformat()
    return civil_date, yesterday, midnight.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _load_active_timers_ro(
    conn: sqlite3.Connection | None,
    *,
    civil_date: str,
    tz_offset_minutes: int = 180,
) -> list[dict[str, Any]]:
    if conn is None or not _table_exists(conn, "yamir_trial_timers"):
        return []
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    rows = conn.execute(
        """
        SELECT timer_id, trial_id, civil_date, kind, action_label_ru, delay_min,
               armed_at_utc, fire_at_utc, linked_session_id, status, channels_json
        FROM yamir_trial_timers
        WHERE (civil_date = ? OR (civil_date = ? AND fire_at_utc >= ?))
          AND status IN ('armed', 'fired')
        ORDER BY armed_at_utc DESC
        """,
        _timer_dates(civil_date, tz),
    ).fetchall()
    by_kind: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        tid = str(r["trial_id"])
        key = (tid, str(r["kind"]))
        if key in by_kind:
            continue
        fire_s = str(r["fire_at_utc"] or "")
        fire_hhmm = None
        try:
            dt = datetime.fromisoformat(fire_s[:-1] + "+00:00" if fire_s.endswith("Z") else fire_s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            loc = dt.astimezone(tz)
            fire_hhmm = f"{loc.hour:02d}:{loc.minute:02d}"
        except ValueError:
            pass
        by_kind[key] = {
            "timer_id": str(r["timer_id"]),
            "trial_id": tid,
            "kind": str(r["kind"]),
            "action_label_ru": str(r["action_label_ru"]),
            "delay_min": int(r["delay_min"]),
            "armed_at_utc": str(r["armed_at_utc"]),
            "fire_at_utc": fire_s,
            "fire_local_hhmm": fire_hhmm,
            "linked_session_id": str(r["linked_session_id"]) if r["linked_session_id"] else None,
            "status": str(r["status"]),
        }
    return list(by_kind.values())


def _load_active_timers_map_ro(
    conn: sqlite3.Connection | None, *, civil_date: str, tz_offset_minutes: int = 180,
) -> dict[str, dict[str, Any]]:
    # Cards show the latest timer per trial, the timers endpoint lists all kinds.
    by_trial: dict[str, dict[str, Any]] = {}
    for timer in _load_active_timers_ro(conn, civil_date=civil_date, tz_offset_minutes=tz_offset_minutes):
        by_trial.setdefault(timer["trial_id"], timer)
    return by_trial


def list_active_trial_timers_ro(
    live_db_path: Path | str,
    *,
    civil_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Read active/fired timers for today strictly in `mode=ro`."""
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    eff_date = (
        validate_civil_date_str(civil_date).isoformat()
        if civil_date and str(civil_date).strip()
        else datetime.now(timezone.utc).astimezone(tz).date().isoformat()
    )
    conn = _open_ro(live_db_path)
    if conn is None:
        return {"ok": True, "date": eff_date, "timers": [], "not_a_diagnosis": True}
    try:
        timers = _load_active_timers_ro(conn, civil_date=eff_date, tz_offset_minutes=tz_offset_minutes)
        return {
            "ok": True,
            "date": eff_date,
            "timers": timers,
            "not_a_diagnosis": True,
        }
    finally:
        conn.close()


def arm_trial_timer(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Arm a real countdown reminder timer for a hypothesis (Muse session break, daytime interval, or snooze)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")
    trial_id = str(payload.get("trial_id") or "").strip()
    if not trial_id or not _ITEM_ID_RE.fullmatch(trial_id):
        raise ValidationError("Invalid trial_id")

    kind = str(payload.get("kind") or "day_experiment").strip().lower()
    if kind not in TIMER_KINDS:
        raise ValidationError(f"kind must be one of {sorted(TIMER_KINDS)}")

    raw_delay = payload.get("delay_min")
    delay_min: int | None = None
    if raw_delay is not None and raw_delay != "":
        if isinstance(raw_delay, bool):
            raise ValidationError("delay_min must be an integer between 1 and 240")
        try:
            delay_min = int(raw_delay)
        except (TypeError, ValueError) as exc:
            raise ValidationError("delay_min must be an integer between 1 and 240") from exc
        if not (1 <= delay_min <= 240):
            raise ValidationError("delay_min must be between 1 and 240")

    linked_sid = _clean_text(payload.get("linked_session_id") or "", max_len=120) or None
    custom_label = _clean_text(payload.get("action_label_ru") or "", max_len=80) or None
    if custom_label:
        rf = detect_text_red_flags(custom_label)
        if rf:
            return {
                "ok": True,
                "red_flag": True,
                "red_flags": rf,
                "red_flag_guidance": RED_FLAG_GUIDANCE,
                "not_a_diagnosis": True,
            }

    eff_now = now_utc or datetime.now(timezone.utc)
    if eff_now.tzinfo is None:
        eff_now = eff_now.replace(tzinfo=timezone.utc)
    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    civil_date = eff_now.astimezone(tz).date().isoformat()
    armed_iso = eff_now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_research_schema(conn)
        _ensure_lab_hub_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        tr_row = conn.execute(
            "SELECT trial_id, question, planned_action, primary_outcome_definition FROM research_trials WHERE trial_id = ?",
            (trial_id,),
        ).fetchone()
        if tr_row is None:
            conn.execute("ROLLBACK")
            raise ValidationError(f"Unknown trial_id: {trial_id}")

        pref_map = _load_trial_ping_prefs_ro(conn)
        pref = pref_map.get(trial_id) or {}
        inferred = infer_trial_execution_profile(
            str(tr_row["question"] or ""),
            str(tr_row["planned_action"] or ""),
            str(tr_row["primary_outcome_definition"] or ""),
        )
        eff_delay = delay_min if delay_min is not None else int(pref.get("action_delay_min") or inferred["action_delay_min"])
        eff_label = custom_label or str(pref.get("prompt_action_short_ru") or inferred["prompt_action_short_ru"])[:80]
        eff_channels = pref.get("ping_channels") if "ping_channels" in pref else ["push", "telegram"]
        if not eff_channels:
            eff_channels = ["push", "telegram"]

        fire_dt = eff_now + timedelta(minutes=eff_delay)
        fire_iso = fire_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        fire_local_hhmm = fire_dt.astimezone(tz).strftime("%H:%M")

        # Use the same day window as the active list, including timers still
        # counting down at midnight. Stored fire timestamps are UTC ISO strings.
        conn.execute(
            """
            UPDATE yamir_trial_timers
            SET status = 'cancelled', updated_at_utc = ?
            WHERE trial_id = ? AND (civil_date = ? OR (civil_date = ? AND fire_at_utc >= ?))
              AND kind = ? AND status = 'armed'
            """,
            (armed_iso, trial_id, *_timer_dates(civil_date, tz), kind),
        )
        timer_id = "tmr-" + hashlib.sha256(f"{trial_id}|{kind}|{armed_iso}".encode("utf-8")).hexdigest()[:12]
        conn.execute(
            """
            INSERT INTO yamir_trial_timers (
                timer_id, trial_id, civil_date, kind, action_label_ru, delay_min,
                armed_at_utc, fire_at_utc, linked_session_id, status, channels_json, updated_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'armed', ?, ?)
            ON CONFLICT(timer_id) DO UPDATE SET
                civil_date = excluded.civil_date,
                action_label_ru = excluded.action_label_ru,
                delay_min = excluded.delay_min,
                armed_at_utc = excluded.armed_at_utc,
                fire_at_utc = excluded.fire_at_utc,
                linked_session_id = excluded.linked_session_id,
                status = 'armed',
                channels_json = excluded.channels_json,
                updated_at_utc = excluded.updated_at_utc
            """,
            (
                timer_id,
                trial_id,
                civil_date,
                kind,
                eff_label,
                eff_delay,
                armed_iso,
                fire_iso,
                linked_sid,
                json.dumps(eff_channels),
                armed_iso,
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "red_flag": False,
        "timer_id": timer_id,
        "trial_id": trial_id,
        "civil_date": civil_date,
        "kind": kind,
        "action_label_ru": eff_label,
        "delay_min": eff_delay,
        "armed_at_utc": armed_iso,
        "fire_at_utc": fire_iso,
        "fire_local_hhmm": fire_local_hhmm,
        "linked_session_id": linked_sid,
        "status": "armed",
        "not_a_diagnosis": True,
    }


def update_trial_timer_status(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Cancel or complete an armed/fired hypothesis timer (`0600`)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")
    action = str(payload.get("action") or "cancel").strip().lower()
    if action not in ("cancel", "complete"):
        raise ValidationError("action must be 'cancel' or 'complete'")
    new_status = "cancelled" if action == "cancel" else "completed"
    timer_id = str(payload.get("timer_id") or "").strip() or None
    trial_id = str(payload.get("trial_id") or "").strip() or None
    kind = str(payload.get("kind") or "").strip().lower() or None
    if not timer_id and not trial_id:
        raise ValidationError("timer_id or trial_id is required")

    now_iso = utc_now_iso()
    resolved = validate_safe_health_db_path(live_db_path)
    if not resolved.is_file():
        return {"ok": True, "updated": 0, "status": new_status, "not_a_diagnosis": True}
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        _ensure_lab_hub_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        if timer_id:
            cur = conn.execute(
                "UPDATE yamir_trial_timers SET status = ?, updated_at_utc = ? WHERE timer_id = ?",
                (new_status, now_iso, timer_id),
            )
        elif kind:
            cur = conn.execute(
                "UPDATE yamir_trial_timers SET status = ?, updated_at_utc = ? WHERE trial_id = ? AND kind = ? AND status IN ('armed', 'fired')",
                (new_status, now_iso, trial_id, kind),
            )
        else:
            cur = conn.execute(
                "UPDATE yamir_trial_timers SET status = ?, updated_at_utc = ? WHERE trial_id = ? AND status IN ('armed', 'fired')",
                (new_status, now_iso, trial_id),
            )
        updated = int(cur.rowcount or 0)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {
        "ok": True,
        "updated": updated,
        "status": new_status,
        "timer_id": timer_id,
        "trial_id": trial_id,
        "not_a_diagnosis": True,
    }


def _load_curated_ru_items(*, locale: str = "ru") -> list[dict[str, Any]]:
    is_en = locale == "en"
    radar_path = CURATED_RADAR_EN_PATH if (is_en and CURATED_RADAR_EN_PATH.is_file()) else CURATED_RADAR_PATH
    if not radar_path.is_file():
        return []
    try:
        data = json.loads(radar_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("items") if isinstance(data, Mapping) else None
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in items:
        if not isinstance(raw, Mapping) or not raw.get("id"):
            continue
        tier = str(raw.get("evidence_tier") or "pilot")
        grade = "C4" if "C4" in str(raw.get("evidence_badge") or "") else ("C3" if tier == "proven" else "C2")
        out.append(
            {
                "item_id": str(raw["id"]),
                "external_id": str(raw["id"]),
                "origin": "curated",
                "bucket": "verified_science" if tier == "proven" else "emerging_pilot",
                "evidence_level": grade,
                "evidence_badge_ru": _clean_text(raw.get("evidence_badge") or grade, max_len=80),
                "category_ru": _clean_text(raw.get("category") or ("Research" if is_en else "Исследование"), max_len=80),
                "title_ru": _clean_text((raw.get("title_en") if is_en else None) or raw.get("title_ru") or raw.get("title") or raw.get("paper_title") or "", max_len=240),
                "paper_title": _clean_text(raw.get("paper_title") or "", max_len=260),
                "authors_year": _clean_text(raw.get("authors_year") or "", max_len=160),
                "venue": _clean_text(raw.get("venue") or "", max_len=120),
                "source_db_ru": "YAMIR Editorial" if is_en else _SOURCE_DB_RU["curated_yamir"],
                "published_date": _clean_text(data.get("date") or "", max_len=20),
                "url": _safe_url(raw.get("url")),
                "summary_ru": _clean_text((raw.get("summary_en") if is_en else None) or raw.get("summary_ru") or "", max_len=700),
                "n_of_1_idea_ru": _clean_text(raw.get("n_of_1_idea") or "", max_len=500),
                "caveat_ru": _clean_text(raw.get("caveat_ru") or "", max_len=400),
                "digest_ru": raw.get("digest_ru") if isinstance(raw.get("digest_ru"), Mapping) else None,
            }
        )
    return out


def load_public_curated_radar_digest(*, limit: int = 6) -> dict[str, Any]:
    """Return strictly public curated Russian Science Radar digest (ZERO health_live.db access).

    Safe for Contract C4 LOCKED room-voice queries (`VoiceRouter.public_research_fn`):
    never opens SQLite, never discloses personal trials, notes, labs, or physiological metrics.
    """
    cap = max(1, min(int(limit), 20))
    curated = _load_curated_ru_items()[:cap]
    recent_literature = [
        {
            "item_id": item["item_id"],
            "title_ru": item["title_ru"],
            "evidence_level": item["evidence_level"],
            "category_ru": item["category_ru"],
            "summary_ru": item["summary_ru"][:220],
        }
        for item in curated
    ]
    return {
        "source": "curated_public_radar",
        "not_a_diagnosis": True,
        "recent_literature": recent_literature,
    }


def make_radar_short_ref(item_id: str) -> str:
    """Deterministic 10-hex short ref for Telegram 64-byte inline callback_data (`yr:<ref>:<act>`)."""
    return hashlib.sha256(str(item_id).strip().encode("utf-8")).hexdigest()[:10]


def resolve_radar_item_id_by_short_ref_ro(live_db_path: Path | str, short_ref: str) -> tuple[str | None, dict[str, Any] | None]:
    """Resolve a 10-hex short ref back to `(item_id, item_meta)` across curated and live radar items."""
    ref = str(short_ref or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8,16}", ref):
        return None, None
    for cur in _load_curated_ru_items():
        if make_radar_short_ref(cur["item_id"]) == ref:
            return cur["item_id"], cur
    conn = _open_ro(live_db_path)
    if conn is None:
        return None, None
    try:
        if not _table_exists(conn, "science_radar_items"):
            return None, None
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(science_radar_items)").fetchall()}
        if "external_id" not in cols:
            return None, None
        sel = [c for c in ("external_id", "title", "title_ru", "trial_suggestion") if c in cols]
        cur = conn.execute(f"SELECT {', '.join(sel)} FROM science_radar_items")
        for r in cur:
            ext_id = str(r["external_id"])
            if make_radar_short_ref(ext_id) == ref:
                return ext_id, {c: r[c] for c in sel}
        return None, None
    finally:
        conn.close()


def _localize_live_radar_row(row: Mapping[str, Any], *, locale: str = "ru") -> dict[str, Any]:
    """Turn a live `science_radar_items` row into a localized card (`'ru'` or `'en'`)."""
    raw_topic = str(row.get("topic") or "").lower()
    raw_title = _clean_text(row.get("title") or row.get("external_id") or "", max_len=260)
    combined = f"{raw_topic} {raw_title.lower()}"
    if locale == "en":
        grade = str(row.get("evidence_level") or "C2").upper()
        grade = grade if grade in ("C1", "C2", "C3", "C4", "C5") else "C2"
        bucket = str(row.get("bucket") or "emerging_pilot")
        design_en = {"systematic_review_or_meta": "Systematic review / meta-analysis", "randomized_controlled_trial": "Randomized controlled trial", "observational_or_cohort": "Observational / cohort", "narrative_review_or_other": "Review / pilot"}.get(str(row.get("design_label") or ""), "Study")
        src_db = str(row.get("source_db") or "")
        src_en = {"pubmed": "PubMed", "europe_pmc": "Europe PMC", "openalex": "OpenAlex", "biorxiv": "bioRxiv (preprint)", "medrxiv": "medRxiv (preprint)", "curated_yamir": "YAMIR Editorial"}.get(src_db, src_db or "Literature archive")
        pub_date = str(row.get("published_date") or row.get("pub_year") or "")
        journal = _clean_text(row.get("journal") or "", max_len=120)
        cited = int(row.get("cited_by_count") or 0)
        raw_abs = _clean_text(row.get("abstract_excerpt") or "", max_len=480)
        raw_lim = _clean_text(row.get("limitations") or "", max_len=360)
        raw_tr = _clean_text(row.get("trial_suggestion") or "", max_len=420)
        caveat_en = raw_lim if (raw_lim and not any("а" <= c.lower() <= "я" for c in raw_lim)) else "Group averages do not transfer automatically to an individual — verify via a personal N-of-1 trial."
        idea_en = raw_tr if (raw_tr and not any("а" <= c.lower() <= "я" for c in raw_tr)) else "Run a 7-10 day N-of-1 trial with a 1-5 outcome check-in against baseline days."
        ext_id = str(row.get("external_id") or "")
        return {
            "item_id": ext_id, "external_id": ext_id, "short_ref": make_radar_short_ref(ext_id), "origin": "live_radar",
            "bucket": "verified_science" if (bucket == "verified_science" or grade in ("C3", "C4")) else "emerging_pilot",
            "evidence_level": grade, "evidence_badge_ru": f"{grade} · {design_en}", "category_ru": "Physiology & Rhythms",
            "title_ru": raw_title, "paper_title": raw_title,
            "authors_year": " · ".join(x for x in (journal or src_en, pub_date, f"citations: {cited}" if cited > 0 else "") if x),
            "venue": journal or src_en, "source_db_ru": src_en, "published_date": pub_date, "url": _safe_url(row.get("url")),
            "summary_ru": raw_abs or f"{design_en} ({journal or src_en}{', ' + pub_date if pub_date else ''}).",
            "n_of_1_idea_ru": idea_en, "caveat_ru": caveat_en,
            "digest_ru": {"what_they_did": raw_abs or raw_title, "key_numbers": f"External evidence tier: {grade}.", "why_it_matters": "Recent paper from YAMIR Science Radar matching your tracked physiology topics.", "self_test_steps": [idea_en], "limits": caveat_en},
            "translation_status": "original_en", "translated_at": None, "translator_model": None,
            "personal_digest": None, "personal_digest_at": None, "personal_digest_model": None,
        }

    cat_ru = "Физиология и ритмы"
    why_ru = "Свежая публикация из автоматического научного радара ЯМИРа по твоим темам наблюдения."
    n_of_1_default = "Сформулировать короткий 7–10-дневный N-of-1 эксперимент с 1-тап оценкой эффекта 1–5 и честным сравнением с обычным фоном."
    for keywords, label, why, trial_hint in _TOPIC_RU_MAP:
        if any(kw in combined for kw in keywords):
            cat_ru = label
            why_ru = why
            n_of_1_default = trial_hint
            break

    grade = str(row.get("evidence_level") or "C2").upper()
    if grade not in ("C1", "C2", "C3", "C4", "C5"):
        grade = "C2"
    bucket = str(row.get("bucket") or "emerging_pilot")
    design_key = str(row.get("design_label") or "")
    design_ru = _DESIGN_RU.get(design_key, "Наблюдение / исследование")
    source_db = str(row.get("source_db") or "")
    source_ru = _SOURCE_DB_RU.get(source_db, source_db or "Научный архив")
    pub_date = str(row.get("published_date") or row.get("pub_year") or "")
    journal = _clean_text(row.get("journal") or "", max_len=120)
    cited = int(row.get("cited_by_count") or 0)

    is_preprint = "rxiv" in source_db.lower() or bucket == "emerging_pilot"
    badge_ru = f"{grade} · {design_ru}" + (" · препринт" if "rxiv" in source_db.lower() else "")

    raw_lim = _clean_text(row.get("limitations") or "", max_len=360)
    if is_preprint and not any("а" <= ch.lower() <= "я" for ch in raw_lim):
        caveat_ru = "Ранний пилот или препринт без завершённого рецензирования; применимость к тебе требует аккуратной N-of-1 проверки."
    elif raw_lim and any("а" <= ch.lower() <= "я" for ch in raw_lim):
        caveat_ru = raw_lim
    else:
        caveat_ru = "Групповые средние из исследования не переносятся автоматически на одного человека — проверяем через личный эксперимент."

    raw_trial = _clean_text(row.get("trial_suggestion") or "", max_len=420)
    n_of_1_ru = raw_trial if (raw_trial and any("а" <= ch.lower() <= "я" for ch in raw_trial)) else n_of_1_default

    raw_abs = _clean_text(row.get("abstract_excerpt") or "", max_len=480)
    meta_line = " · ".join(x for x in (journal or source_ru, pub_date, f"цитирований: {cited}" if cited > 0 else "") if x)

    # Prefer real Russian translation stored by Mac Ollama (Tier 1) if present
    stored_title_ru = _clean_text(row.get("title_ru") or "", max_len=240)
    stored_summary_ru = _clean_text(row.get("summary_ru") or "", max_len=700)
    stored_digest: dict[str, Any] | None = None
    if row.get("digest_ru_json"):
        try:
            parsed_d = json.loads(str(row["digest_ru_json"]))
            if isinstance(parsed_d, dict):
                stored_digest = parsed_d
        except ValueError:
            stored_digest = None

    personal_digest: dict[str, Any] | None = None
    if row.get("personal_digest_json"):
        try:
            parsed_p = json.loads(str(row["personal_digest_json"]))
            if isinstance(parsed_p, dict):
                personal_digest = parsed_p
        except ValueError:
            personal_digest = None

    tr_status = str(row.get("translation_status") or ("translated_local" if stored_title_ru else "pending"))

    if stored_title_ru and stored_summary_ru and tr_status != "pending":
        eff_title_ru = stored_title_ru
        eff_summary_ru = stored_summary_ru
        digest_ru = stored_digest or {
            "what_they_did": stored_summary_ru,
            "key_numbers": f"Уровень внешних данных: {grade}.",
            "why_it_matters": why_ru,
            "self_test_steps": [n_of_1_ru],
            "limits": caveat_ru,
        }
    else:
        eff_title_ru = f"{cat_ru}: {raw_title}"
        eff_summary_ru = (
            f"Тема: {cat_ru.lower()}. Тип: {design_ru.lower()} ({source_ru}"
            + (f", {pub_date}" if pub_date else "")
            + "). Ожидает утреннего перевода на Mac Ollama. "
            + (f"Оригинал: «{raw_title}»." if raw_title else "")
        )
        digest_ru = {
            "what_they_did": (
                f"Работа опубликована в {journal or source_ru} ({pub_date or 'свежий выпуск'}), тип дизайна — {design_ru.lower()}. "
                + (f"Фрагмент аннотации: {raw_abs}" if raw_abs else f"Название исследования: «{raw_title}».")
            ),
            "key_numbers": (
                f"Уровень внешних данных: {grade} ({'проверенная наука' if bucket == 'verified_science' else 'пилот / ранний сигнал'}). "
                + (f"Зафиксировано цитирований в OpenAlex: {cited}." if cited > 0 else "Свежая публикация, цитирования ещё накапливаются.")
            ),
            "why_it_matters": why_ru,
            "self_test_steps": [
                f"1. Оцени, актуальна ли тема «{cat_ru}» для твоего текущего фокуса — если да, нажми «В гипотезу».",
                f"2. Эксперимент: {n_of_1_ru}",
                "3. Отмечай выполненные дни и контрольные дни в «Лаборатории» (пропуск ≠ 0); через 6+ дней ЯМИР честно покажет, видна ли разница.",
            ],
            "limits": caveat_ru,
        }

    ext_id = str(row.get("external_id") or "")
    return {
        "item_id": ext_id,
        "external_id": ext_id,
        "short_ref": make_radar_short_ref(ext_id),
        "origin": "live_radar",
        "bucket": "verified_science" if (bucket == "verified_science" or grade in ("C3", "C4")) else "emerging_pilot",
        "evidence_level": grade,
        "evidence_badge_ru": badge_ru,
        "category_ru": cat_ru,
        "title_ru": eff_title_ru,
        "paper_title": raw_title,
        "authors_year": meta_line,
        "venue": journal or source_ru,
        "source_db_ru": source_ru,
        "published_date": pub_date,
        "url": _safe_url(row.get("url")),
        "summary_ru": eff_summary_ru,
        "n_of_1_idea_ru": n_of_1_ru,
        "caveat_ru": caveat_ru,
        "digest_ru": digest_ru,
        "translation_status": tr_status,
        "translated_at": str(row.get("translated_at") or "") or None,
        "translator_model": str(row.get("translator_model") or "") or None,
        "personal_digest": personal_digest,
        "personal_digest_at": str(row.get("personal_digest_at") or "") or None,
        "personal_digest_model": str(row.get("personal_digest_model") or "") or None,
    }


def generate_personal_hypotheses(
    *,
    live_db_path: Path | str,
    target_date: date,
    triage_map: Mapping[str, dict[str, Any]],
    tz_offset_minutes: int = 180,
) -> list[dict[str, Any]]:
    """Generate honest, data-grounded personal N-of-1 hypothesis proposals from live `health_live.db`."""
    prefs = get_yamir_user_prefs_ro(live_db_path)
    solar = compute_solar_day(
        target_date,
        lat=prefs.get("lat"),
        lon=prefs.get("lon"),
        city_ru=prefs.get("city_ru"),
        tz_offset_minutes=tz_offset_minutes,
    )
    baselines = compute_personal_baselines(live_db_path, target_date=target_date.isoformat())

    env_count = 0
    latest_temp: float | None = None
    latest_hum: float | None = None
    latest_pm25: float | None = None
    muse_count = 0
    muse_total_min = 0.0

    conn = _open_ro(live_db_path)
    try:
        if conn is not None:
            if _table_exists(conn, "environment_snapshots"):
                env_count = int(conn.execute("SELECT COUNT(*) FROM environment_snapshots").fetchone()[0])
                for kind, attr in (("temperature", "t"), ("humidity", "h"), ("pm25", "p")):
                    r = conn.execute(
                        "SELECT value_num FROM environment_snapshots WHERE sensor_kind = ? AND value_num IS NOT NULL ORDER BY observed_at DESC LIMIT 1",
                        (kind,),
                    ).fetchone()
                    if r is not None:
                        if attr == "t":
                            latest_temp = round(float(r[0]), 1)
                        elif attr == "h":
                            latest_hum = round(float(r[0]), 1)
                        elif attr == "p":
                            latest_pm25 = round(float(r[0]), 1)
            if _table_exists(conn, "muse_sessions"):
                r_m = conn.execute("SELECT COUNT(*), COALESCE(SUM(duration_seconds), 0) FROM muse_sessions").fetchone()
                if r_m is not None:
                    muse_count = int(r_m[0] or 0)
                    muse_total_min = round(float(r_m[1] or 0.0) / 60.0, 0)
    finally:
        if conn is not None:
            conn.close()

    proposals: list[dict[str, Any]] = []

    # 0. Dynamic experience-driven hypotheses mined from REAL owner observations (last 30 days)
    obs_conn = _open_ro(live_db_path)
    try:
        if obs_conn is not None and _table_exists(obs_conn, "yamir_hub_observations"):
            since_30 = (target_date - timedelta(days=30)).isoformat()
            obs_rows = obs_conn.execute(
                """
                SELECT date, tag, energy_score, created_at
                FROM yamir_hub_observations
                WHERE date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                (since_30, target_date.isoformat()),
            ).fetchall()
            if obs_rows:
                by_day_tags: dict[str, set[str]] = {}
                by_day_energy: dict[str, list[int]] = {}
                for r in obs_rows:
                    d = str(r["date"])[:10]
                    by_day_tags.setdefault(d, set()).add(str(r["tag"] or ""))
                    if r["energy_score"] is not None:
                        by_day_energy.setdefault(d, []).append(int(r["energy_score"]))

                # Experience Pattern A: walk / break vs days without walk/break
                walk_scores = [
                    sum(by_day_energy[d]) / len(by_day_energy[d])
                    for d, tset in by_day_tags.items()
                    if ({"walk", "break", "movement"} & tset) and d in by_day_energy
                ]
                no_walk_scores = [
                    sum(by_day_energy[d]) / len(by_day_energy[d])
                    for d, tset in by_day_tags.items()
                    if not ({"walk", "break", "movement"} & tset) and d in by_day_energy
                ]
                if len(walk_scores) >= 2 and len(no_walk_scores) >= 2:
                    w_avg = round(sum(walk_scores) / len(walk_scores), 2)
                    nw_avg = round(sum(no_walk_scores) / len(no_walk_scores), 2)
                    if w_avg >= nw_avg + 0.4:
                        proposals.append(
                            {
                                "id": "hyp_exp_walk_energy_lift",
                                "origin": "experience",
                                "title_ru": f"Из твоих отметок: в дни с прогулкой/перерывом энергия выше ({w_avg} vs {nw_avg})",
                                "evidence_level": "C2",
                                "device_tag": "Твои 1-тап отметки (30 дн.)",
                                "why_from_data_ru": (
                                    f"За последние 30 дней в {len(walk_scores)} дн. с тегом прогулки/перерыва "
                                    f"средний ресурс составил {w_avg}/5 против {nw_avg}/5 в {len(no_walk_scores)} обычных днях."
                                ),
                                "planned_action": "Выходить на 15–20 мин прогулку или паузу без экрана в середине дня",
                                "comparison_condition": "Обычный рабочий день без выделенной прогулки",
                                "primary_outcome": "Вечерний ресурс и ясность (1–5)",
                                "duration_days": 10,
                                "reminder_cadence": "daily_evening",
                            }
                        )

                # Experience Pattern B: repeated fatigue/tension coinciding with coffee or dense meetings/interruptions
                fatigue_days = [d for d, tset in by_day_tags.items() if ({"fatigue", "tension"} & tset)]
                coffee_fatigue_days = [
                    d for d in fatigue_days if ({"coffee", "food_caffeine"} & by_day_tags.get(d, set()))
                ]
                if len(coffee_fatigue_days) >= 2:
                    proposals.append(
                        {
                            "id": "hyp_exp_coffee_cutoff_13",
                            "origin": "experience",
                            "title_ru": f"Из твоих отметок: отсечка кофе после 13:00 (усталость/напряжение совпали {len(coffee_fatigue_days)} раза)",
                            "evidence_level": "C2",
                            "device_tag": "Твои 1-тап отметки (Кофе + Усталость)",
                            "why_from_data_ru": (
                                f"В твоих записях теги «Кофе» и «Усталость / Напряжённость» совпали в {len(coffee_fatigue_days)} днях за последний месяц. "
                                f"Проверим, снижает ли ранний стоп кофе вечернее напряжение и улучшает ли сон."
                            ),
                            "planned_action": "Последняя чашка кофе строго до 13:00 (дни А)",
                            "comparison_condition": "Обычный режим кофе (дни Б)",
                            "primary_outcome": "Вечернее напряжение/усталость (1–5) и лёгкость засыпания",
                            "duration_days": 10,
                            "reminder_cadence": "daily_evening",
                        }
                    )

                interruption_fatigue_days = [
                    d for d in fatigue_days if ({"interruption", "meeting", "call"} & by_day_tags.get(d, set()))
                ]
                if len(interruption_fatigue_days) >= 2:
                    proposals.append(
                        {
                            "id": "hyp_exp_focus_shield_meetings",
                            "origin": "experience",
                            "title_ru": f"Из твоих отметок: 10-мин буфер после встреч и прерываний ({len(interruption_fatigue_days)} дн. совпадений)",
                            "evidence_level": "C2",
                            "device_tag": "Твои 1-тап отметки (Встречи / Кто-то пришёл)",
                            "why_from_data_ru": (
                                f"Усталость или напряжённость регулярно отмечались в те же дни, что и встречи/созвоны/прерывания ({len(interruption_fatigue_days)} дн.)."
                            ),
                            "planned_action": "Делать 10-минутный буфер-перерыв после сложной встречи/разговора",
                            "comparison_condition": "Переход к следующей задаче сразу без буфера",
                            "primary_outcome": "Ресурс во второй половине дня (1–5)",
                            "duration_days": 10,
                            "reminder_cadence": "daily_evening",
                        }
                    )
    finally:
        if obs_conn is not None:
            obs_conn.close()

    # 1. Winter / Latitude Solar Light Hypothesis
    if solar["daylight_minutes"] < 460.0:
        proposals.append(
            {
                "id": "hyp_data_winter_light_spb",
                "title_ru": "Легче ли сосредоточиться утром, если включить свет до рассвета?",
                "evidence_level": "C3",
                "device_tag": "Свет дома (HA) + отметка ясности",
                "why_from_data_ru": (
                    f"В {solar['city_ru']} сейчас световой день всего {solar['daylight_label_ru']} "
                    f"(рассвет {solar['sunrise_local']}, закат {solar['sunset_local']}). "
                    "Сравни похожие по длительности ночи. Оцени ясность в 11 утра."
                ),
                "planned_action": "Включать яркий нейтральный свет в первые 45 мин после подъёма до рассвета",
                "comparison_condition": "Обычное утро без дополнительного яркого света",
                "primary_outcome": "Субъективная ясность к 11:00 (1–5) и лёгкость засыпания вечером",
                "duration_days": 10,
                "reminder_cadence": "daily_morning",
            }
        )

    # 2. Bedroom Microclimate Hypothesis (from REAL HA sensors!)
    env_facts: list[str] = []
    if latest_temp is not None:
        env_facts.append(f"T° {latest_temp} °C")
    if latest_hum is not None:
        env_facts.append(f"влажность {latest_hum}%")
    if latest_pm25 is not None:
        env_facts.append(f"PM2.5 {latest_pm25} мкг/м³")
    env_fact_str = ", ".join(env_facts) if env_facts else f"{env_count} снимков HA"
    proposals.append(
        {
            "id": "hyp_data_bedroom_humidity_ha",
            "title_ru": "Легче ли проснуться после подготовки спальни?",
            "evidence_level": "C2",
            "device_tag": "Home Assistant (климат и воздух) · Контур А",
            "why_from_data_ru": (
                f"Данные по квартире ({env_fact_str}). Сравни бодрость после обычной ночи "
                "и ночи с проветриванием и увлажнением. Эти два условия проверяются вместе."
            ),
            "planned_action": "Запускать сценарий подготовки спальни (увлажнение до 45% + 10 мин проветривания) за час до сна",
            "comparison_condition": "Обычный отбой без увлажнения",
            "primary_outcome": "Утреннее ощущение восстановления (1–5) и длительность сна (при ношении Fitbit)",
            "duration_days": 10,
            "reminder_cadence": "daily_evening",
        }
    )

    # 3. Break duration is a prospective comparison. Z8 has no focus observations.
    session_summary = (
        f"Записано сессий Muse — {muse_count} ({int(muse_total_min)} мин). " if muse_count else ""
    )
    proposals.append(
        {
            "id": "hyp_data_microbreak_12min",
            "title_ru": "После какой паузы легче вернуться к работе — 2 или 12 минут?",
            "evidence_level": "C3",
            "device_tag": "Самооценка ясности после перерыва",
            "why_from_data_ru": (
                f"{session_summary}"
                "Сравни похожие задачи и оцени ясность через 20 минут после возвращения."
            ),
            "planned_action": "После 60–90 мин работы уходить от экрана и чатов на 10–12 минут",
            "comparison_condition": "Встать на 2 минуты без телефона",
            "primary_outcome": "Ясность через 20 минут после возвращения к работе (1–5)",
            "duration_days": 10,
            "reminder_cadence": "after_session",
        }
    )

    # 4. Sleep Corridor / Evening Dimming (using real historical anchor!)
    sleep_bl = baselines["families"].get("sleep") or {}
    sl_ref = sleep_bl if sleep_bl.get("status") == "eligible" else sleep_bl.get("historical_anchor")
    sl_hint = (
        f"твой личный ориентир сна — медиана {round(float(sl_ref.get('median', 0)) / 60.0, 1)} ч "
        f"(коридор {round(float(sl_ref.get('p10', 0)) / 60.0, 1)}–{round(float(sl_ref.get('p90', 0)) / 60.0, 1)} ч)"
        if isinstance(sl_ref, Mapping) and sl_ref.get("median")
        else "накапливаем свежую 30-дневную базу сна"
    )
    proposals.append(
        {
            "id": "hyp_data_deep_cube_abab",
            "title_ru": "Меняется ли бодрость утром после ночи с кубом Deep?",
            "evidence_level": "C1",
            "device_tag": "Куб Deep и утренняя отметка",
            "why_from_data_ru": (
                f"Чередуй две ночи с кубом и две без него. Утром оцени бодрость до просмотра Fitbit. "
                f"Учти длительность сна ({sl_hint}). Ожидания тоже могут влиять на оценку."
            ),
            "planned_action": "Включать куб сна Deep в режиме A (ночи A)",
            "comparison_condition": "Сон без куба Deep (ночи B)",
            "primary_outcome": "Субъективное качество пробуждения (1–5) + сон/HRV при надетом Fitbit",
            "duration_days": 12,
            "reminder_cadence": "daily_evening",
        }
    )

    # 5. Polar on-demand N-of-1 template
    proposals.append(
        {
            "id": "hyp_data_polar_meeting_cost",
            "title_ru": "Помогает ли пауза после сложного разговора?",
            "evidence_level": "C2",
            "device_tag": "Polar Flow / Beat → Apple Health",
            "why_from_data_ru": (
                "Выбери похожие созвоны. Сравни пульс и напряжение сразу после разговора и через пять минут."
            ),
            "planned_action": "После созвона спокойно посидеть пять минут с Polar",
            "comparison_condition": "После созвона сразу вернуться к работе за столом с Polar",
            "primary_outcome": "Снижение пульса за 2–5 мин после созвона и ощущение напряжения (1–5)",
            "duration_days": 10,
            "reminder_cadence": "after_session",
        }
    )

    # 6. OMRON on-demand N-of-1 template
    proposals.append(
        {
            "id": "hyp_data_omron_caffeine_bp",
            "title_ru": "Различается ли давление в дни с дневным кофе и без него?",
            "evidence_level": "C2",
            "device_tag": "Тонометр OMRON (разовые замеры)",
            "why_from_data_ru": (
                "Подходит, если и так измеряешь давление. Сравни записи в одно и то же время и в похожих условиях. "
                "Сохрани обычный режим измерений."
            ),
            "planned_action": "Отметить обычный замер в день, когда уже был кофе после 14:00",
            "comparison_condition": "Контрольный замер в тот же час в день без кофе после 14:00",
            "primary_outcome": "Систолическое/диастолическое АД (мм рт. ст.) и субъективная собранность (1–5)",
            "duration_days": 8,
            "reminder_cadence": "none",
        }
    )

    # 7. Healbe NEEM (taVNS) N-of-1 verification template
    proposals.append(
        {
            "id": "hyp_data_neem_neurobalance_abab",
            "title_ru": "Снижается ли напряжение после сеанса NEEM?",
            "evidence_level": "C2",
            "device_tag": "Healbe NEEM (taVNS) + Fitbit / субъективная оценка",
            "why_from_data_ru": (
                "Если сеанс уже запланирован, сравни его с обычным перерывом такой же длины. "
                "В обоих случаях оцени изменение напряжения."
            ),
            "planned_action": "Отметить обычный сеанс Healbe NEEM тегом «NEEM · баланс»",
            "comparison_condition": "Сопоставимый напряжённый день/вечер без сеанса NEEM",
            "primary_outcome": "Снижение напряжённости до/после (1–5) + динамика ЧСС/HRV и сна на Fitbit",
            "duration_days": 14,
            "reminder_cadence": "daily_evening",
        }
    )

    out: list[dict[str, Any]] = []
    for prop in proposals:
        tr = triage_map.get(prop["id"]) or {}
        out.append(
            {
                **prop,
                "triage_status": tr.get("status", "new"),
                "linked_trial_id": tr.get("linked_trial_id"),
                "reminder_cadence": tr.get("reminder_cadence") or prop["reminder_cadence"],
            }
        )
    return out


def unstarted_radar_ideas(conn: sqlite3.Connection) -> set[str]:
    """Only original auto-filled questions linked to the radar, never free-form trials."""
    if not all(_table_exists(conn, t) for t in ("research_trials", "research_trial_cases", "yamir_radar_triage")):
        return set()
    return {str(r[0]) for r in conn.execute(
        """SELECT t.trial_id FROM research_trials t
           JOIN yamir_radar_triage r ON t.trial_id = r.linked_trial_id
           WHERE t.status = 'active' AND t.question LIKE 'Проверить вывод работы «%'
             AND NOT EXISTS (SELECT 1 FROM research_trial_cases c WHERE c.trial_id=t.trial_id)"""
    )}


def _extract_lab_guides(annotations: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    entries = annotations.get("guides")
    if not isinstance(entries, dict):
        return {}
    fields = ("title", "decision", "why")
    return {key: {k: _clean_text(row[k], max_len=420) for k in fields}
            for key, row in entries.items() if isinstance(row, dict)
            and all(isinstance(row.get(k), str) and row[k].strip() for k in fields)}


def _lab_guides(db: Path | str) -> dict[str, dict[str, str]]:
    return _extract_lab_guides(read_lab_annotations(db))


def _format_sensor_session_row(r: sqlite3.Row) -> dict[str, Any]:
    try:
        summ = json.loads(r["summary_json"]) if r["summary_json"] else {}
    except ValueError:
        summ = {}
    return {
        "session_id": str(r["session_id"]),
        "date": str(r["date"])[:10],
        "device_family": str(r["device_family"]),
        "source_id": str(r["source_id"]),
        "device_name": str(r["device_name"]),
        "template_id": str(r["template_id"] or "session"),
        "hypothesis_id": str(r["hypothesis_id"]) if r["hypothesis_id"] else None,
        "trial_id": str(r["trial_id"]) if r["trial_id"] else None,
        "started_at": str(r["started_at"]),
        "ended_at": str(r["ended_at"]),
        "duration_min": round(float(r["duration_seconds"] or 0.0) / 60.0, 1),
        "clean_pct": round(float(r["clean_pct"]), 1) if r["clean_pct"] is not None else None,
        "recording_status": str(r["recording_status"]),
        "summary": summ if isinstance(summ, dict) else {},
    }


def _format_muse_session_row(r: sqlite3.Row) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        flags = json.loads(r["quality_flags_json"]) if r["quality_flags_json"] else []
    except ValueError:
        flags = []
    sid = str(r["session_id"])
    dur_min = round(float(r["duration_seconds"]) / 60.0, 1)
    cov_pct = round(float(r["eeg_coverage_pct"]), 1) if r["eeg_coverage_pct"] is not None else None
    muse_item = {
        "session_id": sid,
        "date": str(r["date"])[:10],
        "device": str(r["device"]),
        "label": str(r["label"]),
        "duration_min": dur_min,
        "recording_status": str(r["recording_status"]),
        "eeg_samples": int(r["eeg_samples"] or 0),
        "optics_samples": int(r["optics_samples"] or 0),
        "eeg_coverage_pct": cov_pct,
        "has_optics": int(r["optics_samples"] or 0) > 0,
        "quality_flags": flags if isinstance(flags, list) else [],
    }
    sensor_item = {
        "session_id": sid,
        "date": str(r["date"])[:10],
        "device_family": "muse_athena",
        "source_id": "muse_athena",
        "device_name": str(r["device"]),
        "template_id": str(r["label"] or "session"),
        "hypothesis_id": None,
        "trial_id": None,
        "started_at": str(r["started_at"]),
        "ended_at": str(r["ended_at"]),
        "duration_min": dur_min,
        "clean_pct": None,
        "eeg_coverage_pct": cov_pct,
        "recording_status": str(r["recording_status"]),
        "summary": {},
    }
    return muse_item, sensor_item


def _format_cognitive_assessment_row(r: sqlite3.Row) -> dict[str, Any]:
    try:
        am = json.loads(r["metrics_json"]) if r["metrics_json"] else {}
    except ValueError:
        am = {}
    return {
        "assessment_id": str(r["assessment_id"]),
        "date": str(r["date"])[:10],
        "kind": str(r["kind"]),
        "measured_at": str(r["measured_at"]),
        "linked_session_id": str(r["linked_session_id"]) if r["linked_session_id"] else None,
        "linked_trial_id": str(r["linked_trial_id"]) if r["linked_trial_id"] else None,
        "primary_score": round(float(r["primary_score"]), 2),
        "primary_unit": str(r["primary_unit"]),
        "metrics": am if isinstance(am, dict) else {},
        "source_id": str(r["source_id"]),
    }


def _query_sensor_and_cognitive_ro(
    conn: sqlite3.Connection,
    *,
    sensor_limit: int,
    muse_limit: int,
    cognitive_limit: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    muse_sessions: list[dict[str, Any]] = []
    sensor_sessions: list[dict[str, Any]] = []
    cognitive_assessments: list[dict[str, Any]] = []
    seen_sensor_ids: set[str] = set()

    if _table_exists(conn, "sensor_sessions"):
        for r in conn.execute(
            """
            SELECT session_id, date, device_family, source_id, device_name,
                   template_id, hypothesis_id, trial_id, started_at, ended_at,
                   duration_seconds, clean_pct, recording_status, summary_json
            FROM sensor_sessions
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (sensor_limit,),
        ).fetchall():
            item = _format_sensor_session_row(r)
            seen_sensor_ids.add(item["session_id"])
            sensor_sessions.append(item)

    if _table_exists(conn, "muse_sessions"):
        for r in conn.execute(
            """
            SELECT session_id, date, device, preset, label, started_at, ended_at,
                   duration_seconds, recording_status, eeg_samples, optics_samples,
                   motion_samples, eeg_coverage_pct, quality_flags_json
            FROM muse_sessions
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (muse_limit,),
        ).fetchall():
            muse_item, fallback_sensor = _format_muse_session_row(r)
            muse_sessions.append(muse_item)
            sid = fallback_sensor["session_id"]
            if sid not in seen_sensor_ids:
                seen_sensor_ids.add(sid)
                sensor_sessions.append(fallback_sensor)

    sensor_sessions.sort(key=lambda item: str(item.get("started_at") or ""), reverse=True)

    if _table_exists(conn, "cognitive_assessments"):
        for r in conn.execute(
            """
            SELECT assessment_id, date, kind, measured_at, linked_session_id,
                   linked_trial_id, primary_score, primary_unit, metrics_json, source_id
            FROM cognitive_assessments
            ORDER BY measured_at DESC
            LIMIT ?
            """,
            (cognitive_limit,),
        ).fetchall():
            cognitive_assessments.append(_format_cognitive_assessment_row(r))

    return sensor_sessions, muse_sessions, cognitive_assessments


def _summarize_trial_review(
    trial: Mapping[str, Any],
    cases: list[Mapping[str, Any]],
    *,
    unverified: Mapping[str, Any],
    state_space_fn: Any | None,
) -> dict[str, Any]:
    """Build the Lab Hub trial review dict identically to `review_research_trial` without extra I/O."""
    action_scores: list[float] = []
    comparison_scores: list[float] = []
    arm_sequence: list[str] = []
    skipped_count = 0
    not_comparable_count = 0
    ss_cases: list[dict[str, Any]] = []

    for c in cases:
        status = str(c["execution_status"])
        arm = str(c["planned_arm"])
        score = _safe_float(c["outcome_score"])
        cid = c.get("case_id")
        if score == 4 and cid is not None and unverified.get(cid) == c.get("updated_at"):
            score = None
        ss_cases.append(
            {
                "case_date": str(c["case_date"]),
                "planned_arm": arm,
                "execution_status": status,
                "outcome_score": score,
            }
        )
        if status == "skipped":
            skipped_count += 1
            continue
        if status == "planned":
            continue
        if status in ("not_comparable", "partial"):
            not_comparable_count += 1
            continue
        if score is None:
            continue
        if arm == "action" and status == "performed":
            action_scores.append(score)
            arm_sequence.append("action")
        elif arm == "comparison" and status == "performed":
            comparison_scores.append(score)
            arm_sequence.append("comparison")
        else:
            not_comparable_count += 1

    eligible_scored = len(action_scores) + len(comparison_scores)
    switches = _count_ab_switches(arm_sequence)
    min_eligible = int(trial["min_eligible_cases"])
    min_arm = int(trial["min_per_arm"])

    median_action = round(float(median(action_scores)), 2) if action_scores else None
    median_comparison = round(float(median(comparison_scores)), 2) if comparison_scores else None
    delta = (
        round(median_action - median_comparison, 2)
        if median_action is not None and median_comparison is not None
        else None
    )

    personal_confidence = "C1"
    if trial["status"] == "stopped_by_owner":
        verdict = "stopped_by_owner"
        summary_ru = "Исследование закрыто владельцем без вывода — это нормальный исход по правилу остановки."
    elif not_comparable_count > eligible_scored and eligible_scored > 0:
        verdict = "not_comparable"
        summary_ru = "Слишком много несопоставимых случаев; условия дней заметно различались."
    elif eligible_scored < min_eligible or len(action_scores) < min_arm or len(comparison_scores) < min_arm:
        verdict = "insufficient"
        summary_ru = (
            f"Пока недостаточно сопоставимых случаев с исходом "
            f"(действие: {len(action_scores)}/{min_arm}, сравнение: {len(comparison_scores)}/{min_arm}, "
            f"всего: {eligible_scored}/{min_eligible}). Вывод делать рано."
        )
    elif delta is not None and abs(delta) < 0.5:
        verdict = "no_clear_difference"
        personal_confidence = "C2"
        summary_ru = (
            f"Устойчивого различия пока не видно (медиана с действием {median_action} "
            f"против сравнения {median_comparison}, разница {delta:+.2f})."
        )
    else:
        verdict = "tentative_difference"
        if len(action_scores) >= 5 and len(comparison_scores) >= 5 and switches >= 2:
            personal_confidence = "C3"
        else:
            personal_confidence = "C2"
        direction = "выше" if (delta or 0.0) > 0 else "ниже"
        summary_ru = (
            f"Заметно предварительное различие ({personal_confidence}): медиана исхода с действием "
            f"({median_action}) {direction}, чем в сравнении ({median_comparison}, {delta:+.2f}). "
            f"Это не доказательство причинности — стоит решить, продолжать ли эксперимент или изменить план."
        )

    state_space_res = (
        state_space_fn(ss_cases, min_eligible_cases=min_eligible, min_per_arm=min_arm)
        if state_space_fn is not None
        else None
    )
    if state_space_res is not None and trial["status"] == "stopped_by_owner":
        state_space_res = {
            **state_space_res,
            "verdict": "stopped_by_owner",
            "suppressed_by_owner_stop": True,
        }

    return {
        "verdict": verdict,
        "verdict_ru": summary_ru or "Накапливаем наблюдения",
        "personal_support": personal_confidence,
        "action_performed": len(action_scores),
        "comparison_performed": len(comparison_scores),
        "skipped": skipped_count,
        "total_cases": len(cases),
        "eligible_scored": eligible_scored,
        "median_action": median_action,
        "median_comparison": median_comparison,
        "delta": delta,
        "state_space": state_space_res,
    }


def get_full_lab_payload(
    *,
    live_db_path: Path | str,
    target_date: date,
    limit: int = 40,
    tz_offset_minutes: int = 180,
    locale: str | None = None,
) -> dict[str, Any]:
    """Assemble full Screen 3 («Лаборатория»): Science Radar + Triage + Personal Hypotheses + R-01Q Trials + Muse."""
    eff_locale = resolve_yamir_locale(query_lang=locale)
    lim = max(1, min(120, int(limit)))
    triage_map: dict[str, dict[str, Any]] = {}
    live_radar_rows: list[dict[str, Any]] = []
    muse_sessions: list[dict[str, Any]] = []
    sensor_sessions: list[dict[str, Any]] = []
    cognitive_assessments: list[dict[str, Any]] = []
    trials_raw: list[dict[str, Any]] = []

    conn = _open_ro(live_db_path)
    ideas: set[str] = set()
    try:
        if conn is not None:
            ideas = unstarted_radar_ideas(conn)
            if _table_exists(conn, "yamir_radar_triage"):
                for r in conn.execute(
                    "SELECT item_id, status, linked_trial_id, reminder_cadence, note, updated_at FROM yamir_radar_triage"
                ).fetchall():
                    triage_map[str(r["item_id"])] = {
                        "status": str(r["status"]),
                        "linked_trial_id": str(r["linked_trial_id"]) if r["linked_trial_id"] else None,
                        "reminder_cadence": str(r["reminder_cadence"] or "none"),
                        "note": str(r["note"]) if r["note"] else None,
                        "updated_at": str(r["updated_at"]),
                    }

            if _table_exists(conn, "science_radar_items"):
                cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(science_radar_items)").fetchall()}
                wanted = [
                    c
                    for c in (
                        "external_id",
                        "source_db",
                        "topic",
                        "title",
                        "journal",
                        "pub_year",
                        "published_date",
                        "cited_by_count",
                        "bucket",
                        "design_label",
                        "evidence_level",
                        "limitations",
                        "abstract_excerpt",
                        "abstract_status",
                        "abstract_source_db",
                        "url",
                        "trial_suggestion",
                        "first_seen_at",
                        "title_ru",
                        "summary_ru",
                        "digest_ru_json",
                        "translation_status",
                        "translated_at",
                        "translator_model",
                        "personal_digest_json",
                        "personal_digest_at",
                        "personal_digest_model",
                    )
                    if c in cols
                ]
                if wanted:
                    order_sql = (
                        "published_date DESC, first_seen_at DESC"
                        if {"published_date", "first_seen_at"}.issubset(cols)
                        else f"{wanted[0]} DESC"
                    )
                    for r in conn.execute(
                        f"SELECT {', '.join(wanted)} FROM science_radar_items ORDER BY {order_sql} LIMIT ?",
                        (lim,),
                    ).fetchall():
                        data = {c: r[c] for c in wanted}
                        card = _localize_live_radar_row(data, locale=eff_locale)
                        card["abstract_status"] = data.get("abstract_status") or (
                            "excerpt_only" if data.get("abstract_excerpt") else "missing")
                        card["abstract_source_db"] = data.get("abstract_source_db")
                        live_radar_rows.append(card)

            sensor_sessions, muse_sessions, cognitive_assessments = _query_sensor_and_cognitive_ro(
                conn,
                sensor_limit=40,
                muse_limit=30,
                cognitive_limit=30,
            )

            if _table_exists(conn, "research_trials"):
                for r in conn.execute(
                    """
                    SELECT trial_id, question, why_it_matters, planned_action,
                           comparison_condition, primary_outcome_definition,
                           duration_days, min_eligible_cases, min_per_arm, status, created_at, closed_at
                    FROM research_trials
                    ORDER BY COALESCE(closed_at, created_at) DESC
                    """
                ).fetchall():
                    trials_raw.append({k: r[k] for k in r.keys()})
                current = [t for t in trials_raw if t["status"] == "active"]
                past = [t for t in trials_raw if t["status"] != "active"]
                trials_raw = sorted(current, key=lambda t: t["trial_id"] in ideas)[:25] + past[:6]
    finally:
        if conn is not None:
            conn.close()

    # Merge curated digests FIRST (high clarity) + deduplicated live radar items
    curated = _load_curated_ru_items(locale=eff_locale)
    seen_urls = {c["url"] for c in curated if c["url"]}
    merged_radar: list[dict[str, Any]] = []
    for item in curated:
        tr = triage_map.get(item["item_id"]) or {}
        merged_radar.append(
            {
                **item,
                "short_ref": make_radar_short_ref(item["item_id"]),
                "translation_status": "translated_curated",
                "triage_status": tr.get("status", "new"),
                "linked_trial_id": tr.get("linked_trial_id"),
                "reminder_cadence": tr.get("reminder_cadence", "none"),
            }
        )
    for item in live_radar_rows:
        if item["url"] and item["url"] in seen_urls:
            continue
        tr = triage_map.get(item["item_id"]) or {}
        merged_radar.append(
            {
                **item,
                "triage_status": tr.get("status", "new"),
                "linked_trial_id": tr.get("linked_trial_id"),
                "reminder_cadence": tr.get("reminder_cadence", "none"),
            }
        )

    annotations = read_lab_annotations(live_db_path) if live_db_path else {}
    guides = _extract_lab_guides(annotations) if eff_locale == "ru" else {}
    for item in merged_radar:
        if item["item_id"] in guides:
            item["lab_guide"] = guides[item["item_id"]]
    # Enrich each R-01Q trial with honest live review summary + today check-in status + reminder cadence
    trial_cadence_map: dict[str, str] = {}
    for tr_info in triage_map.values():
        tid = tr_info.get("linked_trial_id")
        if tid:
            trial_cadence_map[str(tid)] = str(tr_info.get("reminder_cadence") or "daily_evening")

    # Only the day, condition and verified score are required for the local results chart.
    chart_rows: dict[str, list[dict[str, Any]]] = {}
    cases_by_trial: dict[str, list[dict[str, Any]]] = {}
    excluded = annotations.get("unverified_fours")
    if not isinstance(excluded, dict):
        excluded = {}
    today_cases: dict[str, dict[str, Any]] = {}
    ping_prefs_map: dict[str, dict[str, Any]] = {}
    active_timers_map: dict[str, dict[str, Any]] = {}
    target_iso = target_date.isoformat()
    trial_ids = [str(t["trial_id"]) for t in trials_raw]
    conn_c = _open_ro(live_db_path)
    try:
        ping_prefs_map = _load_trial_ping_prefs_ro(conn_c)
        active_timers_map = _load_active_timers_map_ro(
            conn_c,
            civil_date=target_iso,
            tz_offset_minutes=tz_offset_minutes,
        )
        if conn_c is not None and trial_ids and _table_exists(conn_c, "research_trial_cases"):
            cols = {str(r[1]) for r in conn_c.execute("PRAGMA table_info(research_trial_cases)")}
            has_chart_cols = {"case_id", "updated_at"} <= cols
            has_note_col = "outcome_note" in cols
            select_cols = ["trial_id", "case_date", "planned_arm", "execution_status", "outcome_score"]
            if has_chart_cols:
                select_cols.extend(["case_id", "updated_at"])
            if has_note_col:
                select_cols.append("outcome_note")
            placeholders = ",".join("?" for _ in trial_ids)
            for row in conn_c.execute(
                f"SELECT {', '.join(select_cols)} FROM research_trial_cases "
                f"WHERE trial_id IN ({placeholders}) ORDER BY case_date ASC",
                tuple(trial_ids),
            ).fetchall():
                tid = str(row["trial_id"])
                status = row["execution_status"]
                arm = row["planned_arm"]
                raw_score = row["outcome_score"]
                cid = row["case_id"] if has_chart_cols else None
                upd = row["updated_at"] if has_chart_cols else None
                cases_by_trial.setdefault(tid, []).append(
                    {
                        "case_id": cid,
                        "case_date": row["case_date"],
                        "planned_arm": arm,
                        "execution_status": status,
                        "outcome_score": raw_score,
                        "updated_at": upd,
                    }
                )
                if has_chart_cols:
                    chart_score = raw_score
                    if (status != "performed" or arm not in ("action", "comparison")
                            or (chart_score == 4 and excluded.get(cid) == upd)):
                        chart_score = None
                    chart_rows.setdefault(tid, []).append(
                        {"date": row["case_date"], "arm": arm, "status": status, "score": chart_score}
                    )
                if str(row["case_date"]) == target_iso:
                    note_val = row["outcome_note"] if has_note_col else None
                    today_cases[tid] = {
                        "planned_arm": str(arm),
                        "execution_status": str(status),
                        "outcome_score": float(raw_score) if raw_score is not None else None,
                        "outcome_note": str(note_val) if note_val else None,
                    }
    finally:
        if conn_c is not None:
            conn_c.close()

    state_space_fn = _import_n1_statespace()
    trials_enriched: list[dict[str, Any]] = []
    for t in trials_raw:
        tid = str(t["trial_id"])
        t["is_radar_idea"] = tid in ideas
        if tid in guides:
            t["lab_guide"] = guides[tid]
        review_summary = _summarize_trial_review(
            t,
            cases_by_trial.get(tid, []),
            unverified=excluded,
            state_space_fn=state_space_fn,
        )
        pref = ping_prefs_map.get(tid) or {}
        inferred = infer_trial_execution_profile(
            str(t.get("question") or ""),
            str(t.get("planned_action") or ""),
            str(t.get("primary_outcome_definition") or ""),
        )
        eff_cadence = pref.get("reminder_cadence") or trial_cadence_map.get(tid, "daily_evening")
        eff_channels = pref.get("ping_channels") if "ping_channels" in pref else list(DEFAULT_PING_CHANNELS)
        eff_delay = int(pref.get("action_delay_min", inferred["action_delay_min"]))
        eff_break_min = int(pref.get("session_break_min", eff_delay if inferred["muse_relevant"] else 25))
        eff_time_local = pref.get("reminder_time_local")
        eff_snooze_min = int(pref.get("snooze_minutes", 0))
        eff_trigger_mode = str(pref.get("trigger_mode") or inferred["trigger_mode"])
        eff_muse_rel = bool(pref.get("muse_relevant")) if "muse_relevant" in pref else bool(inferred["muse_relevant"])
        eff_cal_aware = bool(pref.get("calendar_aware")) if "calendar_aware" in pref else bool(inferred["calendar_aware"])
        eff_win_start = str(pref.get("day_window_start") or inferred["day_window_start"])
        eff_win_end = str(pref.get("day_window_end") or inferred["day_window_end"])
        eff_short_action = str(pref.get("prompt_action_short_ru") or inferred["prompt_action_short_ru"])
        trials_enriched.append(
            {
                **t,
                "reminder_cadence": eff_cadence,
                "ping_channels": eff_channels,
                "session_break_min": eff_break_min,
                "action_delay_min": eff_delay,
                "trigger_mode": eff_trigger_mode,
                "muse_relevant": eff_muse_rel,
                "calendar_aware": eff_cal_aware,
                "day_window_start": eff_win_start,
                "day_window_end": eff_win_end,
                "prompt_action_short_ru": eff_short_action,
                "active_timer": active_timers_map.get(tid),
                "reminder_time_local": eff_time_local,
                "snooze_minutes": eff_snooze_min,
                "today_case": today_cases.get(tid),
                "case_series": chart_rows.get(tid, []),
                "review": review_summary,
            }
        )

    hypotheses = generate_personal_hypotheses(
        live_db_path=live_db_path,
        target_date=target_date,
        triage_map=triage_map,
        tz_offset_minutes=tz_offset_minutes,
    )
    # Older custom trials may predate the radar link. Match the exact NEEM template only.
    if any(t["status"] == "active" and str(t["question"]).startswith("Healbe NEEM «Нейробаланс» (Контур В):")
           for t in trials_raw):
        hypotheses = [h for h in hypotheses if h["id"] != "hyp_data_neem_neurobalance_abab"]

    radar_status = get_radar_runs_status_ro(live_db_path, tz_offset_minutes=tz_offset_minutes)
    lab_activity = list_recent_activity_ro(
        live_db_path,
        hours=168,
        limit=10,
        event_kinds=("radar_fetch", "radar_translate", "radar_deep_digest"),
    )

    cognitive_studio = get_cognitive_studio_payload_ro(
        live_db_path,
        target_date=target_date.isoformat(),
        tz_offset_minutes=tz_offset_minutes,
        history_limit=20,
    )

    counts = {
        "radar_total": len(merged_radar),
        "radar_new": sum(1 for x in merged_radar if x["triage_status"] == "new"),
        "radar_saved": sum(1 for x in merged_radar if x["triage_status"] == "saved"),
        "radar_accepted": sum(1 for x in merged_radar if x["triage_status"] == "accepted"),
        "radar_reviewed": sum(1 for x in merged_radar if x["triage_status"] == "reviewed"),
        "radar_dismissed": sum(1 for x in merged_radar if x["triage_status"] == "dismissed"),
        "active_trials": sum(1 for x in trials_enriched if x.get("status") == "active"),
        "hypotheses_new": sum(1 for x in hypotheses if x["triage_status"] == "new"),
        "sensor_sessions": len(sensor_sessions),
        "cognitive_assessments": len(cognitive_assessments),
        "cognitive_warmup_7d": int((cognitive_studio.get("counts") or {}).get("warmup_runs_7d") or 0),
    }

    return localize_api_payload({
        "ok": True,
        "generated_at": utc_now_iso(),
        "not_a_diagnosis": True,
        "counts": counts,
        "radar_status": radar_status,
        "activity_events": lab_activity,
        "hypotheses": hypotheses,
        "trials": trials_enriched,
        "science_radar": merged_radar,
        "muse_sessions": muse_sessions,
        "sensor_sessions": sensor_sessions,
        "cognitive_assessments": cognitive_assessments,
        "cognitive_studio": cognitive_studio,
    }, eff_locale)


def list_sensor_sessions_ro(
    live_db_path: Path | str,
    *,
    limit: int = 30,
) -> dict[str, Any]:
    """Lightweight read-only multi-device SensorLab sessions + cognitive assessments payload."""
    cap = max(1, min(100, int(limit)))
    sensor_sessions: list[dict[str, Any]] = []
    cognitive_assessments: list[dict[str, Any]] = []
    conn = _open_ro(live_db_path)
    try:
        if conn is not None:
            sensor_sessions, _muse_sessions, cognitive_assessments = _query_sensor_and_cognitive_ro(
                conn,
                sensor_limit=cap,
                muse_limit=cap,
                cognitive_limit=cap,
            )
    finally:
        if conn is not None:
            conn.close()
    return {
        "ok": True,
        "not_a_diagnosis": True,
        "generated_at": utc_now_iso(),
        "sensor_sessions": sensor_sessions[:cap],
        "cognitive_assessments": cognitive_assessments[:cap],
    }


def _parse_duration_days(raw: Any, *, default: int = 10) -> int:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise ValidationError("duration_days must be an integer between 3 and 60")
    if isinstance(raw, float):
        if not math.isfinite(raw) or not raw.is_integer():
            raise ValidationError("duration_days must be an integer between 3 and 60")
        val = int(raw)
    else:
        try:
            val = int(raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError("duration_days must be an integer between 3 and 60") from exc
    if not (3 <= val <= 60):
        raise ValidationError("duration_days must be between 3 and 60")
    return val


def record_radar_triage(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Record owner triage (`reviewed` | `dismissed` | `accepted` | `new`) atomically with optional R-01Q trial."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    item_id = str(payload.get("item_id") or "").strip()
    resolved_meta: dict[str, Any] | None = None
    if not item_id and payload.get("short_ref"):
        res_id, resolved_meta = resolve_radar_item_id_by_short_ref_ro(
            live_db_path, str(payload.get("short_ref") or "")
        )
        if res_id:
            item_id = res_id
    if not item_id or not _ITEM_ID_RE.fullmatch(item_id):
        raise ValidationError("Invalid item_id")

    status = str(payload.get("status") or "").strip().lower()
    if status not in TRIAGE_STATUSES:
        raise ValidationError(f"status must be one of {sorted(TRIAGE_STATUSES)}")

    raw_cadence = payload.get("reminder_cadence")
    if raw_cadence is None or str(raw_cadence).strip() == "":
        cadence = "daily_evening"
    else:
        cadence = str(raw_cadence).strip().lower()
        if cadence not in REMINDER_CADENCES:
            raise ValidationError(f"reminder_cadence must be one of {sorted(REMINDER_CADENCES)}")

    raw_create_trial = payload.get("create_trial", True)
    if not isinstance(raw_create_trial, bool):
        raise ValidationError("create_trial must be a boolean")
    create_trial = raw_create_trial

    note = _clean_text(payload.get("note") or "", max_len=300) or None
    fallback_title = (
        (resolved_meta or {}).get("title_ru") or (resolved_meta or {}).get("title") or ""
    )
    fallback_action = (
        (resolved_meta or {}).get("n_of_1_idea_ru")
        or (resolved_meta or {}).get("trial_suggestion")
        or "Проверить идею исследования в 10-дневном N-of-1 эксперименте"
    )
    question = _clean_text(payload.get("question") or payload.get("title_ru") or fallback_title, max_len=360)
    planned_action = _clean_text(payload.get("planned_action") or payload.get("n_of_1_idea_ru") or fallback_action, max_len=360)
    comparison = _clean_text(
        payload.get("comparison_condition") or "Обычный режим без изменения (контроль)",
        max_len=360,
    )
    outcome = _clean_text(
        payload.get("primary_outcome") or "Субъективная ясность и ресурс дня (1–5) + показания датчиков",
        max_len=360,
    )
    why = _clean_text(
        payload.get("why_it_matters") or "Выбрано из Научного радара / личных гипотез ЯМИРа",
        max_len=360,
    )

    # Unconditionally scan ALL user-supplied text fields for clinical red flags before any DB write
    rf_all = detect_text_red_flags(
        " ".join(x for x in (note, question, planned_action, comparison, outcome, why) if x)
    )
    if rf_all:
        return {
            "ok": True,
            "red_flag": True,
            "red_flags": rf_all,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    dur = _parse_duration_days(payload.get("duration_days", 10), default=10)
    should_spawn_trial = status == "accepted" and create_trial and bool(question and planned_action)
    deterministic_tid = "tr-" + hashlib.sha256(f"radar|{item_id}".encode("utf-8")).hexdigest()[:12]
    stop_rule = "Остановить без вывода в любой момент, если нагрузка отметок выше пользы."

    now_iso = utc_now_iso()
    linked_trial_id: str | None = None
    created_trial: dict[str, Any] | None = None

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_research_schema(conn)
        _ensure_lab_hub_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        if should_spawn_trial:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO research_trials (
                    trial_id, contract_id, question, why_it_matters,
                    planned_action, comparison_condition, primary_outcome_definition,
                    duration_days, min_eligible_cases, min_per_arm, stop_rule,
                    confounders_json, status, created_at, closed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 6, 2, ?, '[]', 'active', ?, NULL)
                """,
                (
                    deterministic_tid,
                    RESEARCH_CONTRACT_ID,
                    question,
                    why,
                    planned_action,
                    comparison,
                    outcome,
                    dur,
                    stop_rule,
                    now_iso,
                ),
            )
            reused = cur.rowcount == 0
            row_tr = conn.execute(
                "SELECT trial_id, status FROM research_trials WHERE trial_id = ?",
                (deterministic_tid,),
            ).fetchone()
            linked_trial_id = str(row_tr["trial_id"]) if row_tr is not None else deterministic_tid
            created_trial = {
                "ok": True,
                "trial_id": linked_trial_id,
                "status": str(row_tr["status"]) if row_tr is not None else "active",
                "reused": reused,
                "not_a_diagnosis": True,
            }
        conn.execute(
            """
            INSERT INTO yamir_radar_triage (
                item_id, status, linked_trial_id, reminder_cadence, note, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                status = excluded.status,
                linked_trial_id = COALESCE(excluded.linked_trial_id, yamir_radar_triage.linked_trial_id),
                reminder_cadence = excluded.reminder_cadence,
                note = COALESCE(excluded.note, yamir_radar_triage.note),
                updated_at = excluded.updated_at
            """,
            (item_id, status, linked_trial_id, cadence, note, now_iso),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "red_flag": False,
        "item_id": item_id,
        "status": status,
        "linked_trial_id": linked_trial_id,
        "reminder_cadence": cadence,
        "trial": created_trial,
        "updated_at": now_iso,
        "not_a_diagnosis": True,
    }


def record_trial_checkin(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Record a 1-tap R-01Q trial check-in (`performed` / `skipped` / `partial`) with red-flag check."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    trial_id = str(payload.get("trial_id") or "").strip()
    planned_arm = str(payload.get("planned_arm") or "action").strip().lower()
    exec_status = str(payload.get("execution_status") or "performed").strip().lower()
    raw_date = payload.get("date")
    if raw_date and str(raw_date).strip():
        case_date = validate_civil_date_str(str(raw_date)).isoformat()
    else:
        tz = timezone(timedelta(minutes=tz_offset_minutes))
        case_date = datetime.now(timezone.utc).astimezone(tz).date().isoformat()

    raw_action = str(payload.get("action") or "").strip().lower()
    is_undo = raw_action == "undo" or payload.get("undo") is True
    if is_undo:
        if not trial_id or not _ITEM_ID_RE.fullmatch(trial_id):
            raise ValidationError("Invalid trial_id")
        resolved = validate_safe_health_db_path(live_db_path)
        removed = 0
        if resolved.is_file():
            conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
            try:
                _ensure_research_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    "DELETE FROM research_trial_cases WHERE trial_id = ? AND case_date = ?",
                    (trial_id, case_date),
                )
                removed = int(cur.rowcount or 0)
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
            _chmod_0600_best_effort(resolved)
        rev = review_research_trial(live_db_path, trial_id=trial_id)
        return {
            "ok": True,
            "red_flag": False,
            "undone": True,
            "removed_count": removed,
            "date": case_date,
            "review": rev,
            "not_a_diagnosis": True,
        }

    raw_score = payload.get("outcome_score")
    score: float | None = None
    if raw_score is not None and raw_score != "":
        if isinstance(raw_score, bool):
            raise ValidationError("outcome_score must be a number between 1 and 5")
        try:
            score = float(raw_score)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError("outcome_score must be a number between 1 and 5") from exc
        if not math.isfinite(score) or not (1.0 <= score <= 5.0):
            raise ValidationError("outcome_score must be between 1 and 5")

    note = _clean_text(payload.get("note") or "", max_len=300) or None
    if note:
        rf = detect_text_red_flags(note)
        if rf:
            return {
                "ok": True,
                "red_flag": True,
                "red_flags": rf,
                "red_flag_guidance": RED_FLAG_GUIDANCE,
                "not_a_diagnosis": True,
            }

    if exec_status in ("skipped", "planned"):
        score = None

    res = log_trial_case(
        live_db_path,
        trial_id=trial_id,
        case_date=case_date,
        planned_arm=planned_arm,
        execution_status=exec_status,
        outcome_score=score,
        outcome_note=note,
    )
    if res.get("red_flag"):
        return {
            "ok": True,
            "red_flag": True,
            "red_flags": res.get("red_flags") or [],
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }
    rev = review_research_trial(live_db_path, trial_id=trial_id)
    return {
        "ok": True,
        "red_flag": False,
        "case": res,
        "review": rev,
        "not_a_diagnosis": True,
    }


def create_hub_trial(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Create a custom prospective R-01Q trial from «Лаборатория» (red-flag checked, atomic 0600)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")
    question = _clean_text(payload.get("question") or "", max_len=360)
    planned_action = _clean_text(payload.get("planned_action") or "", max_len=360)
    if not question or not planned_action:
        raise ValidationError("question and planned_action are required")
    comparison = _clean_text(
        payload.get("comparison_condition") or "Обычный режим без изменения (контроль)",
        max_len=360,
    )
    outcome = _clean_text(
        payload.get("primary_outcome") or "Субъективная ясность и ресурс дня (1–5)",
        max_len=360,
    )
    why = _clean_text(
        payload.get("why_it_matters") or "Личная N-of-1 гипотеза владельца",
        max_len=360,
    )
    dur = _parse_duration_days(payload.get("duration_days", 10), default=10)

    event_id = payload.get("client_event_id")
    if event_id is not None and (
        not isinstance(event_id, str) or not re.fullmatch(r"trial-[0-9a-f]{16}", event_id)
    ):
        raise ValidationError("Invalid trial event identifier")
    res = create_research_trial(
        live_db_path,
        question=question,
        why_it_matters=why,
        planned_action=planned_action,
        comparison_condition=comparison,
        primary_outcome_definition=outcome,
        duration_days=dur,
        trial_id=event_id,
        replay_if_unchanged=event_id is not None,
    )
    if res.get("red_flag"):
        return {
            "ok": True,
            "red_flag": True,
            "red_flags": res.get("red_flags") or [],
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }
    return {
        "ok": True,
        "red_flag": False,
        "trial": res,
        "not_a_diagnosis": True,
    }


def stop_hub_trial(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Close or stop a research trial from the Hub UI without forcing a conclusion."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")
    trial_id = str(payload.get("trial_id") or "").strip()
    status = str(payload.get("status") or "stopped_by_owner").strip().lower()
    res = stop_research_trial(live_db_path, trial_id=trial_id, status=status)
    return {**res, "not_a_diagnosis": True}


def update_trial_ping_prefs(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Persist per-trial reminder cadence, multi-channel routing (voice/push/telegram), and session break minutes."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")
    trial_id = str(payload.get("trial_id") or "").strip()
    if not trial_id or not _ITEM_ID_RE.fullmatch(trial_id):
        raise ValidationError("Invalid trial_id")
    raw_cadence = str(payload.get("reminder_cadence") or "daily_evening").strip().lower()
    if raw_cadence not in REMINDER_CADENCES:
        raise ValidationError(f"reminder_cadence must be one of {sorted(REMINDER_CADENCES)}")
    channels = _normalize_ping_channels(payload.get("ping_channels"))
    break_min = _parse_session_break_min(payload.get("session_break_min", 25), default=25)
    raw_time = payload.get("reminder_time_local")
    reminder_time_local: str | None = None
    if raw_time is not None and str(raw_time).strip():
        cand_time = str(raw_time).strip()
        if not _HHMM_RE.fullmatch(cand_time):
            raise ValidationError("reminder_time_local must be HH:MM")
        hh, mm = int(cand_time[:2]), int(cand_time[3:5])
        mins_total = hh * 60 + mm
        if raw_cadence == "custom_time" and (mins_total >= 22 * 60 + 30 or mins_total < 6 * 60):
            raise ValidationError("Тихие часы с 22:30 до 06:00 — выберите дневное время")
        reminder_time_local = cand_time
    elif raw_cadence == "custom_time":
        raise ValidationError("reminder_time_local is required when reminder_cadence='custom_time'")

    raw_snooze = payload.get("snooze_minutes", 0)
    if isinstance(raw_snooze, bool):
        raise ValidationError("snooze_minutes must be one of 0, 15, 30, 60")
    try:
        snooze_min = int(raw_snooze or 0)
    except (TypeError, ValueError) as exc:
        raise ValidationError("snooze_minutes must be one of 0, 15, 30, 60") from exc
    if snooze_min not in ALLOWED_SNOOZE_MINUTES:
        raise ValidationError("snooze_minutes must be one of 0, 15, 30, 60")

    raw_trigger_mode = payload.get("trigger_mode")
    if raw_trigger_mode is not None and str(raw_trigger_mode).strip():
        trigger_mode = str(raw_trigger_mode).strip().lower()
        if trigger_mode not in TRIAL_TRIGGER_MODES:
            raise ValidationError(f"trigger_mode must be one of {sorted(TRIAL_TRIGGER_MODES)}")
    else:
        if raw_cadence in ("on_session_start", "after_session"):
            trigger_mode = "muse_session"
        elif raw_cadence == "calendar_window":
            trigger_mode = "calendar_window"
        elif raw_cadence == "interval_timer":
            trigger_mode = "interval_timer"
        elif raw_cadence == "custom_time":
            trigger_mode = "fixed_time"
        else:
            trigger_mode = "daily_checkin"

    action_delay_min = _parse_action_delay_min(
        payload.get("action_delay_min", break_min if break_min >= 5 else 60),
        default=60,
    )
    if "action_delay_min" in payload and "session_break_min" not in payload:
        break_min = min(180, action_delay_min)

    muse_relevant = bool(payload.get("muse_relevant", trigger_mode == "muse_session"))
    calendar_aware = bool(payload.get("calendar_aware", trigger_mode in ("calendar_window", "interval_timer", "daily_checkin")))

    day_win_start = str(payload.get("day_window_start") or "09:30").strip()
    day_win_end = str(payload.get("day_window_end") or "19:00").strip()
    if not _HHMM_RE.fullmatch(day_win_start) or not _HHMM_RE.fullmatch(day_win_end):
        raise ValidationError("day_window_start and day_window_end must be HH:MM")

    prompt_short = _clean_text(payload.get("prompt_action_short_ru") or "", max_len=80)
    if prompt_short:
        rf = detect_text_red_flags(prompt_short)
        if rf:
            return {
                "ok": True,
                "red_flag": True,
                "red_flags": rf,
                "red_flag_guidance": RED_FLAG_GUIDANCE,
                "not_a_diagnosis": True,
            }

    now_iso = utc_now_iso()

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        _ensure_research_schema(conn)
        _ensure_lab_hub_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM research_trials WHERE trial_id = ?",
            (trial_id,),
        ).fetchone()
        if not exists:
            conn.execute("ROLLBACK")
            raise ValidationError(f"Unknown trial_id: {trial_id}")
        conn.execute(
            """
            INSERT INTO yamir_trial_ping_prefs (
                trial_id, reminder_cadence, channels_json, session_break_min,
                reminder_time_local, snooze_minutes, trigger_mode, action_delay_min,
                muse_relevant, calendar_aware, day_window_start, day_window_end,
                prompt_action_short_ru, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(trial_id) DO UPDATE SET
                reminder_cadence = excluded.reminder_cadence,
                channels_json = excluded.channels_json,
                session_break_min = excluded.session_break_min,
                reminder_time_local = excluded.reminder_time_local,
                snooze_minutes = excluded.snooze_minutes,
                trigger_mode = excluded.trigger_mode,
                action_delay_min = excluded.action_delay_min,
                muse_relevant = excluded.muse_relevant,
                calendar_aware = excluded.calendar_aware,
                day_window_start = excluded.day_window_start,
                day_window_end = excluded.day_window_end,
                prompt_action_short_ru = excluded.prompt_action_short_ru,
                updated_at = excluded.updated_at
            """,
            (
                trial_id,
                raw_cadence,
                json.dumps(channels),
                break_min,
                reminder_time_local,
                snooze_min,
                trigger_mode,
                action_delay_min,
                1 if muse_relevant else 0,
                1 if calendar_aware else 0,
                day_win_start,
                day_win_end,
                prompt_short,
                now_iso,
            ),
        )
        conn.execute(
            "UPDATE yamir_radar_triage SET reminder_cadence = ?, updated_at = ? WHERE linked_trial_id = ?",
            (raw_cadence, now_iso, trial_id),
        )
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()
    _chmod_0600_best_effort(resolved)
    return {
        "ok": True,
        "trial_id": trial_id,
        "reminder_cadence": raw_cadence,
        "ping_channels": channels,
        "session_break_min": break_min,
        "action_delay_min": action_delay_min,
        "trigger_mode": trigger_mode,
        "muse_relevant": muse_relevant,
        "calendar_aware": calendar_aware,
        "day_window_start": day_win_start,
        "day_window_end": day_win_end,
        "prompt_action_short_ru": prompt_short,
        "reminder_time_local": reminder_time_local,
        "snooze_minutes": snooze_min,
        "updated_at": now_iso,
        "not_a_diagnosis": True,
    }


def get_active_trials_for_today(
    live_db_path: Path | str,
    *,
    ref_iso: str,
    tz_offset_minutes: int = 180,
) -> list[dict[str, Any]]:
    """Lightweight read-only list of active R-01Q trials for the «Сегодня» hero card («Моя проверка»)."""
    conn = _open_ro(live_db_path)
    if conn is None:
        return []
    rows: list[dict[str, Any]] = []
    today_cases: dict[str, dict[str, Any]] = {}
    cadence_by_trial: dict[str, str] = {}
    try:
        if not _table_exists(conn, "research_trials"):
            return []
        ideas = unstarted_radar_ideas(conn)
        for r in conn.execute(
            """
            SELECT trial_id, question, planned_action, comparison_condition,
                   primary_outcome_definition, duration_days, min_eligible_cases, created_at
            FROM research_trials
            WHERE status = 'active'
            ORDER BY created_at DESC
            """
        ).fetchall():
            rows.append({k: r[k] for k in r.keys()})
        if _table_exists(conn, "research_trial_cases"):
            for r in conn.execute(
                """
                SELECT trial_id, planned_arm, execution_status, outcome_score
                FROM research_trial_cases
                WHERE case_date = ?
                """,
                (ref_iso,),
            ).fetchall():
                today_cases[str(r["trial_id"])] = {
                    "planned_arm": str(r["planned_arm"]),
                    "execution_status": str(r["execution_status"]),
                    "outcome_score": float(r["outcome_score"]) if r["outcome_score"] is not None else None,
                }
        if _table_exists(conn, "yamir_radar_triage"):
            for r in conn.execute(
                "SELECT linked_trial_id, reminder_cadence FROM yamir_radar_triage WHERE linked_trial_id IS NOT NULL"
            ).fetchall():
                cadence_by_trial[str(r["linked_trial_id"])] = str(r["reminder_cadence"] or "daily_evening")
        ping_prefs = _load_trial_ping_prefs_ro(conn)
        active_timers = _load_active_timers_map_ro(conn, civil_date=ref_iso, tz_offset_minutes=tz_offset_minutes)
    finally:
        conn.close()

    out: list[dict[str, Any]] = []
    guides = _lab_guides(live_db_path)
    for t in sorted(rows, key=lambda row: row["trial_id"] in ideas)[:25]:
        tid = str(t["trial_id"])
        rev: dict[str, Any] = {}
        try:
            rev = review_research_trial(live_db_path, trial_id=tid)
        except (ValidationError, sqlite3.Error):
            rev = {}
        rc = rev.get("counts") or {}
        pref = ping_prefs.get(tid) or {}
        inferred = infer_trial_execution_profile(
            str(t["question"]),
            str(t["planned_action"]),
            str(t.get("primary_outcome_definition") or ""),
        )
        eff_delay = int(pref.get("action_delay_min", inferred["action_delay_min"]))
        out.append(
            {
                "trial_id": tid,
                "is_radar_idea": tid in ideas,
                **({"lab_guide": guides[tid]} if tid in guides else {}),
                "primary_outcome_definition": str(t.get("primary_outcome_definition") or ""),
                "question": str(t["question"]),
                "planned_action": str(t["planned_action"]),
                "comparison_condition": str(t["comparison_condition"]),
                "duration_days": int(t["duration_days"]),
                "days_logged": int(rc.get("total_cases_logged", 0)),
                "action_scored": int(rc.get("action_scored", 0)),
                "comparison_scored": int(rc.get("comparison_scored", 0)),
                "reminder_cadence": pref.get("reminder_cadence") or cadence_by_trial.get(tid, "daily_evening"),
                "ping_channels": pref.get("ping_channels") if "ping_channels" in pref else list(DEFAULT_PING_CHANNELS),
                "session_break_min": int(pref.get("session_break_min", eff_delay if inferred["muse_relevant"] else 25)),
                "action_delay_min": eff_delay,
                "trigger_mode": str(pref.get("trigger_mode") or inferred["trigger_mode"]),
                "muse_relevant": bool(pref.get("muse_relevant")) if "muse_relevant" in pref else bool(inferred["muse_relevant"]),
                "calendar_aware": bool(pref.get("calendar_aware")) if "calendar_aware" in pref else bool(inferred["calendar_aware"]),
                "day_window_start": str(pref.get("day_window_start") or inferred["day_window_start"]),
                "day_window_end": str(pref.get("day_window_end") or inferred["day_window_end"]),
                "prompt_action_short_ru": str(pref.get("prompt_action_short_ru") or inferred["prompt_action_short_ru"]),
                "active_timer": active_timers.get(tid),
                "reminder_time_local": pref.get("reminder_time_local"),
                "snooze_minutes": int(pref.get("snooze_minutes", 0)),
                "today_case": today_cases.get(tid),
                "verdict_ru": rev.get("summary_ru") or "Накапливаем наблюдения",
            }
        )
    return out


_BASE_EVENT_SOURCE_LABELS_RU: dict[str, str] = {
    "apple_calendar": "Apple Календарь",
    "icloud_caldav": "Apple Календарь",
    "reminder": "Напоминания",
    "manual": "Вручную",
}


def _event_source_labels_ru() -> dict[str, str]:
    return {**_BASE_EVENT_SOURCE_LABELS_RU, **get_yamir_host_profile().extra_calendar_sources}


def _parse_attendees_json_safe(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, Any]] = []
    for item in parsed[:40]:
        if isinstance(item, Mapping) and item.get("name"):
            out.append(
                {
                    "name": str(item.get("name"))[:120],
                    "email": str(item.get("email"))[:160] if item.get("email") else None,
                    "partstat": str(item.get("partstat") or "NEEDS-ACTION")[:32],
                    "role": str(item.get("role") or "REQ-PARTICIPANT")[:32],
                }
            )
    return out


def list_day_events(
    conn: sqlite3.Connection | None,
    *,
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]]:
    """Read-only list of calendar / day schedule events in `[start_date, end_date]` (full local details)."""
    if conn is None or not _table_exists(conn, "yamir_day_events"):
        return []
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(yamir_day_events)").fetchall()}
    has_rich = "attendees_json" in cols and "description" in cols
    if has_rich:
        rows = conn.execute(
            """
            SELECT event_id, date, start_local, end_local, title, category, source, created_at,
                   external_uid, calendar_name, description, location, organizer,
                   attendees_json, participation_status, all_day
            FROM yamir_day_events
            WHERE date >= ? AND date <= ?
            ORDER BY date ASC, COALESCE(start_local, '00:00') ASC, created_at ASC
            """,
            (start_date, end_date),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT event_id, date, start_local, end_local, title, category, source, created_at
            FROM yamir_day_events
            WHERE date >= ? AND date <= ?
            ORDER BY date ASC, COALESCE(start_local, '99:99') ASC, created_at ASC
            """,
            (start_date, end_date),
        ).fetchall()

    out: list[dict[str, Any]] = []
    for r in rows:
        src = str(r["source"] or "manual")
        entry: dict[str, Any] = {
            "event_id": str(r["event_id"]),
            "date": str(r["date"]),
            "start_local": str(r["start_local"]) if r["start_local"] else None,
            "end_local": str(r["end_local"]) if r["end_local"] else None,
            "title": str(r["title"]),
            "category": str(r["category"]),
            "source": src,
            "source_label_ru": _event_source_labels_ru().get(src, src),
            "created_at": str(r["created_at"]),
            "external_uid": str(r["external_uid"]) if (has_rich and r["external_uid"]) else None,
            "calendar_name": str(r["calendar_name"]) if (has_rich and r["calendar_name"]) else None,
            "description": str(r["description"]) if (has_rich and r["description"]) else None,
            "location": str(r["location"]) if (has_rich and r["location"]) else None,
            "organizer": str(r["organizer"]) if (has_rich and r["organizer"]) else None,
            "attendees": _parse_attendees_json_safe(r["attendees_json"]) if has_rich else [],
            "participation_status": str(r["participation_status"]) if (has_rich and r["participation_status"]) else None,
            "all_day": bool(r["all_day"]) if has_rich else (r["start_local"] is None),
        }
        if src in CALENDAR_SOURCES:
            entry["invitee_status"] = "invited" if entry["attendees"] else "unknown"
            entry["attendance_status"] = "unknown"
            if entry["participation_status"] in ("confirmed", "cancelled"):
                entry["participation_status"] = None  # legacy event STATUS
        out.append(entry)
    return out


def record_day_event(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    tz_offset_minutes: int = 180,
    allow_external_source: bool = False,
) -> dict[str, Any]:
    """Create one clean day schedule event on «Сегодня» / «Линия» (R1, atomic, 0600)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    title = _clean_text(payload.get("title") or "", max_len=140)
    if not title:
        raise ValidationError("title is required")

    rf = detect_text_red_flags(title)
    if rf:
        return {
            "ok": True,
            "red_flag": True,
            "red_flags": rf,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    raw_date = payload.get("date")
    if raw_date and str(raw_date).strip():
        civil_date = validate_civil_date_str(str(raw_date)).isoformat()
    else:
        tz = timezone(timedelta(minutes=tz_offset_minutes))
        civil_date = datetime.now(timezone.utc).astimezone(tz).date().isoformat()

    start_local: str | None = None
    raw_start = payload.get("start_local")
    if raw_start is not None and str(raw_start).strip():
        s = str(raw_start).strip()
        if not _HHMM_RE.fullmatch(s):
            raise ValidationError("start_local must be HH:MM (24h)")
        start_local = s

    end_local: str | None = None
    raw_end = payload.get("end_local")
    if raw_end is not None and str(raw_end).strip():
        e = str(raw_end).strip()
        if not _HHMM_RE.fullmatch(e):
            raise ValidationError("end_local must be HH:MM (24h)")
        if start_local is None:
            raise ValidationError("end_local requires start_local")
        if e < start_local:
            raise ValidationError("end_local must be >= start_local")
        end_local = e

    category = str(payload.get("category") or "personal").strip().lower()
    if category not in DAY_EVENT_CATEGORIES:
        raise ValidationError(f"category must be one of {sorted(DAY_EVENT_CATEGORIES)}")

    if allow_external_source:
        source = str(payload.get("source") or "manual").strip().lower()
        allowed_sources = tuple(_event_source_labels_ru().keys())
        if source not in allowed_sources:
            raise ValidationError(f"source must be one of {', '.join(allowed_sources)}")
    else:
        source = "manual"

    now_iso = utc_now_iso()
    event_id = "ev-" + hashlib.sha256(
        f"{civil_date}|{start_local or ''}|{title.lower()}|{source}".encode("utf-8")
    ).hexdigest()[:16]

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    try:
        _ensure_lab_hub_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO yamir_day_events (
                event_id, date, start_local, end_local, title, category, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                end_local = excluded.end_local,
                category = excluded.category
            """,
            (event_id, civil_date, start_local, end_local, title, category, source, now_iso),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)

    return {
        "ok": True,
        "red_flag": False,
        "event_id": event_id,
        "date": civil_date,
        "start_local": start_local,
        "end_local": end_local,
        "title": title,
        "category": category,
        "source": source,
        "created_at": now_iso,
        "not_a_diagnosis": True,
    }
