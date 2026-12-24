"""YAMIR 2.0 Slice Y2.3 — Multilayer Day Timeline (`00:00..23:59`) & Deterministic Day Synthesis («Сцепка дня»).

Design & security invariants:
- Pure Python stdlib, 0 LLM tokens (deterministic, auditable co-occurrence mining).
- Evidence level strictly `C2` (single-day co-occurrence within ±90 min — NEVER phrased as causal proof or diagnosis).
- `not_a_diagnosis = True` on every payload and persisted record.
- All GET/read helpers open SQLite strictly in `mode=ro` + `PRAGMA query_only=ON`.
- All writes validate `live_db_path` against symlink/path traversal, use `BEGIN IMMEDIATE`, and enforce `0600`.
- Default schedule: `08:45` next morning for yesterday (`mode='next_morning'`), once night sleep and morning
  Withings weigh-in have landed; also supports `same_evening` (`21:15`) per `yamir_user_prefs`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Mapping, Sequence

from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_activity import (
    DEFAULT_QUICK_TAGS,
    get_yamir_user_prefs_ro,
    log_yamir_activity,
    validate_no_symlink_health_db_path,
)
from .yamir_body import compute_personal_baselines
from .yamir_environment import load_home_presence_timeline_ro, validate_civil_date_str
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_lab_engine import compute_solar_day, create_hub_trial
from .yamir_probe import detect_nocturnal_hr_fragmentation, step_minutes_ro, validate_safe_health_db_path
from .yamir_runtime_config import get_yamir_host_profile
from .yamir_sleep_analysis import analyze_night_sleep_ro, format_sleep_context_for_synthesis

QUICK_TAG_LABELS_RU: dict[str, str] = {
    **{
        "stress_work": "Рабочая нагрузка",
        "food_caffeine": "Еда / Кофе",
        "movement": "Движение",
        "sleep_context": "Сон",
        "environment": "Среда",
        "neem_balance": "NEEM · баланс",
        "neem_appetite": "NEEM · аппетит",
        "commute_walk": "Шёл пешком / дорога",
        "workout": "Нагрузка / спорт",
        "stress_call": "Созвон / стресс",
        "caffeine": "Кофеин",
        "late_sleep": "Поздно лёг",
        "unexplained": "Причина неясна",
        "other": "Другое",
    },
    **{str(t["key"]): str(t["label_ru"]) for t in DEFAULT_QUICK_TAGS},
}

_LOCATION_LABELS_RU: dict[str, str] = {
    "home": "дома",
    "work": "на работе",
    "outside": "в дороге / на улице",
    "unknown": "место не указано",
}

_RECOVERY_MUSE_TOKENS: tuple[str, ...] = (
    "breath",
    "dmn",
    "medit",
    "rest",
    "calm",
    "relax",
    "sleep",
    "recovery",
    "сброс",
    "дыхан",
    "отдых",
    "пауза",
    "восстанов",
)

_AWAY_LOCATION_HINTS: tuple[str, ...] = (
    "офис",
    "office",
    "работа",
    "work",
    "переговор",
    "бц ",
    "клиник",
    "больниц",
    "зал",
    "фитнес",
    "ресторан",
    "кафе",
    "аэропорт",
    "вокзал",
    "дорог",
)

_ONLINE_OR_HOME_HINTS: tuple[str, ...] = (
    "дом",
    "home",
    "zoom",
    "meet",
    "teams",
    "онлайн",
    "online",
    "телемост",
    "telemost",
    "telegram",
    "http://",
    "https://",
)

ALLOWED_SYNTHESIS_MODES: frozenset[str] = frozenset({"next_morning", "same_evening", "manual"})
CO_OCCURRENCE_WINDOW_MIN = 90
MAX_HR_POINTS_PER_DAY = 288

_LAYER_LABELS_RU: dict[str, str] = {
    "physiology": "Физиология",
    "environment": "Среда и свет",
    "calendar": "Календарь",
    "tags": "1-тап теги",
    "brain": "Мозг и приборы",
}

_COG_ASSESSMENT_LABELS_RU: dict[str, str] = {
    "pvt_60s": "PVT-Lite",
    "go_no_go_60s": "Go / No-Go",
    "dsst_60s": "DSST-Lite",
    "kss_clarity": "Шкала ясности",
    "breath_hrr": "Восстановление ЧСС",
}


def ensure_day_synthesis_schema(conn: sqlite3.Connection) -> None:
    """Create `yamir_day_syntheses` table idempotently."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yamir_day_syntheses (
            date TEXT PRIMARY KEY,
            generated_at TEXT NOT NULL,
            mode TEXT NOT NULL,
            headline_ru TEXT NOT NULL,
            layers_present_json TEXT NOT NULL,
            co_occurrences_json TEXT NOT NULL,
            hypothesis_drafts_json TEXT NOT NULL,
            day_analysis_json TEXT,
            deep_analysis_json TEXT,
            evidence_level TEXT NOT NULL DEFAULT 'C2',
            not_a_diagnosis INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(yamir_day_syntheses)").fetchall()}
    if "day_analysis_json" not in cols:
        conn.execute("ALTER TABLE yamir_day_syntheses ADD COLUMN day_analysis_json TEXT")
    if "deep_analysis_json" not in cols:
        conn.execute("ALTER TABLE yamir_day_syntheses ADD COLUMN deep_analysis_json TEXT")


def _open_ro(live_db_path: Path | str) -> sqlite3.Connection | None:
    resolved = validate_no_symlink_health_db_path(live_db_path)
    if not resolved.is_file():
        return None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
            (table_name,),
        ).fetchone()
        is not None
    )


_ALLOWED_INSPECT_TABLES: frozenset[str] = frozenset(
    {
        "health_daily_metrics",
        "health_hr_minutes",
        "health_blood_pressure",
        "environment_snapshots",
        "home_presence_snapshots",
        "outdoor_weather_snapshots",
        "yamir_day_events",
        "yamir_hub_observations",
        "muse_sessions",
        "sensor_sessions",
        "cognitive_assessments",
        "yamir_day_syntheses",
    }
)


