"""Pure stdlib read-only & R1 API core for `yamir-hub.service` (Track 2, T2-M3).

Architecture & epistemic invariants:
- Strictly Python stdlib (zero third-party deps).
- Every GET endpoint reads `health_live.db` strictly in `mode=ro` + `PRAGMA query_only=ON`.
- Never conflates `missing` with `0`, never interpolates across missing calendar days on
  timelines, and never merges distinct physical devices (`apple_health_iphone` vs
  `google_health_live` vs `polar_flow`) into one blended series.
- Every response includes `not_a_diagnosis: True` and explicit `C1`–`C4` evidence tags.
- `POST /api/v1/actions/observe` (R1) short-circuits immediately on red-flag text symptoms
  (`RED_FLAG_GUIDANCE`), enforces strict field bounds, and writes atomically (`BEGIN IMMEDIATE`,
  `0600`) to `yamir_hub_observations` + `YamirProbeStateStore`.
- Never reads blocked private archive directories, raw medical PDFs, secrets, or personal journal free text.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import sys
import threading
from typing import Any, Mapping

from .muse_tracker import _ensure_private_dir
from .types import APPROVAL_STATUSES, LIFE_ORIGINS, LIFE_SPHERES, ValidationError, utc_now_iso
from .yamir_activity import (
    get_activity_pulse_summary_ro,
    get_registered_custom_tag_keys_ro,
    get_yamir_user_prefs_ro,
)
from .yamir_body import (
    CIRCADIAN_DISCLAIMER,
    HISTORICAL_ANCHOR_DISCLAIMER,
    _compute_stock_summary,
    compute_personal_baselines,
    evaluate_circadian_profile,
    list_body_intervention_logs,
    list_body_interventions,
    list_reconciliation_items,
)
from .yamir_day_plan import get_day_plan_ro, get_yesterday_evening_catchup_ro
from .yamir_day_synthesis import (
    build_multilayer_day_timeline,
    get_day_synthesis_ro,
    synthesize_day_co_occurrences,
)
from .yamir_environment import (
    evaluate_environment_context,
    load_home_presence_timeline_ro,
    load_synoptic_pressure_episodes_ro,
    validate_civil_date_str,
)
from .yamir_i18n import localize_api_payload, resolve_yamir_locale
from .yamir_ingest import _chmod_0600_best_effort, get_ingest_status
from .yamir_lab_engine import (
    get_active_trials_for_today,
    get_full_lab_payload,
    list_day_events,
)
from .yamir_me_engine import get_me_full_payload
from .yamir_probe import (
    ALLOWED_CONTEXT_TAGS,
    DEFAULT_SNOOZE_SECONDS,
    RED_FLAG_GUIDANCE,
    YamirProbeStateStore,
    detect_nocturnal_hr_fragmentation,
    detect_text_red_flags,
    evaluate_yamir_signal,
    validate_context_tag,
    validate_safe_health_db_path,
)
from .yamir_push_dispatcher import inspect_calendar_window_ro
from .yamir_runtime_config import get_yamir_host_profile
from .yamir_sleep_analysis import analyze_night_sleep_ro
from .yamir_solar import build_solar_aware_circadian, compute_solar_day
from .yamir_withings_local import BODY_COMPOSITION_METRICS, read_body_scale_snapshot_ro

HUB_CONTRACT_ID = "yamir.hub-api/1"
MAX_TIMELINE_DAYS = 180
MAX_OBSERVATION_NOTE_CHARS = 400
ALLOWED_LOCATION_CONTEXTS: frozenset[str] = frozenset({"home", "work", "outside", "unknown"})
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SAFE_EPISODE_RE = re.compile(r"^[A-Za-z0-9:._-]{1,120}$")

_SLEEP_METRICS = ("sleep_duration_minutes", "sleep_minutes_asleep", "sleep_minutes", "sleep_hours")
_STEPS_METRICS = ("steps", "steps_total", "step_count", "steps_daily")
_OBSERVED_DAILY_SQL = "(value > 0 OR (value = 0 AND metric_name = 'steps' AND source_id = 'google_health_live'))"
_RHR_METRICS = ("resting_heart_rate_bpm", "resting_hr_bpm", "resting_hr", "resting_heart_rate")
_HRV_METRICS = ("hrv_avg_ms", "hrv_rmssd_ms", "hrv_ms")
_SOURCE_PRECEDENCE_RECOVERY = (
    "google_health_live",
    "fitbit_takeout",
    "apple_health_watch",
    "oura_ring",
    "whoop_strap",
    "garmin_connect",
    "health_connect",
    "apple_health_iphone",
)
class _SourceLabelsDict(dict[str, str]):
    def get(self, key: str, default: Any = None) -> Any:  # type: ignore[override]
        return get_yamir_host_profile().extra_source_labels_ru.get(key) or super().get(key, default)

    def __getitem__(self, key: str) -> str:
        return get_yamir_host_profile().extra_source_labels_ru.get(key) or super().__getitem__(key)


_SOURCE_LABELS_RU: dict[str, str] = _SourceLabelsDict({
    "withings_body_smart": "Withings Body Smart",
    "oura_ring": "Oura Ring",
    "whoop_strap": "WHOOP",
    "garmin_connect": "Garmin Connect",
    "health_connect": "Health Connect",
    "apple_health_iphone": "iPhone (Apple Health)",
    "google_health_live": "Fitbit (Google Health)",
    "fitbit_takeout": "Fitbit (архив Takeout)",
    "polar_flow": "Polar Flow",
    "polar_beat": "Polar Beat",
    "omron_connect": "OMRON connect",
    "muse_athena": "Muse S Athena",
    "muse_athena_neurolab": "Muse S Athena (NeuroLab)",
    "ha_env": "Home Assistant",
    "tg_z8": "Коммуникации (агрегаты без текстов)",
})


_RU_MONTHS_SHORT: tuple[str, ...] = (
    "",
    "янв",
    "фев",
    "мар",
    "апр",
    "май",
    "июн",
    "июл",
    "авг",
    "сен",
    "окт",
    "ноя",
    "дек",
)


def _session_union_minutes(items: list[dict[str, Any]]) -> float:
    """Keep distinct source rows, count overlapping recording time only once."""
    intervals = []
    total = 0.0
    for item in items:
        minutes = item["duration_min"]
        try:
            start = datetime.fromisoformat(item["started_at"].replace("Z", "+00:00"))
        except ValueError:
            total += minutes
            continue
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        intervals.append((start, start + timedelta(minutes=minutes)))
    last = None
    for start, end in sorted(intervals):
        if last is None or end > last:
            total += (end - (max(start, last) if last else start)).total_seconds() / 60
            last = end
    return round(total, 1)


def _short_ru_date(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        d = date.fromisoformat(str(iso_str)[:10])
    except ValueError:
        return str(iso_str)[:10]
    return f"{d.day} {_RU_MONTHS_SHORT[d.month]}"


def _today_local_date(tz_offset_minutes: int = 180) -> date:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    return datetime.now(timezone.utc).astimezone(tz).date()


def _now_local_hour(tz_offset_minutes: int = 180) -> int:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    return datetime.now(timezone.utc).astimezone(tz).hour


def _now_local_minutes(tz_offset_minutes: int = 180) -> int:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    dt = datetime.now(timezone.utc).astimezone(tz)
    return dt.hour * 60 + dt.minute


def _iso_to_local_hhmm(raw_iso: str | None, tz_offset_minutes: int = 180) -> str | None:
    if not raw_iso:
        return None
    s = str(raw_iso).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        tz = timezone(timedelta(minutes=tz_offset_minutes))
        loc = dt.astimezone(tz)
        return f"{loc.hour:02d}:{loc.minute:02d}"
    except ValueError:
        return None


_STATE_LOCK = threading.Lock()


def _open_ro_db(live_db_path: Path | str | None) -> sqlite3.Connection | None:
    if live_db_path is None:
        return None
    resolved = validate_safe_health_db_path(live_db_path)
    if not resolved.is_file():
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
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,),
    ).fetchone()
    return row is not None


def _safe_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ensure_observations_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_hub_observations (
            obs_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            tag TEXT NOT NULL,
            energy_score INTEGER,
            note TEXT,
            episode_id TEXT,
            fingerprint TEXT,
            client_event_id TEXT,
            observed_at TEXT,
            location_context TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    existing_cols = {
        str(r[1]) for r in conn.execute("PRAGMA table_info(yamir_hub_observations)").fetchall()
    }
    if "client_event_id" not in existing_cols:
        conn.execute("ALTER TABLE yamir_hub_observations ADD COLUMN client_event_id TEXT")
    if "observed_at" not in existing_cols:
        conn.execute("ALTER TABLE yamir_hub_observations ADD COLUMN observed_at TEXT")
    if "location_context" not in existing_cols:
        conn.execute("ALTER TABLE yamir_hub_observations ADD COLUMN location_context TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yho_date_created ON yamir_hub_observations(date, created_at)"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_yho_client_event_id ON yamir_hub_observations(client_event_id) WHERE client_event_id IS NOT NULL"
    )


def _format_age_ru(ref_date: date, latest_date_str: str | None) -> tuple[str, int | None, str]:
    """Return `(status, age_days, human_ru)` with honest missing/stale labeling."""
    if not latest_date_str:
        return "missing", None, "нет данных"
    try:
        latest_d = date.fromisoformat(str(latest_date_str)[:10])
    except ValueError:
        return "missing", None, "нет данных"
    age = (ref_date - latest_d).days
    if age < 0:
        return "fresh", 0, f"от {latest_d.isoformat()}"
    if age == 0:
        return "fresh", 0, "сегодня"
    if age == 1:
        return "fresh", 1, "вчера"
    if age <= 2:
        return "fresh", age, f"{age} дн. назад"
    if age <= 14:
        return "stale", age, f"{age} дн. назад"
    return "stale", age, f"архив: {latest_d.isoformat()}"


def _pick_source_rank(source_id: str) -> int:
    try:
        return _SOURCE_PRECEDENCE_RECOVERY.index(source_id)
    except ValueError:
        return len(_SOURCE_PRECEDENCE_RECOVERY)


def _query_latest_metric_row(
    conn: sqlite3.Connection,
    metric_names: tuple[str, ...],
    *,
    up_to_date: str | None = None,
) -> dict[str, Any] | None:
    if not _table_exists(conn, "health_daily_metrics"):
        return None
    placeholders = ",".join("?" for _ in metric_names)
    params: list[Any] = list(metric_names)
    date_clause = ""
    if up_to_date is not None:
        date_clause = " AND date <= ?"
        params.append(up_to_date)
    rows = conn.execute(
        f"""
        SELECT date, metric_name, value, unit, source_id, device_name, available_at
        FROM health_daily_metrics
        WHERE metric_name IN ({placeholders}) AND {_OBSERVED_DAILY_SQL}{date_clause}
        ORDER BY date DESC, available_at DESC
        LIMIT 12
        """,
        params,
    ).fetchall()
    if not rows:
        return None
    max_date = str(rows[0]["date"])[:10]
    same_day = [r for r in rows if str(r["date"])[:10] == max_date]
    best = min(same_day, key=lambda r: _pick_source_rank(str(r["source_id"] or "")))
    val = _safe_float(best["value"])
    if val is None or val < 0.0:
        return None
    if str(best["metric_name"]) == "sleep_hours":
        val = round(val * 60.0, 1)
    return {
        "date": max_date,
        "metric_name": str(best["metric_name"]),
        "value": round(val, 2),
        "unit": "min" if str(best["metric_name"]) == "sleep_hours" else str(best["unit"] or ""),
        "source_id": str(best["source_id"] or "unknown"),
        "device_name": str(best["device_name"] or best["source_id"] or ""),
        "available_at": str(best["available_at"] or ""),
    }


def _query_day_metric_by_source(
    conn: sqlite3.Connection,
    metric_names: tuple[str, ...],
    target_date: str,
) -> dict[str, dict[str, Any]]:
    if not _table_exists(conn, "health_daily_metrics"):
        return {}
    placeholders = ",".join("?" for _ in metric_names)
    rows = conn.execute(
        f"""
        SELECT date, metric_name, value, unit, source_id, device_name, available_at
        FROM health_daily_metrics
        WHERE date = ? AND metric_name IN ({placeholders}) AND {_OBSERVED_DAILY_SQL}
        ORDER BY available_at DESC
        """,
        [target_date, *metric_names],
    ).fetchall()
    by_source: dict[str, list[tuple[float, dict[str, Any]]]] = defaultdict(list)
    for r in rows:
        val = _safe_float(r["value"])
        if val is None or val < 0.0:
            continue
        if str(r["metric_name"]) == "sleep_hours":
            val = round(val * 60.0, 1)
        src = str(r["source_id"] or "unknown")
        by_source[src].append(
            (
                val,
                {
                    "date": target_date,
                    "metric_name": str(r["metric_name"]),
                    "unit": "min" if str(r["metric_name"]) == "sleep_hours" else str(r["unit"] or ""),
                    "source_id": src,
                    "device_name": str(r["device_name"] or src),
                    "available_at": str(r["available_at"] or ""),
                },
            )
        )
    out: dict[str, dict[str, Any]] = {}
    for src, items in by_source.items():
        vals = [v for v, _ in items]
        chosen_val = max(vals) if any(m in metric_names for m in ("steps", "steps_total", "sleep_duration_minutes")) else float(median(vals))
        meta = items[0][1]
        out[src] = {**meta, "value": round(chosen_val, 2)}
    return out


def _describe_baseline_position(value: float | None, corridor: Mapping[str, Any] | None) -> str:
    if value is None or not isinstance(corridor, Mapping):
        return "unavailable"
    p10 = _safe_float(corridor.get("p10"))
    p90 = _safe_float(corridor.get("p90"))
    if p10 is None or p90 is None:
        return "unavailable"
    if value < p10:
        return "below"
    if value > p90:
        return "above"
    return "in_corridor"


def get_hub_health(live_db_path: Path | str) -> dict[str, Any]:
    """Content-free operational health summary for `yamir-hub.service`."""
    resolved = validate_safe_health_db_path(live_db_path)
    exists = resolved.is_file()
    readable = False
    if exists:
        try:
            conn = _open_ro_db(resolved)
            if conn is not None:
                try:
                    conn.execute("SELECT 1").fetchone()
                    readable = True
                finally:
                    conn.close()
        except sqlite3.Error:
            readable = False
    return {
        "ok": readable or not exists,
        "service": "yamir-hub",
        "contract_id": HUB_CONTRACT_ID,
        "db_exists": exists,
        "db_readable": readable,
        "generated_at": utc_now_iso(),
    }


_STRAIN_OBS_TAGS: frozenset[str] = frozenset({"fatigue", "tension"})
_SPHERE_CHANNEL_META: tuple[tuple[str, str, str], ...] = (
    ("sensors", "Датчики и замеры", "cyan"),
    ("notes", "Личные отметки", "violet"),
    ("context", "Среда и события", "emerald"),
    ("signals", "Сигналы внимания", "amber"),
)
_SPHERE_TIE_PRIORITY: tuple[str, ...] = ("signals", "context", "notes", "sensors")


def _parse_local_hhmm_minutes(raw: Any) -> int | None:
    """Parse local `"HH:MM"` or ISO timestamp into minutes from midnight (`0..1439`)."""
    if raw is None:
        return None
    txt = str(raw).strip()
    if not txt:
        return None
    if "T" in txt:
        txt = txt.split("T", 1)[1]
    elif " " in txt and ":" in txt:
        txt = txt.split(" ", 1)[1]
    m = re.match(r"^(\d{1,2}):(\d{2})", txt)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2))
    if hh == 24 and mm == 0:
        return 1440
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def _merge_calendar_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    return merged


def _compute_elapsed_calendar_load(
    day_events: list[dict[str, Any]],
    *,
    is_today: bool,
    is_future: bool,
    now_local_minutes: int,
) -> dict[str, Any]:
    """Keep the original 70/20/10 model separate from elapsed scheduled time.

    Neither the calendar nor the score establishes actual attendance.
    """
    planned_count = len(day_events)
    if is_future or planned_count == 0:
        return {
            "planned_events_count": planned_count,
            "elapsed_events_count": 0,
            "timed_elapsed_count": 0,
            "all_day_elapsed_count": 0,
            "busy_hours": 0.0,
            "elapsed_scheduled_min": 0,
            "load_equivalent_hours": 0.0,
            "no_recovery_gap": False,
            "day_load_score": 0.0,
            "calendar_units": 0,
        }

    timed_intervals: list[tuple[int, int]] = []
    elapsed_intervals: list[tuple[int, int]] = []
    all_day_elapsed = 0
    for ev in day_events:
        if not isinstance(ev, Mapping):
            continue
        # Routine habit placeholders (e.g. flexible lunch "обедс") are not meeting load.
        if str(ev.get("category") or "").strip().lower() == "habit":
            continue
        is_all_day = bool(ev.get("all_day"))
        start_min = _parse_local_hhmm_minutes(ev.get("start_local"))
        if is_all_day or start_min is None:
            all_day_elapsed += 1
            continue
        if is_today and start_min > now_local_minutes:
            continue
        end_min = _parse_local_hhmm_minutes(ev.get("end_local"))
        if (end_min is not None and end_min > start_min
                and str(ev.get("participation_status") or "").lower() != "declined"):
            cutoff = min(now_local_minutes, end_min) if is_today else end_min
            if cutoff > start_min:
                elapsed_intervals.append((start_min, cutoff))
        # The 45-minute fallback and 30-minute floor belong only to the score.
        if end_min is None or end_min <= start_min:
            end_min = min(1440, start_min + 45)
        if is_today:
            sched_dur = max(1, end_min - start_min)
            min_live_slice = min(sched_dur, 30)
            eff_end = min(end_min, max(start_min + min_live_slice, now_local_minutes))
        else:
            eff_end = end_min
        timed_intervals.append((start_min, max(start_min + 1, eff_end)))

    timed_elapsed_count = len(timed_intervals)
    elapsed_events_count = timed_elapsed_count + all_day_elapsed

    elapsed_minutes = sum(end - start for start, end in _merge_calendar_intervals(elapsed_intervals))
    merged = _merge_calendar_intervals(timed_intervals)
    load_hours = round(sum(end - start for start, end in merged) / 60.0, 2)

    no_recovery_gap = False
    if timed_elapsed_count >= 3 and len(merged) >= 2:
        gaps = [merged[idx + 1][0] - merged[idx][1] for idx in range(len(merged) - 1)]
        if all(g < 60 for g in gaps):
            no_recovery_gap = True
    elif timed_elapsed_count >= 3 and len(merged) == 1:
        no_recovery_gap = True

    day_load_score = round(
        min(
            100.0,
            70.0 * min(load_hours / 8.0, 1.0)
            + 20.0 * min(timed_elapsed_count / 8.0, 1.0)
            + (10.0 if no_recovery_gap else 0.0),
        ),
        1,
    )
    calendar_units = int(
        round(
            timed_elapsed_count * 1.5
            + load_hours * 1.5
            + (2.0 if no_recovery_gap else 0.0)
            + all_day_elapsed * 1.0
        )
    )
    return {
        "planned_events_count": planned_count,
        "elapsed_events_count": elapsed_events_count,
        "timed_elapsed_count": timed_elapsed_count,
        "all_day_elapsed_count": all_day_elapsed,
        "busy_hours": round(elapsed_minutes / 60.0, 2),
        "elapsed_scheduled_min": elapsed_minutes,
        "load_equivalent_hours": load_hours,
        "no_recovery_gap": no_recovery_gap,
        "day_load_score": day_load_score,
        "calendar_units": calendar_units,
    }


def compute_day_sphere_spectrum(
    *,
    ref_iso: str,
    today_iso: str,
    now_local_minutes: int,
    metric_cards: list[dict[str, Any]],
    body_scale_today: bool,
    bp_today: Mapping[str, Any] | None,
    muse_today_row: Mapping[str, Any] | None,
    cog_today_count: int,
    hr_today_minutes: int,
    obs_today_rows: list[Mapping[str, Any]],
    intakes_taken_today: int,
    day_events: list[dict[str, Any]],
    comm_today_row: Mapping[str, Any] | None,
    env_day_cnt: int,
    env_observations: list[Mapping[str, Any]],
    outdoor_today: bool,
    probe: Mapping[str, Any],
    active_trials: list[Mapping[str, Any]],
    observed_pills_today: list[Mapping[str, Any]],
    latest_data_date: str | None = None,
    completed_trials_today: int = 0,
    completed_plan_steps_today: int = 0,
    skin_temp_delta_c: float | None = None,
    home_presence_confirmed: bool | None = None,
) -> dict[str, Any]:
    """Compute honest selected-day Day Spectrum (Variant 2: 4 observation layers, zero artificial floors).

    Starts at `(0, 0, 0, 0)` (clean pearl sphere) when nothing has occurred on `ref_iso`, and grows
    proportionally as measurements, check-ins, elapsed events/environment readings, and attention
    signals accumulate over the course of the day.
    """
    is_today = ref_iso == today_iso
    is_future = ref_iso > today_iso

    # 1. Cyan — sensors (actual measurements observed strictly on ref_iso)
    sensors_weight = 0
    sensors_parts: list[str] = []
    metric_labels_today = [str(c.get("label_ru") or c.get("key") or "") for c in metric_cards if c.get("status") == "observed"]
    if metric_labels_today:
        sensors_weight += len(metric_labels_today) * 2
        sensors_parts.extend(metric_labels_today)
    if body_scale_today:
        sensors_weight += 2
        sensors_parts.append("Весы")
    if bp_today is not None:
        sensors_weight += 2
        sensors_parts.append("АД")
    if muse_today_row is not None:
        sensors_weight += 3
        sensors_parts.append("Muse")
    if cog_today_count > 0:
        sensors_weight += min(6, cog_today_count * 2)
        sensors_parts.append(f"Когнитивные сверки ({cog_today_count})")
    if hr_today_minutes > 0 and not metric_labels_today:
        sensors_weight += 2 if hr_today_minutes >= 60 else 1
        sensors_parts.append(f"Пульс ({hr_today_minutes} мин)")

    # 2. Violet — notes («Мой вклад — я молодец»: personal marks, intakes, completed trials & day-plan steps)
    obs_today_count = len(obs_today_rows)
    notes_weight = (
        obs_today_count * 3
        + min(8, max(0, intakes_taken_today) * 2)
        + min(9, max(0, completed_trials_today) * 3)
        + min(8, max(0, completed_plan_steps_today) * 2)
    )
    notes_parts: list[str] = []
    if obs_today_count > 0:
        notes_parts.append(f"Отметки ({obs_today_count})")
    if intakes_taken_today > 0:
        notes_parts.append(f"Приёмы ({intakes_taken_today})")
    if completed_trials_today > 0:
        notes_parts.append(f"Пробы ({completed_trials_today} ✓)")
    if completed_plan_steps_today > 0:
        notes_parts.append(f"План дня ({completed_plan_steps_today} ✓)")

    # 3. Emerald — context (elapsed calendar day_load, Z8 comms today, HA indoor when at home, outdoor weather)
    cal_load = _compute_elapsed_calendar_load(
        day_events,
        is_today=is_today,
        is_future=is_future,
        now_local_minutes=now_local_minutes,
    )
    context_weight = 0
    context_parts: list[str] = []
    if cal_load["calendar_units"] > 0:
        context_weight += cal_load["calendar_units"]
        ev_cnt = cal_load["elapsed_events_count"]
        elapsed = cal_load["elapsed_scheduled_min"]
        context_parts.append(f"Календарь / план дня · {ev_cnt} соб." + (f" ({elapsed} мин)" if elapsed else ""))
        if cal_load["no_recovery_gap"]:
            context_parts.append("без часового окна")
    if comm_today_row is not None and not is_future:
        outgoing = int(comm_today_row.get("outgoing_total") or 0)
        deep_gap = int(comm_today_row.get("deep_work_max_gap_min") or 0)
        comm_w = 2 + min(8, outgoing // 15) + (2 if (outgoing >= 20 and deep_gap < 60) else 0)
        context_weight += comm_w
        context_parts.append(f"Связь Z8 ({outgoing} исх.)")
    if env_day_cnt > 0 and not is_future and home_presence_confirmed is not False:
        context_weight += 3 if env_day_cnt >= 4 else 2
        context_parts.append(f"Дом ({env_day_cnt} датч.)")
    if outdoor_today and not is_future:
        context_weight += 1
        context_parts.append("Погода")

    # 4. Amber — signals (ONLY genuine strain/overload: rest HR spikes, recovery dips, nocturnal wakes, fatigue)
    signals_weight = 0
    signals_parts: list[str] = []
    decision = str(probe.get("decision") or "silence")
    sustained_episodes = [
        ep
        for ep in (probe.get("sustained_episodes") or [])
        if isinstance(ep, Mapping) and ep.get("motion_likely") is False
    ]
    if decision == "red_flag":
        signals_weight += 8
        signals_parts.append("Красный сигнал")
    elif decision == "question":
        signals_weight += 4
        signals_parts.append("Вопрос дня")
    if sustained_episodes:
        signals_weight += len(sustained_episodes) * 3
        signals_parts.append(f"HR-эпизоды ({len(sustained_episodes)})")

    corridor_strain_labels: list[str] = []
    sleep_already_flagged = False
    for c in metric_cards:
        if c.get("status") != "observed":
            continue
        key = str(c.get("key") or "")
        pos = str(c.get("position") or "")
        if key == "sleep":
            sa_card = c.get("sleep_analysis") if isinstance(c.get("sleep_analysis"), Mapping) else None
            if sa_card and sa_card.get("available") and not is_future:
                qs = str(sa_card.get("quality_status") or "")
                if qs == "split_night":
                    signals_weight += 3
                    corridor_strain_labels.append("сон с разрывом")
                    sleep_already_flagged = True
                elif qs == "fragmented":
                    signals_weight += 2
                    corridor_strain_labels.append("фрагментированный сон")
                    sleep_already_flagged = True
        if c.get("corridor_mode") not in ("current_30d", "historical_anchor"):
            continue
        if key == "sleep" and pos == "below" and not sleep_already_flagged:
            signals_weight += 3
            corridor_strain_labels.append("сон ниже нормы")
            sleep_already_flagged = True
        elif key == "hrv" and pos == "below":
            signals_weight += 3
            corridor_strain_labels.append("HRV ниже нормы")
        elif key == "resting_hr" and pos == "above":
            signals_weight += 3
            corridor_strain_labels.append("RHR выше нормы")
        elif key == "steps" and pos == "below" and (not is_today or now_local_minutes >= 18 * 60):
            signals_weight += 1
            corridor_strain_labels.append("мало шагов")
    if skin_temp_delta_c is not None and skin_temp_delta_c >= 0.35 and not is_future:
        signals_weight += 2
        corridor_strain_labels.append(f"Δt° кожи +{skin_temp_delta_c:.2f}°C")
    noct_frag = probe.get("nocturnal_fragmentation") if isinstance(probe.get("nocturnal_fragmentation"), Mapping) else {}
    if noct_frag.get("fragmented") and not is_future and not sleep_already_flagged:
        signals_weight += 3
        win_txt = f" ({noct_frag['wake_window_ru']})" if noct_frag.get("wake_window_ru") else ""
        corridor_strain_labels.append(f"ночные пробуждения{win_txt}")
    if corridor_strain_labels:
        signals_parts.extend(corridor_strain_labels)

    if env_day_cnt > 0 and env_observations and not is_future and home_presence_confirmed is not False:
        signals_weight += len(env_observations) * 2
        env_sig_labels = {
            "elevated_co2": "CO₂",
            "warm_bedroom_evening": "жарко в спальне",
            "dry_air": "сухой воздух",
            "late_evening_bright_light": "поздний свет",
        }
        seen_env: list[str] = []
        for ob in env_observations:
            lbl = env_sig_labels.get(str(ob.get("signal") or ""), "дискомфорт среды")
            if lbl not in seen_env:
                seen_env.append(lbl)
        signals_parts.append("Среда: " + ", ".join(seen_env))

    strain_marks = 0
    for row in obs_today_rows:
        tag = str(row.get("tag") or "").strip().lower()
        en = row.get("energy_score")
        has_strain_tag = tag in _STRAIN_OBS_TAGS
        has_low_energy = isinstance(en, int) and en <= 2
        if has_strain_tag and has_low_energy:
            signals_weight += 4
            strain_marks += 1
        elif has_strain_tag or has_low_energy:
            signals_weight += 3
            strain_marks += 1
    if strain_marks > 0:
        signals_parts.append(f"Усталость/напряжение ({strain_marks})")

    counts = {
        "sensors": int(sensors_weight),
        "notes": int(notes_weight),
        "context": int(context_weight),
        "signals": int(signals_weight),
    }
    total = sum(counts.values())

    if total <= 0:
        density = 0.0
        fragmentation = 0.0
        dominant_channel: str | None = None
        dominant_share = 0.0
    else:
        density = min(1.0, 0.12 + 0.88 * ((total / 64.0) ** 0.78))
        signals_share = counts["signals"] / float(total)
        fragmentation = min(0.90, signals_share * 1.45) * density
        max_val = max(counts.values())
        dominant_channel = next(k for k in _SPHERE_TIE_PRIORITY if counts[k] == max_val)
        dominant_share = counts[dominant_channel] / float(total)

    details_map = {
        "sensors": " · ".join(sensors_parts) if sensors_parts else "Замеров за этот день пока нет",
        "notes": " · ".join(notes_parts) if notes_parts else "Личных отметок за день пока нет",
        "context": (
            " · ".join(context_parts)
            if context_parts
            else (
                f"В плане событий: {cal_load['planned_events_count']} (ещё не начались)"
                if cal_load["planned_events_count"] > 0
                else "Событий и среды за день пока нет"
            )
        ),
        "signals": " · ".join(signals_parts) if signals_parts else "Явных сигналов внимания нет",
    }

    channels_breakdown: list[dict[str, Any]] = []
    for key, label_ru, color in _SPHERE_CHANNEL_META:
        w = counts[key]
        share_pct = int(round((w / float(total)) * 100)) if total > 0 else 0
        channels_breakdown.append(
            {
                "key": key,
                "label_ru": label_ru,
                "color": color,
                "weight": w,
                "share_pct": share_pct,
                "detail_ru": details_map[key],
            }
        )

    dom_label_map = {k: lbl for k, lbl, _ in _SPHERE_CHANNEL_META}
    dom_pct = int(round(dominant_share * 100)) if dominant_channel else 0
    dom_label = dom_label_map.get(dominant_channel or "", "")

    if total <= 0:
        sphere_state = "buffering"
        if is_future:
            sphere_status_ru = (
                f"Будущий день · в плане событий: {cal_load['planned_events_count']}"
                if cal_load["planned_events_count"] > 0
                else "Будущий день · событий пока нет"
            )
        elif cal_load["planned_events_count"] > 0:
            sphere_status_ru = (
                f"Чистое утро · впереди событий: {cal_load['planned_events_count']}, шар наполнится по ходу дня"
            )
        else:
            sphere_status_ru = "Чистый лист дня · шар наполнится по мере замеров и событий"
    elif decision == "red_flag" or len(sustained_episodes) >= 2:
        sphere_state = "overload"
        sig_pct = int(round((counts["signals"] / float(total)) * 100))
        sphere_status_ru = f"Сигнал внимания · янтарный слой {sig_pct}% · {details_map['signals']}"
    elif dominant_channel == "signals" and dominant_share >= 0.35:
        sphere_state = "overload"
        sphere_status_ru = f"Перекос в сигналы внимания ({dom_pct}%) · {details_map['signals']}"
    elif dominant_channel == "context" and dominant_share >= 0.45 and cal_load["elapsed_events_count"] >= 2:
        sphere_state = "focus"
        sphere_status_ru = f"Плотный день по событиям ({dom_pct}%) · {details_map['context']}"
    elif dominant_channel == "notes" and dominant_share >= 0.45:
        sphere_state = "focus"
        sphere_status_ru = f"Активные отметки дня ({dom_pct}%) · {details_map['notes']}"
    elif muse_today_row is not None or len(active_trials) > 0:
        sphere_state = "focus"
        sphere_status_ru = f"Живой день · доминирует: {dom_label} ({dom_pct}%)"
    else:
        sphere_state = "dmn_rest"
        sphere_status_ru = f"Ровный ритм · {dom_label} ({dom_pct}%)"

    obs_names = [str(p.get("label_ru") or "") for p in observed_pills_today if p.get("label_ru")]
    if obs_names:
        sphere_freshness_ru = f"За {ref_iso} есть данные ({len(obs_names)}/8): {', '.join(obs_names)}"
    else:
        sphere_freshness_ru = (
            f"За {ref_iso} измерений пока нет · архив доступен до {_short_ru_date(latest_data_date)}"
        )

    return {
        "counts": counts,
        "total": total,
        "density": round(density, 3),
        "fragmentation": round(fragmentation, 3),
        "dominant_channel": dominant_channel,
        "dominant_share": round(dominant_share, 3),
        "channels": channels_breakdown,
        "day_load": {
            "score": cal_load["day_load_score"],
            "elapsed_events": cal_load["elapsed_events_count"],
            "planned_events": cal_load["planned_events_count"],
            "busy_hours": cal_load["busy_hours"],
            "elapsed_scheduled_min": cal_load["elapsed_scheduled_min"],
            "load_equivalent_hours": cal_load["load_equivalent_hours"],
            "no_recovery_gap": cal_load["no_recovery_gap"],
        },
        "state_kind": sphere_state,
        "status_ru": sphere_status_ru,
        "freshness_line_ru": sphere_freshness_ru,
    }


_INTAKE_SLOT_ORDER: dict[str, int] = {
    "morning": 10,
    "breakfast": 15,
    "daytime": 20,
    "lunch": 20,
    "midday": 20,
    "with_food": 20,
    "dinner": 30,
    "evening": 35,
    "bedtime": 40,
    "before_sleep": 40,
    "night": 40,
    "other": 50,
    "prn": 60,
}

_INTAKE_SCHEDULE_WORDS: frozenset[str] = frozenset({
    "morning", "breakfast", "daytime", "lunch", "midday", "with_food",
    "dinner", "evening", "bedtime", "before_sleep", "night", "other", "prn",
    "утром", "днём", "днем", "с едой", "в обед", "вечером", "по ситуации", "по плану",
})


def _daily_intake_sort_key(item: Mapping[str, Any]) -> tuple[int, int, str, str]:
    sched = str(item.get("schedule") or item.get("slot") or "other").strip().lower()
    slot_rank = _INTAKE_SLOT_ORDER.get(sched, 50)
    name_low = str(item.get("name") or item.get("title") or "").strip().lower()
    timing_dose = " ".join(
        str(item.get(k) or "").strip().lower()
        for k in ("dose_text", "timing_rule")
    )
    sub_order = 0
    if slot_rank in (30, 35):
        is_psyllium = bool(re.search(r"псил+иум|psyllium", name_low))
        if not is_psyllium and re.search(
            r"после\s+псил+иум|перед\s+сном|до\s+сна|before\s+sleep|bedtime",
            timing_dose,
        ):
            sub_order = 3
        elif is_psyllium or re.search(r"с\s+ужином|до\s+ужина|at\s+dinner|with\s+dinner", timing_dose):
            sub_order = 1
        else:
            sub_order = 2
    return (slot_rank, sub_order, name_low, str(item.get("item_id") or ""))


def _daily_intake_card_fields(item: dict[str, Any]) -> None:
    """Compute concise card_slot_ru and short_hint for the 1-tap Today list without altering full rules."""
    sched = str(item.get("schedule") or item.get("slot") or "").strip().lower()
    dose_raw = str(item.get("dose_text") or "").strip()
    rule_raw = str(item.get("timing_rule") or "").strip()

    card_slot_ru: str | None = None
    if sched == "with_food" and re.search(r"\bобед\w*", rule_raw, re.I):
        card_slot_ru = "В обед"

    dose_head = re.split(r"\s*=\s*|\s*\(", dose_raw, maxsplit=1)[0].strip(" ;,")
    m_count = re.match(
        r"^(\d+(?:[.,–-]\d+)?\s*(?:капс\.?|таб\.?|табл\.?|порц(?:ия|ии|ий)?|ч\.?\s*л\.?|ст\.?\s*л\.?|шт\.?|кап(?:ел[ья]|ли)?|саше))",
        dose_head,
        re.I,
    )
    count_prefix = m_count.group(1).strip() if m_count else ""

    redundant_cues = _INTAKE_SCHEDULE_WORDS - ({"с едой"} if card_slot_ru == "В обед" else set())
    rule_cue = ""
    if rule_raw and rule_raw.lower() not in _INTAKE_SCHEDULE_WORDS:
        head = re.split(r"\s*\(|\s*;", rule_raw, maxsplit=1)[0].strip(" ,.")
        head = re.sub(
            r"^(?:утром|вечером|дн[её]м|в\s+обед)\s+",
            "",
            head,
            flags=re.I,
        ).strip(" ,.-—·")
        if count_prefix:
            head = re.sub(
                r"^\d+(?:[.,–-]\d+)?\s*(?:капс\.?|таб\.?|табл\.?|порц(?:ия|ии|ий)?|ч\.?\s*л\.?|ст\.?\s*л\.?|шт\.?)\s*",
                "",
                head,
                flags=re.I,
            ).strip(" ,.-—·")
        head = re.sub(r"^строго\s+", "", head, flags=re.I).strip()
        if head and head.lower() not in redundant_cues:
            if re.match(r"^(?:После|Через|Дома|С|Во|За|Перед|Во время)\b", head):
                head = head[0].lower() + head[1:]
            rule_cue = head

    if count_prefix and rule_cue:
        short_hint = f"{count_prefix} {rule_cue}"
    elif rule_cue:
        short_hint = rule_cue
    elif dose_head and dose_head.lower() not in _INTAKE_SCHEDULE_WORDS:
        short_hint = dose_head
    else:
        short_hint = ""

    if card_slot_ru:
        item["card_slot_ru"] = card_slot_ru
    if short_hint:
        item["short_hint"] = short_hint


def _daily_intake_labels(items: list[dict[str, Any]]) -> None:
    """Sort chronologically and compute concise labels/hints for Today intakes. Keep original name and full rules."""
    items.sort(key=_daily_intake_sort_key)
    single_names = (
        (r"псил+иум|psyllium|шелух[ауы]\s+(?:семян\s+)?подорожника", "Псиллиум"),
        (r"(?<!\w)[dд]\s*[-–]?\s*3(?!\d)|холекальциферол|cholecalciferol", "Витамин D3"),
        (r"омега[\s–-]*3(?!\d)|omega[\s–-]*3(?!\d)", "Омега-3"),
        (r"магни[йя]|magnesium", "Магний"),
        (r"цинк|zinc", "Цинк"),
        (r"(?<!\w)[bв]\s*12(?!\d)|кобаламин|cobalamin", "Витамин B12"),
        (r"креатин|creatine", "Креатин"),
        (r"желез[оа]|iron|феррум", "Железо"),
    )
    labels = []
    for item in items:
        raw = str(item.get("name") or "").strip()
        if item.get("kind") != "supplement" or re.search(r"мультивит|multi[- ]?vit", raw, re.I):
            labels.append(raw)
        elif re.search(r"магни[йя]|magnesium", raw, re.I) and re.search(r"[bв]\s*6|p[- ]?5[- ]?p|пиридокс", raw, re.I):
            labels.append("Магний + B6")
        elif re.search(r"(?<!\w)[dд]\s*[-–]?\s*3(?!\d)|холекальциферол|cholecalciferol", raw, re.I) and re.search(r"(?<!\w)[kк]\s*2(?!\d)|менахинон", raw, re.I):
            labels.append("Витамин D3 + K2")
        else:
            candidates = [label for pattern, label in single_names if re.search(pattern, raw, re.I)]
            if len(candidates) == 1 and not re.search(r"\+|[kк]\s*2|[bв]\s*6", raw, re.I):
                labels.append(candidates[0])
            else:
                labels.append(raw)
        _daily_intake_card_fields(item)
    for item, label in zip(items, labels):
        item["short_name"] = label if labels.count(label) == 1 else item["name"]


def get_today_payload(
    *,
    live_db_path: Path | str,
    target_date: str | None = None,
    state_path: Path | str | None = None,
    tz_offset_minutes: int = 180,
    locale: str | None = None,
) -> dict[str, Any]:
    """Assemble the complete Screen 1 («Сегодня») read-only JSON payload."""
    eff_locale = resolve_yamir_locale(query_lang=locale)
    ref_date = (
        validate_civil_date_str(target_date)
        if target_date and str(target_date).strip()
        else _today_local_date(tz_offset_minutes)
    )
    ref_iso = ref_date.isoformat()
    today_real = _today_local_date(tz_offset_minutes)
    local_hour = _now_local_hour(tz_offset_minutes)
    local_minutes = _now_local_minutes(tz_offset_minutes)

    state_store = YamirProbeStateStore(state_path) if state_path is not None else None
    probe = evaluate_yamir_signal(
        health_live_db_path=live_db_path,
        target_date=ref_iso,
        window_days=14,
        mode="on_demand",
        state_store=state_store,
        commit_prompt=False,
        tz_offset_minutes=tz_offset_minutes,
    )
    baselines = compute_personal_baselines(live_db_path, target_date=ref_iso)
    env_ctx = evaluate_environment_context(
        target_date=ref_iso,
        live_db_path=live_db_path,
        now_local_hour=local_hour,
        now_local_date=today_real,
        persist_polled=False,
    )

    conn = _open_ro_db(live_db_path)
    bp_latest: dict[str, Any] | None = None
    bp_today: dict[str, Any] | None = None
    muse_latest_row: dict[str, Any] | None = None
    muse_today_row: dict[str, Any] | None = None
    latest_sensor_session: dict[str, Any] | None = None
    session_families: set[str] = set()
    latest_assessment: dict[str, Any] | None = None
    env_latest_date: str | None = None
    env_today_sensors: int = 0
    comm_latest_row: dict[str, Any] | None = None
    comm_today_row: dict[str, Any] | None = None
    day_events: list[dict[str, Any]] = []
    day_metrics: dict[str, dict[str, dict[str, Any]]] = {}
    latest_metrics: dict[str, dict[str, Any] | None] = {}
    recent_obs: list[dict[str, Any]] = []
    obs_today_count: int = 0
    obs_today_rows: list[dict[str, Any]] = []
    cog_today_count: int = 0
    hr_today_minutes: int = 0
    counts_summary: dict[str, Any] = {
        "science_radar_items": 0,
        "muse_sessions": 0,
        "active_trials": 0,
        "daily_metrics": 0,
        "hr_minutes": 0,
        "blood_pressure": 0,
        "environment_snapshots": 0,
        "observations_7d": 0,
    }
    raw_circadian: dict[str, Any] = {}

    try:
        if conn is not None:
            raw_circadian = evaluate_circadian_profile(conn, ref_date=ref_date)

            for fam, mnames in (
                ("sleep", _SLEEP_METRICS),
                ("hrv", _HRV_METRICS),
                ("resting_hr", _RHR_METRICS),
                ("steps", _STEPS_METRICS),
                ("distance_km", ("distance_km",)),
            ):
                day_metrics[fam] = _query_day_metric_by_source(conn, mnames, ref_iso)
                latest_metrics[fam] = _query_latest_metric_row(conn, mnames, up_to_date=ref_iso)

            if _table_exists(conn, "health_blood_pressure"):
                r_bp = conn.execute(
                    """
                    SELECT date, measured_at, systolic_mmhg, diastolic_mmhg, pulse_bpm, source_id, device_name, available_at
                    FROM health_blood_pressure
                    WHERE date <= ?
                    ORDER BY measured_at DESC
                    LIMIT 1
                    """,
                    (ref_iso,),
                ).fetchone()
                if r_bp is not None:
                    bp_latest = {
                        "date": str(r_bp["date"])[:10],
                        "measured_at": str(r_bp["measured_at"]),
                        "systolic_mmhg": round(float(r_bp["systolic_mmhg"]), 1),
                        "diastolic_mmhg": round(float(r_bp["diastolic_mmhg"]), 1),
                        "pulse_bpm": round(float(r_bp["pulse_bpm"]), 1) if r_bp["pulse_bpm"] is not None else None,
                        "source_id": str(r_bp["source_id"]),
                        "device_name": str(r_bp["device_name"]),
                    }
                    if bp_latest["date"] == ref_iso:
                        bp_today = bp_latest
                counts_summary["blood_pressure"] = int(
                    conn.execute("SELECT COUNT(*) FROM health_blood_pressure").fetchone()[0]
                )

            if _table_exists(conn, "muse_sessions"):
                r_muse = conn.execute(
                    """
                    SELECT session_id, date, device, label, duration_seconds, eeg_coverage_pct, optics_samples
                    FROM muse_sessions
                    WHERE date <= ?
                    ORDER BY started_at DESC
                    LIMIT 1
                    """,
                    (ref_iso,),
                ).fetchone()
                if r_muse is not None:
                    muse_latest_row = {
                        "session_id": str(r_muse["session_id"]),
                        "date": str(r_muse["date"])[:10],
                        "device": str(r_muse["device"]),
                        "label": str(r_muse["label"]),
                        "duration_min": round(float(r_muse["duration_seconds"]) / 60.0, 1),
                        "eeg_coverage_pct": round(float(r_muse["eeg_coverage_pct"]), 1) if r_muse["eeg_coverage_pct"] is not None else None,
                        "has_optics": int(r_muse["optics_samples"] or 0) > 0,
                    }
                    if muse_latest_row["date"] == ref_iso:
                        muse_today_row = muse_latest_row
                counts_summary["muse_sessions"] = int(
                    conn.execute("SELECT COUNT(*) FROM muse_sessions").fetchone()[0]
                )

            if _table_exists(conn, "sensor_sessions"):
                # A session from a different device later in the day must not hide this one.
                session_families = {str(r[0]).lower() for r in conn.execute(
                    "SELECT DISTINCT device_family FROM sensor_sessions WHERE date = ?", (ref_iso,)
                )}
                r_ss = conn.execute(
                    """
                    SELECT session_id, date, device_family, device_name, duration_seconds, clean_pct, summary_json
                    FROM sensor_sessions
                    WHERE date <= ?
                    ORDER BY started_at DESC
                    LIMIT 1
                    """,
                    (ref_iso,),
                ).fetchone()
                if r_ss is not None:
                    try:
                        ss_sum = json.loads(r_ss["summary_json"] or "{}")
                    except ValueError:
                        ss_sum = {}
                    if not isinstance(ss_sum, dict):
                        ss_sum = {}
                    latest_sensor_session = {
                        "session_id": str(r_ss["session_id"]),
                        "date": str(r_ss["date"])[:10],
                        "device_family": str(r_ss["device_family"]),
                        "device_name": str(r_ss["device_name"]),
                        "duration_min": round(float(r_ss["duration_seconds"] or 0.0) / 60.0, 1),
                        "clean_pct": round(float(r_ss["clean_pct"]), 1) if r_ss["clean_pct"] is not None else None,
                        "focus_pct": _safe_float(ss_sum.get("focus_pct")),
                        "engagement_mean": _safe_float(ss_sum.get("engagement_mean")),
                        "aperiodic_chi_mean": _safe_float(ss_sum.get("aperiodic_chi_mean")),
                        "rmssd_ms": _safe_float(ss_sum.get("rmssd_ms")),
                    }
                    if latest_sensor_session["device_family"] == "muse_athena" and muse_latest_row is None:
                        muse_latest_row = {
                            "session_id": latest_sensor_session["session_id"],
                            "date": latest_sensor_session["date"],
                            "device": latest_sensor_session["device_name"],
                            "label": "session",
                            "duration_min": latest_sensor_session["duration_min"],
                            "eeg_coverage_pct": None,
                            "has_optics": True,
                        }
                        if muse_latest_row["date"] == ref_iso:
                            muse_today_row = muse_latest_row
            elif muse_latest_row is not None:
                latest_sensor_session = {
                    "session_id": muse_latest_row["session_id"],
                    "date": muse_latest_row["date"],
                    "device_family": "muse_athena",
                    "device_name": muse_latest_row["device"],
                    "duration_min": muse_latest_row["duration_min"],
                    "clean_pct": None,
                    "focus_pct": None,
                    "engagement_mean": None,
                    "aperiodic_chi_mean": None,
                    "rmssd_ms": None,
                }

            if _table_exists(conn, "cognitive_assessments"):
                cog_today_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM cognitive_assessments WHERE date = ?",
                        (ref_iso,),
                    ).fetchone()[0]
                )
                r_ca = conn.execute(
                    """
                    SELECT assessment_id, date, kind, primary_score, primary_unit
                    FROM cognitive_assessments
                    WHERE date <= ?
                    ORDER BY measured_at DESC
                    LIMIT 1
                    """,
                    (ref_iso,),
                ).fetchone()
                if r_ca is not None:
                    latest_assessment = {
                        "assessment_id": str(r_ca["assessment_id"]),
                        "date": str(r_ca["date"])[:10],
                        "kind": str(r_ca["kind"]),
                        "primary_score": round(float(r_ca["primary_score"]), 2),
                        "primary_unit": str(r_ca["primary_unit"]),
                    }

            if _table_exists(conn, "environment_snapshots"):
                r_env = conn.execute(
                    "SELECT MAX(date) AS max_d, COUNT(*) AS cnt FROM environment_snapshots WHERE date <= ?",
                    (ref_iso,),
                ).fetchone()
                if r_env is not None:
                    env_latest_date = str(r_env["max_d"])[:10] if r_env["max_d"] else None
                    counts_summary["environment_snapshots"] = int(r_env["cnt"] or 0)
                r_env_day = conn.execute(
                    "SELECT COUNT(DISTINCT entity_id) AS sc FROM environment_snapshots WHERE date = ?",
                    (ref_iso,),
                ).fetchone()
                if r_env_day is not None:
                    env_today_sensors = int(r_env_day["sc"] or 0)

            if _table_exists(conn, "comm_metabolism_daily"):
                r_comm = conn.execute(
                    """
                    SELECT date, outgoing_total, deep_work_max_gap_min
                    FROM comm_metabolism_daily
                    WHERE date <= ?
                    ORDER BY date DESC
                    LIMIT 1
                    """,
                    (ref_iso,),
                ).fetchone()
                if r_comm is not None:
                    comm_latest_row = {
                        "date": str(r_comm["date"])[:10],
                        "outgoing_total": int(r_comm["outgoing_total"] or 0),
                        "deep_work_max_gap_min": int(r_comm["deep_work_max_gap_min"] or 0),
                    }
                    if comm_latest_row["date"] == ref_iso:
                        comm_today_row = comm_latest_row

            if _table_exists(conn, "yamir_hub_observations"):
                week_ago = (ref_date - timedelta(days=6)).isoformat()
                counts_summary["observations_7d"] = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM yamir_hub_observations WHERE date >= ? AND date <= ?",
                        (week_ago, ref_iso),
                    ).fetchone()[0]
                )
                obs_cols = {
                    str(c[1]) for c in conn.execute("PRAGMA table_info(yamir_hub_observations)").fetchall()
                }
                loc_sel = "location_context" if "location_context" in obs_cols else "NULL AS location_context"
                ep_sel = "episode_id" if "episode_id" in obs_cols else "NULL AS episode_id"
                today_obs_db = conn.execute(
                    f"""
                    SELECT tag, energy_score, {loc_sel}
                    FROM yamir_hub_observations
                    WHERE date = ?
                    ORDER BY created_at ASC
                    """,
                    (ref_iso,),
                ).fetchall()
                obs_today_rows = [
                    {
                        "tag": str(r["tag"]),
                        "energy_score": int(r["energy_score"]) if r["energy_score"] is not None else None,
                        "location_context": str(r["location_context"]) if r["location_context"] else None,
                    }
                    for r in today_obs_db
                ]
                obs_today_count = len(obs_today_rows)
                obs_rows = conn.execute(
                    f"""
                    SELECT obs_id, date, tag, energy_score, note, {ep_sel}, {loc_sel}, created_at
                    FROM yamir_hub_observations
                    WHERE date <= ?
                    ORDER BY created_at DESC
                    LIMIT 5
                    """,
                    (ref_iso,),
                ).fetchall()
                recent_obs = [
                    {
                        "obs_id": str(r["obs_id"]),
                        "date": str(r["date"]),
                        "tag": str(r["tag"]),
                        "energy_score": int(r["energy_score"]) if r["energy_score"] is not None else None,
                        "note": str(r["note"]) if r["note"] else None,
                        "episode_id": str(r["episode_id"]) if r["episode_id"] else None,
                        "location_context": str(r["location_context"]) if r["location_context"] else None,
                        "created_at": str(r["created_at"]),
                    }
                    for r in obs_rows
                ]

            day_events = list_day_events(conn, start_date=ref_iso, end_date=ref_iso)

            if _table_exists(conn, "science_radar_items"):
                counts_summary["science_radar_items"] = int(
                    conn.execute("SELECT COUNT(*) FROM science_radar_items").fetchone()[0]
                )
            if _table_exists(conn, "research_trials"):
                counts_summary["active_trials"] = int(
                    conn.execute("SELECT COUNT(*) FROM research_trials WHERE status = 'active'").fetchone()[0]
                )
            if _table_exists(conn, "health_daily_metrics"):
                counts_summary["daily_metrics"] = int(
                    conn.execute("SELECT COUNT(*) FROM health_daily_metrics").fetchone()[0]
                )
            if _table_exists(conn, "health_hr_minutes"):
                counts_summary["hr_minutes"] = int(
                    conn.execute("SELECT COUNT(*) FROM health_hr_minutes").fetchone()[0]
                )
                hr_today_minutes = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM health_hr_minutes WHERE date = ? AND bpm >= 25 AND bpm <= 240",
                        (ref_iso,),
                    ).fetchone()[0]
                )
    finally:
        if conn is not None:
            conn.close()

    user_prefs = get_yamir_user_prefs_ro(live_db_path)
    activity_pulse = get_activity_pulse_summary_ro(live_db_path, hours=72, limit=12)
    goals_cfg = user_prefs.get("goals") if isinstance(user_prefs.get("goals"), Mapping) else {}
    target_weight_kg = _safe_float(goals_cfg.get("target_weight_kg"))
    body_scale = read_body_scale_snapshot_ro(
        live_db_path,
        target_date=ref_iso,
        target_weight_kg=target_weight_kg,
        tz_offset_minutes=tz_offset_minutes,
    )

    # Solar-aware astronomical circadian profile (exact sunrise/sunset for user latitude!)
    circadian = build_solar_aware_circadian(
        ref_date,
        typical_wake_hour=7.5,
        recent_sleep_days=int(raw_circadian.get("recent_14d_sleep_days") or 0),
        recent_sleep_median_hours=_safe_float(raw_circadian.get("recent_14d_sleep_median_hours")),
        sleep_source_id=str(raw_circadian["sleep_source_id"]) if raw_circadian.get("sleep_source_id") else None,
        lat=_safe_float(user_prefs.get("lat")),
        lon=_safe_float(user_prefs.get("lon")),
        city_ru=str(user_prefs.get("city_ru") or "") or None,
        tz_offset_minutes=tz_offset_minutes,
    )

    solar_today = circadian.get("solar") or {}
    if (solar_today.get("daylight_minutes") is not None and solar_today.get("sunrise_local")
            and solar_today.get("sunset_local") and ref_date > date.min):
        previous_solar = compute_solar_day(
            ref_date - timedelta(days=1), lat=solar_today.get("lat"), lon=solar_today.get("lon"),
            tz_offset_minutes=tz_offset_minutes,
        )
        if previous_solar.get("sunrise_local") and previous_solar.get("sunset_local"):
            solar_today["change_minutes"] = round(solar_today["daylight_minutes"] - previous_solar["daylight_minutes"])

    def _corridor_hint_ru(fam_key: str, unit: str, divide_by: float = 1.0, decimals: int = 0) -> str | None:
        fam_bl = baselines["families"].get(fam_key) or {}
        csrc = fam_bl if fam_bl.get("status") == "eligible" else fam_bl.get("historical_anchor")
        if not isinstance(csrc, Mapping):
            return None
        p10 = _safe_float(csrc.get("p10"))
        p90 = _safe_float(csrc.get("p90"))
        if p10 is None or p90 is None:
            return None
        lo = p10 / divide_by
        hi = p90 / divide_by
        if decimals == 0:
            lo_s = f"{int(round(lo)):,}".replace(",", " ")
            hi_s = f"{int(round(hi)):,}".replace(",", " ")
        else:
            lo_s = f"{lo:.{decimals}f}"
            hi_s = f"{hi:.{decimals}f}"
        return f"обычно {lo_s}–{hi_s} {unit}"

    def _pick_day_primary(fam_key: str) -> dict[str, Any] | None:
        by_src = day_metrics.get(fam_key) or {}
        if not by_src:
            return None
        best_src = min(by_src.keys(), key=_pick_source_rank)
        return by_src[best_src]

    # Build 8-pill STRICT selected-day Freshness Strip (NEVER displays archived dates as today's headline!)
    def _strict_day_pill(
        key: str,
        label_ru: str,
        *,
        day_value_display: str | None,
        day_source_id: str | None,
        latest_d: str | None,
        tier: str,
        typical_hint_ru: str | None = None,
    ) -> dict[str, Any]:
        observed_today = day_value_display is not None
        if observed_today:
            day_status = "observed_today"
            st = "fresh"
            age_days = 0
            age_ru = "за день"
            last_seen_ru = "есть за день"
        elif latest_d:
            day_status = "none_today"
            st = "missing"
            _, age_days, _ = _format_age_ru(ref_date, latest_d)
            age_ru = "нет за день"
            last_seen_ru = f"посл. {_short_ru_date(latest_d)}"
        else:
            day_status = "never"
            st = "missing"
            age_days = None
            age_ru = "нет данных"
            last_seen_ru = "ещё не поступало"

        return {
            "key": key,
            "label_ru": label_ru,
            "status": st,
            "day_status": day_status,
            "latest_date": ref_iso if observed_today else latest_d,
            "age_days": age_days,
            "age_label_ru": age_ru,
            "value_display": day_value_display,
            "typical_hint_ru": typical_hint_ru,
            "last_seen_date": latest_d,
            "last_seen_ru": last_seen_ru,
            "source_id": day_source_id if observed_today else None,
            "source_label_ru": _SOURCE_LABELS_RU.get(day_source_id or "", day_source_id or "—") if observed_today else "—",
            "tier": tier,
        }

    sl_day = _pick_day_primary("sleep")
    hv_day = _pick_day_primary("hrv")
    rh_day = _pick_day_primary("resting_hr")
    st_day = _pick_day_primary("steps")

    sl_lat = latest_metrics.get("sleep")
    hv_lat = latest_metrics.get("hrv")
    rh_lat = latest_metrics.get("resting_hr")
    st_lat = latest_metrics.get("steps")

    env_day_cnt = env_today_sensors if env_today_sensors > 0 else (env_ctx["readings_count"] if env_latest_date == ref_iso else 0)

    freshness_pills: list[dict[str, Any]] = [
        _strict_day_pill(
            "sleep",
            "Сон",
            day_value_display=f"{sl_day['value'] / 60.0:.1f} ч" if sl_day else None,
            day_source_id=sl_day["source_id"] if sl_day else None,
            latest_d=sl_lat["date"] if sl_lat else None,
            tier="A",
            typical_hint_ru=_corridor_hint_ru("sleep", "ч", divide_by=60.0, decimals=1),
        ),
        _strict_day_pill(
            "hrv",
            "HRV",
            day_value_display=f"{hv_day['value']:.0f} мс" if hv_day else None,
            day_source_id=hv_day["source_id"] if hv_day else None,
            latest_d=hv_lat["date"] if hv_lat else None,
            tier="A",
            typical_hint_ru=_corridor_hint_ru("hrv", "мс", divide_by=1.0, decimals=0),
        ),
        _strict_day_pill(
            "resting_hr",
            "RHR",
            day_value_display=f"{rh_day['value']:.0f} уд/м" if rh_day else None,
            day_source_id=rh_day["source_id"] if rh_day else None,
            latest_d=rh_lat["date"] if rh_lat else None,
            tier="A",
            typical_hint_ru=_corridor_hint_ru("resting_hr", "уд/м", divide_by=1.0, decimals=0),
        ),
        _strict_day_pill(
            "steps",
            "Шаги",
            day_value_display=f"{int(round(st_day['value'])):,}".replace(",", " ") if st_day else None,
            day_source_id=st_day["source_id"] if st_day else None,
            latest_d=st_lat["date"] if st_lat else None,
            tier="A",
            typical_hint_ru=_corridor_hint_ru("steps", "шагов", divide_by=1.0, decimals=0),
        ),
        _strict_day_pill(
            "blood_pressure",
            "АД",
            day_value_display=(
                f"{bp_today['systolic_mmhg']:.0f}/{bp_today['diastolic_mmhg']:.0f}" if bp_today else None
            ),
            day_source_id=bp_today["source_id"] if bp_today else None,
            latest_d=bp_latest["date"] if bp_latest else None,
            tier="B",
        ),
        _strict_day_pill(
            "muse",
            "Muse",
            day_value_display=f"{muse_today_row['duration_min']:.0f} мин" if muse_today_row else None,
            day_source_id="muse_athena" if muse_today_row else None,
            latest_d=muse_latest_row["date"] if muse_latest_row else None,
            tier="B",
        ),
        _strict_day_pill(
            "ha_env",
            "Среда HA",
            day_value_display=f"{env_day_cnt} датч." if env_day_cnt > 0 else None,
            day_source_id="ha_env" if env_day_cnt > 0 else None,
            latest_d=env_latest_date,
            tier="A",
        ),
        _strict_day_pill(
            "comm_z8",
            "Внимание Z8",
            day_value_display=f"{comm_today_row['outgoing_total']} исх." if comm_today_row else None,
            day_source_id="tg_z8" if comm_today_row else None,
            latest_d=comm_latest_row["date"] if comm_latest_row else None,
            tier="A",
        ),
    ]

    # Build Today's Metric Cards with A-033 corridors (or honest historical_anchor)
    def _metric_card(
        key: str,
        label_ru: str,
        unit: str,
        *,
        divide_by: float = 1.0,
        decimals: int = 0,
    ) -> dict[str, Any]:
        by_src = day_metrics.get(key) or {}
        fam_bl = baselines["families"].get(key) or {}
        corridor_src = fam_bl if fam_bl.get("status") == "eligible" else fam_bl.get("historical_anchor")
        corridor_mode = (
            "current_30d"
            if fam_bl.get("status") == "eligible"
            else ("historical_anchor" if fam_bl.get("historical_anchor") else "abstention")
        )

        # Pick primary value for target_date without blending sources
        chosen: dict[str, Any] | None = None
        if by_src:
            best_src = min(by_src.keys(), key=_pick_source_rank)
            chosen = by_src[best_src]

        val_raw = chosen["value"] if chosen else None
        val_disp = round(val_raw / divide_by, decimals) if val_raw is not None else None
        corridor_source_id = (
            str(corridor_src.get("source_id"))
            if isinstance(corridor_src, Mapping) and corridor_src.get("source_id")
            else None
        )
        if (
            val_raw is not None
            and chosen is not None
            and corridor_source_id is not None
            and chosen["source_id"] != corridor_source_id
        ):
            position = "source_mismatch"
        else:
            position = _describe_baseline_position(val_raw, corridor_src)

        p10 = _safe_float(corridor_src.get("p10")) if isinstance(corridor_src, Mapping) else None
        p50_raw = (
            corridor_src.get("p50")
            if isinstance(corridor_src, Mapping) and corridor_src.get("p50") is not None
            else (corridor_src.get("median") if isinstance(corridor_src, Mapping) else None)
        )
        p50 = _safe_float(p50_raw)
        p90 = _safe_float(corridor_src.get("p90")) if isinstance(corridor_src, Mapping) else None

        secondary_sources = [
            {
                "source_id": s,
                "source_label_ru": _SOURCE_LABELS_RU.get(s, s),
                "value": round(item["value"] / divide_by, decimals),
                "unit": unit,
            }
            for s, item in sorted(by_src.items())
            if chosen is None or s != chosen["source_id"]
        ]

        return {
            "key": key,
            "label_ru": label_ru,
            "unit": unit,
            "value": val_disp,
            "status": "observed" if val_disp is not None else "missing",
            "source_id": chosen["source_id"] if chosen else None,
            "source_label_ru": _SOURCE_LABELS_RU.get(chosen["source_id"], chosen["source_id"]) if chosen else None,
            "available_at": chosen["available_at"] if chosen else None,
            "secondary_sources": secondary_sources,
            "corridor_mode": corridor_mode,
            "corridor": {
                "p10": round(p10 / divide_by, decimals) if p10 is not None else None,
                "p50": round(p50 / divide_by, decimals) if p50 is not None else None,
                "p90": round(p90 / divide_by, decimals) if p90 is not None else None,
                "window_start": corridor_src.get("window_start") if isinstance(corridor_src, Mapping) else None,
                "window_end": corridor_src.get("window_end") if isinstance(corridor_src, Mapping) else None,
                "source_id": corridor_src.get("source_id") if isinstance(corridor_src, Mapping) else None,
                "eligible_days": fam_bl.get("eligible_days", 0),
                "required_days": fam_bl.get("required_days", 24),
            },
            "position": position,
            "evidence_level": "C3" if corridor_mode == "current_30d" else ("C2" if corridor_mode == "historical_anchor" else "C1"),
        }

    sleep_analysis: dict[str, Any] = {"available": False, "date": ref_iso, "quality_status": "missing", "short_summary_ru": None, "caveats_ru": []}
    ro_sleep = _open_ro_db(live_db_path)
    if ro_sleep is not None:
        try:
            sleep_analysis = analyze_night_sleep_ro(ro_sleep, ref_iso, tz_offset_minutes=tz_offset_minutes)
        except Exception:
            pass
        finally:
            ro_sleep.close()

    sleep_card = _metric_card("sleep", "Сон", "ч", divide_by=60.0, decimals=1)
    if sleep_analysis.get("available"):
        sleep_card["sleep_analysis"] = sleep_analysis

    metric_cards = [
        sleep_card,
        _metric_card("hrv", "HRV (ночь)", "мс", divide_by=1.0, decimals=0),
        _metric_card("resting_hr", "Пульс покоя", "уд/мин", divide_by=1.0, decimals=0),
        _metric_card("steps", "Шаги", "шагов", divide_by=1.0, decimals=0),
    ]

    active_trials = get_active_trials_for_today(live_db_path, ref_iso=ref_iso, tz_offset_minutes=tz_offset_minutes)

    observed_pills_today = [p for p in freshness_pills if p["day_status"] == "observed_today"]

    solar_info = circadian.get("solar") or {}
    focus_parts: list[str] = []
    if st_day:
        focus_parts.append(f"{int(round(st_day['value'])):,} шагов".replace(",", " "))
    if env_day_cnt > 0:
        focus_parts.append(f"среда дома ({env_day_cnt} датч.)")
    if day_events:
        focus_parts.append(f"событий в плане: {len(day_events)}")
    if active_trials:
        focus_parts.append(f"активных экспериментов: {len(active_trials)}")
    focus_headline_ru = (
        " · ".join(focus_parts)
        if focus_parts
        else "Чистый лист дня — добавь событие, короткую заметку или выбери гипотезу в «Лаборатории»."
    )

    snooze_until = None
    if state_store is not None:
        st_loaded = state_store.load()
        snooze_until = st_loaded.get("snooze_until")

    intakes_today: list[dict[str, Any]] = []
    recon_summary: dict[str, Any] = {
        "pending_user_facts": 0,
        "pending_system_proposals": 0,
        "pending_total": 0,
        "confirmed_count": 0,
        "edited_count": 0,
        "rejected_count": 0,
    }
    ro_int_conn = _open_ro_db(live_db_path)
    try:
        if ro_int_conn is not None:
            active_ivs = list_body_interventions(ro_int_conn, include_unapproved=False, status="active")
            today_logs = list_body_intervention_logs(ro_int_conn, target_date=ref_iso)
            logs_by_item: dict[str, list[dict[str, Any]]] = {}
            for lg in today_logs:
                logs_by_item.setdefault(str(lg["item_id"]), []).append(lg)
            for iv in active_ivs:
                s_date = str(iv.get("started_date") or "")
                e_date = iv.get("ended_date")
                if s_date and s_date > ref_iso:
                    continue
                if e_date and str(e_date) < ref_iso:
                    continue
                iid = str(iv["item_id"])
                sched = str(iv.get("schedule") or "other")
                item_logs = logs_by_item.get(iid, [])
                matching_log = next((lg for lg in reversed(item_logs) if lg["slot"] == sched), None)
                if matching_log is None and item_logs:
                    matching_log = item_logs[-1]
                days_rem, reorder_needed = _compute_stock_summary(
                    iv.get("remaining_units"),
                    iv.get("units_per_dose"),
                    iv.get("reorder_threshold_days"),
                )
                rem_u = iv.get("remaining_units")
                if rem_u is not None and float(rem_u) <= 0.0:
                    inv_st = "missing"
                elif reorder_needed:
                    inv_st = "low"
                elif rem_u is not None:
                    inv_st = "in_stock"
                else:
                    inv_st = str(iv.get("inventory_status") or "unknown")
                intakes_today.append(
                    {
                        "item_id": iid,
                        "name": iv["name"],
                        "title": iv["name"],
                        "kind": iv["kind"],
                        "schedule": sched,
                        "slot": sched,
                        "status": str(matching_log["status"]) if matching_log else "pending",
                        "intervention_status": iv["status"],
                        "inventory_status": inv_st,
                        "prescriber": iv["prescriber"],
                        "origin": iv.get("origin") or "user_fact",
                        "approval_status": iv.get("approval_status") or "confirmed",
                        "dose_text": iv.get("dose_text"),
                        "timing_rule": iv.get("timing_rule"),
                        "spacing_notes": iv.get("spacing_notes"),
                        "remaining_units": iv.get("remaining_units"),
                        "units_per_dose": iv.get("units_per_dose"),
                        "reorder_threshold_days": iv.get("reorder_threshold_days"),
                        "days_remaining": days_rem,
                        "reorder_needed": reorder_needed,
                        "linked_inventory_id": iv.get("linked_inventory_id"),
                        "log_status": str(matching_log["status"]) if matching_log else "pending",
                        "logged_at": matching_log["logged_at"] if matching_log else None,
                        "log_note": matching_log["note"] if matching_log else None,
                        "today_logs": item_logs,
                    }
                )
            all_recon = list_reconciliation_items(ro_int_conn, ref_date=ref_iso)
            recon_summary = {
                "pending_user_facts": sum(
                    1 for it in all_recon if it["origin"] == "user_fact" and it["approval_status"] == "pending_review"
                ),
                "pending_system_proposals": sum(
                    1
                    for it in all_recon
                    if it["origin"] == "system_proposal" and it["approval_status"] == "pending_review"
                ),
                "pending_total": sum(1 for it in all_recon if it["approval_status"] == "pending_review"),
                "confirmed_count": sum(1 for it in all_recon if it["approval_status"] == "confirmed"),
                "edited_count": sum(1 for it in all_recon if it["approval_status"] == "edited"),
                "rejected_count": sum(1 for it in all_recon if it["approval_status"] == "rejected"),
            }
    finally:
        if ro_int_conn is not None:
            ro_int_conn.close()

    # Honest Selected-Day Spectrum (Variant 2: 0 at empty morning -> proportional territorial expansion)
    outdoor_info = env_ctx.get("outdoor") if isinstance(env_ctx.get("outdoor"), Mapping) else {}
    outdoor_today = bool(
        outdoor_info.get("available")
        and (
            str(outdoor_info.get("date") or "")[:10] == ref_iso
            or str(outdoor_info.get("observed_at") or "")[:10] == ref_iso
        )
    )
    _daily_intake_labels(intakes_today)
    intakes_taken_today = sum(1 for it in intakes_today if it.get("log_status") == "taken")
    body_scale_today = bool(body_scale.get("available") and str(body_scale.get("date") or "")[:10] == ref_iso)

    day_plan = get_day_plan_ro(live_db_path, ref_date=ref_date, tz_offset_minutes=tz_offset_minutes)
    if isinstance(day_plan, dict):
        loc_tz = timezone(timedelta(minutes=tz_offset_minutes))
        loc_now = datetime.now(timezone.utc).astimezone(loc_tz)
        day_plan["calendar_window"] = inspect_calendar_window_ro(
            live_db_path,
            str(day_plan.get("today_date") or ref_iso),
            loc_now,
        )
    yesterday_evening = (
        get_yesterday_evening_catchup_ro(live_db_path, ref_date=ref_date)
        if ref_iso == today_real.isoformat()
        else {"available": False, "yesterday_date": (ref_date - timedelta(days=1)).isoformat(), "items": []}
    )
    completed_trials_today = sum(
        1
        for tr in active_trials
        if isinstance(tr.get("today_case"), Mapping) and tr["today_case"].get("execution_status") == "performed"
    )
    completed_plan_steps_today = int((day_plan.get("today") or {}).get("completed_count") or 0)

    # Read today's skin_temperature_delta_c (if available) & determine honest home presence for Sphere env gating
    skin_temp_delta_today: float | None = None
    ro_extra = _open_ro_db(live_db_path)
    try:
        if ro_extra is not None and _table_exists(ro_extra, "health_daily_metrics"):
            st_row = ro_extra.execute(
                """
                SELECT value FROM health_daily_metrics
                WHERE date = ? AND metric_name = 'skin_temperature_delta_c' AND value IS NOT NULL
                ORDER BY available_at DESC LIMIT 1
                """,
                (ref_iso,),
            ).fetchone()
            if st_row is not None:
                skin_temp_delta_today = _safe_float(st_row["value"])
    except sqlite3.Error:
        skin_temp_delta_today = None
    finally:
        if ro_extra is not None:
            ro_extra.close()

    # Determine home_presence_confirmed: latest explicit location_context > today's HA presence > daytime guard
    home_presence_confirmed: bool | None = None
    for row_obs in reversed(obs_today_rows):
        loc_c = str(row_obs.get("location_context") or "").strip().lower()
        if loc_c in ("work", "outside"):
            home_presence_confirmed = False
            break
        if loc_c == "home":
            home_presence_confirmed = True
            break
    if home_presence_confirmed is None:
        try:
            hp_info = load_home_presence_timeline_ro(
                live_db_path,
                target_date=ref_date,
                tz_offset_minutes=tz_offset_minutes,
            )
            if hp_info.get("has_data") and hp_info.get("latest_state") in ("home", "away"):
                home_presence_confirmed = hp_info["latest_state"] == "home"
        except Exception:
            pass
    if home_presence_confirmed is None and ref_iso == today_real.isoformat() and (9 <= local_hour < 18):
        home_presence_confirmed = False

    sphere_payload = compute_day_sphere_spectrum(
        ref_iso=ref_iso,
        today_iso=today_real.isoformat(),
        now_local_minutes=local_minutes,
        metric_cards=metric_cards,
        body_scale_today=body_scale_today,
        bp_today=bp_today,
        muse_today_row=muse_today_row,
        cog_today_count=cog_today_count,
        hr_today_minutes=hr_today_minutes,
        obs_today_rows=obs_today_rows,
        intakes_taken_today=intakes_taken_today,
        day_events=day_events,
        comm_today_row=comm_today_row,
        env_day_cnt=env_day_cnt,
        env_observations=list(env_ctx.get("observations") or []),
        outdoor_today=outdoor_today,
        probe=probe,
        active_trials=active_trials,
        observed_pills_today=observed_pills_today,
        latest_data_date=probe.get("latest_data_date"),
        completed_trials_today=completed_trials_today,
        completed_plan_steps_today=completed_plan_steps_today,
        skin_temp_delta_c=skin_temp_delta_today,
        home_presence_confirmed=home_presence_confirmed,
    )

    # Build compact 14-day single-source series for Today focus widget sparklines (missing != 0, no interpolation)
    dates_14d = [(ref_date - timedelta(days=13 - i)).isoformat() for i in range(14)]
    sleep_dates = [(ref_date - timedelta(days=34 - i)).isoformat() for i in range(35)]
    sleep_35d = {"dates": sleep_dates, "source_id": None, "values": [None] * 35}
    recent_14d_series: dict[str, dict[str, Any]] = {
        "dates": dates_14d,
        "weight": {
            "source_id": body_scale.get("source_id"),
            "values": [
                (pt.get("value") if isinstance(pt, Mapping) else None)
                for pt in (body_scale.get("weight_series_14d") or [])
            ]
            if body_scale.get("available") and body_scale.get("date") == ref_iso
            else [None] * 14,
        },
        "sleep": {"source_id": None, "values": [None] * 14},
        "steps": {"source_id": None, "values": [None] * 14},
        "resting_hr": {"source_id": None, "values": [None] * 14},
        "hrv": {"source_id": None, "values": [None] * 14},
        "home_temp": {"source_id": "ha_env", "values": [None] * 14},
    }
    ro_s14 = _open_ro_db(live_db_path)
    try:
        if ro_s14 is not None:
            if _table_exists(ro_s14, "health_daily_metrics"):
                fam_specs = (
                    ("sleep", _SLEEP_METRICS, 60.0, 2),
                    ("steps", _STEPS_METRICS, 1.0, 0),
                    ("resting_hr", _RHR_METRICS, 1.0, 0),
                    ("hrv", _HRV_METRICS, 1.0, 0),
                )
                for fkey, mnames, div_by, dec in fam_specs:
                    ph = ",".join("?" for _ in mnames)
                    s_rows = ro_s14.execute(
                        f"""
                        SELECT date, metric_name, value, source_id, available_at
                        FROM health_daily_metrics
                        WHERE metric_name IN ({ph}) AND date >= ? AND date <= ? AND {_OBSERVED_DAILY_SQL}
                        ORDER BY date DESC, available_at DESC
                        """,
                        [*mnames, sleep_dates[0] if fkey == "sleep" else dates_14d[0], dates_14d[-1]],
                    ).fetchall()
                    if not s_rows:
                        continue
                    # Pick primary source without blending devices
                    by_src_day: dict[str, dict[str, float]] = defaultdict(dict)
                    for sr in s_rows:
                        sid = str(sr["source_id"] or "")
                        sd = str(sr["date"])[:10]
                        if sd in by_src_day[sid]:
                            continue
                        sv = _safe_float(sr["value"])
                        if sv is None or sv < 0:
                            continue
                        if str(sr["metric_name"]) == "sleep_hours":
                            sv = sv * 60.0
                        by_src_day[sid][sd] = round(sv / div_by, dec)
                    if by_src_day:
                        current = [sid for sid, points in by_src_day.items() if any(d in points for d in dates_14d)]
                        chosen_sid = min(current or by_src_day.keys(), key=_pick_source_rank)
                        if fkey == "sleep":
                            sleep_35d.update(source_id=chosen_sid, source_label_ru=_SOURCE_LABELS_RU.get(chosen_sid, chosen_sid),
                                             values=[by_src_day[chosen_sid].get(d) for d in sleep_dates])
                        if not current:
                            continue
                        recent_14d_series[fkey] = {
                            "source_id": chosen_sid,
                            "source_label_ru": _SOURCE_LABELS_RU.get(chosen_sid, chosen_sid),
                            "values": [by_src_day[chosen_sid].get(d) for d in dates_14d],
                        }
            if _table_exists(ro_s14, "environment_snapshots"):
                env_cols = {
                    str(c[1]) for c in ro_s14.execute("PRAGMA table_info(environment_snapshots)").fetchall()
                }
                v_col = "value_num" if "value_num" in env_cols else ("value" if "value" in env_cols else None)
                k_col = "sensor_kind" if "sensor_kind" in env_cols else ("metric_name" if "metric_name" in env_cols else None)
                d_expr = "date" if "date" in env_cols else "substr(observed_at, 1, 10)"
                if v_col and k_col:
                    t_rows = ro_s14.execute(
                        f"""
                        SELECT {d_expr} AS d, AVG({v_col}) AS avg_t
                        FROM environment_snapshots
                        WHERE {k_col} = 'temperature' AND {d_expr} >= ? AND {d_expr} <= ?
                          AND {v_col} IS NOT NULL
                        GROUP BY {d_expr}
                        """,
                        (dates_14d[0], dates_14d[-1]),
                    ).fetchall()
                    t_map = {
                        str(r["d"])[:10]: round(float(r["avg_t"]), 1)
                        for r in t_rows
                        if _safe_float(r["avg_t"]) is not None
                    }
                    recent_14d_series["home_temp"] = {
                        "source_id": "ha_env",
                        "source_label_ru": "Дом · климат",
                        "values": [t_map.get(d) for d in dates_14d],
                    }
    finally:
        if ro_s14 is not None:
            ro_s14.close()

    # Build additive 9-channel receiver summary (keeps legacy 8-item `freshness_pills` intact!)
    def _ch9(
        key: str,
        short_ru: str,
        full_ru: str,
        icon: str,
        *,
        active_today: bool,
        status_ru: str,
        stamp_ru: str,
        how_ru: str,
        via_ru: str,
        ref_id: str,
        tier: str,
    ) -> dict[str, Any]:
        return {
            "key": key,
            "short_ru": short_ru,
            "full_ru": full_ru,
            "icon": icon,
            "active_today": active_today,
            "status_ru": status_ru,
            "stamp_ru": stamp_ru,
            "how_ru": how_ru,
            "via_ru": via_ru,
            "ref_id": ref_id,
            "tier": tier,
        }

    withings_today = bool(body_scale.get("available") and body_scale.get("date") == ref_iso)
    withings_hhmm = body_scale.get("measured_local_hhmm") or ""
    iphone_today = any(
        (m and m.get("source_id") == "apple_health_iphone")
        for m in (sl_day, st_day, rh_day, hv_day)
    )
    iphone_avail = next(
        (_iso_to_local_hhmm(m.get("available_at"), tz_offset_minutes) for m in (st_day, rh_day, sl_day) if m and m.get("source_id") == "apple_health_iphone"),
        None,
    )
    fitbit_today = any(
        (m and str(m.get("source_id") or "").startswith(("google_health", "fitbit")))
        for m in (sl_day, st_day, rh_day, hv_day)
    )
    polar_today = bool(session_families & {"polar_ble", "polar"})
    muse_today = muse_today_row is not None or bool(session_families & {"muse_athena", "muse"})
    cal_today = len(day_events) > 0

    channels_9: list[dict[str, Any]] = [
        _ch9(
            "withings",
            "Весы",
            "Withings Body Smart",
            "scale",
            active_today=withings_today,
            status_ru="Замер получен" if withings_today else "За день нет записи",
            stamp_ru=(withings_hhmm or "Есть замер") if withings_today else (
                "Последний замер · " + _short_ru_date(body_scale["date"]) + (" · " + withings_hhmm if withings_hhmm else "")
                if body_scale.get("date") else "Нет записей от весов"
            ),
            how_ru="Вес и состав тела после взвешивания",
            via_ru="Withings Body Smart · BLE → Home Assistant → ЯМИР",
            ref_id="withings_body_smart",
            tier="A",
        ),
        _ch9(
            "iphone",
            "iPhone",
            "iPhone · Apple Health",
            "phone",
            active_today=iphone_today,
            status_ru="Активен сегодня" if iphone_today else "За день нет записи",
            stamp_ru=(iphone_avail or "Есть данные") if iphone_today else _short_ru_date(ref_iso),
            how_ru="Сон, шаги и пульс с телефона",
            via_ru="YamirSync · Apple Health",
            ref_id="apple_health_iphone",
            tier="A",
        ),
        _ch9(
            "ha_env",
            "Дом",
            "Дом · климат",
            "house",
            active_today=env_day_cnt > 0,
            status_ru="Активен сегодня" if env_day_cnt > 0 else "За день нет записи",
            stamp_ru=f"{env_day_cnt} датч." if env_day_cnt > 0 else (_short_ru_date(env_latest_date) if env_latest_date else "Ждём"),
            how_ru="Температура, влажность, свет и воздух",
            via_ru="Home Assistant · датчики комнат",
            ref_id="ha_env",
            tier="A",
        ),
        _ch9(
            "muse",
            "Muse",
            "Muse S Athena",
            "brain",
            active_today=muse_today,
            status_ru="Есть сеанс" if muse_today else "Нет сеанса",
            stamp_ru=f"{muse_today_row['duration_min']:.0f} мин" if muse_today_row else ("Есть сеанс" if muse_today else (_short_ru_date(muse_latest_row["date"]) if muse_latest_row else "По запросу")),
            how_ru="ЭЭГ и оптика во время сеанса",
            via_ru="NeuroLab или нативный iPhone · Muse S Athena",
            ref_id="muse_athena",
            tier="B",
        ),
        _ch9(
            "polar",
            "Polar",
            "Polar BLE",
            "pulse",
            active_today=polar_today,
            status_ru="Активен сегодня" if polar_today else "Нет сеанса",
            stamp_ru="сегодня" if polar_today else _short_ru_date(ref_iso),
            how_ru="Пульс и RR-интервалы во время сеанса",
            via_ru="Polar BLE · интервалы RR",
            ref_id="polar_ble",
            tier="B",
        ),
        _ch9(
            "omron",
            "OMRON",
            "OMRON · давление",
            "heart",
            active_today=bp_today is not None,
            status_ru="Активен сегодня" if bp_today is not None else "За день нет записи",
            stamp_ru=(f"{bp_today['systolic_mmhg']:.0f}/{bp_today['diastolic_mmhg']:.0f}" if bp_today else (_short_ru_date(bp_latest["date"]) if bp_latest else "По запросу")),
            how_ru="Артериальное давление при замере",
            via_ru="OMRON connect · артериальное давление",
            ref_id="omron_connect",
            tier="B",
        ),
        _ch9(
            "fitbit",
            "Fitbit",
            "Fitbit · Google Health",
            "watch",
            active_today=fitbit_today,
            status_ru="Есть данные" if fitbit_today else "За день нет записи",
            stamp_ru=_short_ru_date(ref_iso),
            how_ru="История и пульс с браслета (отдельно от iPhone)",
            via_ru="Fitbit · Google Health / Takeout",
            ref_id="google_health_live",
            tier="A",
        ),
        _ch9(
            "tg_z8",
            "Внимание",
            "Внимание и коммуникации",
            "signals",
            active_today=comm_today_row is not None,
            status_ru="Активен сегодня" if comm_today_row is not None else "За день нет записи",
            stamp_ru=(f"{comm_today_row['outgoing_total']} исх." if comm_today_row else (_short_ru_date(comm_latest_row["date"]) if comm_latest_row else "Ждём")),
            how_ru="Исходящие сообщения Telegram в полученных данных",
            via_ru="Метаданные коммуникаций (без текстов)",
            ref_id="tg_z8",
            tier="A",
        ),
        _ch9(
            "calendars",
            "Календари",
            "Календари",
            "calendar",
            active_today=cal_today,
            status_ru="Есть события" if cal_today else "Нет событий",
            stamp_ru=f"{len(day_events)} соб." if cal_today else _short_ru_date(ref_iso),
            how_ru="Встречи и занятые интервалы дня",
            via_ru=" · ".join(["Apple Calendar", *list(get_yamir_host_profile().extra_calendar_sources.values())[:1]]) + " (только чтение)",
            ref_id="yamir_day_events",
            tier="A",
        ),
    ]

    try:
        core_bio = _import_yamir_core_biophysics()
        if core_bio is None:
            raise ImportError("yamir_core.biophysics unavailable")
        sim_s, sim_c, comp_caff = core_bio
        src_dates = list(sleep_35d.get("dates") or [])[-7:]
        src_vals = list(sleep_35d.get("values") or [])[-7:]
        if not any(v is not None for v in src_vals):
            r_sl = recent_14d_series.get("sleep") or {}
            src_dates = list(recent_14d_series.get("dates") or [])[-7:]
            src_vals = list(r_sl.get("values") or [])[-7:]
        sleep_eps = []
        for d_iso, raw_v in zip(src_dates, src_vals):
            if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool) and math.isfinite(float(raw_v)) and float(raw_v) > 0.0:
                sh = max(1.0, min(14.0, float(raw_v)))
                sleep_eps.append({"date": d_iso, "sleep_start_hour": round((7.0 - sh) % 24.0, 3), "sleep_end_hour": 7.0, "status": "observed"})
            else:
                sleep_eps.append({"date": d_iso, "sleep_start_hour": None, "sleep_end_hour": None, "status": "missing"})
        corridor_h = (6.0, 8.5)
        sl_card = next((c for c in metric_cards if c.get("key") == "sleep"), None)
        corr = (sl_card or {}).get("corridor") or {}
        p10, p90 = _safe_float(corr.get("p10")), _safe_float(corr.get("p90"))
        if p10 is not None and p90 is not None and p10 > 0.0 and p90 > 0.0:
            c_lo = max(3.0, min(12.0, p10 / 60.0 if p10 > 18.0 else p10))
            c_hi = max(c_lo, max(3.0, min(12.0, p90 / 60.0 if p90 > 18.0 else p90)))
            corridor_h = (c_lo, c_hi)
        sp = sim_s(sleep_eps, corridor_sleep_hours=corridor_h)
        circ_bio = None
        if isinstance(solar_today, Mapping) and solar_today:
            try:
                circ_bio = sim_c(solar_days=[solar_today] * 3)
            except Exception:
                circ_bio = None
        cutoff_local = comp_caff([], eval_hours=(9.0, 14.0, 23.0)).get("recommended_cutoff_local")
        biophysics_payload: dict[str, Any] = {
            "available": True,
            "sleep_pressure": sp,
            "circadian": circ_bio,
            "caffeine_cutoff_local": cutoff_local,
            "sleep_end_hour_assumed": 7.0,
            "evidence_level": "C2",
            "not_a_diagnosis": True,
        }
    except Exception:
        biophysics_payload = {"available": False, "not_a_diagnosis": True}
    try:
        synoptic_payload = load_synoptic_pressure_episodes_ro(live_db_path, days=14, end_date=ref_date)
    except Exception:
        synoptic_payload = {"available": False, "episode_count": 0, "episodes": [], "not_a_diagnosis": True}

    return localize_api_payload({
        "ok": True,
        "contract_id": HUB_CONTRACT_ID,
        "target_date": ref_iso,
        "today_local_date": today_real.isoformat(),
        "local_hour": local_hour,
        "now_local_minutes": local_minutes,
        "generated_at": utc_now_iso(),
        "not_a_diagnosis": True,
        "sphere": sphere_payload,
        "focus_summary": {
            "observed_channels_today": len(observed_pills_today),
            "events_count": len(day_events),
            "active_trials_count": len(active_trials),
            "observations_today": obs_today_count,
            "solar_daylight_ru": solar_info.get("daylight_label_ru"),
            "sunrise_local": solar_info.get("sunrise_local"),
            "sunset_local": solar_info.get("sunset_local"),
            "headline_ru": focus_headline_ru,
        },
        "day_events": day_events,
        "active_trials": active_trials,
        "freshness_pills": freshness_pills,
        "channels_9": channels_9,
        "recent_14d_series": recent_14d_series,
        "sleep_35d": sleep_35d,
        "probe": {
            "decision": probe["decision"],
            "silence_reason": probe["silence_reason"],
            "question": probe["question"],
            "red_flags": probe["red_flags"],
            "sustained_episodes": probe["sustained_episodes"],
            "motion_hr_episodes": probe.get("motion_hr_episodes") or [],
            "nocturnal_fragmentation": probe.get("nocturnal_fragmentation") or {"available": False, "fragmented": False},
            "evidence_level": probe["evidence_level"],
            "snooze_until": snooze_until,
            "recent_observations": recent_obs,
            "allowed_tags": list(ALLOWED_CONTEXT_TAGS),
            "quick_tags": list(user_prefs.get("quick_tags") or []),
        },
        "day_plan": day_plan,
        "yesterday_evening": yesterday_evening,
        "metrics_cards": metric_cards,
        "sleep_analysis": sleep_analysis,
        "body_scale": body_scale,
        "blood_pressure_today": bp_today,
        "blood_pressure_latest": bp_latest,
        "latest_sensor_session": latest_sensor_session,
        "latest_assessment": latest_assessment,
        "environment": {
            "ha_status": env_ctx["ha_status"],
            "readings_count": env_ctx["readings_count"],
            "humidifier_active": bool(env_ctx.get("humidifier_active")),
            "pm25_humidifier_artifact_likely": bool(env_ctx.get("pm25_humidifier_artifact_likely")),
            "rooms": env_ctx["rooms"],
            "co2_summary": env_ctx.get("co2_summary"),
            "outdoor": env_ctx.get("outdoor") or {"available": False},
            "observations": env_ctx["observations"],
            "suggested_scenes": env_ctx["suggested_scenes"],
        },
        "circadian": circadian,
        "biophysics": biophysics_payload,
        "synoptic_episodes": synoptic_payload,
        "intakes_today": intakes_today,
        "reconciliation_summary": recon_summary,
        "life_context": {"available": False},
        "user_prefs": {
            "unit_system": "metric",
            "lab_unit_system": "si",
            **user_prefs,
        },
        "activity_pulse": activity_pulse,
        "counts": counts_summary,
        "caveats": [
            "ЯМИР не заменяет врача и не ставит врачебный диагноз по симптомам, но сопоставляет факты с исследованиями и подсвечивает, куда смотреть и что стоит попробовать.",
            "На выбранный день показываются только замеры этого дня (— при отсутствии, никогда архив вместо сегодня).",
            HISTORICAL_ANCHOR_DISCLAIMER,
        ],
    }, eff_locale)


def get_timeline_payload(
    *,
    live_db_path: Path | str,
    from_date: str | None = None,
    to_date: str | None = None,
    days: int | None = None,
    focus_date: str | None = None,
    tz_offset_minutes: int = 180,
    locale: str | None = None,
) -> dict[str, Any]:
    """Assemble the 4-track Screen 2 («Линия») payload with ZERO interpolation across missing days."""
    eff_locale = resolve_yamir_locale(query_lang=locale)
    today_local = _today_local_date(tz_offset_minutes)
    end_d = validate_civil_date_str(to_date) if to_date and str(to_date).strip() else today_local
    if from_date and str(from_date).strip():
        start_d = validate_civil_date_str(from_date)
    else:
        span_days = 30 if days is None else max(1, min(MAX_TIMELINE_DAYS, int(days)))
        start_d = end_d - timedelta(days=span_days - 1)

    if start_d > end_d:
        raise ValidationError("from_date must be <= to_date")
    total_days = (end_d - start_d).days + 1
    if total_days > MAX_TIMELINE_DAYS:
        raise ValidationError(f"Timeline window exceeds maximum allowed span ({MAX_TIMELINE_DAYS} days)")

    dates = [(start_d + timedelta(days=i)).isoformat() for i in range(total_days)]
    date_index = {d: idx for idx, d in enumerate(dates)}

    # Pre-initialize explicit null arrays (missing != 0, never interpolated!)
    sleep_by_src: dict[str, list[dict[str, Any] | None]] = {}
    hrv_by_src: dict[str, list[dict[str, Any] | None]] = {}
    rhr_by_src: dict[str, list[dict[str, Any] | None]] = {}
    steps_by_src: dict[str, list[dict[str, Any] | None]] = {}
    skin_temp_delta_by_src: dict[str, list[dict[str, Any] | None]] = {}
    body_comp_by_metric: dict[str, dict[str, list[dict[str, Any] | None]]] = {}
    hr_daily: list[dict[str, Any] | None] = [None] * total_days
    nocturnal_fragmentation_daily: list[dict[str, Any] | None] = [None] * total_days
    sleep_analysis_daily: list[dict[str, Any] | None] = [None] * total_days
    focus_sleep_analysis: dict[str, Any] | None = None
    bp_points: list[dict[str, Any] | None] = [None] * total_days
    env_daily: list[dict[str, Any] | None] = [None] * total_days
    outdoor_daily: list[dict[str, Any] | None] = [None] * total_days
    muse_daily: list[dict[str, Any] | None] = [None] * total_days
    pvt_daily: list[dict[str, Any] | None] = [None] * total_days
    comm_daily: list[dict[str, Any] | None] = [None] * total_days
    obs_daily: list[list[dict[str, Any]]] = [[] for _ in range(total_days)]
    energy_daily: list[dict[str, Any] | None] = [None] * total_days
    day_events_daily: list[list[dict[str, Any]]] = [[] for _ in range(total_days)]
    day_events_flat: list[dict[str, Any]] = []

    _scale_metrics = ("weight_kg", *BODY_COMPOSITION_METRICS)
    _scale_units: dict[str, str] = {
        "weight_kg": "кг",
        "body_fat_pct": "%",
        "fat_mass_kg": "кг",
        "fat_free_mass_kg": "кг",
        "muscle_mass_kg": "кг",
        "bone_mass_kg": "кг",
        "water_mass_kg": "кг",
        "visceral_fat_index": "инд.",
        "bmr_kcal": "ккал",
        "metabolic_age_years": "лет",
        "standing_hr_bpm": "уд/мин",
    }

    archive_min: str | None = None
    archive_max: str | None = None
    sources_seen: set[str] = set()

    def _slot(bucket: dict[str, list[dict[str, Any] | None]], src: str) -> list[dict[str, Any] | None]:
        if src not in bucket:
            bucket[src] = [None] * total_days
        return bucket[src]

    conn = _open_ro_db(live_db_path)
    try:
        if conn is not None:
            if _table_exists(conn, "health_daily_metrics"):
                span_row = conn.execute(
                    f"SELECT MIN(date) AS mn, MAX(date) AS mx FROM health_daily_metrics WHERE {_OBSERVED_DAILY_SQL}"
                ).fetchone()
                if span_row is not None:
                    archive_min = str(span_row["mn"])[:10] if span_row["mn"] else None
                    archive_max = str(span_row["mx"])[:10] if span_row["mx"] else None

                all_wanted = _SLEEP_METRICS + _HRV_METRICS + _RHR_METRICS + _STEPS_METRICS + _scale_metrics
                placeholders = ",".join("?" for _ in all_wanted)
                rows = conn.execute(
                    f"""
                    SELECT date, metric_name, value, unit, source_id, device_name, available_at
                    FROM health_daily_metrics
                    WHERE date >= ? AND date <= ? AND metric_name IN ({placeholders}) AND {_OBSERVED_DAILY_SQL}
                    ORDER BY date ASC, available_at ASC
                    """,
                    [dates[0], dates[-1], *all_wanted],
                ).fetchall()
                for r in rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is None:
                        continue
                    val = _safe_float(r["value"])
                    if val is None or val < 0.0:
                        continue
                    m = str(r["metric_name"])
                    src = str(r["source_id"] or "unknown")
                    sources_seen.add(src)
                    dev = str(r["device_name"] or src)
                    avail = str(r["available_at"] or "")
                    if m in _SLEEP_METRICS:
                        hrs = round((val if m == "sleep_hours" else val / 60.0), 2)
                        arr = _slot(sleep_by_src, src)
                        if arr[idx] is None or hrs > arr[idx]["value"]:
                            arr[idx] = {
                                "date": d,
                                "value": hrs,
                                "unit": "ч",
                                "source_id": src,
                                "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                                "device_name": dev,
                                "available_at": avail,
                            }
                    elif m in _HRV_METRICS:
                        _slot(hrv_by_src, src)[idx] = {
                            "date": d,
                            "value": round(val, 1),
                            "unit": "мс",
                            "source_id": src,
                            "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                            "device_name": dev,
                            "available_at": avail,
                        }
                    elif m in _RHR_METRICS:
                        _slot(rhr_by_src, src)[idx] = {
                            "date": d,
                            "value": round(val, 1),
                            "unit": "уд/мин",
                            "source_id": src,
                            "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                            "device_name": dev,
                            "available_at": avail,
                        }
                    elif m in _STEPS_METRICS:
                        arr = _slot(steps_by_src, src)
                        if arr[idx] is None or val > arr[idx]["value"]:
                            arr[idx] = {
                                "date": d,
                                "value": round(val, 0),
                                "unit": "шагов",
                                "source_id": src,
                                "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                                "device_name": dev,
                                "available_at": avail,
                            }
                    elif m in _scale_metrics:
                        m_bucket = body_comp_by_metric.setdefault(m, {})
                        arr = _slot(m_bucket, src)
                        # Latest weigh-in of the day wins for that source (rows ordered ASC by available_at)
                        arr[idx] = {
                            "date": d,
                            "value": round(val, 2),
                            "unit": _scale_units.get(m, str(r["unit"] or "")),
                            "source_id": src,
                            "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                            "device_name": dev,
                            "available_at": avail,
                        }

                # Signed skin temperature delta (°C) — can be negative or zero, so queried without `value > 0`
                st_rows = conn.execute(
                    """
                    SELECT date, value, source_id, device_name, available_at
                    FROM health_daily_metrics
                    WHERE date >= ? AND date <= ? AND metric_name = 'skin_temperature_delta_c' AND value IS NOT NULL
                    ORDER BY date ASC, available_at ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for r in st_rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is None:
                        continue
                    val = _safe_float(r["value"])
                    if val is None or not (-6.0 <= val <= 6.0):
                        continue
                    src = str(r["source_id"] or "unknown")
                    sources_seen.add(src)
                    _slot(skin_temp_delta_by_src, src)[idx] = {
                        "date": d,
                        "value": round(val, 2),
                        "unit": "°C",
                        "source_id": src,
                        "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                        "device_name": str(r["device_name"] or src),
                        "available_at": str(r["available_at"] or ""),
                    }

            if _table_exists(conn, "health_hr_minutes"):
                hr_rows = conn.execute(
                    """
                    SELECT date, source_id, MIN(bpm) AS mn, MAX(bpm) AS mx, AVG(bpm) AS av, COUNT(*) AS cnt
                    FROM health_hr_minutes
                    WHERE date >= ? AND date <= ? AND bpm >= 25 AND bpm <= 240
                    GROUP BY date, source_id
                    ORDER BY date ASC, cnt DESC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for r in hr_rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is None or hr_daily[idx] is not None:
                        continue
                    src = str(r["source_id"] or "unknown")
                    sources_seen.add(src)
                    hr_daily[idx] = {
                        "date": d,
                        "min_bpm": round(float(r["mn"]), 1),
                        "avg_bpm": round(float(r["av"]), 1),
                        "max_bpm": round(float(r["mx"]), 1),
                        "samples": int(r["cnt"]),
                        "source_id": src,
                        "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                    }

                # Per-day nocturnal HR fragmentation (00:00..04:59 local) for Period Sleep view
                tz_loc = timezone(timedelta(minutes=int(tz_offset_minutes)))
                night_by_day: dict[str, list[tuple[str, datetime, float]]] = defaultdict(list)
                n_rows = conn.execute(
                    """
                    SELECT date, minute_iso, bpm
                    FROM health_hr_minutes
                    WHERE date >= ? AND date <= ? AND bpm >= 25 AND bpm <= 240
                    ORDER BY date ASC, minute_iso ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for nr in n_rows:
                    d = str(nr["date"])[:10]
                    raw_iso = str(nr["minute_iso"] or "").strip()
                    if not raw_iso or d not in date_index:
                        continue
                    norm_iso = raw_iso[:-1] + "+00:00" if raw_iso.endswith("Z") else raw_iso
                    try:
                        dt_p = datetime.fromisoformat(norm_iso)
                        dt_l = dt_p.replace(tzinfo=tz_loc) if dt_p.tzinfo is None else dt_p.astimezone(tz_loc)
                        if 0 <= dt_l.hour < 5:
                            night_by_day[d].append((d, dt_l, float(nr["bpm"])))
                    except ValueError:
                        continue
                for d, n_pts in night_by_day.items():
                    nf = detect_nocturnal_hr_fragmentation(n_pts, target_date=d)
                    if nf.get("available"):
                        nocturnal_fragmentation_daily[date_index[d]] = {
                            "date": d,
                            "fragmented": bool(nf.get("fragmented")),
                            "elevated_minutes": int(nf.get("elevated_minutes") or 0),
                            "peak_bpm": nf.get("peak_bpm"),
                            "wake_window_ru": nf.get("wake_window_ru"),
                        }

            # Multi-signal sleep analysis per day in window (where health_sleep_sessions or overnight Muse exists)
            if _table_exists(conn, "health_sleep_sessions"):
                ss_dates = {
                    str(r["date"])[:10]
                    for r in conn.execute(
                        "SELECT DISTINCT date FROM health_sleep_sessions WHERE date >= ? AND date <= ?",
                        (dates[0], dates[-1]),
                    ).fetchall()
                }
                for d in sorted(ss_dates):
                    idx_s = date_index.get(d)
                    if idx_s is None:
                        continue
                    try:
                        sa_d = analyze_night_sleep_ro(conn, d, tz_offset_minutes=int(tz_offset_minutes))
                    except Exception:
                        continue
                    if not sa_d.get("available"):
                        continue
                    fb_d = sa_d.get("fitbit") or {}
                    sleep_analysis_daily[idx_s] = {
                        "date": d,
                        "quality_status": sa_d.get("quality_status"),
                        "short_summary_ru": sa_d.get("short_summary_ru"),
                        "main_consolidated_min": fb_d.get("main_consolidated_min"),
                        "post_break_tail_min": fb_d.get("post_break_tail_min"),
                        "minutes_asleep": fb_d.get("minutes_asleep"),
                        "minutes_awake": fb_d.get("minutes_awake"),
                        "efficiency_pct": fb_d.get("efficiency_pct"),
                        "biphasic": bool(fb_d.get("biphasic")),
                        "muse_available": bool((sa_d.get("muse_eeg") or {}).get("available")),
                    }
                    if sa_d.get("quality_status") in ("split_night", "fragmented"):
                        cur_nf = nocturnal_fragmentation_daily[idx_s]
                        mid_aw = fb_d.get("mid_night_awakenings") or []
                        trail_w = fb_d.get("trailing_awake_window")
                        wake_w = (
                            f"{mid_aw[0]['start_local']}–{mid_aw[0]['end_local']}"
                            if mid_aw
                            else (
                                f"{trail_w['start_local']}–{trail_w['end_local']}"
                                if isinstance(trail_w, Mapping) and trail_w.get("start_local") and trail_w.get("end_local")
                                else None
                            )
                        )
                        if cur_nf is None:
                            nocturnal_fragmentation_daily[idx_s] = {
                                "date": d,
                                "fragmented": True,
                                "elevated_minutes": int(round(fb_d.get("minutes_awake") or 0)),
                                "peak_bpm": (sa_d.get("hr_crosscheck") or {}).get("peak_bpm"),
                                "wake_window_ru": wake_w,
                                "sleep_quality_status": sa_d.get("quality_status"),
                                "sleep_summary_ru": sa_d.get("short_summary_ru"),
                            }
                        else:
                            cur_nf["fragmented"] = True
                            cur_nf["sleep_quality_status"] = sa_d.get("quality_status")
                            cur_nf["sleep_summary_ru"] = sa_d.get("short_summary_ru")
                            if wake_w and not cur_nf.get("wake_window_ru"):
                                cur_nf["wake_window_ru"] = wake_w

            if _table_exists(conn, "health_blood_pressure"):
                bp_rows = conn.execute(
                    """
                    SELECT date, measured_at, systolic_mmhg, diastolic_mmhg, pulse_bpm, source_id, device_name, available_at
                    FROM health_blood_pressure
                    WHERE date >= ? AND date <= ?
                    ORDER BY measured_at ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for r in bp_rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is None:
                        continue
                    src = str(r["source_id"] or "omron_connect")
                    sources_seen.add(src)
                    bp_points[idx] = {
                        "date": d,
                        "systolic_mmhg": round(float(r["systolic_mmhg"]), 1),
                        "diastolic_mmhg": round(float(r["diastolic_mmhg"]), 1),
                        "pulse_bpm": round(float(r["pulse_bpm"]), 1) if r["pulse_bpm"] is not None else None,
                        "source_id": src,
                        "source_label_ru": _SOURCE_LABELS_RU.get(src, src),
                        "device_name": str(r["device_name"] or src),
                        "available_at": str(r["available_at"] or ""),
                    }

            if _table_exists(conn, "environment_snapshots"):
                env_rows = conn.execute(
                    """
                    SELECT date, sensor_kind, AVG(value_num) AS av, MAX(observed_at) AS ts
                    FROM environment_snapshots
                    WHERE date >= ? AND date <= ? AND value_num IS NOT NULL
                    GROUP BY date, sensor_kind
                    ORDER BY date ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                by_day_env: dict[str, dict[str, Any]] = defaultdict(dict)
                for r in env_rows:
                    d = str(r["date"])[:10]
                    if d in date_index:
                        by_day_env[d][str(r["sensor_kind"])] = round(float(r["av"]), 1)
                        by_day_env[d]["available_at"] = str(r["ts"] or "")
                # Prefer bedroom humidity separately for sleep/humidifier tracking
                bed_hum_rows = conn.execute(
                    """
                    SELECT date, AVG(value_num) AS av
                    FROM environment_snapshots
                    WHERE date >= ? AND date <= ?
                      AND LOWER(room) = 'bedroom'
                      AND sensor_kind = 'humidity'
                      AND value_num IS NOT NULL
                    GROUP BY date
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for br in bed_hum_rows:
                    d = str(br["date"])[:10]
                    if d in date_index and br["av"] is not None:
                        by_day_env[d]["bedroom_humidity"] = round(float(br["av"]), 1)
                # Use only recorded bedroom samples in the displayed local minute.
                env_cols = {str(c[1]) for c in conn.execute("PRAGMA table_info(environment_snapshots)")}
                indoor = (" AND LOWER(COALESCE(exposure_precision, 'room_sensor')) != 'city_outdoor'"
                          if "exposure_precision" in env_cols else "")
                ppm = " AND LOWER(TRIM(COALESCE(unit, 'ppm'))) IN ('ppm', '')" if "unit" in env_cols else ""
                for row in conn.execute(
                    f"""
                    SELECT date, AVG(value_num) AS value
                    FROM environment_snapshots
                    WHERE date BETWEEN ? AND ? AND LOWER(room) = 'bedroom'
                      AND sensor_kind = 'co2' AND value_num > 0 AND value_num <= 10000
                      AND strftime('%Y-%m-%d %H:%M', observed_at, ?) = date || ' 03:20'
                      {indoor}{ppm}
                    GROUP BY date
                    """,
                    (dates[0], dates[-1], f"{int(tz_offset_minutes):+d} minutes"),
                ):
                    if row["date"] in date_index:
                        by_day_env[row["date"]]["bedroom_co2_0320"] = round(float(row["value"]), 1)
                for d, payload in by_day_env.items():
                    env_daily[date_index[d]] = {
                        "date": d,
                        "source_id": "ha_env",
                        "source_label_ru": _SOURCE_LABELS_RU["ha_env"],
                        **payload,
                    }

            if _table_exists(conn, "outdoor_weather_snapshots"):
                ow_rows = conn.execute(
                    """
                    SELECT date, AVG(temperature_c) AS t_avg, AVG(humidity_pct) AS h_avg,
                           AVG(pressure_hpa) AS p_avg, AVG(cloud_cover_pct) AS c_avg,
                           MAX(city_ru) AS city_ru, MAX(observed_at) AS ts
                    FROM outdoor_weather_snapshots
                    WHERE date >= ? AND date <= ?
                    GROUP BY date
                    ORDER BY date ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for r in ow_rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is not None:
                        outdoor_daily[idx] = {
                            "date": d,
                            "city_ru": str(r["city_ru"] or ""),
                            "temperature_c": round(float(r["t_avg"]), 1) if r["t_avg"] is not None else None,
                            "humidity_pct": round(float(r["h_avg"]), 1) if r["h_avg"] is not None else None,
                            "pressure_hpa": round(float(r["p_avg"]), 1) if r["p_avg"] is not None else None,
                            "cloud_cover_pct": round(float(r["c_avg"]), 1) if r["c_avg"] is not None else None,
                            "available_at": str(r["ts"] or ""),
                            "exposure_precision": "city_outdoor",
                            "source_id": "open_meteo",
                        }

            if _table_exists(conn, "muse_sessions"):
                muse_rows = conn.execute(
                    """
                    SELECT date, session_id, device, label, duration_seconds, eeg_coverage_pct, optics_samples, started_at
                    FROM muse_sessions
                    WHERE date >= ? AND date <= ?
                    ORDER BY started_at ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                by_day_muse: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for r in muse_rows:
                    d = str(r["date"])[:10]
                    if d in date_index:
                        by_day_muse[d].append(
                            {
                                "session_id": str(r["session_id"]),
                                "device": str(r["device"]),
                                "label": str(r["label"]),
                                "duration_min": round(float(r["duration_seconds"]) / 60.0, 1),
                                "eeg_coverage_pct": round(float(r["eeg_coverage_pct"]), 1) if r["eeg_coverage_pct"] is not None else None,
                                "has_optics": int(r["optics_samples"] or 0) > 0,
                                "started_at": str(r["started_at"]),
                            }
                        )
                for d, items in by_day_muse.items():
                    coverage = [x["eeg_coverage_pct"] for x in items if x["eeg_coverage_pct"] is not None]
                    muse_daily[date_index[d]] = {
                        "date": d,
                        "sessions_count": len(items),
                        "total_minutes": _session_union_minutes(items),
                        "avg_coverage_pct": round(sum(coverage) / len(coverage), 1) if coverage else None,
                        "has_optics": any(x["has_optics"] for x in items),
                        "source_id": "muse_athena",
                        "source_label_ru": _SOURCE_LABELS_RU["muse_athena"],
                        "sessions": items,
                    }

            if _table_exists(conn, "cognitive_assessments"):
                pvt_by_day: dict[str, list[float]] = defaultdict(list)
                pvt_times: dict[str, str | None] = {}
                pvt_cols = {str(c[1]) for c in conn.execute("PRAGMA table_info(cognitive_assessments)")}
                ts = next((name for name in ("measured_at", "completed_at", "recorded_at") if name in pvt_cols), "NULL")
                for pr in conn.execute(
                    f"""
                    SELECT date, primary_score, {ts} AS test_time
                    FROM cognitive_assessments
                    WHERE date >= ? AND date <= ? AND kind = 'pvt_60s' AND primary_score > 0
                    ORDER BY date ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall():
                    d = str(pr["date"])[:10]
                    sc = _safe_float(pr["primary_score"])
                    if d in date_index and sc is not None and 100.0 <= sc <= 3000.0:
                        pvt_by_day[d].append(sc)
                        pvt_times[d] = _iso_to_local_hhmm(pr["test_time"], tz_offset_minutes)
                for d, scores in pvt_by_day.items():
                    pvt_daily[date_index[d]] = {
                        "date": d,
                        "value": round(float(median(scores)), 0),
                        "count": len(scores),
                        "time_local": pvt_times[d] if len(scores) == 1 else None,
                        "unit": "мс",
                        "source_id": "yamir_cog",
                    }

            if _table_exists(conn, "comm_metabolism_daily"):
                comm_rows = conn.execute(
                    """
                    SELECT date, outgoing_total, quiet_hours_share_pct, deep_work_max_gap_min
                    FROM comm_metabolism_daily
                    WHERE date >= ? AND date <= ?
                    ORDER BY date ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for r in comm_rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is not None:
                        outgoing = int(r["outgoing_total"] or 0)
                        gap = r["deep_work_max_gap_min"]
                        quiet = _safe_float(r["quiet_hours_share_pct"])
                        comm_daily[idx] = {
                            "date": d,
                            "outgoing_total": outgoing,
                            "quiet_hours_share_pct": round(quiet, 1) if outgoing and quiet is not None else None,
                            "deep_work_max_gap_min": int(gap) if outgoing and gap is not None else None,
                            "reported_max_gap_min": int(gap) if gap is not None else None,
                            "gap_basis": "outgoing_messages_and_window_edges",
                            "coverage_status": "unknown",
                            "focus_observed": None,
                            "source_id": "tg_z8",
                            "source_label_ru": _SOURCE_LABELS_RU["tg_z8"],
                            "metadata_only": True,
                        }

            if _table_exists(conn, "yamir_hub_observations"):
                obs_cols = {
                    str(c[1]) for c in conn.execute("PRAGMA table_info(yamir_hub_observations)").fetchall()
                }
                loc_sel = "location_context" if "location_context" in obs_cols else "NULL AS location_context"
                ep_sel = "episode_id" if "episode_id" in obs_cols else "NULL AS episode_id"
                ts_sel = "COALESCE(observed_at, created_at) AS ts_val" if "observed_at" in obs_cols else "created_at AS ts_val"
                obs_rows = conn.execute(
                    f"""
                    SELECT obs_id, date, tag, energy_score, note, {ep_sel}, {loc_sel}, created_at, {ts_sel}
                    FROM yamir_hub_observations
                    WHERE date >= ? AND date <= ?
                    ORDER BY ts_val ASC
                    """,
                    (dates[0], dates[-1]),
                ).fetchall()
                for r in obs_rows:
                    d = str(r["date"])[:10]
                    idx = date_index.get(d)
                    if idx is not None:
                        obs_daily[idx].append(
                            {
                                "obs_id": str(r["obs_id"]),
                                "date": d,
                                "tag": str(r["tag"]),
                                "energy_score": int(r["energy_score"]) if r["energy_score"] is not None else None,
                                "note": str(r["note"]) if r["note"] else None,
                                "episode_id": str(r["episode_id"]) if r["episode_id"] else None,
                                "location_context": str(r["location_context"]) if r["location_context"] else None,
                                "observed_at": str(r["ts_val"]),
                                "created_at": str(r["created_at"]),
                            }
                        )

            day_events_flat = list_day_events(conn, start_date=dates[0], end_date=dates[-1])
            for ev in day_events_flat:
                idx = date_index.get(ev["date"])
                if idx is not None:
                    day_events_daily[idx].append(ev)

            for idx, day_obs in enumerate(obs_daily):
                e_scores = [int(o["energy_score"]) for o in day_obs if o.get("energy_score") is not None]
                if e_scores:
                    energy_daily[idx] = {
                        "date": dates[idx],
                        "value": round(float(median(e_scores)), 1),
                        "count": len(e_scores),
                        "min_score": min(e_scores),
                        "max_score": max(e_scores),
                        "unit": "/5",
                    }
    finally:
        if conn is not None:
            conn.close()

    # Build chronological single-day vertical stream for `end_d` (used in «День» view, matching Timeline.png!)
    focus_idx = total_days - 1
    focus_date_iso = dates[focus_idx]
    tl_prefs = get_yamir_user_prefs_ro(live_db_path)
    solar_focus = compute_solar_day(
        end_d,
        lat=_safe_float(tl_prefs.get("lat")),
        lon=_safe_float(tl_prefs.get("lon")),
        city_ru=str(tl_prefs.get("city_ru") or "") or None,
        tz_offset_minutes=tz_offset_minutes,
    )

    # Personal A-033 corridors projected into display units for chart band overlay (YP-08)
    tl_baselines = compute_personal_baselines(live_db_path, target_date=end_d.isoformat())
    corridors: dict[str, dict[str, Any]] = {}
    for fam_k, div_by, decs, unit_ru in (
        ("sleep", 60.0, 2, "ч"),
        ("hrv", 1.0, 1, "мс"),
        ("resting_hr", 1.0, 1, "уд/мин"),
        ("steps", 1.0, 0, "шагов"),
    ):
        fam_bl = (tl_baselines.get("families") or {}).get(fam_k) or {}
        csrc = fam_bl if fam_bl.get("status") == "eligible" else fam_bl.get("historical_anchor")
        mode = (
            "current_30d"
            if fam_bl.get("status") == "eligible"
            else ("historical_anchor" if fam_bl.get("historical_anchor") else "abstention")
        )
        p10 = _safe_float(csrc.get("p10")) if isinstance(csrc, Mapping) else None
        p50_raw = (
            csrc.get("p50")
            if isinstance(csrc, Mapping) and csrc.get("p50") is not None
            else (csrc.get("median") if isinstance(csrc, Mapping) else None)
        )
        p50 = _safe_float(p50_raw)
        p90 = _safe_float(csrc.get("p90")) if isinstance(csrc, Mapping) else None
        corridors[fam_k] = {
            "mode": mode,
            "unit": unit_ru,
            "source_id": str(csrc.get("source_id")) if isinstance(csrc, Mapping) and csrc.get("source_id") else None,
            "p10": round(p10 / div_by, decs) if p10 is not None else None,
            "p50": round(p50 / div_by, decs) if p50 is not None else None,
            "p90": round(p90 / div_by, decs) if p90 is not None else None,
            "eligible_days": int(fam_bl.get("eligible_days") or 0),
            "required_days": int(fam_bl.get("required_days") or 24),
            "window_start": csrc.get("window_start") if isinstance(csrc, Mapping) else None,
            "window_end": csrc.get("window_end") if isinstance(csrc, Mapping) else None,
        }

    has_any_body_points = any(
        any(pt is not None for pt in arr)
        for src_map in (sleep_by_src, hrv_by_src, rhr_by_src, steps_by_src)
        for arr in src_map.values()
    ) or any(
        any(pt is not None for pt in arr)
        for src_map in body_comp_by_metric.values()
        for arr in src_map.values()
    ) or any(pt is not None for pt in bp_points) or any(pt is not None for pt in hr_daily)

    empty_state_hint_ru: str | None = None
    if not has_any_body_points:
        empty_state_hint_ru = (
            f"За выбранный период ({total_days} дн.) измерений тела пока нет — "
            f"встань на весы Withings, запусти синхронизацию Apple Health или открой архив."
        )
    day_stream: list[dict[str, Any]] = []
    if solar_focus.get("sunrise_local"):
        day_stream.append(
            {
                "time_local": solar_focus["sunrise_local"],
                "kind": "solar",
                "title_ru": f"Рассвет · {solar_focus['city_ru']}",
                "detail_ru": f"Световой день {solar_focus['daylight_label_ru']} (полдень {solar_focus.get('solar_noon_local') or '—'})",
                "source_ru": "NOAA · C4",
            }
        )
    if solar_focus.get("sunset_local"):
        day_stream.append(
            {
                "time_local": solar_focus["sunset_local"],
                "kind": "solar",
                "title_ru": f"Закат · {solar_focus['city_ru']}",
                "detail_ru": f"Сумерки до {solar_focus.get('civil_dusk_local') or '—'}",
                "source_ru": "NOAA · C4",
            }
        )
    for ev in day_events_daily[focus_idx]:
        tm = ev.get("start_local") or "весь день"
        span = f"{ev['start_local']}–{ev['end_local']}" if (ev.get("start_local") and ev.get("end_local")) else tm
        attendees = ev.get("attendees") or []
        att_names = [str(a.get("name") or "") for a in attendees if isinstance(a, Mapping) and a.get("name")]
        detail_bits: list[str] = []
        if ev.get("organizer"):
            detail_bits.append(f"Орг.: {ev['organizer']}")
        if att_names:
            shown = ", ".join(att_names[:4])
            extra = f" +{len(att_names) - 4}" if len(att_names) > 4 else ""
            detail_bits.append(f"Участники ({len(att_names)}): {shown}{extra}")
        if ev.get("location"):
            detail_bits.append(f"Место: {ev['location']}")
        if not detail_bits:
            detail_bits.append(ev.get("calendar_name") or "Календарь / план дня")
        day_stream.append(
            {
                "time_local": ev.get("start_local") or "08:00",
                "display_time": span,
                "kind": "calendar",
                "category": ev.get("category") or "personal",
                "source": ev.get("source") or "manual",
                "calendar_name": ev.get("calendar_name"),
                "title_ru": ev["title"],
                "detail_ru": " · ".join(detail_bits),
                "description": ev.get("description"),
                "location": ev.get("location"),
                "organizer": ev.get("organizer"),
                "attendees": attendees,
                "invitee_status": ev.get("invitee_status", "unknown"),
                "attendance_status": ev.get("attendance_status", "unknown"),
                "participation_status": ev.get("participation_status"),
                "all_day": bool(ev.get("all_day")),
                "source_ru": ev.get("source_label_ru") or (
                    "Напоминания" if ev.get("source") == "reminder" else "Событие дня"
                ),
            }
        )
    if muse_daily[focus_idx]:
        for ms in muse_daily[focus_idx].get("sessions") or []:
            hhmm = _iso_to_local_hhmm(ms.get("started_at"), tz_offset_minutes) or "12:00"
            day_stream.append(
                {
                    "time_local": hhmm,
                    "kind": "muse",
                    "session_id": ms.get("session_id"),
                    "title_ru": f"Muse S Athena · {ms.get('label') or 'сессия'} ({ms['duration_min']} мин)",
                    "detail_ru": (f"Покрытие ЭЭГ {ms['eeg_coverage_pct']}%" if ms["eeg_coverage_pct"] is not None else "Покрытие ЭЭГ неизвестно") + f" · оптика {'да' if ms.get('has_optics') else 'нет'}",
                    "source_ru": "Muse S Athena",
                }
            )
    if bp_points[focus_idx]:
        bp_i = bp_points[focus_idx]
        hhmm = _iso_to_local_hhmm(bp_i.get("available_at"), tz_offset_minutes) or "09:00"
        day_stream.append(
            {
                "time_local": hhmm,
                "kind": "body",
                "title_ru": f"Давление {bp_i['systolic_mmhg']:.0f}/{bp_i['diastolic_mmhg']:.0f} мм рт. ст.",
                "detail_ru": f"Пульс {bp_i['pulse_bpm']:.0f} уд/мин" if bp_i.get("pulse_bpm") else "Замер тонометром",
                "source_ru": bp_i.get("source_label_ru") or "OMRON",
            }
        )
    if env_daily[focus_idx]:
        ed = env_daily[focus_idx]
        env_bits = []
        if ed.get("temperature") is not None:
            env_bits.append(f"T {ed['temperature']} °C")
        if ed.get("humidity") is not None:
            env_bits.append(f"влажн. {ed['humidity']}%")
        if ed.get("pm25") is not None:
            env_bits.append(f"PM2.5 {ed['pm25']}")
        hhmm = _iso_to_local_hhmm(ed.get("available_at"), tz_offset_minutes) or "12:00"
        day_stream.append(
            {
                "time_local": hhmm,
                "kind": "environment",
                "title_ru": "Микроклимат дома (Home Assistant)",
                "detail_ru": " · ".join(env_bits) if env_bits else "Снимок датчиков комнаты",
                "source_ru": "Home Assistant",
            }
        )
    for obs in obs_daily[focus_idx]:
        hhmm = _iso_to_local_hhmm(obs.get("observed_at") or obs.get("created_at"), tz_offset_minutes) or "12:00"
        sc = f" · энергия {obs['energy_score']}/5" if obs.get("energy_score") else ""
        loc_ru = {"home": "дома", "work": "работа", "outside": "в дороге"}.get(str(obs.get("location_context") or ""), "")
        loc_part = f" · {loc_ru}" if loc_ru else ""
        ep_prefix = "Ответ на сигнал: " if obs.get("episode_id") else "Личная отметка: "
        day_stream.append(
            {
                "time_local": hhmm,
                "kind": "observation",
                "episode_id": obs.get("episode_id"),
                "location_context": obs.get("location_context"),
                "title_ru": f"{ep_prefix}{obs['tag']}{sc}{loc_part}",
                "detail_ru": obs.get("note") or "Без комментария",
                "source_ru": "Ответ на сигнал дня" if obs.get("episode_id") else "Мои заметки",
            }
        )
    # Add body daily totals observed on focus_date_iso
    body_bits: list[str] = []
    for label, by_s in (("Сон", sleep_by_src), ("HRV", hrv_by_src), ("RHR", rhr_by_src), ("Шаги", steps_by_src)):
        for src, arr in by_s.items():
            pt = arr[focus_idx]
            if pt is not None:
                body_bits.append(f"{label}: {pt['value']} {pt['unit']} ({pt['source_label_ru']})")
    if body_bits:
        day_stream.append(
            {
                "time_local": "08:30",
                "kind": "body",
                "title_ru": f"Показатели тела за {focus_date_iso}",
                "detail_ru": " · ".join(body_bits),
                "source_ru": "Пассивные датчики",
            }
        )
    day_stream.sort(key=lambda item: str(item.get("time_local") or "99:99"))

    eff_day_focus = (
        validate_civil_date_str(str(focus_date)).isoformat()
        if focus_date and str(focus_date).strip()
        else focus_date_iso
    )
    multilayer_day = build_multilayer_day_timeline(
        live_db_path,
        eff_day_focus,
        tz_offset_minutes=tz_offset_minutes,
    )
    focus_sleep_analysis = (
        ((multilayer_day.get("layers") or {}).get("physiology") or {}).get("daily") or {}
    ).get("sleep_analysis")
    stored_syn = get_day_synthesis_ro(live_db_path, eff_day_focus)
    if stored_syn is not None:
        if stored_syn.get("day_analysis") is None:
            fresh_preview = synthesize_day_co_occurrences(
                live_db_path,
                eff_day_focus,
                mode="manual",
                tz_offset_minutes=tz_offset_minutes,
                persist=False,
            )
            stored_syn = {
                **stored_syn,
                "co_occurrences": fresh_preview["co_occurrences"],
                "day_analysis": fresh_preview["day_analysis"],
            }
        day_synthesis = {**stored_syn, "persisted": True}
    else:
        preview_syn = synthesize_day_co_occurrences(
            live_db_path,
            eff_day_focus,
            mode="manual",
            tz_offset_minutes=tz_offset_minutes,
            persist=False,
        )
        day_synthesis = {**preview_syn, "persisted": False}

    return localize_api_payload({
        "ok": True,
        "contract_id": HUB_CONTRACT_ID,
        "from_date": dates[0],
        "to_date": dates[-1],
        "days_count": total_days,
        "dates": dates,
        "focus_date": eff_day_focus,
        "not_a_diagnosis": True,
        "interpolation": "none",
        "day_stream": day_stream,
        "multilayer_day": multilayer_day,
        "day_synthesis": day_synthesis,
        "focus_sleep_analysis": focus_sleep_analysis,
        "solar_focus": solar_focus,
        "corridors": corridors,
        "empty_state_hint_ru": empty_state_hint_ru,
        "tracks": {
            "body": {
                "sleep_by_source": sleep_by_src,
                "sleep_analysis_daily": sleep_analysis_daily,
                "hrv_by_source": hrv_by_src,
                "resting_hr_by_source": rhr_by_src,
                "steps_by_source": steps_by_src,
                "skin_temp_delta_by_source": skin_temp_delta_by_src,
                "body_composition_by_metric": body_comp_by_metric,
                "hr_daily": hr_daily,
                "nocturnal_fragmentation_daily": nocturnal_fragmentation_daily,
                "blood_pressure": bp_points,
            },
            "environment": {
                "daily": env_daily,
                "outdoor_daily": outdoor_daily,
            },
            "brain_attention": {
                "muse_daily": muse_daily,
                "pvt_daily": pvt_daily,
                "comm_daily": comm_daily,
            },
            "events": {
                "observations_by_day": obs_daily,
                "energy_daily": energy_daily,
                "day_events_by_day": day_events_daily,
                "day_events": day_events_flat,
            },
        },
        "sources": [
            {"source_id": s, "label_ru": _SOURCE_LABELS_RU.get(s, s)}
            for s in sorted(sources_seen)
        ],
        "archive_span": {
            "min_date": archive_min,
            "max_date": archive_max,
        },
    }, eff_locale)


def _block_fingerprint(state_store: YamirProbeStateStore, fingerprint: str) -> None:
    st = state_store.load()
    blocked = list(st.get("blocked_fingerprints") or [])
    if fingerprint not in blocked:
        blocked.append(fingerprint)
    st["blocked_fingerprints"] = blocked
    state_store.save(st)


def record_hub_observation(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    state_path: Path | str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Process an R1 quick observation, snooze (`4h`), or skip from the «Сегодня» screen."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    action = str(payload.get("action") or "answer").strip().lower()
    if action not in ("answer", "snooze", "skip"):
        raise ValidationError("action must be one of: answer, snooze, skip")

    state_store = YamirProbeStateStore(state_path) if state_path is not None else None
    now_iso = utc_now_iso()

    if action == "snooze":
        raw_sec = payload.get("snooze_seconds", DEFAULT_SNOOZE_SECONDS)
        if isinstance(raw_sec, bool):
            raise ValidationError("snooze_seconds must be an integer")
        try:
            secs = int(raw_sec)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError("snooze_seconds must be an integer") from exc
        secs = max(900, min(24 * 3600, secs))
        snooze_until = (datetime.now(timezone.utc) + timedelta(seconds=secs)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if state_store is not None:
            with _STATE_LOCK:
                saved = state_store.record_snooze(seconds=secs)
            snooze_until = str(saved.get("snooze_until") or snooze_until)
        return {
            "ok": True,
            "action": "snooze",
            "snooze_until": snooze_until,
            "not_a_diagnosis": True,
        }

    if action == "skip":
        fp = str(payload.get("fingerprint") or "").strip()
        if fp and len(fp) <= 128 and state_store is not None:
            with _STATE_LOCK:
                _block_fingerprint(state_store, fp)
        return {
            "ok": True,
            "action": "skip",
            "fingerprint": fp or None,
            "not_a_diagnosis": True,
        }

    # action == "answer"
    registered_custom = get_registered_custom_tag_keys_ro(live_db_path)
    tag = validate_context_tag(payload.get("tag"), allowed_custom_tags=registered_custom)

    raw_date = payload.get("date")
    civil_date = (
        validate_civil_date_str(str(raw_date)).isoformat()
        if raw_date and str(raw_date).strip()
        else _today_local_date(tz_offset_minutes).isoformat()
    )

    raw_client_event_id = payload.get("client_event_id")
    client_event_id: str | None = None
    if raw_client_event_id is not None and str(raw_client_event_id).strip():
        ceid = str(raw_client_event_id).strip()
        if not re.fullmatch(r"[A-Za-z0-9:._-]{4,80}", ceid):
            raise ValidationError("Invalid client_event_id format")
        client_event_id = ceid

    raw_obs_at = payload.get("observed_at")
    observed_at: str | None = None
    if raw_obs_at is not None and str(raw_obs_at).strip():
        obs_s = str(raw_obs_at).strip()[:40]
        try:
            iso_chk = obs_s[:-1] + "+00:00" if obs_s.endswith("Z") else obs_s
            datetime.fromisoformat(iso_chk)
        except ValueError as exc:
            raise ValidationError("observed_at must be valid ISO-8601 timestamp") from exc
        observed_at = obs_s
        if not (raw_date and str(raw_date).strip()):
            try:
                parsed_obs = datetime.fromisoformat(obs_s[:-1] + "+00:00" if obs_s.endswith("Z") else obs_s)
                if parsed_obs.tzinfo is not None:
                    loc_tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
                    civil_date = parsed_obs.astimezone(loc_tz).date().isoformat()
                else:
                    civil_date = parsed_obs.date().isoformat()
            except ValueError:
                pass

    raw_energy = payload.get("energy_score")
    energy_score: int | None = None
    if raw_energy is not None and raw_energy != "":
        if isinstance(raw_energy, bool):
            raise ValidationError("energy_score must be an integer 1..5")
        try:
            energy_score = int(raw_energy)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError("energy_score must be an integer 1..5") from exc
        if not (1 <= energy_score <= 5):
            raise ValidationError("energy_score must be between 1 and 5")

    raw_note = payload.get("note")
    note: str | None = None
    if raw_note is not None:
        if not isinstance(raw_note, str):
            raise ValidationError("note must be a string")
        cleaned = _CTRL_CHARS_RE.sub("", raw_note).strip()
        if len(cleaned) > MAX_OBSERVATION_NOTE_CHARS:
            raise ValidationError(f"note exceeds maximum length ({MAX_OBSERVATION_NOTE_CHARS})")
        note = cleaned or None

    # Immediate clinical red-flag short-circuit
    red_flags = detect_text_red_flags(note or "")
    if red_flags:
        return {
            "ok": True,
            "action": "red_flag",
            "red_flag": True,
            "red_flags": red_flags,
            "red_flag_guidance": RED_FLAG_GUIDANCE,
            "not_a_diagnosis": True,
        }

    raw_ep = payload.get("episode_id")
    episode_id: str | None = None
    if raw_ep is not None and str(raw_ep).strip():
        ep_s = str(raw_ep).strip()
        if not _SAFE_EPISODE_RE.fullmatch(ep_s):
            raise ValidationError("Invalid episode_id format")
        episode_id = ep_s

    raw_fp = payload.get("fingerprint")
    fingerprint = str(raw_fp).strip()[:128] if isinstance(raw_fp, str) and raw_fp.strip() else None

    raw_loc = payload.get("location_context")
    location_context: str | None = None
    if raw_loc is not None and str(raw_loc).strip():
        loc_s = str(raw_loc).strip().lower()
        if loc_s not in ALLOWED_LOCATION_CONTEXTS:
            raise ValidationError(f"location_context must be one of {sorted(ALLOWED_LOCATION_CONTEXTS)}")
        location_context = None if loc_s == "unknown" else loc_s

    obs_id = (
        "obs-" + hashlib.sha256(f"ceid|{client_event_id}".encode("utf-8")).hexdigest()[:16]
        if client_event_id
        else "obs-" + hashlib.sha256(
            f"{civil_date}|{tag}|{energy_score}|{note or ''}|{now_iso}".encode("utf-8")
        ).hexdigest()[:16]
    )
    eff_observed_at = observed_at or now_iso
    deduplicated = False

    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_observations_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        if client_event_id:
            existing = conn.execute(
                "SELECT obs_id, date, tag, note, episode_id, energy_score, observed_at, location_context, created_at FROM yamir_hub_observations WHERE client_event_id = ?",
                (client_event_id,),
            ).fetchone()
            if existing is not None:
                obs_id = str(existing["obs_id"])
                civil_date = str(existing["date"])
                tag = str(existing["tag"])
                note = existing["note"]
                episode_id = existing["episode_id"]
                energy_score = int(existing["energy_score"]) if existing["energy_score"] is not None else None
                eff_observed_at = str(existing["observed_at"] or existing["created_at"])
                location_context = str(existing["location_context"]) if existing["location_context"] else None
                now_iso = str(existing["created_at"])
                deduplicated = True
        if not deduplicated:
            conn.execute(
                """
                INSERT INTO yamir_hub_observations (
                    obs_id, date, tag, energy_score, note, episode_id, fingerprint,
                    client_event_id, observed_at, location_context, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obs_id,
                    civil_date,
                    tag,
                    energy_score,
                    note,
                    episode_id,
                    fingerprint,
                    client_event_id,
                    eff_observed_at,
                    location_context,
                    now_iso,
                ),
            )
        stored = conn.execute(
            "SELECT date,tag,note,client_event_id FROM yamir_hub_observations WHERE obs_id=?", (obs_id,)
        ).fetchone()
        if stored is None or tuple(stored) != (civil_date, tag, note, client_event_id):
            raise ValidationError("Observation was not saved")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved)
        conn.close()
    _chmod_0600_best_effort(resolved)

    if state_store is not None and not deduplicated:
        with _STATE_LOCK:
            if episode_id:
                state_store.record_episode_answered(episode_id)
            if fingerprint:
                _block_fingerprint(state_store, fingerprint)

    return {
        "ok": True,
        "action": "answer",
        "red_flag": False,
        "deduplicated": deduplicated,
        "obs_id": obs_id,
        "client_event_id": client_event_id,
        "date": civil_date,
        "tag": tag,
        "energy_score": energy_score,
        "note": note,
        "episode_id": episode_id,
        "location_context": location_context,
        "observed_at": eff_observed_at,
        "created_at": now_iso,
        "not_a_diagnosis": True,
    }


def get_lab_payload(
    *,
    live_db_path: Path | str,
    target_date: str | None = None,
    limit: int = 40,
    tz_offset_minutes: int = 180,
    locale: str | None = None,
) -> dict[str, Any]:
    """Full Screen 3 («Лаборатория», T2-M4): Science Radar, triage, data-driven hypotheses, R-01Q trials, Muse."""
    eff_locale = resolve_yamir_locale(query_lang=locale)
    ref_date = (
        validate_civil_date_str(target_date)
        if target_date and str(target_date).strip()
        else _today_local_date(tz_offset_minutes)
    )
    payload = get_full_lab_payload(
        live_db_path=live_db_path,
        target_date=ref_date,
        limit=limit,
        tz_offset_minutes=tz_offset_minutes,
        locale=eff_locale,
    )
    return localize_api_payload({
        "contract_id": HUB_CONTRACT_ID,
        **payload,
    }, eff_locale)


def get_lab_preview_payload(
    *,
    live_db_path: Path | str,
    limit: int = 40,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
    locale: str | None = None,
) -> dict[str, Any]:
    """Backwards-compatible alias delegating to the full T2-M4 Lab payload."""
    return get_lab_payload(
        live_db_path=live_db_path,
        target_date=target_date,
        limit=limit,
        tz_offset_minutes=tz_offset_minutes,
        locale=locale,
    )


def _import_yamir_core_biophysics() -> tuple[Any, Any, Any] | None:
    try:
        from yamir_core.biophysics import compute_caffeine_pk, simulate_borbely_sleep_pressure, simulate_fjk99_circadian
    except ImportError:
        core_pkg = Path(__file__).resolve().parent.parent / "packages" / "yamir-core"
        if core_pkg.is_dir() and str(core_pkg) not in sys.path:
            sys.path.insert(0, str(core_pkg))
        try:
            from yamir_core.biophysics import compute_caffeine_pk, simulate_borbely_sleep_pressure, simulate_fjk99_circadian
        except ImportError:
            return None
    return simulate_borbely_sleep_pressure, simulate_fjk99_circadian, compute_caffeine_pk


def get_me_payload(
    *,
    live_db_path: Path | str,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
    locale: str | None = None,
) -> dict[str, Any]:
    """Full Screen 4 («Я», T2-M5): A-033 baselines, blood labs, derived ratios, interventions, VLM status, 3 tiers."""
    eff_locale = resolve_yamir_locale(query_lang=locale)
    payload = get_me_full_payload(
        live_db_path=live_db_path,
        target_date=target_date,
        tz_offset_minutes=tz_offset_minutes,
    )
    cq_payload: dict[str, Any] = {
        "available": False,
        "total_jobs": 0,
        "queued": 0,
        "succeeded": 0,
        "cancelled_input_deleted": 0,
        "not_a_diagnosis": True,
    }
    ro_cq = None
    try:
        ro_cq = _open_ro_db(live_db_path)
        has_cq = ro_cq is not None and _table_exists(ro_cq, "yamir_compute_jobs")
    except (sqlite3.Error, OSError, ValidationError):
        has_cq = False
    finally:
        if ro_cq is not None:
            ro_cq.close()
    if has_cq:
        try:
            from .yamir_compute_queue import get_queue_stats_ro
            cq_payload = {"available": True, **get_queue_stats_ro(live_db_path)}
        except (sqlite3.Error, OSError, ValidationError, ImportError):
            pass
    return localize_api_payload({
        "contract_id": HUB_CONTRACT_ID,
        "compute_queue": cq_payload,
        **payload,
    }, eff_locale)


def get_me_preview_payload(
    *,
    live_db_path: Path | str,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Backwards-compatible alias delegating to full Screen 4 («Я», T2-M5) payload."""
    return get_me_payload(
        live_db_path=live_db_path,
        target_date=target_date,
        tz_offset_minutes=tz_offset_minutes,
    )


def get_reconciliation_payload(
    *,
    live_db_path: Path | str,
    sphere: str | None = None,
    approval_status: str | None = None,
    origin: str | None = None,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
    life_reconciliation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble unified 8-sphere R2 reconciliation payload (YAMIR health + optional Life State API)."""
    if sphere is not None and sphere not in LIFE_SPHERES:
        raise ValidationError(f"Invalid sphere: {sphere!r}")
    if approval_status is not None and approval_status not in APPROVAL_STATUSES:
        raise ValidationError(f"Invalid approval_status: {approval_status!r}")
    if origin is not None and origin not in LIFE_ORIGINS:
        raise ValidationError(f"Invalid origin: {origin!r}")

    ref_date = (
        validate_civil_date_str(target_date)
        if target_date and str(target_date).strip()
        else _today_local_date(tz_offset_minutes)
    )
    ref_iso = ref_date.isoformat()

    target_spheres = (sphere,) if sphere is not None else LIFE_SPHERES
    spheres_out: dict[str, dict[str, list[dict[str, Any]]]] = {
        sp: {"user_facts": [], "system_proposals": []} for sp in target_spheres
    }

    if isinstance(life_reconciliation, Mapping):
        life_spheres = life_reconciliation.get("spheres")
        if isinstance(life_spheres, Mapping):
            for sp in target_spheres:
                grp = life_spheres.get(sp)
                if not isinstance(grp, Mapping):
                    continue
                for part_key in ("user_facts", "system_proposals"):
                    for item in grp.get(part_key) or []:
                        if not isinstance(item, Mapping):
                            continue
                        if str(item.get("target_store") or "life_state") == "yamir":
                            continue
                        it_app = str(item.get("approval_status") or "confirmed")
                        it_org = str(item.get("origin") or "user_fact")
                        if approval_status is not None and it_app != approval_status:
                            continue
                        if origin is not None and it_org != origin:
                            continue
                        spheres_out[sp][part_key].append(dict(item))

    if sphere is None or sphere == "health":
        yamir_items = list_reconciliation_items(
            live_db_path,
            ref_date=ref_iso,
            approval_status=approval_status,
            origin=origin,
        )
        for it in yamir_items:
            bucket_key = "user_facts" if it["origin"] == "user_fact" else "system_proposals"
            spheres_out["health"][bucket_key].append(it)

    summary_by_sphere: dict[str, dict[str, int]] = {}
    total = 0
    pending_review = 0
    confirmed = 0
    edited = 0
    rejected = 0
    pending_user_facts = 0
    pending_system_proposals = 0

    for sp, grp in spheres_out.items():
        uf = grp["user_facts"]
        sp_list = grp["system_proposals"]
        all_sp = uf + sp_list
        p_uf = sum(1 for i in uf if i["approval_status"] == "pending_review")
        p_sp = sum(1 for i in sp_list if i["approval_status"] == "pending_review")
        c_sp = sum(1 for i in all_sp if i["approval_status"] == "confirmed")
        e_sp = sum(1 for i in all_sp if i["approval_status"] == "edited")
        r_sp = sum(1 for i in all_sp if i["approval_status"] == "rejected")
        summary_by_sphere[sp] = {
            "total": len(all_sp),
            "user_facts": len(uf),
            "system_proposals": len(sp_list),
            "pending_review": p_uf + p_sp,
            "confirmed": c_sp,
            "edited": e_sp,
            "rejected": r_sp,
        }
        total += len(all_sp)
        pending_user_facts += p_uf
        pending_system_proposals += p_sp
        pending_review += p_uf + p_sp
        confirmed += c_sp
        edited += e_sp
        rejected += r_sp

    questionnaire_block: dict[str, Any] | None = None
    if isinstance(life_reconciliation, Mapping) and isinstance(life_reconciliation.get("questionnaire"), Mapping):
        questionnaire_block = dict(life_reconciliation["questionnaire"])
    elif (q_fn := get_yamir_host_profile().questionnaire_default_fn) is not None:
        try:
            questionnaire_block = q_fn()
        except Exception:
            questionnaire_block = None

    return {
        "ok": True,
        "contract_id": HUB_CONTRACT_ID,
        "target_date": ref_iso,
        "life_context_available": isinstance(life_reconciliation, Mapping),
        "questionnaire": questionnaire_block,
        "spheres": spheres_out,
        "summary": {
            "total": total,
            "pending_review": pending_review,
            "pending_total": pending_review,
            "pending_user_facts": pending_user_facts,
            "pending_system_proposals": pending_system_proposals,
            "confirmed": confirmed,
            "confirmed_count": confirmed,
            "edited": edited,
            "edited_count": edited,
            "rejected": rejected,
            "rejected_count": rejected,
            "by_sphere": summary_by_sphere,
        },
        "not_a_diagnosis": True,
    }


_TILE_ROOM_LABELS_RU: dict[str, str] = {
    "bedroom": "Спальня",
    "living_room": "Гостиная",
    "hall": "Коридор",
    "hallway": "Коридор",
    "office": "Кабинет",
    "kitchen": "Кухня",
    "bathroom": "Ванная",
}
_WEIGHT_METRICS: tuple[str, ...] = ("weight_kg", "body_mass_kg", "body_mass")
_TODAY_TILE_CONTRACT_ID = "yamir.today-tile/1"
_TIMELINE_SUMMARY_CONTRACT_ID = "yamir.timeline-summary/1"


def _unpack_env_reading(raw: Any) -> tuple[float | None, str | None, str | None]:
    if isinstance(raw, Mapping):
        v_num = _safe_float(raw.get("value_num"))
        v_txt = str(raw.get("value_text")).strip() if raw.get("value_text") is not None else None
        unit = str(raw.get("unit")).strip() if raw.get("unit") is not None else None
        return v_num, v_txt or None, unit or None
    v_num = _safe_float(raw)
    if v_num is not None:
        return v_num, None, None
    if isinstance(raw, str) and raw.strip():
        return None, raw.strip(), None
    return None, None, None


def _format_environment_line_ru(env_block: Mapping[str, Any]) -> str:
    rooms = env_block.get("rooms")
    if not isinstance(rooms, Mapping) or not rooms:
        return "Среда дома: нет свежих показаний"
    room_parts: list[str] = []
    for room_key in sorted(rooms.keys()):
        rdata = rooms.get(room_key)
        if not isinstance(rdata, Mapping):
            continue
        label = _TILE_ROOM_LABELS_RU.get(str(room_key).strip().lower(), str(room_key))
        bits: list[str] = []
        t_num, _, _ = _unpack_env_reading(rdata.get("temperature") if "temperature" in rdata else rdata.get("temperature_c"))
        h_num, _, _ = _unpack_env_reading(rdata.get("humidity") if "humidity" in rdata else rdata.get("humidity_pct"))
        pm_num, _, _ = _unpack_env_reading(rdata.get("pm25"))
        co2_num, _, _ = _unpack_env_reading(rdata.get("co2") if "co2" in rdata else rdata.get("co2_ppm"))
        if t_num is not None:
            bits.append(f"{t_num:.1f} °C")
        if h_num is not None:
            bits.append(f"{int(round(h_num))}%")
        if pm_num is not None:
            bits.append(f"PM2.5 {int(round(pm_num))}")
        if co2_num is not None:
            bits.append(f"CO₂ {int(round(co2_num))}")
        if not bits:
            _, l_txt, _ = _unpack_env_reading(rdata.get("light_state"))
            if l_txt:
                norm_l = l_txt.lower()
                tr = {"on": "вкл", "off": "выкл"}.get(norm_l, l_txt)
                bits.append(f"свет {tr}")
        if bits:
            room_parts.append(f"{label}: {', '.join(bits)}")
    if not room_parts:
        return "Среда дома: нет свежих показаний"
    return " · ".join(room_parts)


def _validate_tz_offset(tz_offset_minutes: Any) -> int:
    if isinstance(tz_offset_minutes, bool) or not isinstance(tz_offset_minutes, int):
        raise ValidationError("tz_offset_minutes must be an integer")
    if tz_offset_minutes < -840 or tz_offset_minutes > 840:
        raise ValidationError("tz_offset_minutes must be in [-840, 840]")
    return tz_offset_minutes


def _query_latest_weight_ro(conn: sqlite3.Connection, ref_iso: str) -> tuple[float | None, str | None, str | None]:
    if not _table_exists(conn, "health_daily_metrics"):
        return None, None, None
    placeholders = ",".join("?" for _ in _WEIGHT_METRICS)
    row = conn.execute(
        f"""
        SELECT date, value, source_id
        FROM health_daily_metrics
        WHERE metric_name IN ({placeholders})
          AND date <= ?
          AND value IS NOT NULL
          AND value > 0
        ORDER BY date DESC, available_at DESC, source_id ASC
        LIMIT 1
        """,
        (*_WEIGHT_METRICS, ref_iso),
    ).fetchone()
    if row is None:
        return None, None, None
    val = _safe_float(row["value"])
    if val is None or val <= 0:
        return None, None, None
    return round(val, 2), str(row["date"]), str(row["source_id"])


def _query_day_sleep_minutes_ro(conn: sqlite3.Connection, ref_iso: str) -> tuple[float | None, str | None]:
    by_src = _query_day_metric_by_source(conn, _SLEEP_METRICS, ref_iso)
    if not by_src:
        return None, None
    best_src = min(by_src.keys(), key=lambda s: (_pick_source_rank(s), s))
    row = by_src[best_src]
    val = _safe_float(row.get("value"))
    if val is None or val <= 0:
        return None, None
    return round(val, 1), best_src


def get_today_tile_payload(
    *,
    live_db_path: Path | str | None,
    state_path: Path | str | None = None,
    target_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Compact privacy-safe Day Dashboard tile for external companion bridges (Track 2 <-> Track 3 C2/C3, mode=ro).

    Strictly excludes raw blood lab results, medication/supplement names, and raw personal notes.
    """
    tz_off = _validate_tz_offset(tz_offset_minutes)
    ref_date = (
        validate_civil_date_str(target_date)
        if target_date and str(target_date).strip()
        else _today_local_date(tz_off)
    )
    ref_iso = ref_date.isoformat()

    solar = compute_solar_day(ref_date, tz_offset_minutes=tz_off)
    if live_db_path is None or not str(live_db_path).strip():
        return {
            "ok": True,
            "contract_id": _TODAY_TILE_CONTRACT_ID,
            "date": ref_iso,
            "available": False,
            "not_a_diagnosis": True,
            "evidence_level": "C1",
            "sphere_weights": {
                "sensors": 0,
                "notes": 0,
                "context": 0,
                "signals": 0,
                "state_kind": "buffering",
                "status_ru": "Тихий фон · база ЯМИР не подключена",
            },
            "freshness_summary": {
                "total_channels": 8,
                "observed_today_count": 0,
                "stale_count": 0,
                "missing_count": 8,
                "channels": [],
            },
            "active_prompt": {
                "mode": "silence",
                "reason_ru": "База ЯМИР не подключена.",
                "evidence_level": "C1",
                "red_flags_count": 0,
            },
            "environment_line": "Среда дома: нет свежих показаний",
            "solar_window": {
                "sunrise_local": solar.get("sunrise_local"),
                "sunset_local": solar.get("sunset_local"),
                "daylight_label_ru": solar.get("daylight_label_ru"),
            },
            "weight_steps_c2": {
                "steps_today": None,
                "steps_source_id": None,
                "sleep_today_minutes": None,
                "sleep_source_id": None,
                "weight_latest_kg": None,
                "weight_latest_date": None,
            },
            "counts": {
                "active_trials_count": 0,
                "day_events_count": 0,
            },
            "latest_sensor_session": None,
            "latest_assessment": None,
            "hub_route_hint": "/yamir",
        }

    safe_db = validate_safe_health_db_path(live_db_path)
    db_exists = safe_db.is_file()
    today = get_today_payload(
        live_db_path=safe_db,
        state_path=state_path,
        target_date=ref_iso,
        tz_offset_minutes=tz_off,
    )

    weight_val: float | None = None
    weight_date: str | None = None
    sleep_today_min: float | None = None
    sleep_today_src: str | None = None
    conn = _open_ro_db(safe_db)
    if conn is not None:
        try:
            weight_val, weight_date, _ = _query_latest_weight_ro(conn, ref_iso)
            sleep_today_min, sleep_today_src = _query_day_sleep_minutes_ro(conn, ref_iso)
        finally:
            conn.close()

    pills = today.get("freshness_pills") or []
    compact_channels: list[dict[str, Any]] = []
    observed_today_cnt = 0
    stale_cnt = 0
    missing_cnt = 0
    for p in pills:
        d_status = str(p.get("day_status") or "never")
        overall = str(p.get("status") or "missing")
        if d_status == "observed_today":
            observed_today_cnt += 1
            val_display = p.get("value_display")
        elif d_status == "none_today":
            val_display = None
            stale_cnt += 1
        else:
            val_display = None
            missing_cnt += 1
        compact_channels.append(
            {
                "key": str(p.get("key") or ""),
                "label_ru": str(p.get("label_ru") or ""),
                "day_status": d_status,
                "overall_status": overall,
                "age_label": str(p.get("age_label_ru") or "нет данных"),
                "value_display": val_display,
                "source_id": p.get("source_id"),
            }
        )

    sphere = today.get("sphere") or {}
    sc = sphere.get("counts") or {}
    probe = today.get("probe") or {}
    decision = str(probe.get("decision") or "silence")
    red_flags = probe.get("red_flags") or []
    q_obj = probe.get("question")
    if decision == "red_flag" or red_flags:
        active_prompt: dict[str, Any] = {
            "mode": "red_flag",
            "prompt_text": RED_FLAG_GUIDANCE,
            "evidence_level": "C1",
            "red_flags_count": len(red_flags) if isinstance(red_flags, list) else 1,
        }
    elif decision == "question" and isinstance(q_obj, Mapping):
        active_prompt = {
            "mode": "question",
            "question_id": q_obj.get("fingerprint") or q_obj.get("episode_id"),
            "prompt_text": str(q_obj.get("text") or q_obj.get("prompt_ru") or q_obj.get("prompt") or "")[:300],
            "evidence_level": str(probe.get("evidence_level") or "C1"),
            "red_flags_count": 0,
        }
    else:
        active_prompt = {
            "mode": "silence",
            "reason_ru": str(probe.get("silence_reason") or "Нет срочных сигналов за выбранный день.")[:240],
            "evidence_level": str(probe.get("evidence_level") or "C1"),
            "red_flags_count": 0,
        }

    cards_by_key = {str(c.get("key")): c for c in (today.get("metrics_cards") or []) if isinstance(c, Mapping)}
    steps_card = cards_by_key.get("steps") or {}
    circ_solar = (today.get("circadian") or {}).get("solar") or solar
    focus_summary = today.get("focus_summary") or {}

    return {
        "ok": True,
        "contract_id": _TODAY_TILE_CONTRACT_ID,
        "date": ref_iso,
        "available": db_exists,
        "not_a_diagnosis": True,
        "evidence_level": "C1-C2",
        "sphere_weights": {
            "sensors": int(sc.get("sensors") or 0),
            "notes": int(sc.get("notes") or 0),
            "context": int(sc.get("context") or 0),
            "signals": int(sc.get("signals") or 0),
            "state_kind": str(sphere.get("state_kind") or "buffering"),
            "status_ru": str(sphere.get("status_ru") or ""),
        },
        "freshness_summary": {
            "total_channels": len(compact_channels),
            "observed_today_count": observed_today_cnt,
            "stale_count": stale_cnt,
            "missing_count": missing_cnt,
            "channels": compact_channels,
        },
        "active_prompt": active_prompt,
        "environment_line": _format_environment_line_ru(today.get("environment") or {}),
        "solar_window": {
            "sunrise_local": circ_solar.get("sunrise_local"),
            "sunset_local": circ_solar.get("sunset_local"),
            "daylight_label_ru": circ_solar.get("daylight_label_ru"),
        },
        "weight_steps_c2": {
            "steps_today": steps_card.get("value") if steps_card.get("status") == "observed" else None,
            "steps_source_id": steps_card.get("source_id") if steps_card.get("status") == "observed" else None,
            "sleep_today_minutes": sleep_today_min,
            "sleep_source_id": sleep_today_src,
            "weight_latest_kg": weight_val,
            "weight_latest_date": weight_date,
        },
        "counts": {
            "active_trials_count": int(focus_summary.get("active_trials_count") or 0),
            "day_events_count": int(focus_summary.get("events_count") or 0),
        },
        "latest_sensor_session": today.get("latest_sensor_session"),
        "latest_assessment": today.get("latest_assessment"),
        "hub_route_hint": "/yamir",
    }


def _summarize_series(
    per_day: Mapping[str, tuple[float, str]],
    *,
    days_in_window: int,
    all_sources: set[str],
    unit: str,
) -> dict[str, Any]:
    if not per_day:
        return {
            "observed_days": 0,
            "missing_days": days_in_window,
            "unit": unit,
            "min": None,
            "median": None,
            "max": None,
            "latest_value": None,
            "latest_date": None,
            "primary_source_id": None,
            "distinct_sources": sorted(all_sources),
        }
    ordered_dates = sorted(per_day.keys())
    values = [per_day[d][0] for d in ordered_dates]
    latest_d = ordered_dates[-1]
    latest_v, latest_src = per_day[latest_d]
    return {
        "observed_days": len(values),
        "missing_days": max(0, days_in_window - len(values)),
        "unit": unit,
        "min": round(min(values), 2),
        "median": round(float(median(values)), 2),
        "max": round(max(values), 2),
        "latest_value": round(latest_v, 2),
        "latest_date": latest_d,
        "primary_source_id": latest_src,
        "distinct_sources": sorted(all_sources),
    }


def get_timeline_summary_payload(
    *,
    live_db_path: Path | str | None,
    from_date: str,
    to_date: str,
) -> dict[str, Any]:
    """Privacy-safe aggregated timeline summary (sleep, steps, weight, HRV, RHR, load; mode=ro).

    Strictly excludes raw blood labs, medication names, and personal free-text notes/event titles.
    Never interpolates missing days (`missing != 0`) and never sums distinct step devices together.
    """
    start_d = validate_civil_date_str(from_date)
    end_d = validate_civil_date_str(to_date)
    if start_d > end_d:
        raise ValidationError("from must be <= to")
    days_in_window = (end_d - start_d).days + 1
    if days_in_window > MAX_TIMELINE_DAYS:
        raise ValidationError(f"Date range exceeds maximum {MAX_TIMELINE_DAYS} days")

    start_iso = start_d.isoformat()
    end_iso = end_d.isoformat()

    empty_agg = {
        "sleep_minutes": _summarize_series({}, days_in_window=days_in_window, all_sources=set(), unit="min"),
        "steps": _summarize_series({}, days_in_window=days_in_window, all_sources=set(), unit="count"),
        "weight_kg": _summarize_series({}, days_in_window=days_in_window, all_sources=set(), unit="kg"),
        "hrv_avg_ms": _summarize_series({}, days_in_window=days_in_window, all_sources=set(), unit="ms"),
        "resting_hr_bpm": _summarize_series({}, days_in_window=days_in_window, all_sources=set(), unit="bpm"),
        "comm_deep_work_gap_min": _summarize_series({}, days_in_window=days_in_window, all_sources=set(), unit="min"),
        "muse_sessions_total": 0,
        "day_events_total": 0,
    }
    if live_db_path is None or not str(live_db_path).strip():
        return {
            "ok": True,
            "contract_id": _TIMELINE_SUMMARY_CONTRACT_ID,
            "from": start_iso,
            "to": end_iso,
            "days_in_window": days_in_window,
            "available": False,
            "interpolation": "none",
            "not_a_diagnosis": True,
            "evidence_level": "C2",
            "sources_present": [],
            "aggregates": empty_agg,
            "daily_points": [],
        }

    conn = _open_ro_db(live_db_path)
    if conn is None:
        return {
            "ok": True,
            "contract_id": _TIMELINE_SUMMARY_CONTRACT_ID,
            "from": start_iso,
            "to": end_iso,
            "days_in_window": days_in_window,
            "available": False,
            "interpolation": "none",
            "not_a_diagnosis": True,
            "evidence_level": "C2",
            "sources_present": [],
            "aggregates": empty_agg,
            "daily_points": [],
        }

    families: dict[str, tuple[str, ...]] = {
        "sleep_minutes": _SLEEP_METRICS,
        "steps": _STEPS_METRICS,
        "weight_kg": _WEIGHT_METRICS,
        "hrv_avg_ms": _HRV_METRICS,
        "resting_hr_bpm": _RHR_METRICS,
    }
    all_metric_names = tuple(m for group in families.values() for m in group)
    metric_to_family: dict[str, str] = {m: fam for fam, group in families.items() for m in group}

    per_family_day_sources: dict[str, dict[str, dict[str, tuple[float, str]]]] = {
        fam: defaultdict(dict) for fam in families
    }
    family_sources: dict[str, set[str]] = {fam: set() for fam in families}
    all_sources_seen: set[str] = set()
    comm_by_day: dict[str, tuple[float, str]] = {}
    muse_count_by_day: dict[str, int] = {}
    events_count_by_day: dict[str, int] = {}

    try:
        if _table_exists(conn, "health_daily_metrics"):
            placeholders = ",".join("?" for _ in all_metric_names)
            rows = conn.execute(
                f"""
                SELECT date, metric_name, value, source_id, available_at
                FROM health_daily_metrics
                WHERE date >= ? AND date <= ?
                  AND metric_name IN ({placeholders})
                  AND value IS NOT NULL
                  AND {_OBSERVED_DAILY_SQL}
                ORDER BY date ASC, available_at ASC, source_id ASC
                """,
                (start_iso, end_iso, *all_metric_names),
            ).fetchall()
            for r in rows:
                val = _safe_float(r["value"])
                if val is None or val < 0:
                    continue
                m_name = str(r["metric_name"])
                fam = metric_to_family.get(m_name)
                if not fam:
                    continue
                if fam == "sleep_minutes" and m_name == "sleep_hours" and val <= 24.0:
                    val = val * 60.0
                d_str = str(r["date"])
                src = str(r["source_id"] or "unknown")
                avail = str(r["available_at"] or "")
                family_sources[fam].add(src)
                all_sources_seen.add(src)
                prev = per_family_day_sources[fam][d_str].get(src)
                if prev is None or avail >= prev[1]:
                    per_family_day_sources[fam][d_str][src] = (val, avail)

        if _table_exists(conn, "comm_metabolism_daily"):
            for r in conn.execute(
                """
                SELECT date, deep_work_max_gap_min
                FROM comm_metabolism_daily
                WHERE date >= ? AND date <= ?
                  AND deep_work_max_gap_min IS NOT NULL
                  AND deep_work_max_gap_min > 0
                ORDER BY date ASC
                """,
                (start_iso, end_iso),
            ).fetchall():
                val = _safe_float(r["deep_work_max_gap_min"])
                if val is not None and val > 0:
                    comm_by_day[str(r["date"])] = (val, "tg_z8")
                    all_sources_seen.add("tg_z8")

        if _table_exists(conn, "muse_sessions"):
            for r in conn.execute(
                """
                SELECT date, COUNT(*) AS cnt
                FROM muse_sessions
                WHERE date >= ? AND date <= ?
                GROUP BY date
                ORDER BY date ASC
                """,
                (start_iso, end_iso),
            ).fetchall():
                cnt = int(r["cnt"] or 0)
                if cnt > 0:
                    muse_count_by_day[str(r["date"])] = cnt
                    all_sources_seen.add("muse_athena")

        if _table_exists(conn, "yamir_day_events"):
            for r in conn.execute(
                """
                SELECT date, COUNT(*) AS cnt
                FROM yamir_day_events
                WHERE date >= ? AND date <= ?
                GROUP BY date
                ORDER BY date ASC
                """,
                (start_iso, end_iso),
            ).fetchall():
                cnt = int(r["cnt"] or 0)
                if cnt > 0:
                    events_count_by_day[str(r["date"])] = cnt
    finally:
        conn.close()

    # Select single primary source per day by precedence (NEVER sum distinct devices!)
    chosen_by_family: dict[str, dict[str, tuple[float, str]]] = {fam: {} for fam in families}
    for fam, day_map in per_family_day_sources.items():
        for d_str, src_map in day_map.items():
            best_src = min(src_map.keys(), key=lambda s: (_pick_source_rank(s), s))
            chosen_by_family[fam][d_str] = (src_map[best_src][0], best_src)

    observed_dates = sorted(
        set().union(
            *(set(m.keys()) for m in chosen_by_family.values()),
            set(comm_by_day.keys()),
            set(muse_count_by_day.keys()),
            set(events_count_by_day.keys()),
        )
    )
    daily_points: list[dict[str, Any]] = []
    for d_str in observed_dates:
        sl = chosen_by_family["sleep_minutes"].get(d_str)
        st = chosen_by_family["steps"].get(d_str)
        wt = chosen_by_family["weight_kg"].get(d_str)
        hv = chosen_by_family["hrv_avg_ms"].get(d_str)
        rh = chosen_by_family["resting_hr_bpm"].get(d_str)
        cm = comm_by_day.get(d_str)
        daily_points.append(
            {
                "date": d_str,
                "sleep_minutes": round(sl[0], 1) if sl else None,
                "steps": int(round(st[0])) if st else None,
                "steps_source_id": st[1] if st else None,
                "weight_kg": round(wt[0], 2) if wt else None,
                "hrv_avg_ms": round(hv[0], 1) if hv else None,
                "resting_hr_bpm": round(rh[0], 1) if rh else None,
                "comm_deep_work_gap_min": round(cm[0], 1) if cm else None,
                "muse_sessions_count": muse_count_by_day.get(d_str),
                "day_events_count": events_count_by_day.get(d_str),
            }
        )

    return {
        "ok": True,
        "contract_id": _TIMELINE_SUMMARY_CONTRACT_ID,
        "from": start_iso,
        "to": end_iso,
        "days_in_window": days_in_window,
        "available": True,
        "interpolation": "none",
        "not_a_diagnosis": True,
        "evidence_level": "C2",
        "sources_present": sorted(all_sources_seen),
        "aggregates": {
            "sleep_minutes": _summarize_series(
                chosen_by_family["sleep_minutes"],
                days_in_window=days_in_window,
                all_sources=family_sources["sleep_minutes"],
                unit="min",
            ),
            "steps": _summarize_series(
                chosen_by_family["steps"],
                days_in_window=days_in_window,
                all_sources=family_sources["steps"],
                unit="count",
            ),
            "weight_kg": _summarize_series(
                chosen_by_family["weight_kg"],
                days_in_window=days_in_window,
                all_sources=family_sources["weight_kg"],
                unit="kg",
            ),
            "hrv_avg_ms": _summarize_series(
                chosen_by_family["hrv_avg_ms"],
                days_in_window=days_in_window,
                all_sources=family_sources["hrv_avg_ms"],
                unit="ms",
            ),
            "resting_hr_bpm": _summarize_series(
                chosen_by_family["resting_hr_bpm"],
                days_in_window=days_in_window,
                all_sources=family_sources["resting_hr_bpm"],
                unit="bpm",
            ),
            "comm_deep_work_gap_min": _summarize_series(
                comm_by_day,
                days_in_window=days_in_window,
                all_sources={"tg_z8"} if comm_by_day else set(),
                unit="min",
            ),
            "muse_sessions_total": sum(muse_count_by_day.values()),
            "day_events_total": sum(events_count_by_day.values()),
        },
        "daily_points": daily_points,
    }