def _table_cols(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if table_name not in _ALLOWED_INSPECT_TABLES:
        raise ValidationError(f"Disallowed table inspection target: {table_name!r}")
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _iso_to_local_hhmm_and_min(raw_iso: str | None, tz_offset_minutes: int) -> tuple[str | None, int | None]:
    if not raw_iso or not isinstance(raw_iso, str):
        return None, None
    s = raw_iso.strip()
    if len(s) == 5 and s[2] == ":" and s[:2].isdigit() and s[3:5].isdigit():
        hh, mm = int(s[:2]), int(s[3:5])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return s, hh * 60 + mm
        return None, None
    try:
        iso_norm = s[:-1] + "+00:00" if s.endswith("Z") else s
        dt = datetime.fromisoformat(iso_norm)
        tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
        if dt.tzinfo is not None:
            loc = dt.astimezone(tz)
        else:
            loc = dt
        return f"{loc.hour:02d}:{loc.minute:02d}", loc.hour * 60 + loc.minute
    except ValueError:
        return None, None


def _hhmm_to_min(raw_hhmm: str | None) -> int | None:
    if not raw_hhmm or not isinstance(raw_hhmm, str):
        return None
    s = raw_hhmm.strip()
    if len(s) >= 5 and s[2] == ":" and s[:2].isdigit() and s[3:5].isdigit():
        hh, mm = int(s[:2]), int(s[3:5])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh * 60 + mm
    return None


def _read_daily_metrics_for_date(conn: sqlite3.Connection, date_iso: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not _table_exists(conn, "health_daily_metrics"):
        return out
    cols = _table_cols(conn, "health_daily_metrics")
    val_col = "value" if "value" in cols else ("value_num" if "value_num" in cols else None)
    if val_col is None or "metric_name" not in cols:
        return out
    rows = conn.execute(
        f"""
        SELECT metric_name, {val_col} AS val_num, unit, source_id, available_at
        FROM health_daily_metrics
        WHERE date = ? AND {val_col} IS NOT NULL
        ORDER BY available_at DESC
        """,
        (date_iso,),
    ).fetchall()
    for r in rows:
        m = str(r["metric_name"] or "").strip()
        if m and m not in out:
            out[m] = {
                "value": round(float(r["val_num"]), 2),
                "unit": str(r["unit"] or ""),
                "source_id": str(r["source_id"] or ""),
                "available_at": str(r["available_at"] or ""),
            }
    return out


def _extract_sleep_hours(metrics: Mapping[str, Mapping[str, Any]]) -> float | None:
    for min_key in ("sleep_duration_minutes", "sleep_minutes_asleep", "sleep_minutes"):
        if min_key in metrics:
            return round(float(metrics[min_key]["value"]) / 60.0, 2)
    if "sleep_hours" in metrics:
        return round(float(metrics["sleep_hours"]["value"]), 2)
    return None


def _extract_weight_kg(metrics: Mapping[str, Mapping[str, Any]]) -> float | None:
    for k in ("weight_kg", "body_weight_kg", "body_mass_kg"):
        if k in metrics:
            return round(float(metrics[k]["value"]), 2)
    return None


def build_multilayer_day_timeline(
    live_db_path: Path | str,
    target_date: str | date,
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Assemble 5 synchronized 00:00..23:59 timeline layers for one civil day (`mode=ro`)."""
    d_obj = target_date if isinstance(target_date, date) else validate_civil_date_str(str(target_date))
    date_iso = d_obj.isoformat()
    next_date_iso = (d_obj + timedelta(days=1)).isoformat()

    prefs = get_yamir_user_prefs_ro(live_db_path)
    loc = prefs.get("location") if isinstance(prefs.get("location"), Mapping) else {}
    raw_lat = prefs.get("lat") if prefs.get("lat") is not None else loc.get("lat")
    raw_lon = prefs.get("lon") if prefs.get("lon") is not None else loc.get("lon")
    host_prof = get_yamir_host_profile()
    lat = float(raw_lat if raw_lat is not None else host_prof.default_lat)
    lon = float(raw_lon if raw_lon is not None else host_prof.default_lon)
    city_ru = str(prefs.get("city_ru") or loc.get("city_ru") or host_prof.default_city_ru)

    solar = compute_solar_day(
        d_obj,
        lat=lat,
        lon=lon,
        tz_offset_minutes=int(tz_offset_minutes),
        city_ru=city_ru,
    )

    hr_points: list[dict[str, Any]] = []
    raw_hr_for_nocturnal: list[tuple[str, datetime, float]] = []
    step_points: list[dict[str, Any]] = []
    minute_steps: dict[int, float] = {}
    hr_minutes: set[int] = set()
    bp_points: list[dict[str, Any]] = []
    daily_metrics: dict[str, dict[str, Any]] = {}
    next_morning_metrics: dict[str, dict[str, Any]] = {}
    sleep_analysis: dict[str, Any] = {"available": False, "date": date_iso, "quality_status": "missing"}
    next_night_sleep_analysis: dict[str, Any] = {"available": False, "date": next_date_iso, "quality_status": "missing"}
    indoor_points: list[dict[str, Any]] = []
    humidifier_on_epochs: list[float] = []
    humidifier_on_minutes: list[int] = []
    outdoor_points: list[dict[str, Any]] = []
    calendar_events: list[dict[str, Any]] = []
    tag_observations: list[dict[str, Any]] = []
    taken_intakes: list[dict[str, Any]] = []
    muse_sessions: list[dict[str, Any]] = []
    sensor_sessions: list[dict[str, Any]] = []
    cognitive_assessments: list[dict[str, Any]] = []
    tz_local = timezone(timedelta(minutes=int(tz_offset_minutes)))

    conn = _open_ro(live_db_path)
    try:
        if conn is not None:
            daily_metrics = _read_daily_metrics_for_date(conn, date_iso)
            next_morning_metrics = _read_daily_metrics_for_date(conn, next_date_iso)
            try:
                sleep_analysis = analyze_night_sleep_ro(conn, date_iso, tz_offset_minutes=int(tz_offset_minutes))
            except Exception:
                pass
            try:
                next_night_sleep_analysis = analyze_night_sleep_ro(conn, next_date_iso, tz_offset_minutes=int(tz_offset_minutes))
            except Exception:
                pass

            # 1. Physiology: intraday HR + BP
            if _table_exists(conn, "health_hr_minutes"):
                raw_hr = conn.execute(
                    """
                    SELECT minute_iso, bpm, source_id
                    FROM health_hr_minutes
                    WHERE date = ?
                    ORDER BY minute_iso ASC
                    """,
                    (date_iso,),
                ).fetchall()
                for r in raw_hr:
                    raw_iso = str(r["minute_iso"] or "").strip()
                    if raw_iso:
                        norm_iso = raw_iso[:-1] + "+00:00" if raw_iso.endswith("Z") else raw_iso
                        try:
                            dt_p = datetime.fromisoformat(norm_iso)
                            dt_loc = dt_p.replace(tzinfo=tz_local) if dt_p.tzinfo is None else dt_p.astimezone(tz_local)
                            if dt_loc.date() == d_obj:
                                hr_minutes.add(dt_loc.hour * 60 + dt_loc.minute)
                            if 0 <= dt_loc.hour < 5:
                                raw_hr_for_nocturnal.append((date_iso, dt_loc, float(r["bpm"])))
                        except ValueError:
                            pass
                # Downsample to 5-min buckets if > MAX_HR_POINTS_PER_DAY
                if len(raw_hr) > MAX_HR_POINTS_PER_DAY:
                    buckets: dict[int, list[float]] = {}
                    bucket_src: dict[int, str] = {}
                    for r in raw_hr:
                        _, m_day = _iso_to_local_hhmm_and_min(str(r["minute_iso"] or ""), tz_offset_minutes)
                        if m_day is None:
                            continue
                        b_key = (m_day // 5) * 5
                        buckets.setdefault(b_key, []).append(float(r["bpm"]))
                        bucket_src.setdefault(b_key, str(r["source_id"] or ""))
                    for b_min in sorted(buckets.keys()):
                        vals = buckets[b_min]
                        hr_points.append(
                            {
                                "time_local": f"{b_min // 60:02d}:{b_min % 60:02d}",
                                "minute_of_day": b_min,
                                "bpm": round(sum(vals) / len(vals), 1),
                                "source_id": bucket_src[b_min],
                            }
                        )
                else:
                    for r in raw_hr:
                        hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["minute_iso"] or ""), tz_offset_minutes)
                        if hhmm is None or m_day is None:
                            continue
                        hr_points.append(
                            {
                                "time_local": hhmm,
                                "minute_of_day": m_day,
                                "bpm": round(float(r["bpm"]), 1),
                                "source_id": str(r["source_id"] or ""),
                            }
                        )

            if _table_exists(conn, "health_step_intervals"):
                step_buckets: dict[int, float] = {}
                minute_steps = step_minutes_ro(conn, date_iso, tz_offset_minutes, confirmed_only=True)
                for m_day, qty in step_minutes_ro(conn, date_iso, tz_offset_minutes).items():
                    b_min = (m_day // 15) * 15
                    step_buckets[b_min] = step_buckets.get(b_min, 0.0) + qty
                for b_min in sorted(step_buckets.keys()):
                    st_val = int(round(step_buckets[b_min]))
                    step_points.append({
                        "time_local": f"{b_min // 60:02d}:{b_min % 60:02d}",
                        "minute_of_day": b_min, "steps": st_val,
                        "observed_minutes": sum(m in minute_steps for m in range(b_min, b_min + 15)),
                    })

            if _table_exists(conn, "health_blood_pressure"):
                for r in conn.execute(
                    """
                    SELECT measured_at, systolic_mmhg, diastolic_mmhg, pulse_bpm, source_id
                    FROM health_blood_pressure
                    WHERE date = ?
                    ORDER BY measured_at ASC
                    """,
                    (date_iso,),
                ).fetchall():
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["measured_at"] or ""), tz_offset_minutes)
                    bp_points.append(
                        {
                            "time_local": hhmm or "09:00",
                            "minute_of_day": m_day if m_day is not None else 540,
                            "systolic_mmhg": round(float(r["systolic_mmhg"]), 0),
                            "diastolic_mmhg": round(float(r["diastolic_mmhg"]), 0),
                            "pulse_bpm": round(float(r["pulse_bpm"]), 0) if r["pulse_bpm"] is not None else None,
                            "source_id": str(r["source_id"] or ""),
                        }
                    )

            # 2. Environment: indoor HA snapshots + outdoor weather snapshots
            if _table_exists(conn, "environment_snapshots"):
                env_cols = _table_cols(conn, "environment_snapshots")
                date_col = "date" if "date" in env_cols else None
                prec_clause = " AND LOWER(COALESCE(exposure_precision, 'room_sensor')) != 'city_outdoor'" if "exposure_precision" in env_cols else ""
                date_pred = "date = ?" if date_col else "substr(observed_at, 1, 10) = ?"
                env_rows = conn.execute(
                    f"SELECT observed_at, room, sensor_kind, value_num, unit FROM environment_snapshots WHERE {date_pred} AND value_num IS NOT NULL{prec_clause} ORDER BY observed_at ASC LIMIT 5000",
                    (date_iso,),
                ).fetchall()
                prev_iso = (d_obj - timedelta(days=1)).isoformat()
                if "value_text" in env_cols and "entity_id" in env_cols:
                    hum_rows = list(
                        reversed(
                            conn.execute(
                                f"""
                                SELECT observed_at
                                FROM environment_snapshots
                                WHERE {'date >= ? AND date <= ?' if date_col else 'substr(observed_at, 1, 10) >= ? AND substr(observed_at, 1, 10) <= ?'}
                                  AND sensor_kind = 'climate_mode'
                                  AND LOWER(COALESCE(value_text, '')) = 'on'
                                  AND (LOWER(entity_id) LIKE 'humidifier.%' OR LOWER(entity_id) LIKE '%uvlazhn%')
                                ORDER BY observed_at DESC
                                LIMIT 2000
                                """,
                                (prev_iso, date_iso),
                            ).fetchall()
                        )
                    )
                    for hr_r in hum_rows:
                        h_raw = str(hr_r["observed_at"] or "").strip()
                        if not h_raw:
                            continue
                        h_norm = h_raw[:-1] + "+00:00" if h_raw.endswith("Z") else h_raw
                        try:
                            h_dt = datetime.fromisoformat(h_norm)
                            if h_dt.tzinfo is None:
                                h_dt = h_dt.replace(tzinfo=timezone.utc)
                            humidifier_on_epochs.append(h_dt.timestamp())
                            h_loc = h_dt.astimezone(tz_local)
                            if h_loc.date().isoformat() == date_iso:
                                humidifier_on_minutes.append(h_loc.hour * 60 + h_loc.minute)
                        except ValueError:
                            continue
                for r in env_rows:
                    obs_raw = str(r["observed_at"] or "")
                    hhmm, m_day = _iso_to_local_hhmm_and_min(obs_raw, tz_offset_minutes)
                    rm_str = str(r["room"] or "home")
                    if hhmm is None or m_day is None or rm_str.strip().lower() in ("outdoor", "outside", "street", "city_outdoor"):
                        continue
                    try:
                        raw_vf = float(r["value_num"])
                    except (TypeError, ValueError):
                        continue
                    s_kind = str(r["sensor_kind"] or "")
                    if not math.isfinite(raw_vf) or (s_kind.lower() == "co2" and not (0.0 < raw_vf <= 10000.0)):
                        continue
                    v_num = round(raw_vf, 2)
                    pt_obj: dict[str, Any] = {
                        "time_local": hhmm,
                        "minute_of_day": m_day,
                        "room": rm_str,
                        "sensor_kind": s_kind,
                        "value_num": v_num,
                        "unit": str(r["unit"] or ""),
                    }
                    if s_kind.lower() == "pm25" and v_num >= 20.0 and humidifier_on_epochs:
                        obs_norm = obs_raw[:-1] + "+00:00" if obs_raw.endswith("Z") else obs_raw
                        try:
                            pm_dt = datetime.fromisoformat(obs_norm)
                            if pm_dt.tzinfo is None:
                                pm_dt = pm_dt.replace(tzinfo=timezone.utc)
                            pm_ep = pm_dt.timestamp()
                            if any(-15.0 <= (pm_ep - h_ep) / 60.0 <= 60.0 for h_ep in humidifier_on_epochs):
                                pt_obj["humidifier_artifact_likely"] = True
                        except ValueError:
                            pass
                    indoor_points.append(pt_obj)

            if _table_exists(conn, "outdoor_weather_snapshots"):
                ow_cols = _table_cols(conn, "outdoor_weather_snapshots")
                t_col = "temperature_c" if "temperature_c" in ow_cols else ("temp_c" if "temp_c" in ow_cols else "NULL")
                cc_col = "cloud_cover_pct" if "cloud_cover_pct" in ow_cols else "NULL"
                city_col = "city_ru" if "city_ru" in ow_cols else "''"
                for r in conn.execute(
                    f"""
                    SELECT observed_at, {city_col} AS city_ru, {t_col} AS temp_c,
                           humidity_pct, pressure_hpa, {cc_col} AS cloud_cover_pct
                    FROM outdoor_weather_snapshots
                    WHERE date = ?
                    ORDER BY observed_at ASC
                    LIMIT 96
                    """,
                    (date_iso,),
                ).fetchall():
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["observed_at"] or ""), tz_offset_minutes)
                    if hhmm is None or m_day is None:
                        continue
                    outdoor_points.append(
                        {
                            "time_local": hhmm,
                            "minute_of_day": m_day,
                            "city_ru": str(r["city_ru"] or ""),
                            "temperature_c": round(float(r["temp_c"]), 1) if r["temp_c"] is not None else None,
                            "humidity_pct": round(float(r["humidity_pct"]), 0) if r["humidity_pct"] is not None else None,
                            "pressure_hpa": round(float(r["pressure_hpa"]), 1) if r["pressure_hpa"] is not None else None,
                            "cloud_cover_pct": round(float(r["cloud_cover_pct"]), 0) if r["cloud_cover_pct"] is not None else None,
                        }
                    )

            # 3. Calendar: yamir_day_events
            if _table_exists(conn, "yamir_day_events"):
                ev_cols = _table_cols(conn, "yamir_day_events")
                has_all_day = "all_day" in ev_cols
                has_location = "location" in ev_cols
                sel_all_day = "all_day" if has_all_day else "0 AS all_day"
                sel_location = "location" if has_location else "NULL AS location"
                for r in conn.execute(
                    f"""
                    SELECT event_id, start_local, end_local, title, category, source, {sel_all_day}, {sel_location}
                    FROM yamir_day_events
                    WHERE date = ?
                    ORDER BY COALESCE(start_local, '08:00') ASC
                    LIMIT 64
                    """,
                    (date_iso,),
                ).fetchall():
                    st_l = str(r["start_local"] or "").strip() or None
                    en_l = str(r["end_local"] or "").strip() or None
                    m_st = _hhmm_to_min(st_l)
                    m_en = _hhmm_to_min(en_l)
                    calendar_events.append(
                        {
                            "event_id": str(r["event_id"]),
                            "time_local": st_l or "08:00",
                            "end_local": en_l,
                            "minute_of_day": m_st if m_st is not None else 480,
                            "end_minute_of_day": m_en,
                            "title": str(r["title"] or ""),
                            "category": str(r["category"] or "personal"),
                            "source": str(r["source"] or "manual"),
                            "location": str(r["location"]).strip() if r["location"] else None,
                            "all_day": bool(r["all_day"]),
                        }
                    )

            # 4. Tags: yamir_hub_observations
            if _table_exists(conn, "yamir_hub_observations"):
                obs_cols = _table_cols(conn, "yamir_hub_observations")
                ts_expr = "COALESCE(observed_at, created_at)" if "observed_at" in obs_cols else "created_at"
                loc_expr = "location_context" if "location_context" in obs_cols else "NULL AS location_context"
                ep_expr = "episode_id" if "episode_id" in obs_cols else "NULL AS episode_id"
                for r in conn.execute(
                    f"""
                    SELECT obs_id, tag, energy_score, note, {loc_expr}, {ep_expr}, {ts_expr} AS ts_val
                    FROM yamir_hub_observations
                    WHERE date = ?
                    ORDER BY ts_val ASC
                    LIMIT 120
                    """,
                    (date_iso,),
                ).fetchall():
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["ts_val"] or ""), tz_offset_minutes)
                    tag_key = str(r["tag"] or "other")
                    loc_val = str(r["location_context"]).strip().lower() if r["location_context"] else None
                    tag_observations.append(
                        {
                            "obs_id": str(r["obs_id"]),
                            "time_local": hhmm or "12:00",
                            "minute_of_day": m_day if m_day is not None else 720,
                            "tag": tag_key,
                            "tag_label_ru": QUICK_TAG_LABELS_RU.get(tag_key, tag_key),
                            "energy_score": int(r["energy_score"]) if r["energy_score"] is not None else None,
                            "note": str(r["note"]) if r["note"] else None,
                            "location_context": loc_val,
                            "location_label_ru": _LOCATION_LABELS_RU.get(loc_val or "unknown") if loc_val else None,
                            "episode_id": str(r["episode_id"]) if r["episode_id"] else None,
                        }
                    )

            # 4b. Taken body interventions (supplements/habits) logged for this day
            if _table_exists(conn, "body_intervention_logs") and _table_exists(conn, "body_interventions"):
                for r in conn.execute(
                    """
                    SELECT l.item_id, l.slot, l.logged_at, b.name
                    FROM body_intervention_logs l
                    INNER JOIN body_interventions b ON b.item_id = l.item_id
                    WHERE l.local_date = ? AND l.status = 'taken'
                    ORDER BY l.logged_at ASC
                    LIMIT 32
                    """,
                    (date_iso,),
                ).fetchall():
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["logged_at"] or ""), tz_offset_minutes)
                    slot_s = str(r["slot"] or "evening")
                    # If logged on a different civil date (e.g. morning catch-up for yesterday), place by slot
                    logged_str = str(r["logged_at"] or "")
                    logged_same_day = False
                    if logged_str:
                        try:
                            l_norm = logged_str[:-1] + "+00:00" if logged_str.endswith("Z") else logged_str
                            l_dt = datetime.fromisoformat(l_norm)
                            l_loc = l_dt.replace(tzinfo=tz_local) if l_dt.tzinfo is None else l_dt.astimezone(tz_local)
                            logged_same_day = l_loc.date().isoformat() == date_iso
                        except ValueError:
                            logged_same_day = False
                    if not logged_same_day or m_day is None:
                        slot_defaults = {"morning": (9 * 60, "09:00"), "with_food": (13 * 60, "13:00"), "evening": (21 * 60, "21:00")}
                        m_day, hhmm = slot_defaults.get(slot_s.lower(), (19 * 60, "19:00"))
                    taken_intakes.append(
                        {
                            "item_id": str(r["item_id"]),
                            "name": str(r["name"] or r["item_id"]),
                            "slot": slot_s,
                            "time_local": hhmm or "19:00",
                            "minute_of_day": int(m_day),
                        }
                    )

            # 5. Brain & Devices: Muse + Sensor sessions + Cognitive assessments
            if _table_exists(conn, "muse_sessions"):
                ms_cols = _table_cols(conn, "muse_sessions")
                preset_sel = "preset" if "preset" in ms_cols else "'' AS preset"
                ended_sel = "ended_at" if "ended_at" in ms_cols else "NULL AS ended_at"
                for r in conn.execute(
                    f"""
                    SELECT session_id, label, {preset_sel}, started_at, {ended_sel}, duration_seconds,
                           eeg_coverage_pct, optics_samples
                    FROM muse_sessions
                    WHERE date = ?
                    ORDER BY started_at ASC
                    LIMIT 32
                    """,
                    (date_iso,),
                ).fetchall():
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["started_at"] or ""), tz_offset_minutes)
                    dur_min = round(float(r["duration_seconds"] or 0.0) / 60.0, 1)
                    end_hhmm, end_m = _iso_to_local_hhmm_and_min(str(r["ended_at"] or ""), tz_offset_minutes)
                    start_m = m_day if m_day is not None else 720
                    if end_m is None:
                        end_m = min(1439, start_m + max(1, int(round(dur_min))))
                        end_hhmm = f"{end_m // 60:02d}:{end_m % 60:02d}"
                    lbl_txt = str(r["label"] or "сессия")
                    preset_txt = str(r["preset"] or "")
                    muse_sessions.append(
                        {
                            "session_id": str(r["session_id"]),
                            "time_local": hhmm or "12:00",
                            "end_time_local": end_hhmm,
                            "minute_of_day": start_m,
                            "end_minute_of_day": end_m,
                            "label": lbl_txt,
                            "preset": preset_txt,
                            "role": _classify_muse_session_role(template_id=preset_txt, label=lbl_txt),
                            "duration_min": dur_min,
                            "eeg_coverage_pct": round(float(r["eeg_coverage_pct"]), 1) if r["eeg_coverage_pct"] is not None else None,
                            "has_optics": int(r["optics_samples"] or 0) > 0,
                        }
                    )

            if _table_exists(conn, "sensor_sessions"):
                ss_cols = _table_cols(conn, "sensor_sessions")
                label_sel = "label" if "label" in ss_cols else "'' AS label"
                tpl_sel = "template_id" if "template_id" in ss_cols else "'' AS template_id"
                end_sel = "ended_at" if "ended_at" in ss_cols else "NULL AS ended_at"
                clean_sel = "clean_pct" if "clean_pct" in ss_cols else "NULL AS clean_pct"
                trial_sel = "trial_id" if "trial_id" in ss_cols else "NULL AS trial_id"
                sum_sel = "summary_json" if "summary_json" in ss_cols else "NULL AS summary_json"
                for r in conn.execute(
                    f"""
                    SELECT session_id, device_family, started_at, {end_sel}, duration_seconds,
                           {label_sel}, {tpl_sel}, {clean_sel}, {trial_sel}, {sum_sel}
                    FROM sensor_sessions
                    WHERE date = ?
                    ORDER BY started_at ASC
                    LIMIT 32
                    """,
                    (date_iso,),
                ).fetchall():
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["started_at"] or ""), tz_offset_minutes)
                    dur_min = round(float(r["duration_seconds"] or 0.0) / 60.0, 1)
                    end_hhmm, end_m = _iso_to_local_hhmm_and_min(str(r["ended_at"] or ""), tz_offset_minutes)
                    start_m = m_day if m_day is not None else 720
                    if end_m is None:
                        end_m = min(1439, start_m + max(1, int(round(dur_min))))
                        end_hhmm = f"{end_m // 60:02d}:{end_m % 60:02d}"
                    tpl_txt = str(r["template_id"] or "")
                    lbl_txt = str(r["label"] or "")
                    summary_obj: dict[str, Any] = {}
                    if r["summary_json"]:
                        try:
                            parsed_s = json.loads(str(r["summary_json"]))
                            if isinstance(parsed_s, dict):
                                summary_obj = parsed_s
                        except ValueError:
                            pass
                    sensor_sessions.append(
                        {
                            "session_id": str(r["session_id"]),
                            "device_family": str(r["device_family"] or ""),
                            "time_local": hhmm or "12:00",
                            "end_time_local": end_hhmm,
                            "minute_of_day": start_m,
                            "end_minute_of_day": end_m,
                            "duration_min": dur_min,
                            "label": lbl_txt,
                            "template_id": tpl_txt,
                            "clean_pct": round(float(r["clean_pct"]), 1) if r["clean_pct"] is not None else None,
                            "trial_id": str(r["trial_id"]) if r["trial_id"] else None,
                            "summary": summary_obj,
                            "role": _classify_muse_session_role(template_id=tpl_txt, label=lbl_txt),
                        }
                    )

            if _table_exists(conn, "cognitive_assessments"):
                ca_cols = _table_cols(conn, "cognitive_assessments")
                ts_col = (
                    "measured_at"
                    if "measured_at" in ca_cols
                    else ("completed_at" if "completed_at" in ca_cols else ("recorded_at" if "recorded_at" in ca_cols else "date"))
                )
                kind_col = (
                    "kind"
                    if "kind" in ca_cols
                    else ("test_kind" if "test_kind" in ca_cols else ("assessment_kind" if "assessment_kind" in ca_cols else "'assessment'"))
                )
                score_sel = "primary_score" if "primary_score" in ca_cols else "NULL"
                unit_sel = "primary_unit" if "primary_unit" in ca_cols else "''"
                diagnostic_kinds = {"pvt_60s", "go_no_go_60s", "dsst_60s", "kss_clarity", "breath_hrr", "assessment"}
                for r in conn.execute(
                    f"""
                    SELECT assessment_id, {kind_col} AS t_kind, {ts_col} AS ts_val,
                           {score_sel} AS p_score, {unit_sel} AS p_unit
                    FROM cognitive_assessments
                    WHERE date = ?
                    ORDER BY ts_val ASC
                    LIMIT 32
                    """,
                    (date_iso,),
                ).fetchall():
                    t_kind = str(r["t_kind"] or "").strip().lower()
                    if t_kind not in diagnostic_kinds:
                        continue
                    hhmm, m_day = _iso_to_local_hhmm_and_min(str(r["ts_val"] or ""), tz_offset_minutes)
                    cognitive_assessments.append(
                        {
                            "assessment_id": str(r["assessment_id"]),
                            "kind": t_kind,
                            "test_kind": t_kind,
                            "mode": "state_check",
                            "primary_score": round(float(r["p_score"]), 2) if r["p_score"] is not None else None,
                            "primary_unit": str(r["p_unit"] or ""),
                            "time_local": hhmm or "12:00",
                            "minute_of_day": m_day if m_day is not None else 720,
                        }
                    )
    finally:
        if conn is not None:
            conn.close()

    phys_daily_summary = {
        "sleep_hours": _extract_sleep_hours(daily_metrics),
        "sleep_analysis": sleep_analysis if sleep_analysis.get("available") else None,
        "hrv_ms": next((daily_metrics[k]["value"] for k in ("hrv_avg_ms", "hrv_rmssd_ms", "hrv_ms") if k in daily_metrics), None),
        "rhr_bpm": next((daily_metrics[k]["value"] for k in ("resting_heart_rate_bpm", "resting_hr_bpm", "resting_hr", "rhr_bpm") if k in daily_metrics), None),
        "steps": next((int(round(daily_metrics[k]["value"])) for k in ("steps", "steps_total", "step_count", "steps_daily") if k in daily_metrics), None),
        "weight_kg": _extract_weight_kg(daily_metrics),
        "next_night_sleep_hours": _extract_sleep_hours(next_morning_metrics),
        "next_night_sleep_analysis": next_night_sleep_analysis if next_night_sleep_analysis.get("available") else None,
        "next_morning_weight_kg": _extract_weight_kg(next_morning_metrics),
    }

    layers_present: list[str] = []
    if hr_points or bp_points or any(v is not None for k, v in phys_daily_summary.items() if not k.startswith("next_")):
        layers_present.append("physiology")
    if indoor_points or outdoor_points:
        layers_present.append("environment")
    if calendar_events:
        layers_present.append("calendar")
    if tag_observations:
        layers_present.append("tags")
    if muse_sessions or sensor_sessions or cognitive_assessments:
        layers_present.append("brain")

    total_events = (
        len(hr_points)
        + len(bp_points)
        + len(indoor_points)
        + len(outdoor_points)
        + len(calendar_events)
        + len(tag_observations)
        + len(muse_sessions)
        + len(sensor_sessions)
        + len(cognitive_assessments)
    )

    home_presence = load_home_presence_timeline_ro(
        live_db_path,
        target_date=date_iso,
        tz_offset_minutes=tz_offset_minutes,
    )

    # Annotate indoor points with honest home-presence state (`home` / `away` / `unknown`)
    away_tag_mins = [
        int(o["minute_of_day"])
        for o in tag_observations
        if str(o.get("location_context") or "").lower() in ("work", "outside")
    ]
    home_tag_mins = [
        int(o["minute_of_day"])
        for o in tag_observations
        if str(o.get("location_context") or "").lower() == "home"
    ]
    for pt in indoor_points:
        m_pt = int(pt.get("minute_of_day") or 0)
        p_st = _resolve_presence_at_minute(home_presence, m_pt)
        if p_st == "unknown":
            if any(abs(m_pt - tm) <= 60 for tm in away_tag_mins):
                p_st = "away"
            elif any(abs(m_pt - tm) <= 60 for tm in home_tag_mins):
                p_st = "home"
        pt["presence_at_point"] = p_st

    nocturnal_fragmentation = detect_nocturnal_hr_fragmentation(
        raw_hr_for_nocturnal,
        target_date=date_iso,
    )

    if step_points and "physiology" not in layers_present:
        layers_present.append("physiology")
    if taken_intakes and "tags" not in layers_present:
        layers_present.append("tags")

    return {
        "date": date_iso,
        "tz_offset_minutes": int(tz_offset_minutes),
        "not_a_diagnosis": True,
        "layers_present": layers_present,
        "layers_present_labels_ru": [_LAYER_LABELS_RU.get(k, k) for k in layers_present],
        "total_events_count": total_events,
        "layers": {
            "physiology": {
                "daily": phys_daily_summary,
                "hr_points": hr_points,
                "step_points": step_points,
                "step_coverage": {
                    "hr_minutes": len(hr_minutes),
                    "observed_minutes": len(minute_steps),
                    "hr_minutes_with_steps": len(hr_minutes.intersection(minute_steps)),
                    "daily_only": not step_points and phys_daily_summary.get("steps") is not None,
                },
                "steps_at_hr_minute": [[m, minute_steps.get(m)] for m in sorted(hr_minutes)],
                "bp_points": bp_points,
                "nocturnal_fragmentation": nocturnal_fragmentation,
            },
            "environment": {
                "solar": solar,
                "indoor_points": indoor_points,
                "humidifier_on_minutes": sorted(set(humidifier_on_minutes)),
                "outdoor_points": outdoor_points,
                "home_presence": home_presence,
            },
            "calendar": {
                "events": calendar_events,
            },
            "tags": {
                "observations": tag_observations,
                "intakes": taken_intakes,
            },
            "brain": {
                "muse_sessions": muse_sessions,
                "sensor_sessions": sensor_sessions,
                "cognitive_assessments": cognitive_assessments,
            },
        },
    }


def _classify_muse_session_role(*, template_id: str = "", label: str = "") -> str:
    """Classify Muse session as `recovery` vs `focus` so work sessions are never mislabelled as recovery anchors."""
    combined = f"{template_id} {label}".strip().lower()
    if any(tok in combined for tok in _RECOVERY_MUSE_TOKENS):
        return "recovery"
    return "focus"


def _resolve_presence_at_minute(home_presence: Mapping[str, Any] | None, minute_of_day: int) -> str:
    """Return latest known HA non-GPS presence mode (`home` | `away` | `unknown`) at or before `minute_of_day`."""
    if not isinstance(home_presence, Mapping):
        return "unknown"
    snaps = home_presence.get("snapshots") if isinstance(home_presence.get("snapshots"), list) else []
    latest_state: str | None = None
    latest_min = -1
    for s in snaps:
        if not isinstance(s, Mapping):
            continue
        m = s.get("minute_of_day")
        if m is None:
            continue
        m_int = int(m)
        if m_int <= int(minute_of_day) and m_int >= latest_min:
            latest_min = m_int
            latest_state = str(s.get("presence_state") or "unknown").strip().lower()
    if latest_state is not None:
        return latest_state if latest_state in ("home", "away", "unknown") else "unknown"
    carry = home_presence.get("carryover_state")
    if isinstance(carry, Mapping):
        c_state = str(carry.get("presence_state") or "unknown").strip().lower()
        return c_state if c_state in ("home", "away", "unknown") else "unknown"
    return "unknown"


def _calendar_indicates_away(minute_of_day: int, cal_events: Sequence[Mapping[str, Any]]) -> bool:
    """Return True if an overlapping calendar event has an explicit out-of-home / office location."""
    for ev in cal_events:
        if ev.get("all_day"):
            continue
        st = ev.get("minute_of_day")
        if st is None:
            continue
        st_i = int(st)
        en_i = int(ev["end_minute_of_day"]) if ev.get("end_minute_of_day") is not None else st_i + 60
        if not (st_i - 15 <= int(minute_of_day) <= en_i + 15):
            continue
        loc_raw = str(ev.get("location") or "").strip().lower()
        if not loc_raw:
            continue
        if any(ok_tok in loc_raw for ok_tok in _ONLINE_OR_HOME_HINTS):
            continue
        if any(away_tok in loc_raw for away_tok in _AWAY_LOCATION_HINTS) or len(loc_raw) >= 12:
            return True
    return False


def _is_observation_confirmed_at_home(
    obs: Mapping[str, Any],
    home_presence: Mapping[str, Any] | None,
    cal_events: Sequence[Mapping[str, Any]],
) -> tuple[bool, str]:
    """Fail-closed gate: indoor home sensors only match an observation when presence at home is confirmed."""
    loc = str(obs.get("location_context") or "").strip().lower()
    if loc == "home":
        return True, "explicit_home"
    if loc in ("work", "outside"):
        return False, f"explicit_{loc}"

    tag = str(obs.get("tag") or "").strip().lower()
    if tag in ("walk", "commute_walk", "workout"):
        return False, "outdoor_or_commute_tag"

    raw_m = obs.get("minute_of_day")
    m_day = int(raw_m) if raw_m is not None else 720
    if _calendar_indicates_away(m_day, cal_events):
        return False, "calendar_away_location"

    ha_state = _resolve_presence_at_minute(home_presence, m_day)
    if ha_state == "away":
        return False, "ha_away"
    if ha_state == "home":
        return True, "ha_home"

    # Presence unknown: fail-closed during daytime; allow late-night/early-morning only without work tags
    if (m_day >= 22 * 60 + 30 or m_day <= 7 * 60 + 30) and tag not in (
        "work_task",
        "meeting",
        "call",
        "stress_call",
        "interruption",
    ):
        return True, "overnight_home_fallback"
    return False, "presence_unconfirmed"


def _make_draft_id(date_iso: str, slug: str) -> str:
    h = hashlib.sha256(f"{date_iso}|{slug}".encode("utf-8")).hexdigest()[:8]
    return f"syn-{slug}-{h}"


def _nearest_preceding_point(
    effect_min: int,
    candidates: Sequence[Mapping[str, Any]],
    *,
    min_lag_min: int = 0,
    max_lag_min: int = CO_OCCURRENCE_WINDOW_MIN,
    exclude_obs_id: str | None = None,
) -> Mapping[str, Any] | None:
    """Strictly directional match: cause MUST occur at or before `effect_min` within `[min_lag_min, max_lag_min]`."""
    best: Mapping[str, Any] | None = None
    best_lag = max_lag_min + 1
    for c in candidates:
        if exclude_obs_id and c.get("obs_id") == exclude_obs_id:
            continue
        m = c.get("minute_of_day")
        if m is None:
            continue
        lag = int(effect_min) - int(m)
        if min_lag_min <= lag <= max_lag_min and lag < best_lag:
            best = c
            best_lag = lag
    return best


def _nearest_preceding_or_overlapping_interval(
    obs_min: int,
    intervals: Sequence[Mapping[str, Any]],
    *,
    min_into_min: int = 10,
    max_after_end_min: int = CO_OCCURRENCE_WINDOW_MIN,
    exclude_obs_id: str | None = None,
) -> Mapping[str, Any] | None:
    """Match an event interval ONLY during (after `min_into_min`) or up to `max_after_end_min` AFTER it ended."""
    best: Mapping[str, Any] | None = None
    best_dist = max_after_end_min + 1440
    for iv in intervals:
        if exclude_obs_id and iv.get("obs_id") == exclude_obs_id:
            continue
        st = iv.get("start_minute_of_day", iv.get("minute_of_day"))
        if st is None:
            continue
        st_i = int(st)
        en_raw = iv.get("end_minute_of_day")
        en_i = int(en_raw) if en_raw is not None else st_i
        dur = max(0, en_i - st_i)
        eff_min_start = st_i + min(min_into_min, dur) if dur >= 15 else st_i
        if int(obs_min) < eff_min_start:
            continue
        if int(obs_min) > en_i + max_after_end_min:
            continue
        dist = max(0, int(obs_min) - en_i)
        if dist < best_dist:
            best = iv
            best_dist = dist
    return best


def _nearest_completed_anchor_before(
    effect_min: int,
    anchors: Sequence[Mapping[str, Any]],
    *,
    max_after_end_min: int = CO_OCCURRENCE_WINDOW_MIN,
    exclude_obs_id: str | None = None,
) -> Mapping[str, Any] | None:
    """Match a recovery anchor ONLY when the anchor completed (or occurred) BEFORE `effect_min`."""
    best: Mapping[str, Any] | None = None
    best_lag = max_after_end_min + 1
    for a in anchors:
        if exclude_obs_id and a.get("obs_id") == exclude_obs_id:
            continue
        st = a.get("minute_of_day")
        if st is None:
            continue
        en_raw = a.get("end_minute_of_day")
        anchor_done_min = int(en_raw) if en_raw is not None else int(st)
        if int(effect_min) < int(st):
            continue
        lag = int(effect_min) - anchor_done_min
        if 0 <= lag <= max_after_end_min and lag < best_lag:
            best = a
            best_lag = lag
    return best


def _build_day_analysis(
    *,
    date_iso: str,
    timeline: Mapping[str, Any],
    co_occurrences: Sequence[Mapping[str, Any]],
    drafts: Sequence[Mapping[str, Any]],
    filtered_false_matches: Mapping[str, int],
) -> dict[str, Any]:
    """Build a holistic, deterministic zero-LLM Day Analysis (`C1`–`C2`) from all observed day layers."""
    layers = timeline.get("layers") or {}
    phys = layers.get("physiology") or {}
    phys_daily = phys.get("daily") or {}
    hr_pts = phys.get("hr_points") or []
    bp_pts = phys.get("bp_points") or []
    env = layers.get("environment") or {}
    indoor_pts = env.get("indoor_points") or []
    outdoor_pts = env.get("outdoor_points") or []
    home_presence = env.get("home_presence") or {}
    cal_events = (layers.get("calendar") or {}).get("events") or []
    obs_list = (layers.get("tags") or {}).get("observations") or []
    brain = layers.get("brain") or {}
    muse_list = brain.get("muse_sessions") or []
    sensor_list = brain.get("sensor_sessions") or []
    cog_list = brain.get("cognitive_assessments") or []

    # Resolved HR/signal episodes explained by user
    resolved_episodes: list[dict[str, Any]] = []
    for o in obs_list:
        if o.get("episode_id"):
            note_txt = str(o.get("note") or "").strip()
            lbl = str(o.get("tag_label_ru") or o.get("tag") or "ответ")
            resolved_episodes.append(
                {
                    "episode_id": str(o["episode_id"]),
                    "time_local": str(o.get("time_local") or ""),
                    "tag": str(o.get("tag") or ""),
                    "tag_label_ru": lbl,
                    "note": note_txt or None,
                    "summary_ru": (
                        f"{o.get('time_local') or 'День'} · объяснение сигнала: {lbl}"
                        + (f" — «{note_txt}»" if note_txt else "")
                    ),
                }
            )

    # Presence summary
    hp_snaps = home_presence.get("snapshots") if isinstance(home_presence.get("snapshots"), list) else []
    hp_states = {str(s.get("presence_state") or "unknown") for s in hp_snaps if isinstance(s, Mapping)}
    carry = home_presence.get("carryover_state")
    if not hp_states and isinstance(carry, Mapping):
        hp_states.add(str(carry.get("presence_state") or "unknown"))
    if "home" in hp_states and "away" in hp_states:
        presence_summary_ru = "Смешанный день: часть дня дома, часть вне дома (домашний воздух учитывался только дома)"
    elif "home" in hp_states:
        presence_summary_ru = "Дома (по Home Assistant)"
    elif "away" in hp_states:
        presence_summary_ru = "Вне дома (домашние датчики изолированы от дневных отметок)"
    else:
        presence_summary_ru = "Присутствие дома не зафиксировано (домашние датчики днём не связываются без отметки «Дома»)"

    sections: list[dict[str, Any]] = []

    # Section 1: Physiology & answered episodes
    sleep_ctx = format_sleep_context_for_synthesis(phys_daily.get("sleep_analysis"))
    phys_bullets: list[str] = []
    if sleep_ctx["available"] and sleep_ctx["phys_bullets_ru"]:
        phys_bullets.extend(sleep_ctx["phys_bullets_ru"])
    elif phys_daily.get("sleep_hours") is not None:
        phys_bullets.append(f"Сон: {float(phys_daily['sleep_hours']):.1f} ч")
    if phys_daily.get("rhr_bpm") is not None:
        phys_bullets.append(f"Пульс покоя: {float(phys_daily['rhr_bpm']):.0f} уд/мин")
    if phys_daily.get("hrv_ms") is not None:
        phys_bullets.append(f"HRV: {float(phys_daily['hrv_ms']):.0f} мс")
    if phys_daily.get("steps") is not None:
        phys_bullets.append(f"Шаги: {int(phys_daily['steps']):,}".replace(",", " "))
    if hr_pts:
        peak_hr = max(hr_pts, key=lambda p: float(p.get("bpm") or 0.0))
        phys_bullets.append(f"Пик пульса за день: {float(peak_hr['bpm']):.0f} уд/мин в {peak_hr['time_local']}")
    if bp_pts:
        last_bp = bp_pts[-1]
        phys_bullets.append(
            f"Давление: {int(round(last_bp['systolic_mmhg']))}/{int(round(last_bp['diastolic_mmhg']))} мм рт. ст. ({last_bp['time_local']})"
        )
    for ep in resolved_episodes:
        phys_bullets.append(ep["summary_ru"])
    if phys_bullets:
        sections.append(
            {
                "key": "physiology",
                "title_ru": "Тело и сигналы",
                "evidence_level": "C1",
                "summary_ru": " · ".join(phys_bullets[:3]),
                "bullets_ru": phys_bullets,
            }
        )

    # Section 2: Rhythm, Energy trajectory & Calendar load
    meetings = [ev for ev in cal_events if not ev.get("all_day") and ev.get("category") in ("meeting", "work")]
    meeting_mins = 0
    for ev in meetings:
        st_m = ev.get("minute_of_day")
        en_m = ev.get("end_minute_of_day")
        if st_m is not None and en_m is not None and int(en_m) > int(st_m):
            meeting_mins += int(en_m) - int(st_m)
        else:
            meeting_mins += 30
    energy_pts = [o for o in obs_list if o.get("energy_score") is not None]
    rhythm_bullets: list[str] = []
    if meetings:
        hrs_txt = f"{meeting_mins // 60} ч {meeting_mins % 60} мин" if meeting_mins >= 60 else f"{meeting_mins} мин"
        rhythm_bullets.append(f"Календарь: {len(meetings)} встреч/рабочих слотов (~{hrs_txt})")
    elif cal_events:
        rhythm_bullets.append(f"Календарь: {len(cal_events)} событий без плотных рабочих встреч")
    if energy_pts:
        scores = [int(o["energy_score"]) for o in energy_pts]
        if len(energy_pts) >= 2:
            first_e, last_e = energy_pts[0], energy_pts[-1]
            delta_e = int(last_e["energy_score"]) - int(first_e["energy_score"])
            trend_ru = "вырос" if delta_e > 0 else ("просел" if delta_e < 0 else "остался ровным")
            rhythm_bullets.append(
                f"Ресурс за день ({len(energy_pts)} отметок): {first_e['energy_score']}/5 ({first_e['time_local']}) → "
                f"{last_e['energy_score']}/5 ({last_e['time_local']}), фон {trend_ru}"
            )
        else:
            rhythm_bullets.append(
                f"Отметка ресурса: {scores[0]}/5 в {energy_pts[0]['time_local']} ({energy_pts[0]['tag_label_ru']})"
            )
    elif obs_list:
        rhythm_bullets.append(f"Личные отметки: {len(obs_list)} ({', '.join(o['tag_label_ru'] for o in obs_list[:3])})")
    if rhythm_bullets:
        sections.append(
            {
                "key": "rhythm_and_load",
                "title_ru": "Нагрузка и динамика состояния",
                "evidence_level": "C1",
                "summary_ru": rhythm_bullets[0],
                "bullets_ru": rhythm_bullets,
            }
        )

    # Section 3: Brain & Muse sessions
    # Merge sensor_sessions (muse_athena) and muse_sessions cleanly by session_id
    muse_by_id: dict[str, dict[str, Any]] = {}
    for ms in muse_list:
        muse_by_id[str(ms["session_id"])] = dict(ms)
    for ss in sensor_list:
        if str(ss.get("device_family") or "") in ("muse_athena", "muse", ""):
            sid = str(ss["session_id"])
            merged = dict(muse_by_id.get(sid) or {})
            merged.update(ss)
            muse_by_id[sid] = merged
    all_muse = sorted(muse_by_id.values(), key=lambda x: int(x.get("minute_of_day") or 0))
    brain_bullets: list[str] = []
    for ms in all_muse:
        role_ru = "восстановление" if ms.get("role") == "recovery" else "фокус/работа"
        sm = ms.get("summary") if isinstance(ms.get("summary"), Mapping) else {}
        bits = [f"{ms.get('time_local') or '—'}–{ms.get('end_time_local') or '—'} · Muse ({role_ru}, {ms.get('duration_min') or 0:.0f} мин)"]
        if ms.get("clean_pct") is not None:
            bits.append(f"чистота {float(ms['clean_pct']):.0f}%")
        elif ms.get("eeg_coverage_pct") is not None:
            bits.append(f"ЭЭГ {float(ms['eeg_coverage_pct']):.0f}%")
        if sm.get("focus_pct") is not None:
            bits.append(f"фокус {float(sm['focus_pct']):.0f}%")
        if sm.get("overload_pct") is not None and float(sm["overload_pct"]) >= 20.0:
            bits.append(f"перегрузка {float(sm['overload_pct']):.0f}%")
        if sm.get("subjective_before") is not None and sm.get("subjective_after") is not None:
            bits.append(f"самочувствие {sm['subjective_before']}→{sm['subjective_after']}")
        brain_bullets.append(" · ".join(bits))
    for ca in cog_list[:3]:
        lbl = _COG_ASSESSMENT_LABELS_RU.get(str(ca.get("kind") or ""), str(ca.get("kind") or "тест"))
        sc = ca.get("primary_score")
        brain_bullets.append(f"{ca.get('time_local') or '—'} · {lbl}" + (f": {float(sc):g}" if sc is not None else ""))
    if brain_bullets:
        sections.append(
            {
                "key": "brain_and_muse",
                "title_ru": "Мозг и сессии Muse",
                "evidence_level": "C1",
                "summary_ru": f"Сессий Muse: {len(all_muse)}" + (f" · когнитивных проверок: {len(cog_list)}" if cog_list else ""),
                "bullets_ru": brain_bullets,
            }
        )

    # Section 4: Validated directional co-occurrences
    filtered_total = sum(int(v) for v in filtered_false_matches.values())
    if co_occurrences:
        co_bullets = [str(c.get("summary_ru") or "") for c in co_occurrences if c.get("summary_ru")]
        sections.append(
            {
                "key": "co_occurrences",
                "title_ru": "Подтверждённые по времени связки",
                "evidence_level": "C2",
                "summary_ru": f"Выделено {len(co_occurrences)} направленных связок (C2)",
                "bullets_ru": co_bullets,
            }
        )
    else:
        empty_msg = "Ложных связок не строили: направленных совпадений по времени и месту за этот день не выделилось."
        if filtered_total > 0:
            empty_msg += f" Отфильтровано {filtered_total} несвязанных по месту/порядку времени кандидатов."
        sections.append(
            {
                "key": "co_occurrences",
                "title_ru": "Связки слоёв",
                "evidence_level": "C1",
                "summary_ru": empty_msg,
                "bullets_ru": [empty_msg],
            }
        )

    # Section 5: Takeaways
    takeaways: list[str] = []
    if drafts:
        for d in drafts[:2]:
            takeaways.append(f"Можно проверить в эксперименте: {d.get('title_ru') or d.get('question')}")
    if all_muse:
        takeaways.append("Открой «Разбор сессии Muse», чтобы сравнить фокус и усталость с твоей личной медианой.")
    if not energy_pts and (meetings or all_muse):
        takeaways.append("Добавь 1–2 быстрые отметки энергии с контекстом места — тогда «Анализ дня» станет точнее.")
    if takeaways:
        sections.append(
            {
                "key": "takeaways",
                "title_ru": "На что опереться",
                "evidence_level": "C2" if drafts else "C1",
                "summary_ru": takeaways[0],
                "bullets_ru": takeaways,
            }
        )

    # Overall natural headline
    parts_h: list[str] = []
    if sleep_ctx["available"] and sleep_ctx.get("headline_fragment_ru"):
        parts_h.append(str(sleep_ctx["headline_fragment_ru"]))
    elif phys_daily.get("sleep_hours") is not None:
        parts_h.append(f"сон {float(phys_daily['sleep_hours']):.1f} ч")
    if meetings:
        parts_h.append(f"{len(meetings)} встреч")
    if all_muse:
        parts_h.append(f"{len(all_muse)} сесс. Muse")
    if co_occurrences:
        parts_h.append(f"{len(co_occurrences)} валидных связок C2")
    if resolved_episodes:
        parts_h.append(f"{len(resolved_episodes)} объяснённый сигнал")

    if parts_h:
        analysis_headline = f"Итог дня ({date_iso}): " + ", ".join(parts_h) + "."
    elif timeline.get("layers_present"):
        analysis_headline = f"За {date_iso} собраны базовые данные ({', '.join(timeline.get('layers_present_labels_ru') or [])}), явных перекосов не выделено."
    else:
        analysis_headline = f"За {date_iso} пока мало данных — отметь состояние в 1 тап или синхронизируй датчики."

    return {
        "date": date_iso,
        "headline_ru": analysis_headline,
        "evidence_level": "C2" if co_occurrences else "C1",
        "not_a_diagnosis": True,
        "presence_summary_ru": presence_summary_ru,
        "sleep_analysis": phys_daily.get("sleep_analysis"),
        "next_night_sleep_analysis": phys_daily.get("next_night_sleep_analysis"),
        "filtered_false_matches": dict(filtered_false_matches),
        "filtered_false_matches_count": filtered_total,
        "resolved_episodes": resolved_episodes,
        "sections": sections,
        "muse_sessions_compact": [
            {
                "session_id": str(ms["session_id"]),
                "time_local": str(ms.get("time_local") or ""),
                "end_time_local": str(ms.get("end_time_local") or ""),
                "duration_min": ms.get("duration_min"),
                "role": ms.get("role"),
                "label": ms.get("label") or ms.get("template_id") or "Muse",
                "clean_pct": ms.get("clean_pct"),
                "eeg_coverage_pct": ms.get("eeg_coverage_pct"),
            }
            for ms in all_muse
        ],
        "data_coverage": {
            "layers_count": len(timeline.get("layers_present") or []),
            "indoor_points": len(indoor_pts),
            "outdoor_points": len(outdoor_pts),
            "calendar_events": len(cal_events),
            "observations": len(obs_list),
            "muse_sessions": len(all_muse),
            "presence_known": bool(home_presence.get("has_data")),
        },
    }


def synthesize_day_co_occurrences(
    live_db_path: Path | str,
    target_date: str | date,
    *,
    mode: str = "next_morning",
    tz_offset_minutes: int = 180,
    persist: bool = True,
) -> dict[str, Any]:
    """Build deterministic zero-LLM directional & presence-gated `C2` synthesis + `day_analysis` (`0600`)."""
    eff_mode = str(mode or "next_morning").strip().lower()
    if eff_mode not in ALLOWED_SYNTHESIS_MODES:
        raise ValidationError(f"Unsupported synthesis mode: {eff_mode!r}")

    timeline = build_multilayer_day_timeline(
        live_db_path,
        target_date,
        tz_offset_minutes=tz_offset_minutes,
    )
    date_iso = timeline["date"]
    layers = timeline["layers"]
    phys_daily = layers["physiology"]["daily"]
    indoor_pts = layers["environment"]["indoor_points"]
    outdoor_pts = layers["environment"]["outdoor_points"]
    home_presence = layers["environment"].get("home_presence") or {}
    solar = layers["environment"]["solar"]
    cal_events = layers["calendar"]["events"]
    obs_list = layers["tags"]["observations"]
    muse_list = layers["brain"]["muse_sessions"]
    sensor_list = layers["brain"].get("sensor_sessions") or []
    cog_list = layers["brain"]["cognitive_assessments"]

    co_occurrences: list[dict[str, Any]] = []
    drafts: list[dict[str, Any]] = []
    seen_draft_slugs: set[str] = set()
    filtered_false_matches: dict[str, int] = {
        "env_location_blocked": 0,
        "env_temporal_order": 0,
        "meeting_temporal_order": 0,
        "recovery_temporal_order": 0,
        "muse_focus_not_recovery": 0,
    }

    low_state_obs = [
        o
        for o in obs_list
        if o["tag"] in ("fatigue", "tension") or (o.get("energy_score") is not None and int(o["energy_score"]) <= 2)
    ]
    high_state_obs = [
        o
        for o in obs_list
        if o.get("energy_score") is not None and int(o["energy_score"]) >= 4
    ]

    # 0. Overnight bedroom CO2 (00:00..07:30, co2 >= 1000 ppm) -> sleep < 7h or impaired / HRV < p10 / RHR > p90 / morning cog or fatigue
    sleep_ctx_today = format_sleep_context_for_synthesis(phys_daily.get("sleep_analysis"))
    next_sleep_ctx = format_sleep_context_for_synthesis(phys_daily.get("next_night_sleep_analysis"))
    overnight_co2 = [p for p in indoor_pts if p["sensor_kind"] == "co2" and p.get("minute_of_day") is not None and 0 <= int(p["minute_of_day"]) <= 450 and 1000.0 <= float(p["value_num"]) <= 10000.0 and str(p.get("room") or "bedroom").lower() in ("bedroom", "спальня", "home") and p.get("presence_at_point") != "away"]
    if overnight_co2:
        co2_effects, co2_layers, has_daily_eff, timed_mins = [], {"environment"}, False, []
        if sleep_ctx_today["available"] and sleep_ctx_today["is_impaired"] and sleep_ctx_today.get("impairment_reason_ru"):
            co2_effects.append(str(sleep_ctx_today["impairment_reason_ru"]))
            co2_layers.add("physiology")
            has_daily_eff = True
        elif phys_daily.get("sleep_hours") is not None and float(phys_daily["sleep_hours"]) < 7.0:
            co2_effects.append(f"сон {float(phys_daily['sleep_hours']):.1f} ч (< 7 ч)")
            co2_layers.add("physiology")
            has_daily_eff = True
        bl_fams = compute_personal_baselines(live_db_path, target_date=date_iso).get("families") or {}
        for f_k, m_k, cmp_op, b_k, lbl in (("hrv", "hrv_ms", "lt", "p10", "HRV ниже p10"), ("resting_hr", "rhr_bpm", "gt", "p90", "RHR выше p90")):
            f_bl = bl_fams.get(f_k) or {}
            cor = f_bl if f_bl.get("status") == "eligible" else (f_bl.get("historical_anchor") or {})
            mv, bv = phys_daily.get(m_k), cor.get(b_k)
            if mv is not None and bv is not None and ((cmp_op == "lt" and float(mv) < float(bv)) or (cmp_op == "gt" and float(mv) > float(bv))):
                co2_effects.append(f"{lbl} ({float(mv):.0f} vs {bv})")
                co2_layers.add("physiology")
                has_daily_eff = True
        for ca in cog_list:
            if ca.get("minute_of_day") is not None and int(ca["minute_of_day"]) <= 720 and ca.get("primary_score") is not None:
                c_min, ck, csc = int(ca["minute_of_day"]), str(ca.get("kind") or ""), float(ca["primary_score"])
                if ((ck == "pvt_60s" and csc >= 320.0) or (ck == "dsst_60s" and csc <= 28.0)) and any(int(p["minute_of_day"]) <= c_min for p in overnight_co2):
                    co2_effects.append(f"утренний {_COG_ASSESSMENT_LABELS_RU.get(ck, ck)} ({csc:g})")
                    co2_layers.add("brain")
                    timed_mins.append(c_min)
                    break
        if m_fat := [o for o in obs_list if o["tag"] == "fatigue" and o.get("minute_of_day") is not None and int(o["minute_of_day"]) <= 660 and any(int(p["minute_of_day"]) <= int(o["minute_of_day"]) for p in overnight_co2)]:
            co2_effects.append(f"утренняя отметка «{m_fat[0]['tag_label_ru']}» ({m_fat[0]['time_local']})")
            co2_layers.add("tags")
            timed_mins.append(int(m_fat[0]["minute_of_day"]))
        if co2_effects:
            elig_co2 = overnight_co2 if has_daily_eff else [p for p in overnight_co2 if int(p["minute_of_day"]) <= min(timed_mins)]
            peak_co2 = max(elig_co2, key=lambda p: float(p["value_num"]))
            co_occurrences.append({
                "id": f"co-overnight-co2-{date_iso}", "layers": sorted(co2_layers),
                "time_window_ru": f"{peak_co2['time_local']} → утро", "direction": "cause_before_effect", "evidence_level": "C2",
                "summary_ru": f"Ночной CO₂ в спальне достиг {peak_co2['value_num']:.0f} ppm ({peak_co2['time_local']}), на фоне чего утром отмечено: {', '.join(co2_effects)}. Совпадение C2, не диагноз.",
            })
            seen_draft_slugs.add("bedroom_night_ventilation")
            drafts.append({
                "draft_id": _make_draft_id(date_iso, "bedroom_night_ventilation"), "slug": "bedroom_night_ventilation", "design": "ABAB",
                "title_ru": "Ночное микропроветривание спальни (ABAB, CO₂ < 800 ppm)",
                "question": "Улучшает ли удержание ночного CO₂ в спальне < 800 ppm сон, HRV и утреннюю свежесть?",
                "planned_action": "Ночное микропроветривание / открытая дверь спальни при целевом CO₂ < 800 ppm (блоки A)",
                "comparison_condition": "Закрытая спальня без микропроветривания (блоки B)",
                "primary_outcome": "Сон, утренний HRV и субъективная свежесть до 11:00 (1–5)",
                "duration_days": 14, "source_date": date_iso, "evidence_level": "C2",
            })

    # 1. Indoor environment (CO2 >= 1000 / temp >= 24C / humidity <= 32%) -> low energy/fatigue
    # Fail-closed home presence gate + strict temporal order (env exposure MUST precede or coincide with obs).
    env_stress_pts = [
        p
        for p in indoor_pts
        if (p["sensor_kind"] == "co2" and p["value_num"] >= 1000.0)
        or (p["sensor_kind"] == "temperature" and p["value_num"] >= 24.0)
        or (p["sensor_kind"] == "humidity" and p["value_num"] <= 32.0)
    ]
    if env_stress_pts and low_state_obs:
        matched_pair: tuple[Mapping[str, Any], Mapping[str, Any], str] | None = None
        for obs in low_state_obs:
            at_home, home_reason = _is_observation_confirmed_at_home(obs, home_presence, cal_events)
            if not at_home:
                filtered_false_matches["env_location_blocked"] += 1
                continue
            hit = _nearest_preceding_point(
                obs["minute_of_day"],
                env_stress_pts,
                min_lag_min=0,
                max_lag_min=CO_OCCURRENCE_WINDOW_MIN,
            )
            if hit is not None:
                matched_pair = (hit, obs, home_reason)
                break
            # Check whether a later-only sensor point existed (for transparency count)
            if any(0 < int(p["minute_of_day"]) - int(obs["minute_of_day"]) <= CO_OCCURRENCE_WINDOW_MIN for p in env_stress_pts):
                filtered_false_matches["env_temporal_order"] += 1
        if matched_pair is not None:
            env_p, obs_p, home_reason = matched_pair
            kind_ru = {"co2": "CO₂", "temperature": "температура", "humidity": "сухой воздух"}.get(
                env_p["sensor_kind"], env_p["sensor_kind"]
            )
            co_occurrences.append(
                {
                    "id": f"co-env-{date_iso}",
                    "layers": ["environment", "tags"],
                    "time_window_ru": f"{env_p['time_local']} → {obs_p['time_local']}",
                    "direction": "cause_before_effect",
                    "location_gate": home_reason,
                    "evidence_level": "C2",
                    "summary_ru": (
                        f"Дома: после изменения микроклимата ({kind_ru} {env_p['value_num']} {env_p['unit']} в {env_p['time_local']}) "
                        f"появилась отметка «{obs_p['tag_label_ru']}» ({obs_p['time_local']}). Это совпадение C2, не диагноз."
                    ),
                }
            )
            if "env_ventilation" not in seen_draft_slugs:
                seen_draft_slugs.add("env_ventilation")
                drafts.append(
                    {
                        "draft_id": _make_draft_id(date_iso, "env_ventilation"),
                        "title_ru": "Проветривание и влажность при росте CO₂/сухости",
                        "question": "Снижает ли 5-мин проветривание или увлажнение до 45% дневную усталость?",
                        "planned_action": "Проветрить комнату 5 мин или включить увлажнение при CO₂ ≥ 1000 / влажности ≤ 35%",
                        "comparison_condition": "Обычный рабочий день без корректировки микроклимата",
                        "primary_outcome": "Субъективная ясность и ресурс во второй половине дня (1–5)",
                        "duration_days": 10,
                        "source_date": date_iso,
                        "evidence_level": "C2",
                    }
                )

    # 2. Meetings / calls / interruptions -> fatigue / tension (strictly DURING or up to 90 min AFTER)
    social_intervals: list[dict[str, Any]] = []
    for ev in cal_events:
        if not ev.get("all_day") and ev.get("category") in ("meeting", "work"):
            st_m = int(ev["minute_of_day"])
            en_m = int(ev["end_minute_of_day"]) if ev.get("end_minute_of_day") is not None else st_m + 30
            social_intervals.append(
                {
                    "start_minute_of_day": st_m,
                    "minute_of_day": st_m,
                    "end_minute_of_day": en_m,
                    "time_local": ev.get("end_local") or ev["time_local"],
                    "start_local": ev["time_local"],
                    "label": ev["title"] or "Встреча в календаре",
                    "layer": "calendar",
                }
            )
    for obs in obs_list:
        if obs["tag"] in ("meeting", "call", "interruption", "stress_call"):
            social_intervals.append(
                {
                    "obs_id": obs["obs_id"],
                    "start_minute_of_day": obs["minute_of_day"],
                    "minute_of_day": obs["minute_of_day"],
                    "end_minute_of_day": obs["minute_of_day"],
                    "time_local": obs["time_local"],
                    "start_local": obs["time_local"],
                    "label": obs["tag_label_ru"],
                    "layer": "tags",
                }
            )
    if social_intervals and low_state_obs:
        for obs in low_state_obs:
            hit = _nearest_preceding_or_overlapping_interval(
                obs["minute_of_day"],
                social_intervals,
                min_into_min=10,
                max_after_end_min=CO_OCCURRENCE_WINDOW_MIN,
                exclude_obs_id=obs["obs_id"],
            )
            if hit is not None:
                used_layers = sorted({str(hit["layer"]), "tags"})
                co_occurrences.append(
                    {
                        "id": f"co-meetings-{date_iso}",
                        "layers": used_layers,
                        "time_window_ru": f"{hit['time_local']} → {obs['time_local']}",
                        "direction": "cause_before_effect",
                        "evidence_level": "C2",
                        "summary_ru": (
                            f"После блока «{hit['label']}» ({hit['time_local']}) в пределах 90 мин отмечено «{obs['tag_label_ru']}» "
                            f"({obs['time_local']}). Стоит проверить, помогает ли короткий буфер-пауза."
                        ),
                    }
                )
                if "meeting_buffer" not in seen_draft_slugs:
                    seen_draft_slugs.add("meeting_buffer")
                    drafts.append(
                        {
                            "draft_id": _make_draft_id(date_iso, "meeting_buffer"),
                            "title_ru": "10-мин буфер без экрана после встреч и прерываний",
                            "question": "Сохраняет ли 10-минутная тихая пауза после созвонов/встреч вечерний ресурс?",
                            "planned_action": "Делать 10-мин буфер без экрана и чатов после плотных встреч",
                            "comparison_condition": "Переход к следующей задаче сразу после встречи",
                            "primary_outcome": "Уровень ресурса и напряжения в конце дня (1–5)",
                            "duration_days": 10,
                            "source_date": date_iso,
                            "evidence_level": "C2",
                        }
                    )
                break
            elif any(0 < int(iv["start_minute_of_day"]) - int(obs["minute_of_day"]) <= CO_OCCURRENCE_WINDOW_MIN for iv in social_intervals):
                filtered_false_matches["meeting_temporal_order"] += 1

    # 3. Late coffee (>= 14:00) -> later low state or next-night sleep (< 7.0 h or fragmented/split)
    late_coffee = [
        o for o in obs_list if o["tag"] in ("coffee", "food_caffeine", "caffeine") and o["minute_of_day"] >= 14 * 60
    ]
    next_sleep_h = phys_daily.get("next_night_sleep_hours")
    next_sleep_impaired = bool(
        (next_sleep_ctx["available"] and next_sleep_ctx["is_impaired"])
        or (next_sleep_h is not None and float(next_sleep_h) < 7.0)
    )
    if late_coffee:
        c_obs = late_coffee[-1]
        late_low = [
            o for o in low_state_obs if o["minute_of_day"] >= c_obs["minute_of_day"] and o["obs_id"] != c_obs["obs_id"]
        ]
        if next_sleep_impaired or late_low:
            bits: list[str] = [f"кофе в {c_obs['time_local']}"]
            used_layers = ["tags"]
            if late_low:
                bits.append(f"вечерняя отметка «{late_low[0]['tag_label_ru']}» ({late_low[0]['time_local']})")
            if next_sleep_ctx["available"] and next_sleep_ctx["is_impaired"] and next_sleep_ctx.get("impairment_reason_ru"):
                bits.append(f"следующая ночь: {next_sleep_ctx['impairment_reason_ru']}")
                used_layers.append("physiology")
            elif next_sleep_h is not None and float(next_sleep_h) < 7.0:
                bits.append(f"сон следующей ночи {next_sleep_h:.1f} ч")
                used_layers.append("physiology")
            co_occurrences.append(
                {
                    "id": f"co-coffee-{date_iso}",
                    "layers": sorted(set(used_layers)),
                    "time_window_ru": f"после {c_obs['time_local']}",
                    "direction": "cause_before_effect",
                    "evidence_level": "C2",
                    "summary_ru": (
                        f"Последовательность по времени: {' → '.join(bits)}. "
                        f"Разовое наблюдение C2 — можно проверить отсечкой кофе до 13:00."
                    ),
                }
            )
            if "coffee_cutoff" not in seen_draft_slugs:
                seen_draft_slugs.add("coffee_cutoff")
                drafts.append(
                    {
                        "draft_id": _make_draft_id(date_iso, "coffee_cutoff"),
                        "title_ru": "Отсечка кофе строго до 13:00",
                        "question": "Улучшает ли отказ от кофе после 13:00 длительность сна и вечернее спокойствие?",
                        "planned_action": "Последняя чашка кофе не позже 13:00 (дни А)",
                        "comparison_condition": "Обычный режим кофе (дни Б)",
                        "primary_outcome": "Сон и вечернее напряжение (1–5)",
                        "duration_days": 10,
                        "source_date": date_iso,
                        "evidence_level": "C2",
                    }
                )

    # 4. Recovery anchors (walk / break / movement / RECOVERY-role Muse) -> high energy (>= 4/5)
    # STRICTLY directional: anchor MUST finish BEFORE high energy mark (never "high energy at 07:23 -> put on Muse later")!
    # Work/focus Muse sessions are excluded from recovery anchors.
    recovery_anchors: list[dict[str, Any]] = []
    focus_muse_sessions: list[dict[str, Any]] = []
    seen_muse_ids: set[str] = set()

    for o in obs_list:
        if o["tag"] in ("walk", "break", "movement"):
            recovery_anchors.append(
                {
                    "obs_id": o["obs_id"],
                    "minute_of_day": o["minute_of_day"],
                    "end_minute_of_day": o["minute_of_day"],
                    "time_local": o["time_local"],
                    "end_time_local": o["time_local"],
                    "label": o["tag_label_ru"],
                    "layer": "tags",
                }
            )

    # Merge sensor_sessions (muse) + muse_sessions so we see template_id and summary cleanly
    merged_muse: list[dict[str, Any]] = []
    for ss in sensor_list:
        if str(ss.get("device_family") or "") in ("muse_athena", "muse", ""):
            seen_muse_ids.add(str(ss["session_id"]))
            merged_muse.append(dict(ss))
    for ms in muse_list:
        if str(ms["session_id"]) not in seen_muse_ids:
            merged_muse.append(dict(ms))

    for ms in merged_muse:
        if ms.get("role") == "recovery":
            recovery_anchors.append(
                {
                    "minute_of_day": ms["minute_of_day"],
                    "end_minute_of_day": ms.get("end_minute_of_day", ms["minute_of_day"]),
                    "time_local": ms["time_local"],
                    "end_time_local": ms.get("end_time_local") or ms["time_local"],
                    "label": f"Muse · восстановление ({ms['duration_min']:.0f} мин)",
                    "layer": "brain",
                }
            )
        else:
            focus_muse_sessions.append(ms)

    if recovery_anchors and high_state_obs:
        for h_obs in high_state_obs:
            hit = _nearest_completed_anchor_before(
                h_obs["minute_of_day"],
                recovery_anchors,
                max_after_end_min=CO_OCCURRENCE_WINDOW_MIN,
                exclude_obs_id=h_obs["obs_id"],
            )
            if hit is not None:
                anchor_t = hit.get("end_time_local") or hit["time_local"]
                co_occurrences.append(
                    {
                        "id": f"co-recovery-{date_iso}",
                        "layers": sorted({str(hit["layer"]), "tags"}),
                        "time_window_ru": f"{anchor_t} → {h_obs['time_local']}",
                        "direction": "cause_before_effect",
                        "evidence_level": "C2",
                        "summary_ru": (
                            f"После «{hit['label']}» (завершено в {anchor_t}) зафиксирован высокий ресурс "
                            f"{h_obs['energy_score']}/5 ({h_obs['time_local']}). Кандидат на повторяемый якорь (C2)."
                        ),
                    }
                )
                if "midday_walk" not in seen_draft_slugs:
                    seen_draft_slugs.add("midday_walk")
                    drafts.append(
                        {
                            "draft_id": _make_draft_id(date_iso, "midday_walk"),
                            "title_ru": "Дневная прогулка или пауза 15–20 мин",
                            "question": "Удерживает ли дневная прогулка/перерыв ресурс во второй половине дня?",
                            "planned_action": "Выделять 15–20 мин прогулки или паузы без экрана в середине дня",
                            "comparison_condition": "Обычный рабочий день без дневной прогулки",
                            "primary_outcome": "Ресурс в 16:00–19:00 (1–5)",
                            "duration_days": 10,
                            "source_date": date_iso,
                            "evidence_level": "C2",
                        }
                    )
                break
            elif any(0 < int(a["minute_of_day"]) - int(h_obs["minute_of_day"]) <= CO_OCCURRENCE_WINDOW_MIN for a in recovery_anchors):
                filtered_false_matches["recovery_temporal_order"] += 1

    # Track when focus-role Muse sessions appeared near high energy without being falsely called recovery anchors
    if focus_muse_sessions and high_state_obs:
        for h_obs in high_state_obs:
            if any(abs(int(ms["minute_of_day"]) - int(h_obs["minute_of_day"])) <= CO_OCCURRENCE_WINDOW_MIN for ms in focus_muse_sessions):
                filtered_false_matches["muse_focus_not_recovery"] += 1

    # 4b. Focus Muse overload/fatigue -> post-session low state (strictly AFTER session end, 0..60 min)
    for ms in focus_muse_sessions:
        sm = ms.get("summary") if isinstance(ms.get("summary"), Mapping) else {}
        ov = sm.get("overload_pct")
        fat = sm.get("fatigue_pct")
        if (ov is not None and float(ov) >= 30.0) or (fat is not None and float(fat) >= 35.0):
            raw_end_m = ms.get("end_minute_of_day")
            end_m = int(raw_end_m) if raw_end_m is not None else int(ms["minute_of_day"])
            post_low = [
                o for o in low_state_obs if 0 <= int(o["minute_of_day"]) - end_m <= 60
            ]
            if post_low:
                metric_txt = (
                    f"перегрузка {float(ov):.0f}%"
                    if (ov is not None and float(ov) >= 30.0)
                    else f"усталость ЭЭГ {float(fat):.0f}%"
                )
                end_t = ms.get("end_time_local") or ms["time_local"]
                co_occurrences.append(
                    {
                        "id": f"co-muse-load-{date_iso}",
                        "layers": ["brain", "tags"],
                        "time_window_ru": f"{end_t} → {post_low[0]['time_local']}",
                        "direction": "cause_before_effect",
                        "evidence_level": "C2",
                        "summary_ru": (
                            f"В рабочей сессии Muse ({ms['time_local']}–{end_t}) проявилась {metric_txt}, "
                            f"а затем в {post_low[0]['time_local']} отмечено «{post_low[0]['tag_label_ru']}». "
                            "Можно проверить короткий перерыв в середине блока (C2)."
                        ),
                    }
                )
                break

    # 5. Outdoor weather (low pressure < 1005 hPa or short winter daylight < 450 min) x low energy
    low_pressure_pts = [p for p in outdoor_pts if p.get("pressure_hpa") is not None and float(p["pressure_hpa"]) < 1005.0]
    raw_daylight = solar.get("daylight_minutes")
    short_daylight = (float(raw_daylight) if raw_daylight is not None else 720.0) < 450.0
    if (low_pressure_pts or short_daylight) and low_state_obs:
        reason_bits: list[str] = []
        if low_pressure_pts:
            reason_bits.append(f"пониженное давление на улице ({low_pressure_pts[0]['pressure_hpa']} гПа)")
        if short_daylight:
            reason_bits.append(f"короткий световой день ({solar.get('daylight_label_ru')})")
        co_occurrences.append(
            {
                "id": f"co-outdoor-{date_iso}",
                "layers": ["environment", "tags"],
                "time_window_ru": low_state_obs[0]["time_local"],
                "evidence_level": "C2",
                "summary_ru": (
                    f"Фон внешней среды ({', '.join(reason_bits)}) совпал с отметкой «{low_state_obs[0]['tag_label_ru']}». "
                    f"Наблюдение C2 для контекста дня."
                ),
            }
        )

    # 6. Morning completion note (when next-morning sleep or weigh-in arrived)
    if eff_mode == "next_morning" and (
        phys_daily.get("next_night_sleep_hours") is not None
        or next_sleep_ctx["available"]
        or phys_daily.get("next_morning_weight_kg") is not None
    ):
        morning_bits: list[str] = []
        if next_sleep_ctx["available"] and next_sleep_ctx.get("morning_closure_ru"):
            morning_bits.append(f"ночь после этого дня — {next_sleep_ctx['morning_closure_ru']}")
        elif phys_daily.get("next_night_sleep_hours") is not None:
            morning_bits.append(f"сон после этого дня {phys_daily['next_night_sleep_hours']:.1f} ч")
        if phys_daily.get("next_morning_weight_kg") is not None:
            morning_bits.append(f"утренний вес {phys_daily['next_morning_weight_kg']:.1f} кг")
        co_occurrences.append(
            {
                "id": f"co-morning-closure-{date_iso}",
                "layers": ["physiology"],
                "time_window_ru": "утро следующего дня",
                "evidence_level": "C2",
                "summary_ru": f"Утреннее закрытие дня: {', '.join(morning_bits)}.",
            }
        )

    # 7. Objective cognitive state checks (strictly state_check; warmups never enter cognitive_assessments)
    if cog_list:
        cog_bits: list[str] = []
        for ca in cog_list[:4]:
            k = str(ca.get("kind") or ca.get("test_kind") or "assessment")
            lbl = _COG_ASSESSMENT_LABELS_RU.get(k, k)
            t_loc = str(ca.get("time_local") or "—")
            sc = ca.get("primary_score")
            unit = str(ca.get("primary_unit") or "").strip()
            if sc is not None:
                unit_ru = "мс" if unit == "ms" else ("верных" if unit == "верно" else unit)
                sc_txt = f"{float(sc):g}" + (f" {unit_ru}" if unit_ru else "")
                cog_bits.append(f"{lbl} {sc_txt} в {t_loc}")
            else:
                cog_bits.append(f"{lbl} в {t_loc}")
        first_t = str(cog_list[0].get("time_local") or "в течение дня")
        last_t = str(cog_list[-1].get("time_local") or first_t)
        time_win = first_t if first_t == last_t else f"{first_t}–{last_t}"
        co_occurrences.append(
            {
                "id": f"co-cognitive-{date_iso}",
                "layers": ["brain"],
                "time_window_ru": time_win,
                "evidence_level": "C2",
                "summary_ru": (
                    f"Зафиксированы проверки состояния: {'; '.join(cog_bits)}. "
                    "Наблюдение C2 для контекста дня без выводов о причинах."
                ),
            }
        )

    layers_present = timeline["layers_present"]
    n_layers = len(layers_present)
    drafts_capped = drafts[:2]
    day_analysis = _build_day_analysis(
        date_iso=date_iso,
        timeline=timeline,
        co_occurrences=co_occurrences,
        drafts=drafts_capped,
        filtered_false_matches=filtered_false_matches,
    )

    if co_occurrences:
        headline_ru = (
            f"Сцепка за {date_iso}: собрано {n_layers} слоёв, подтверждено {len(co_occurrences)} направленных связок (C2)"
        )
    elif n_layers > 0:
        headline_ru = (
            f"Сцепка за {date_iso}: собрано {n_layers} слоёв ({', '.join(timeline['layers_present_labels_ru'])}), "
            f"выраженных совпадений нагрузки пока не выделено"
        )
    else:
        headline_ru = f"За {date_iso} пока мало данных по слоям — добавь 1-тап тег или проверь синхронизацию датчиков"

    generated_at = utc_now_iso()

    if persist:
        resolved = validate_no_symlink_health_db_path(live_db_path)
        _ensure_private_dir(resolved.parent)
        conn_w = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
        try:
            ensure_day_synthesis_schema(conn_w)
            conn_w.execute("BEGIN IMMEDIATE")
            conn_w.execute(
                """
                INSERT INTO yamir_day_syntheses (
                    date, generated_at, mode, headline_ru, layers_present_json,
                    co_occurrences_json, hypothesis_drafts_json, day_analysis_json, evidence_level, not_a_diagnosis
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'C2', 1)
                ON CONFLICT(date) DO UPDATE SET
                    generated_at = excluded.generated_at,
                    mode = excluded.mode,
                    headline_ru = excluded.headline_ru,
                    layers_present_json = excluded.layers_present_json,
                    co_occurrences_json = excluded.co_occurrences_json,
                    hypothesis_drafts_json = excluded.hypothesis_drafts_json,
                    day_analysis_json = excluded.day_analysis_json
                """,
                (
                    date_iso,
                    generated_at,
                    eff_mode,
                    headline_ru[:240],
                    json.dumps(layers_present, ensure_ascii=False),
                    json.dumps(co_occurrences, ensure_ascii=False),
                    json.dumps(drafts_capped, ensure_ascii=False),
                    json.dumps(day_analysis, ensure_ascii=False),
                ),
            )
            conn_w.execute("COMMIT")
        except Exception:
            if conn_w.in_transaction:
                conn_w.execute("ROLLBACK")
            raise
        finally:
            _chmod_0600_best_effort(resolved)
            conn_w.close()
        _chmod_0600_best_effort(resolved)

        try:
            log_yamir_activity(
                resolved,
                event_kind="day_synthesis",
                status="ok",
                title_ru=f"Готова сцепка дня за {date_iso}",
                detail_ru=f"Слоёв: {n_layers} · совпадений C2: {len(co_occurrences)} · черновиков гипотез: {len(drafts_capped)}",
                count_new=max(1, len(co_occurrences)),
                deep_link=f"yamir://timeline?mode=day&date={date_iso}",
                event_id=f"act-synth-{date_iso}",
            )
        except Exception:
            pass

    return {
        "ok": True,
        "date": date_iso,
        "generated_at": generated_at,
        "mode": eff_mode,
        "headline_ru": headline_ru,
        "layers_present": layers_present,
        "layers_present_labels_ru": [_LAYER_LABELS_RU.get(k, k) for k in layers_present],
        "co_occurrences": co_occurrences,
        "hypothesis_drafts": drafts_capped,
        "day_analysis": day_analysis,
        "filtered_false_matches": filtered_false_matches,
        "evidence_level": "C2",
        "not_a_diagnosis": True,
    }


def get_day_synthesis_ro(live_db_path: Path | str, target_date: str | date) -> dict[str, Any] | None:
    """Read a persisted day synthesis strictly in `mode=ro` (`None` if not yet generated)."""
    d_obj = target_date if isinstance(target_date, date) else validate_civil_date_str(str(target_date))
    date_iso = d_obj.isoformat()
    conn = _open_ro(live_db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "yamir_day_syntheses"):
            return None
        cols = _table_cols(conn, "yamir_day_syntheses")
        da_sel = "day_analysis_json" if "day_analysis_json" in cols else "NULL AS day_analysis_json"
        deep_sel = "deep_analysis_json" if "deep_analysis_json" in cols else "NULL AS deep_analysis_json"
        row = conn.execute(
            f"""
            SELECT date, generated_at, mode, headline_ru, layers_present_json,
                   co_occurrences_json, hypothesis_drafts_json, {da_sel}, {deep_sel}, evidence_level
            FROM yamir_day_syntheses
            WHERE date = ?
            """,
            (date_iso,),
        ).fetchone()
        if row is None:
            return None
        try:
            layers_present = json.loads(str(row["layers_present_json"] or "[]"))
        except ValueError:
            layers_present = []
        try:
            co_occ = json.loads(str(row["co_occurrences_json"] or "[]"))
        except ValueError:
            co_occ = []
        try:
            drafts = json.loads(str(row["hypothesis_drafts_json"] or "[]"))
        except ValueError:
            drafts = []
        day_analysis = None
        if row["day_analysis_json"]:
            try:
                parsed_da = json.loads(str(row["day_analysis_json"]))
                if isinstance(parsed_da, dict):
                    day_analysis = parsed_da
            except ValueError:
                pass
        deep_analysis = None
        if row["deep_analysis_json"]:
            try:
                parsed_deep = json.loads(str(row["deep_analysis_json"]))
                if isinstance(parsed_deep, dict):
                    deep_analysis = parsed_deep
            except ValueError:
                pass
        return {
            "date": str(row["date"]),
            "generated_at": str(row["generated_at"]),
            "mode": str(row["mode"]),
            "headline_ru": str(row["headline_ru"] or ""),
            "layers_present": layers_present if isinstance(layers_present, list) else [],
            "layers_present_labels_ru": [
                _LAYER_LABELS_RU.get(str(k), str(k))
                for k in (layers_present if isinstance(layers_present, list) else [])
            ],
            "co_occurrences": co_occ if isinstance(co_occ, list) else [],
            "hypothesis_drafts": drafts if isinstance(drafts, list) else [],
            "day_analysis": day_analysis,
            "deep_analysis": deep_analysis,
            "evidence_level": str(row["evidence_level"] or "C2"),
            "not_a_diagnosis": True,
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def promote_synthesis_draft_to_trial(
    *,
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Promote one Day Synthesis hypothesis draft into a real prospective R-01Q trial (`create_hub_trial`)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Request payload must be a JSON object")

    draft_obj: dict[str, Any] | None = None
    raw_date = payload.get("date")
    validated_date: str | None = None
    if raw_date is not None and str(raw_date).strip():
        validated_date = validate_civil_date_str(str(raw_date).strip()).isoformat()
    draft_id = str(payload.get("draft_id") or "").strip()
    if validated_date and draft_id:
        syn = get_day_synthesis_ro(live_db_path, validated_date)
        if syn is None:
            raise ValidationError(f"Day synthesis not found for date {validated_date!r}")
        for d in syn.get("hypothesis_drafts") or []:
            if isinstance(d, Mapping) and str(d.get("draft_id") or "") == draft_id:
                draft_obj = dict(d)
                break
        if draft_obj is None:
            raise ValidationError(f"Hypothesis draft not found: {draft_id!r}")

    question = str(payload.get("question") or (draft_obj or {}).get("question") or "").strip()
    planned_action = str(payload.get("planned_action") or (draft_obj or {}).get("planned_action") or "").strip()
    comparison = str(
        payload.get("comparison_condition")
        or (draft_obj or {}).get("comparison_condition")
        or "Обычный режим без изменения (контроль)"
    ).strip()
    outcome = str(
        payload.get("primary_outcome")
        or (draft_obj or {}).get("primary_outcome")
        or "Субъективная ясность и ресурс дня (1–5)"
    ).strip()
    duration_days = payload.get("duration_days") or (draft_obj or {}).get("duration_days") or 10
    src_date_label = validated_date or str((draft_obj or {}).get("source_date") or "недавний день")
    why = f"Сформировано из «Сцепки дня» за {src_date_label} (наблюдение C2)"

    res = create_hub_trial(
        live_db_path=live_db_path,
        payload={
            "question": question,
            "planned_action": planned_action,
            "comparison_condition": comparison,
            "primary_outcome": outcome,
            "why_it_matters": why,
            "duration_days": duration_days,
        },
    )
    res["promoted_from_draft_id"] = draft_id or None
    res["source_date"] = validated_date
    return res
