"""Pure stdlib hybrid mobile/anywhere ingest for Yamir (ADR-009, Wave 1 Y-Capture).

Supports:
1. Apple Health automated background exports from iOS `Health Auto Export` (JSON webhook),
   normalizing allowlisted metrics into `health_live.db` (`health_daily_metrics`,
   `health_step_intervals`, `health_hr_minutes`) with strict source separation,
   plausible range checks, `missing != 0` discipline, and durable atomic `ingest_receipts`.
2. Muse S Athena mobile recordings from iOS `Mind Monitor` (`.csv` / `.csv.gz`),
   preserving raw EEG 256 Hz + Optics/fNIRS 64 Hz + Motion in immutable `0600`
   archives with SHA-256 verification and indexing technical coverage/contact
   metadata into `health_live.db` (`muse_sessions`).

Safety & Privacy:
- Strictly stdlib; never reads secrets, `.env`, or `private archives`.
- Never deletes original source files during folder scans.
- Never invents diagnoses or merges different physical devices blindly.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
import csv
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any, Mapping
import zlib

from .muse_tracker import (
    DEFAULT_MUSE_RAW_ROOT,
    _atomic_write_json_0600,
    _ensure_private_dir,
    _slugify,
    record_muse_session_to_live_db,
)
from .types import ValidationError, utc_now_iso
from .yamir_probe import detect_text_red_flags, validate_safe_health_db_path

MAX_JSON_PAYLOAD_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_CSV_UPLOAD_BYTES = 32 * 1024 * 1024  # 32 MiB compressed/raw upload
MAX_DECOMPRESSED_CSV_BYTES = 128 * 1024 * 1024  # 128 MiB gzip-bomb cap

_HAE_METRIC_ALIASES: dict[str, str] = {
    "sleep_analysis": "sleep_duration_minutes",
    "sleep": "sleep_duration_minutes",
    "step_count": "steps",
    "steps": "steps",
    "resting_heart_rate": "resting_heart_rate_bpm",
    "resting_hr": "resting_heart_rate_bpm",
    "heart_rate_variability": "hrv_avg_ms",
    "heart_rate_variability_sdnn": "hrv_avg_ms",
    "hrv": "hrv_avg_ms",
    "heart_rate": "heart_rate_bpm_minute",
    "weight_body_mass": "weight_kg",
    "body_mass": "weight_kg",
    "respiratory_rate": "respiratory_rate",
    "blood_oxygen_saturation": "blood_oxygen_pct",
    "active_energy": "active_energy_kcal",
    "blood_pressure": "blood_pressure",
    "blood_pressure_systolic": "blood_pressure_systolic",
    "systolic_blood_pressure": "blood_pressure_systolic",
    "blood_pressure_diastolic": "blood_pressure_diastolic",
    "diastolic_blood_pressure": "blood_pressure_diastolic",
}

_SOURCE_SLUG_RE = re.compile(r"[^a-z0-9._-]+")
_COMPACT_TZ_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*([+-]\d{2})(\d{2})$"
)
_MM_TS_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S.%f",
    "%Y/%m/%d %H:%M:%S",
)


@lru_cache(maxsize=64)
def _tz_for_offset(tz_offset_minutes: int) -> timezone:
    return timezone(timedelta(minutes=tz_offset_minutes))


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", ".")
        if not cleaned:
            return None
        value = cleaned
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _normalize_source_id(raw_source: Any, *, default: str = "apple_health") -> str:
    if not isinstance(raw_source, str) or not raw_source.strip():
        return default
    slug = _SOURCE_SLUG_RE.sub("_", raw_source.strip().lower()).strip("_")
    return (slug or default)[:64]


def _parse_flexible_datetime(raw: Any, *, tz_offset_minutes: int = 180) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    local_tz = _tz_for_offset(tz_offset_minutes)

    if "/" not in text:
        iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        m_compact_tz = _COMPACT_TZ_RE.match(iso_candidate)
        if m_compact_tz:
            iso_candidate = f"{m_compact_tz.group(1)}{m_compact_tz.group(2)}:{m_compact_tz.group(3)}"
        try:
            parsed = datetime.fromisoformat(iso_candidate)
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return parsed.replace(tzinfo=local_tz)
            return parsed.astimezone(local_tz)
        except ValueError:
            pass

    for fmt in _MM_TS_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=local_tz)
        except ValueError:
            continue
    return None


def _allow_unknown_quality(conn: sqlite3.Connection, table: str, column: str) -> None:
    """Allow unknown quality without reinterpreting any historical percentages."""

    if (table, column) not in {("sensor_sessions", "clean_pct"), ("muse_sessions", "eeg_coverage_pct")}:
        raise ValueError("Unexpected quality column")

    def required() -> bool:
        return any(r[1] == column and r[3] for r in conn.execute(f"PRAGMA table_info({table})"))

    if not required():
        return

    # Use a portable rebuild. Keep views pointing at sensor_sessions and
    # prevent ON DELETE actions during DROP. Both settings are connection-local.
    foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    legacy_rename = conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("PRAGMA legacy_alter_table=ON")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if not required():  # A concurrent writer finished the migration.
                return
            ddl = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()[0]
            columns, count = re.subn(
                rf"(?i)([(,]\s*{column}\s+REAL)\s+NOT\s+NULL\b", r"\1", ddl[ddl.index("("):]
            )
            if count != 1:
                raise sqlite3.DatabaseError("Unexpected quality column schema")
            objects = conn.execute(
                f"SELECT sql FROM sqlite_master WHERE tbl_name='{table}' "
                "AND type IN ('index', 'trigger') AND sql IS NOT NULL"
            ).fetchall()
            conn.execute(f"CREATE TABLE {table}_nullable " + columns)
            names = ", ".join(
                '"' + r[1].replace('"', '""') + '"' for r in conn.execute(f"PRAGMA table_info({table})")
            )
            conn.execute(f"INSERT INTO {table}_nullable(rowid, {names}) SELECT rowid, * FROM {table}")
            conn.execute(f"DROP TABLE {table}")
            conn.execute(f"ALTER TABLE {table}_nullable RENAME TO {table}")
            if required():
                raise sqlite3.DatabaseError("quality column still requires a value")
            for obj in objects:
                conn.execute(obj[0])
    finally:
        conn.execute(f"PRAGMA legacy_alter_table={legacy_rename}")
        conn.execute(f"PRAGMA foreign_keys={foreign_keys}")


def _ensure_live_ingest_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS health_daily_metrics (
            dedup_key TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            value REAL NOT NULL,
            unit TEXT NOT NULL,
            source_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            available_at TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            delivery_id TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hdm_metric_date ON health_daily_metrics(metric_name, date)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS health_step_intervals (
            interval_key TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            date TEXT NOT NULL,
            interval_iso TEXT NOT NULL,
            qty REAL NOT NULL,
            interval_seconds INTEGER,
            available_at TEXT NOT NULL,
            delivery_id TEXT NOT NULL
        )
        """
    )
    if "interval_seconds" not in {row[1] for row in conn.execute("PRAGMA table_info(health_step_intervals)")}:
        try:
            conn.execute("ALTER TABLE health_step_intervals ADD COLUMN interval_seconds INTEGER")
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hsi_src_date ON health_step_intervals(source_id, date)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS health_hr_minutes (
            dedup_key TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            minute_iso TEXT NOT NULL,
            bpm REAL NOT NULL,
            source_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            available_at TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            delivery_id TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hhm_date_min ON health_hr_minutes(date, minute_iso)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS health_blood_pressure (
            dedup_key TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            measured_at TEXT NOT NULL,
            systolic_mmhg REAL NOT NULL,
            diastolic_mmhg REAL NOT NULL,
            pulse_bpm REAL,
            source_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            available_at TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            delivery_id TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hbp_date_measured ON health_blood_pressure(date, measured_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS health_sleep_sessions (
            dedup_key TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            source_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            start_utc TEXT NOT NULL,
            end_utc TEXT NOT NULL,
            start_local TEXT NOT NULL,
            end_local TEXT NOT NULL,
            minutes_in_period REAL NOT NULL,
            minutes_asleep REAL NOT NULL,
            minutes_awake REAL NOT NULL,
            efficiency_pct REAL,
            deep_minutes REAL,
            rem_minutes REAL,
            light_minutes REAL,
            awake_minutes REAL,
            is_main_sleep INTEGER NOT NULL DEFAULT 1,
            stages_json TEXT NOT NULL DEFAULT '[]',
            short_awakenings_json TEXT NOT NULL DEFAULT '[]',
            available_at TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            delivery_id TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_health_sleep_sessions_date ON health_sleep_sessions(date, source_id)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ingest_receipts (
            delivery_id TEXT PRIMARY KEY,
            source_kind TEXT NOT NULL,
            status TEXT NOT NULL,
            records_accepted INTEGER NOT NULL,
            records_skipped_duplicate INTEGER NOT NULL,
            records_rejected INTEGER NOT NULL,
            payload_sha256 TEXT NOT NULL,
            received_at TEXT NOT NULL,
            details_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS muse_sessions (
            session_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            device TEXT NOT NULL,
            preset TEXT NOT NULL,
            label TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            recording_status TEXT NOT NULL,
            chunks_flushed INTEGER NOT NULL,
            eeg_samples INTEGER NOT NULL,
            motion_samples INTEGER NOT NULL,
            optics_samples INTEGER NOT NULL,
            eeg_coverage_pct REAL,
            motion_coverage_pct REAL NOT NULL,
            optics_coverage_pct REAL NOT NULL,
            quality_flags_json TEXT NOT NULL,
            manifest_sha256 TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_muse_sessions_date ON muse_sessions(date)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sensor_sessions (
            session_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            device_family TEXT NOT NULL,
            source_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            template_id TEXT NOT NULL,
            hypothesis_id TEXT,
            trial_id TEXT,
            started_at TEXT NOT NULL,
            ended_at TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            clean_pct REAL,
            recording_status TEXT NOT NULL,
            summary_json TEXT NOT NULL DEFAULT '{}',
            manifest_sha256 TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )
        """
    )
    _allow_unknown_quality(conn, "sensor_sessions", "clean_pct")
    _allow_unknown_quality(conn, "muse_sessions", "eeg_coverage_pct")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sensor_sessions_date_family ON sensor_sessions(date, device_family)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sensor_session_epochs (
            session_id TEXT NOT NULL,
            epoch_idx INTEGER NOT NULL,
            ts_utc TEXT NOT NULL,
            elapsed_sec REAL NOT NULL,
            metrics_json TEXT NOT NULL DEFAULT '{}',
            recorded_at TEXT NOT NULL,
            PRIMARY KEY (session_id, epoch_idx)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sensor_session_epochs_sid ON sensor_session_epochs(session_id, elapsed_sec)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sensor_session_markers (
            session_id TEXT NOT NULL,
            marker_id TEXT NOT NULL,
            tag TEXT NOT NULL,
            label_ru TEXT NOT NULL,
            phase_role TEXT NOT NULL DEFAULT 'point',
            elapsed_sec REAL NOT NULL,
            ts_utc TEXT,
            source TEXT NOT NULL DEFAULT 'live',
            created_at TEXT NOT NULL,
            PRIMARY KEY (session_id, marker_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sensor_session_markers_sid ON sensor_session_markers(session_id, elapsed_sec)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cognitive_assessments (
            assessment_id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            kind TEXT NOT NULL,
            measured_at TEXT NOT NULL,
            linked_session_id TEXT,
            linked_trial_id TEXT,
            primary_score REAL NOT NULL,
            primary_unit TEXT NOT NULL,
            metrics_json TEXT NOT NULL DEFAULT '{}',
            source_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cog_assess_date_kind ON cognitive_assessments(date, kind)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS apns_devices (
            device_id TEXT PRIMARY KEY,
            token_hex TEXT NOT NULL,
            token_sha256 TEXT NOT NULL,
            environment TEXT NOT NULL,
            platform TEXT NOT NULL DEFAULT 'ios',
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        )
        """
    )


def _open_rw_live_db(live_db_path: Path | str) -> tuple[sqlite3.Connection, Path]:
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)
    conn = sqlite3.connect(str(resolved), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    _ensure_live_ingest_schema(conn)
    return conn, resolved


def _chmod_0600_best_effort(path: Path) -> None:
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        try:
            if candidate.exists() and not candidate.is_symlink():
                os.chmod(candidate, 0o600)
        except OSError:
            pass


def _plausible_metric_value(metric_name: str, value: float) -> bool:
    """Validate plausible positive/physiological bounds without confusing unworn 0-fill buckets with measurements."""
    if not math.isfinite(value):
        return False
    bounds: dict[str, tuple[float, float]] = {
        "sleep_duration_minutes": (1.0, 1440.0),
        "steps": (0.001, 200_000.0),
        "resting_heart_rate_bpm": (25.0, 220.0),
        "hrv_avg_ms": (1.0, 500.0),
        "heart_rate_bpm_minute": (25.0, 240.0),
        "weight_kg": (25.0, 300.0),
        "respiratory_rate": (4.0, 60.0),
        "blood_oxygen_pct": (50.0, 100.0),
        "active_energy_kcal": (0.001, 15_000.0),
    }
    lo, hi = bounds.get(metric_name, (0.001, 1e9))
    return lo <= value <= hi


def _plausible_blood_pressure(
    systolic: float,
    diastolic: float,
    pulse_bpm: float | None = None,
) -> bool:
    """Validate plausible arterial blood pressure bounds (mmHg) and optional resting cuff pulse (bpm)."""
    if not (math.isfinite(systolic) and math.isfinite(diastolic)):
        return False
    if not (60.0 <= systolic <= 260.0 and 35.0 <= diastolic <= 160.0):
        return False
    if systolic <= diastolic:
        return False
    if pulse_bpm is not None:
        if not math.isfinite(pulse_bpm) or not (30.0 <= pulse_bpm <= 220.0):
            return False
    return True


def _bp_pressure_to_mmhg(value: float, unit_norm: str) -> float:
    if unit_norm == "kpa":
        return value * 7.5006156
    return value


def _extract_hae_bp_point(
    units: str,
    point: Mapping[str, Any],
) -> tuple[float, float, float | None] | None:
    """Extract (systolic_mmhg, diastolic_mmhg, pulse_bpm|None) from a HAE/Shortcut blood_pressure point."""
    unit_norm = units.strip().lower()
    lower_map = {str(k).strip().lower(): v for k, v in point.items()}

    raw_sys = None
    for key in ("systolic", "systolic_mmhg", "sys"):
        if key in lower_map and lower_map[key] is not None:
            raw_sys = lower_map[key]
            break

    raw_dia = None
    for key in ("diastolic", "diastolic_mmhg", "dia"):
        if key in lower_map and lower_map[key] is not None:
            raw_dia = lower_map[key]
            break

    sys_val = _safe_float(raw_sys)
    dia_val = _safe_float(raw_dia)
    if sys_val is None or dia_val is None:
        return None

    sys_mmhg = round(_bp_pressure_to_mmhg(sys_val, unit_norm), 1)
    dia_mmhg = round(_bp_pressure_to_mmhg(dia_val, unit_norm), 1)

    pulse_bpm: float | None = None
    for key in ("pulse", "pulse_bpm", "heart_rate", "heartrate"):
        if key in lower_map:
            raw_pulse = lower_map[key]
            if raw_pulse is None or (isinstance(raw_pulse, str) and not raw_pulse.strip()):
                pulse_bpm = None
            else:
                parsed_pulse = _safe_float(raw_pulse)
                if parsed_pulse is None:
                    return None
                pulse_bpm = round(parsed_pulse, 1)
            break

    if not _plausible_blood_pressure(sys_mmhg, dia_mmhg, pulse_bpm):
        return None
    return sys_mmhg, dia_mmhg, pulse_bpm


def _normalize_hae_metric_name(raw_name: Any) -> str | None:
    if not isinstance(raw_name, str) or not raw_name.strip():
        return None
    slug = re.sub(r"[^a-z0-9]+", "_", raw_name.strip().lower()).strip("_")
    return _HAE_METRIC_ALIASES.get(slug)


def _extract_hae_point_value(metric_name: str, units: str, point: Mapping[str, Any]) -> tuple[float | None, str]:
    unit_norm = units.strip().lower()

    if metric_name == "sleep_duration_minutes":
        val = _safe_float(point.get("asleep"))
        if val is None:
            val = _safe_float(point.get("totalSleep"))
        if val is None:
            stage_vals = [
                _safe_float(point.get(k))
                for k in ("core", "deep", "rem")
                if point.get(k) is not None
            ]
            valid_stages = [v for v in stage_vals if v is not None and v >= 0.0]
            if valid_stages:
                val = sum(valid_stages)
        if val is None:
            val = _safe_float(point.get("qty"))
        if val is None:
            return None, "min"
        if unit_norm in ("hr", "hrs", "hour", "hours") or (not unit_norm and 0.0 < val <= 24.0):
            val = val * 60.0
        elif unit_norm in ("s", "sec", "secs", "second", "seconds"):
            val = val / 60.0
        return round(val, 2), "min"

    if metric_name == "heart_rate_bpm_minute":
        val = _safe_float(point.get("Avg"))
        if val is None:
            val = _safe_float(point.get("avg"))
        if val is None:
            val = _safe_float(point.get("qty"))
        return (round(val, 2) if val is not None else None), "bpm"

    if metric_name == "weight_kg":
        val = _safe_float(point.get("qty"))
        if val is None:
            return None, "kg"
        if unit_norm in ("lb", "lbs", "pound", "pounds"):
            val = val * 0.45359237
        return round(val, 3), "kg"

    if metric_name == "blood_oxygen_pct":
        val = _safe_float(point.get("qty"))
        if val is None:
            return None, "%"
        if 0.5 <= val <= 1.0:
            val = val * 100.0
        return round(val, 2), "%"

    if metric_name == "active_energy_kcal":
        val = _safe_float(point.get("qty"))
        if val is None:
            return None, "kcal"
        if unit_norm in ("kj", "kilojoule", "kilojoules"):
            val = val / 4.184
        return round(val, 2), "kcal"

    val = _safe_float(point.get("qty"))
    if val is None:
        val = _safe_float(point.get("avg"))
    default_units = {
        "steps": "count",
        "resting_heart_rate_bpm": "bpm",
        "hrv_avg_ms": "ms",
        "respiratory_rate": "count/min",
    }
    return (round(val, 3) if val is not None else None), (units.strip() or default_units.get(metric_name, "unit"))


def _receipt_response(row: sqlite3.Row, *, resolved_db: Path, replayed: bool) -> dict[str, Any]:
    return {
        "ok": True,
        "replayed": replayed,
        "delivery_id": str(row["delivery_id"]),
        "source_kind": str(row["source_kind"]),
        "status": str(row["status"]),
        "records_accepted": int(row["records_accepted"]),
        "records_skipped_duplicate": int(row["records_skipped_duplicate"]),
        "records_rejected": int(row["records_rejected"]),
        "payload_sha256": str(row["payload_sha256"]),
        "received_at": str(row["received_at"]),
        "live_db": str(resolved_db),
    }


def _step_total_without_overlap(rows: list[sqlite3.Row]) -> float:
    """Maximum supported sum over whole, non-overlapping intervals of one source.

    A partial overlap has no known split. Never prorate step counts. Legacy rows
    occupy their original time bin for deduplication only, not for matching HR.
    """
    intervals = []
    for row in rows:
        start = _parse_flexible_datetime(row["interval_iso"], tz_offset_minutes=0)
        if start is None:
            continue
        seconds = row["interval_seconds"] or 60
        intervals.append((start + timedelta(seconds=seconds), start, row["qty"]))
    ends = []
    best = [0.0]
    for end, start, qty in sorted(intervals):
        prior = bisect_right(ends, start)
        best.append(max(best[-1], best[prior] + qty))
        ends.append(end)
    return round(best[-1], 1)


def ingest_health_auto_export_payload(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    delivery_id: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Idempotently ingest an iOS `Health Auto Export` JSON webhook payload into `health_live.db`."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Health Auto Export payload must be a JSON object")

    canonical_bytes = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(canonical_bytes) > MAX_JSON_PAYLOAD_BYTES:
        raise ValidationError("Health Auto Export payload exceeds maximum size limit")
    payload_sha = hashlib.sha256(canonical_bytes).hexdigest()

    eff_delivery_id = (
        delivery_id.strip()
        if isinstance(delivery_id, str) and delivery_id.strip()
        else f"hae:{payload_sha[:24]}"
    )
    if len(eff_delivery_id) > 128:
        raise ValidationError("delivery_id exceeds maximum length (128)")

    data_block = payload.get("data") if isinstance(payload.get("data"), Mapping) else payload
    metrics_raw = data_block.get("metrics")
    if not isinstance(metrics_raw, list):
        raise ValidationError("Health Auto Export payload must contain a 'metrics' list")

    now_iso = utc_now_iso()

    step_interval_rows: list[tuple[str, str, str, str, str, float, str, str, float | None]] = []
    touched_step_days: dict[tuple[str, str], str] = {}
    daily_rows: list[tuple[str, str, str, float, str, str, str, str, str, str]] = []
    hr_rows: list[tuple[str, str, str, float, str, str, str, str, str]] = []
    bp_rows: list[tuple[str, str, str, float, float, float | None, str, str, str, str, str]] = []
    bp_split_pending: dict[tuple[str, str], dict[str, Any]] = {}

    rejected = 0
    metrics_seen: set[str] = set()

    for entry in metrics_raw:
        if not isinstance(entry, Mapping):
            rejected += 1
            continue
        metric_name = _normalize_hae_metric_name(entry.get("name"))
        if metric_name is None:
            continue
        units = str(entry.get("units") or "")
        points = entry.get("data")
        if not isinstance(points, list):
            rejected += 1
            continue

        for pt in points:
            if not isinstance(pt, Mapping):
                rejected += 1
                continue
            raw_date = pt.get("date") or pt.get("sleepEnd") or pt.get("endDate")
            if metric_name == "steps":
                raw_date = pt.get("startDate") or raw_date
            dt = _parse_flexible_datetime(raw_date, tz_offset_minutes=tz_offset_minutes)
            if dt is None:
                rejected += 1
                continue

            raw_device = str(pt.get("source") or entry.get("source") or "Apple Health").strip()[:80]
            source_id = _normalize_source_id(raw_device, default="apple_health")
            civil_date = dt.date().isoformat()
            utc_dt = dt.astimezone(timezone.utc)
            available_iso = utc_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            sample_minute_utc = utc_dt.replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%MZ")

            if metric_name == "blood_pressure":
                bp_parsed = _extract_hae_bp_point(units, pt)
                if bp_parsed is None:
                    rejected += 1
                    continue
                sys_mmhg, dia_mmhg, pulse_bpm = bp_parsed
                dedup_key = hashlib.sha256(f"bp|{source_id}|{sample_minute_utc}".encode("utf-8")).hexdigest()
                bp_rows.append(
                    (
                        dedup_key,
                        civil_date,
                        dt.isoformat(),
                        sys_mmhg,
                        dia_mmhg,
                        pulse_bpm,
                        source_id,
                        raw_device,
                        available_iso,
                        now_iso,
                        eff_delivery_id,
                    )
                )
                metrics_seen.add("blood_pressure")
                continue

            if metric_name in ("blood_pressure_systolic", "blood_pressure_diastolic"):
                raw_val = _safe_float(pt.get("qty"))
                if raw_val is None:
                    raw_val = _safe_float(pt.get("avg"))
                if raw_val is None:
                    rejected += 1
                    continue
                mmhg_val = round(_bp_pressure_to_mmhg(raw_val, units.strip().lower()), 1)
                slot_key = (source_id, sample_minute_utc)
                slot = bp_split_pending.setdefault(
                    slot_key,
                    {
                        "date": civil_date,
                        "measured_at": dt.isoformat(),
                        "source_id": source_id,
                        "device_name": raw_device,
                        "available_at": available_iso,
                        "count": 0,
                    },
                )
                slot["count"] += 1
                if metric_name == "blood_pressure_systolic":
                    slot["systolic"] = mmhg_val
                else:
                    slot["diastolic"] = mmhg_val
                continue

            val, canonical_unit = _extract_hae_point_value(metric_name, units, pt)
            step_daily = step_minute = False
            if metric_name == "steps":
                granularity = str(pt.get("granularity") or entry.get("granularity") or "").lower()
                end = _parse_flexible_datetime(pt.get("endDate"), tz_offset_minutes=tz_offset_minutes)
                if pt.get("endDate"):
                    interval_seconds = (end - dt).total_seconds() if end and end > dt else None
                else:
                    interval_seconds = {"minute": 60, "1min": 60, "1m": 60, "hour": 3600,
                                        "hourly": 3600, "15min": 900, "5min": 300}.get(granularity)
                step_daily = (len(str(raw_date).strip()) == 10 or granularity in ("day", "daily", "1d")
                              or (end is not None and end - dt >= timedelta(hours=23)))
                step_minute = not step_daily and interval_seconds == 60
            # Unqualified zero-fill buckets still lack evidence of wear.
            if val is None or not (_plausible_metric_value(metric_name, val) or (step_minute and val == 0)):
                rejected += 1
                continue

            metrics_seen.add(metric_name)

            if metric_name == "heart_rate_bpm_minute":
                minute_dt = dt.replace(second=0, microsecond=0)
                minute_iso = minute_dt.isoformat()
                dedup_key = hashlib.sha256(f"hr|{source_id}|{sample_minute_utc}".encode("utf-8")).hexdigest()
                hr_rows.append(
                    (
                        dedup_key,
                        civil_date,
                        minute_iso,
                        float(val),
                        source_id,
                        raw_device,
                        available_iso,
                        now_iso,
                        eff_delivery_id,
                    )
                )
            elif step_daily:
                key = hashlib.sha256(f"daily|{source_id}|steps|{civil_date}".encode()).hexdigest()
                daily_rows.append((key, civil_date, "steps", float(val), "count", source_id, raw_device,
                                   available_iso, now_iso, eff_delivery_id))
            elif metric_name == "steps":
                # Keep the existing key for minute and legacy rows. Coarser
                # buckets sharing the same start must not overwrite those rows.
                interval_start = available_iso if utc_dt.second or utc_dt.microsecond else sample_minute_utc
                width = ("|" + str(interval_seconds).removesuffix(".0")
                         if interval_seconds not in (60, None) else "")
                interval_key = hashlib.sha256(
                    f"steps|{source_id}|{interval_start}{width}".encode("utf-8")
                ).hexdigest()
                step_interval_rows.append(
                    (
                        interval_key,
                        source_id,
                        raw_device,
                        civil_date,
                        interval_start,
                        float(val),
                        available_iso,
                        eff_delivery_id,
                        interval_seconds,
                    )
                )
                touched_step_days[(source_id, civil_date)] = raw_device
            elif metric_name == "sleep_duration_minutes":
                # One sleep summary per (source_id, wake_civil_date); updated if later sync completes night
                dedup_key = hashlib.sha256(
                    f"daily|{source_id}|sleep_duration_minutes|{civil_date}".encode("utf-8")
                ).hexdigest()
                daily_rows.append(
                    (
                        dedup_key,
                        civil_date,
                        metric_name,
                        float(val),
                        canonical_unit,
                        source_id,
                        raw_device,
                        available_iso,
                        now_iso,
                        eff_delivery_id,
                    )
                )
            else:
                # Multi-sample daily metrics (HRV, RHR, SpO2, respiratory, weight, active energy):
                # deduplicate by sample UTC minute so distinct intraday readings are preserved.
                dedup_key = hashlib.sha256(
                    f"daily|{source_id}|{metric_name}|{sample_minute_utc}".encode("utf-8")
                ).hexdigest()
                daily_rows.append(
                    (
                        dedup_key,
                        civil_date,
                        metric_name,
                        float(val),
                        canonical_unit,
                        source_id,
                        raw_device,
                        available_iso,
                        now_iso,
                        eff_delivery_id,
                    )
                )

    for (src_id, minute_utc), slot in sorted(bp_split_pending.items()):
        sys_v = slot.get("systolic")
        dia_v = slot.get("diastolic")
        if (
            isinstance(sys_v, float)
            and isinstance(dia_v, float)
            and _plausible_blood_pressure(sys_v, dia_v, None)
        ):
            dedup_key = hashlib.sha256(f"bp|{src_id}|{minute_utc}".encode("utf-8")).hexdigest()
            bp_rows.append(
                (
                    dedup_key,
                    str(slot["date"]),
                    str(slot["measured_at"]),
                    sys_v,
                    dia_v,
                    None,
                    src_id,
                    str(slot["device_name"]),
                    str(slot["available_at"]),
                    now_iso,
                    eff_delivery_id,
                )
            )
            metrics_seen.add("blood_pressure")
        else:
            rejected += int(slot.get("count", 1))

    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM ingest_receipts WHERE delivery_id = ?",
            (eff_delivery_id,),
        ).fetchone()
        if existing is not None:
            conn.execute("ROLLBACK")
            if existing["payload_sha256"] != payload_sha:
                raise ValidationError(
                    "delivery_id conflict: different payload submitted under existing delivery_id"
                )
            return _receipt_response(existing, resolved_db=resolved_db, replayed=True)

        accepted = 0
        skipped_dup = 0

        for row in step_interval_rows:
            if row[8] == 60:
                # Old databases may already have an hourly bucket at the minute key.
                prev = conn.execute("SELECT interval_seconds FROM health_step_intervals WHERE interval_key=?",
                                    (row[0],)).fetchone()
                if prev and prev[0] not in (None, 60):
                    key = hashlib.sha256(f"steps|{row[1]}|{row[4]}|60".encode()).hexdigest()
                    row = (key, *row[1:])
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO health_step_intervals (
                    interval_key, source_id, device_name, date,
                    interval_iso, qty, available_at, delivery_id, interval_seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
            if cur.rowcount == 1:
                accepted += 1
            else:
                upd = conn.execute(
                    """
                    UPDATE health_step_intervals
                    SET qty = ?, available_at = ?, delivery_id = ?, interval_seconds = ?
                    WHERE interval_key = ? AND (
                        (interval_seconds IS ? AND qty < ?)
                        OR (interval_seconds IS NULL AND ? = 60 AND qty <= ?)
                    )
                    """,
                    (row[5], row[6], row[7], row[8], row[0], row[8], row[5], row[8], row[5]),
                )
                if upd.rowcount == 1:
                    accepted += 1
                else:
                    skipped_dup += 1

        # Recompute per-source daily step totals cleanly from deduplicated intervals
        for (source_id, civil_date), device_name in sorted(touched_step_days.items()):
            intervals = conn.execute(
                """
                SELECT interval_iso, interval_seconds, qty, available_at
                FROM health_step_intervals
                WHERE source_id = ? AND date = ?
                """,
                (source_id, civil_date),
            ).fetchall()
            total_qty = _step_total_without_overlap(intervals)
            max_avail = max((r["available_at"] for r in intervals), default=now_iso)
            if _plausible_metric_value("steps", total_qty):
                daily_step_key = hashlib.sha256(
                    f"daily|{source_id}|steps|{civil_date}".encode("utf-8")
                ).hexdigest()
                conn.execute(
                    """
                    INSERT INTO health_daily_metrics (
                        dedup_key, date, metric_name, value, unit,
                        source_id, device_name, available_at, ingested_at, delivery_id
                    ) VALUES (?, ?, 'steps', ?, 'count', ?, ?, ?, ?, ?)
                    ON CONFLICT(dedup_key) DO UPDATE SET
                        value = MAX(health_daily_metrics.value, excluded.value),
                        available_at = excluded.available_at,
                        ingested_at = excluded.ingested_at,
                        delivery_id = excluded.delivery_id
                    """,
                    (
                        daily_step_key,
                        civil_date,
                        total_qty,
                        source_id,
                        device_name,
                        max_avail,
                        now_iso,
                        eff_delivery_id,
                    ),
                )

        for row in daily_rows:
            if row[2] in ("sleep_duration_minutes", "steps"):
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO health_daily_metrics (
                        dedup_key, date, metric_name, value, unit,
                        source_id, device_name, available_at, ingested_at, delivery_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
                if cur.rowcount == 1:
                    accepted += 1
                else:
                    upd = conn.execute(
                        """
                        UPDATE health_daily_metrics
                        SET value = ?, available_at = ?, ingested_at = ?, delivery_id = ?
                        WHERE dedup_key = ? AND value < ?
                        """,
                        (row[3], row[7], row[8], row[9], row[0], row[3]),
                    )
                    if upd.rowcount == 1:
                        accepted += 1
                    else:
                        skipped_dup += 1
            else:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO health_daily_metrics (
                        dedup_key, date, metric_name, value, unit,
                        source_id, device_name, available_at, ingested_at, delivery_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
                if cur.rowcount == 1:
                    accepted += 1
                else:
                    skipped_dup += 1

        if hr_rows:
            before = conn.total_changes
            conn.executemany(
                """
                INSERT OR IGNORE INTO health_hr_minutes (
                    dedup_key, date, minute_iso, bpm,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                hr_rows,
            )
            inserted = conn.total_changes - before
            accepted += inserted
            skipped_dup += len(hr_rows) - inserted

        if bp_rows:
            before = conn.total_changes
            conn.executemany(
                """
                INSERT OR IGNORE INTO health_blood_pressure (
                    dedup_key, date, measured_at, systolic_mmhg, diastolic_mmhg, pulse_bpm,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                bp_rows,
            )
            inserted = conn.total_changes - before
            accepted += inserted
            skipped_dup += len(bp_rows) - inserted

        status = "imported" if accepted > 0 or skipped_dup > 0 else "empty"
        details = {
            "metrics_seen": sorted(metrics_seen),
            "daily_candidates": len(daily_rows) + len(touched_step_days),
            "step_interval_candidates": len(step_interval_rows),
            "hr_minute_candidates": len(hr_rows),
            "blood_pressure_candidates": len(bp_rows),
        }
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eff_delivery_id,
                "health_auto_export",
                status,
                accepted,
                skipped_dup,
                rejected,
                payload_sha,
                now_iso,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "replayed": False,
        "delivery_id": eff_delivery_id,
        "source_kind": "health_auto_export",
        "status": status,
        "records_accepted": accepted,
        "records_skipped_duplicate": skipped_dup,
        "records_rejected": rejected,
        "metrics_seen": sorted(metrics_seen),
        "payload_sha256": payload_sha,
        "received_at": now_iso,
        "live_db": str(resolved_db),
    }


def _read_bounded_csv_bytes(raw_bytes: bytes, *, is_gzip: bool) -> bytes:
    if len(raw_bytes) > MAX_CSV_UPLOAD_BYTES:
        raise ValidationError("Mind Monitor CSV payload exceeds maximum upload size (32 MiB)")
    if not is_gzip:
        return raw_bytes
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes), mode="rb") as gz:
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = gz.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DECOMPRESSED_CSV_BYTES:
                    raise ValidationError("Decompressed Mind Monitor CSV exceeds 128 MiB safety limit")
                chunks.append(chunk)
            return b"".join(chunks)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValidationError(f"Invalid gzip Mind Monitor CSV: {exc}") from exc


def _atomic_write_bytes_0600(path: Path, data: bytes) -> None:
    _ensure_private_dir(path.parent)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def ingest_mind_monitor_csv(
    *,
    live_db_path: Path | str,
    archive_root: Path | str = DEFAULT_MUSE_RAW_ROOT,
    csv_path: Path | str | None = None,
    raw_bytes: bytes | None = None,
    filename_hint: str | None = None,
    label: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Archive and index a `Mind Monitor` CSV/CSV.GZ recording from Muse S Athena (EEG + fNIRS + Motion)."""
    if (csv_path is None) == (raw_bytes is None):
        raise ValidationError("Provide exactly one of csv_path or raw_bytes")

    validated_archive = validate_safe_health_db_path(archive_root)
    validated_db = validate_safe_health_db_path(live_db_path)

    source_name = filename_hint or "mind_monitor.csv"
    if csv_path is not None:
        validated_src = validate_safe_health_db_path(csv_path)
        if not validated_src.is_file():
            raise ValidationError(f"Mind Monitor CSV file not found: {validated_src.name}")
        size = validated_src.stat().st_size
        if size > MAX_CSV_UPLOAD_BYTES:
            raise ValidationError("Mind Monitor CSV file exceeds 32 MiB upload cap")
        raw_payload = validated_src.read_bytes()
        source_name = validated_src.name
    else:
        assert raw_bytes is not None
        raw_payload = raw_bytes

    is_gzip = source_name.lower().endswith(".gz") or raw_payload[:2] == b"\x1f\x8b"
    csv_bytes = _read_bounded_csv_bytes(raw_payload, is_gzip=is_gzip)
    if b"\x00" in csv_bytes:
        raise ValidationError("Mind Monitor CSV must not contain NUL bytes")
    csv_sha = hashlib.sha256(csv_bytes).hexdigest()
    delivery_id = f"mind_monitor:{csv_sha[:24]}"

    conn, resolved_db = _open_rw_live_db(validated_db)
    try:
        existing = conn.execute(
            "SELECT * FROM ingest_receipts WHERE delivery_id = ?",
            (delivery_id,),
        ).fetchone()
        if existing is not None:
            details = json.loads(existing["details_json"]) if existing["details_json"] else {}
            return {
                "ok": True,
                "replayed": True,
                "delivery_id": delivery_id,
                "source_kind": "mind_monitor",
                "status": existing["status"],
                "session_id": details.get("session_id"),
                "payload_sha256": existing["payload_sha256"],
                "received_at": existing["received_at"],
                "live_db": str(resolved_db),
            }
    finally:
        conn.close()

    try:
        with io.TextIOWrapper(io.BytesIO(csv_bytes), encoding="utf-8-sig", newline="") as text_stream:
            reader = csv.reader(text_stream)
            raw_headers = next(reader, None)
            if not raw_headers:
                raise ValidationError("Mind Monitor CSV is missing header row")

            headers = [h.strip() for h in raw_headers]
            header_idx = {h.lower(): idx for idx, h in enumerate(headers)}

            ts_idx = header_idx.get("timestamp")
            if ts_idx is None:
                raise ValidationError("Mind Monitor CSV missing required 'TimeStamp' column")

            eeg_idxs = [
                header_idx[k]
                for k in ("raw_tp9", "raw_af7", "raw_af8", "raw_tp10")
                if k in header_idx
            ]
            if not eeg_idxs:
                raise ValidationError("Mind Monitor CSV missing required RAW_TP9..RAW_TP10 EEG columns")
            eeg_cols = [headers[idx] for idx in eeg_idxs]

            optics_idxs = [
                idx for idx, h in enumerate(headers) if h.lower().startswith(("optics", "fnirs", "ppg_"))
            ]
            optics_cols = [headers[idx] for idx in optics_idxs]
            motion_idxs = [
                idx for idx, h in enumerate(headers) if h.lower().startswith(("accelerometer_", "gyro_"))
            ]
            motion_cols = [headers[idx] for idx in motion_idxs]
            hsi_idxs = [
                header_idx[k]
                for k in ("hsi_tp9", "hsi_af7", "hsi_af8", "hsi_tp10")
                if k in header_idx
            ]
            elements_idx = header_idx.get("elements")

            first_dt: datetime | None = None
            last_dt: datetime | None = None
            total_rows = 0
            eeg_valid_rows = 0
            optics_valid_rows = 0
            motion_valid_rows = 0
            hsi_checks = 0
            hsi_good = 0
            markers_count = 0

            for row in reader:
                row_len = len(row)
                if row_len == 0:
                    continue
                ts_val = row[ts_idx] if ts_idx < row_len else None
                dt = _parse_flexible_datetime(ts_val, tz_offset_minutes=tz_offset_minutes)
                if dt is not None:
                    if first_dt is None or dt < first_dt:
                        first_dt = dt
                    if last_dt is None or dt > last_dt:
                        last_dt = dt

                if elements_idx is not None and elements_idx < row_len and row[elements_idx].strip():
                    markers_count += 1

                has_eeg = False
                for idx in eeg_idxs:
                    if idx < row_len and _safe_float(row[idx]) is not None:
                        has_eeg = True
                        break
                if has_eeg:
                    eeg_valid_rows += 1

                if optics_idxs:
                    for idx in optics_idxs:
                        if idx < row_len and _safe_float(row[idx]) is not None:
                            optics_valid_rows += 1
                            break

                if motion_idxs:
                    for idx in motion_idxs:
                        if idx < row_len and _safe_float(row[idx]) is not None:
                            motion_valid_rows += 1
                            break

                if hsi_idxs and has_eeg:
                    for idx in hsi_idxs:
                        if idx < row_len:
                            hv = _safe_float(row[idx])
                            if hv is not None:
                                hsi_checks += 1
                                if hv <= 2.0:
                                    hsi_good += 1

                total_rows += 1
    except UnicodeDecodeError as exc:
        raise ValidationError(f"Mind Monitor CSV must be UTF-8 encoded: {exc}") from exc
    except csv.Error as exc:
        raise ValidationError(f"Malformed Mind Monitor CSV: {exc}") from exc

    if eeg_valid_rows == 0 or first_dt is None or last_dt is None:
        raise ValidationError("Mind Monitor CSV contains no valid timestamped EEG samples")

    duration_sec = round(max(0.0, (last_dt - first_dt).total_seconds()), 2)
    started_utc = first_dt.astimezone(timezone.utc)
    ended_utc = last_dt.astimezone(timezone.utc)
    started_iso = started_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    ended_iso = ended_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    nominal_eeg_hz = 256
    expected_eeg = duration_sec * nominal_eeg_hz if duration_sec > 0.5 else float(eeg_valid_rows)
    eeg_coverage_pct = round(min(100.0, (eeg_valid_rows / expected_eeg) * 100.0), 2) if expected_eeg > 0 else 0.0
    optics_coverage_pct = (
        round(min(100.0, (optics_valid_rows / max(1.0, duration_sec * 64.0)) * 100.0), 2)
        if optics_valid_rows > 0 and duration_sec > 0.5
        else (100.0 if optics_valid_rows > 0 else 0.0)
    )
    motion_coverage_pct = (
        round(min(100.0, (motion_valid_rows / max(1.0, duration_sec * 52.0)) * 100.0), 2)
        if motion_valid_rows > 0 and duration_sec > 0.5
        else (100.0 if motion_valid_rows > 0 else 0.0)
    )
    contact_quality_pct = round((hsi_good / hsi_checks) * 100.0, 2) if hsi_checks > 0 else None

    quality_flags: list[str] = []
    if eeg_coverage_pct < 80.0:
        quality_flags.append("eeg_low_coverage")
    if contact_quality_pct is not None and contact_quality_pct < 70.0:
        quality_flags.append("low_sensor_contact")
    if optics_valid_rows == 0:
        quality_flags.append("optics_absent")

    clean_label = _slugify(label or Path(source_name).stem)
    session_id = f"mm-{started_utc.strftime('%Y%m%dT%H%M%SZ')}-{clean_label[:24]}-{csv_sha[:8]}"
    session_dir = validated_archive / "mind-monitor" / session_id
    _ensure_private_dir(session_dir)

    raw_archive_path = session_dir / "mind_monitor.csv"
    _atomic_write_bytes_0600(raw_archive_path, csv_bytes)

    streams: list[dict[str, Any]] = [
        {
            "kind": "eeg",
            "file": raw_archive_path.name,
            "sampling_rate_hz": nominal_eeg_hz,
            "samples": eeg_valid_rows,
            "coverage_pct": eeg_coverage_pct,
            "columns": eeg_cols,
            "sha256": csv_sha,
        }
    ]
    if optics_valid_rows > 0:
        streams.append(
            {
                "kind": "optics",
                "file": raw_archive_path.name,
                "sampling_rate_hz": 64,
                "samples": optics_valid_rows,
                "coverage_pct": optics_coverage_pct,
                "columns": optics_cols,
                "sha256": csv_sha,
            }
        )
    if motion_valid_rows > 0:
        streams.append(
            {
                "kind": "motion",
                "file": raw_archive_path.name,
                "sampling_rate_hz": 52,
                "samples": motion_valid_rows,
                "coverage_pct": motion_coverage_pct,
                "columns": motion_cols,
                "sha256": csv_sha,
            }
        )

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "connector": "mind-monitor-csv",
        "session_id": session_id,
        "device": "Muse S Athena (Mind Monitor iOS)",
        "label": label or Path(source_name).stem,
        "preset": "mind_monitor_athena_optics" if optics_valid_rows > 0 else "mind_monitor_eeg",
        "started_at": started_iso,
        "ended_at": ended_iso,
        "duration_seconds_actual": duration_sec,
        "chunks_flushed": 1,
        "recording_status": "completed",
        "source_filename": Path(source_name).name,
        "total_csv_rows": total_rows,
        "has_optics": optics_valid_rows > 0,
        "contact_quality_pct": contact_quality_pct,
        "markers_count": markers_count,
        "quality_flags": quality_flags,
        "not_a_diagnosis": True,
        "streams": streams,
    }
    manifest_path = session_dir / "session.json"
    _atomic_write_json_0600(manifest_path, manifest)

    live_index = record_muse_session_to_live_db(
        validated_db,
        manifest,
        tz_offset_minutes=tz_offset_minutes,
    )

    now_iso = utc_now_iso()
    conn, resolved_db = _open_rw_live_db(validated_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                delivery_id,
                "mind_monitor",
                "imported",
                eeg_valid_rows,
                0,
                max(0, total_rows - eeg_valid_rows),
                csv_sha,
                now_iso,
                json.dumps(
                    {
                        "session_id": session_id,
                        "duration_seconds": duration_sec,
                        "has_optics": optics_valid_rows > 0,
                        "contact_quality_pct": contact_quality_pct,
                        "eeg_coverage_pct": eeg_coverage_pct,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            ),
        )
        was_race_replay = cur.rowcount == 0
        existing_row = (
            conn.execute("SELECT * FROM ingest_receipts WHERE delivery_id = ?", (delivery_id,)).fetchone()
            if was_race_replay
            else None
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()
    _chmod_0600_best_effort(resolved_db)

    if was_race_replay and existing_row is not None:
        details = json.loads(existing_row["details_json"]) if existing_row["details_json"] else {}
        return {
            "ok": True,
            "replayed": True,
            "delivery_id": delivery_id,
            "source_kind": "mind_monitor",
            "status": existing_row["status"],
            "session_id": details.get("session_id"),
            "payload_sha256": existing_row["payload_sha256"],
            "received_at": existing_row["received_at"],
            "live_db": str(resolved_db),
        }

    return {
        "ok": True,
        "replayed": False,
        "delivery_id": delivery_id,
        "source_kind": "mind_monitor",
        "status": "imported",
        "session_id": session_id,
        "session_dir": str(session_dir),
        "manifest_path": str(manifest_path),
        "duration_seconds": duration_sec,
        "eeg_samples": eeg_valid_rows,
        "optics_samples": optics_valid_rows,
        "motion_samples": motion_valid_rows,
        "has_optics": optics_valid_rows > 0,
        "eeg_coverage_pct": eeg_coverage_pct,
        "contact_quality_pct": contact_quality_pct,
        "quality_flags": quality_flags,
        "payload_sha256": csv_sha,
        "live_db_index": live_index,
        "received_at": now_iso,
    }


_INBOX_SEEN_REQUIRED_COLS: frozenset[str] = frozenset(
    {"inbox_dir", "filename", "size_bytes", "mtime_ns", "inode", "ctime_ns", "session_id", "seen_at"}
)


def _inbox_seen_table_has_v2_schema(conn: sqlite3.Connection) -> bool:
    info = conn.execute("PRAGMA table_info(mind_monitor_inbox_seen)").fetchall()
    if not info:
        return False
    col_names = {str(row[1]) for row in info}
    pk_cols = [str(row[1]) for row in sorted(info, key=lambda r: int(r[5])) if int(row[5]) > 0]
    return _INBOX_SEEN_REQUIRED_COLS.issubset(col_names) and pk_cols == ["inbox_dir", "filename"]


def _ensure_inbox_seen_table(conn: sqlite3.Connection) -> None:
    if not conn.in_transaction:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mind_monitor_inbox_seen'"
    ).fetchone()
    if exists is not None and not _inbox_seen_table_has_v2_schema(conn):
        # Derived fast-skip cache only (canonical receipts remain intact in ingest_receipts):
        # recreate cleanly with composite PK (inbox_dir, filename) + inode/ctime_ns columns.
        conn.execute("DROP TABLE mind_monitor_inbox_seen")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mind_monitor_inbox_seen (
            inbox_dir TEXT NOT NULL,
            filename TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            inode INTEGER NOT NULL,
            ctime_ns INTEGER NOT NULL,
            session_id TEXT,
            seen_at TEXT NOT NULL,
            PRIMARY KEY (inbox_dir, filename)
        )
        """
    )


def _load_inbox_seen_map(
    live_db_path: Path | str,
    *,
    inbox_dir: str,
) -> dict[str, tuple[int, int, int, int, str | None]]:
    resolved_db = validate_safe_health_db_path(live_db_path)
    if not resolved_db.is_file():
        return {}
    conn = sqlite3.connect(f"{resolved_db.as_uri()}?mode=ro", uri=True, timeout=3.0)
    try:
        conn.execute("PRAGMA query_only=ON")
        if not _inbox_seen_table_has_v2_schema(conn):
            return {}
        rows = conn.execute(
            """
            SELECT filename, size_bytes, mtime_ns, inode, ctime_ns, session_id
            FROM mind_monitor_inbox_seen
            WHERE inbox_dir = ?
            """,
            (inbox_dir,),
        ).fetchall()
        return {
            str(fname): (
                int(sz),
                int(mt),
                int(ino),
                int(ct),
                str(sid) if sid is not None else None,
            )
            for fname, sz, mt, ino, ct, sid in rows
        }
    finally:
        conn.close()


def _record_inbox_seen(
    live_db_path: Path | str,
    *,
    inbox_dir: str,
    filename: str,
    size_bytes: int,
    mtime_ns: int,
    inode: int,
    ctime_ns: int,
    session_id: str | None,
) -> None:
    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _ensure_inbox_seen_table(conn)
        conn.execute(
            """
            INSERT INTO mind_monitor_inbox_seen (
                inbox_dir, filename, size_bytes, mtime_ns, inode, ctime_ns, session_id, seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(inbox_dir, filename) DO UPDATE SET
                size_bytes = excluded.size_bytes,
                mtime_ns = excluded.mtime_ns,
                inode = excluded.inode,
                ctime_ns = excluded.ctime_ns,
                session_id = excluded.session_id,
                seen_at = excluded.seen_at
            """,
            (
                inbox_dir,
                filename,
                int(size_bytes),
                int(mtime_ns),
                int(inode),
                int(ctime_ns),
                session_id,
                utc_now_iso(),
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()
    _chmod_0600_best_effort(resolved_db)


def scan_mind_monitor_inbox(
    inbox_dir: Path | str,
    *,
    live_db_path: Path | str,
    archive_root: Path | str = DEFAULT_MUSE_RAW_ROOT,
    tz_offset_minutes: int = 180,
    min_settle_seconds: float = 0.0,
    now_epoch: float | None = None,
) -> dict[str, Any]:
    """Non-destructively scan an inbox directory for Mind Monitor CSV/CSV.GZ files and ingest new ones."""
    if (
        isinstance(min_settle_seconds, bool)
        or not isinstance(min_settle_seconds, (int, float))
        or not math.isfinite(min_settle_seconds)
        or min_settle_seconds < 0.0
    ):
        raise ValidationError("min_settle_seconds must be a finite non-negative number")
    if now_epoch is not None and (
        isinstance(now_epoch, bool)
        or not isinstance(now_epoch, (int, float))
        or not math.isfinite(now_epoch)
    ):
        raise ValidationError("now_epoch must be a finite number")

    validated_inbox = validate_safe_health_db_path(inbox_dir)
    if not validated_inbox.exists():
        return {
            "ok": True,
            "inbox_dir": str(validated_inbox),
            "inbox_exists": False,
            "imported": 0,
            "replayed": 0,
            "fast_skipped": 0,
            "skipped_settling": 0,
            "failed": 0,
            "items": [],
        }
    if not validated_inbox.is_dir():
        raise ValidationError("inbox_dir must be a directory")

    inbox_key_dir = str(validated_inbox)
    settle_sec = float(min_settle_seconds)
    ref_now = float(now_epoch) if now_epoch is not None else datetime.now(timezone.utc).timestamp()
    seen_map = _load_inbox_seen_map(live_db_path, inbox_dir=inbox_key_dir)

    items: list[dict[str, Any]] = []
    imported = 0
    replayed = 0
    fast_skipped = 0
    skipped_settling = 0
    failed = 0

    for entry in sorted(validated_inbox.iterdir()):
        if entry.name.startswith(".") or entry.is_symlink() or not entry.is_file():
            continue
        low = entry.name.lower()
        if not (low.endswith(".csv") or low.endswith(".csv.gz")):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError as exc:
            failed += 1
            items.append(
                {
                    "filename": entry.name,
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            continue

        if settle_sec > 0.0 and st.st_mtime > (ref_now - settle_sec):
            skipped_settling += 1
            items.append(
                {
                    "filename": entry.name,
                    "ok": True,
                    "replayed": False,
                    "fast_skipped": False,
                    "skipped_settling": True,
                }
            )
            continue

        cached = seen_map.get(entry.name)
        if (
            cached is not None
            and cached[0] == st.st_size
            and cached[1] == st.st_mtime_ns
            and cached[2] == st.st_ino
            and cached[3] == st.st_ctime_ns
        ):
            replayed += 1
            fast_skipped += 1
            items.append(
                {
                    "filename": entry.name,
                    "ok": True,
                    "replayed": True,
                    "fast_skipped": True,
                    "session_id": cached[4],
                }
            )
            continue

        try:
            res = ingest_mind_monitor_csv(
                live_db_path=live_db_path,
                archive_root=archive_root,
                csv_path=entry,
                tz_offset_minutes=tz_offset_minutes,
            )
            if res.get("replayed"):
                replayed += 1
            else:
                imported += 1
            try:
                st_after = entry.stat(follow_symlinks=False)
                if (
                    st_after.st_size == st.st_size
                    and st_after.st_mtime_ns == st.st_mtime_ns
                    and st_after.st_ino == st.st_ino
                    and st_after.st_ctime_ns == st.st_ctime_ns
                ):
                    sid = str(res.get("session_id")) if res.get("session_id") is not None else None
                    _record_inbox_seen(
                        live_db_path,
                        inbox_dir=inbox_key_dir,
                        filename=entry.name,
                        size_bytes=st.st_size,
                        mtime_ns=st.st_mtime_ns,
                        inode=st.st_ino,
                        ctime_ns=st.st_ctime_ns,
                        session_id=sid,
                    )
                    seen_map[entry.name] = (
                        st.st_size,
                        st.st_mtime_ns,
                        st.st_ino,
                        st.st_ctime_ns,
                        sid,
                    )
            except OSError:
                pass
            items.append(
                {
                    "filename": entry.name,
                    "ok": True,
                    "replayed": bool(res.get("replayed")),
                    "fast_skipped": False,
                    "session_id": res.get("session_id"),
                }
            )
        except Exception as exc:
            failed += 1
            items.append(
                {
                    "filename": entry.name,
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    return {
        "ok": failed == 0,
        "inbox_dir": str(validated_inbox),
        "inbox_exists": True,
        "imported": imported,
        "replayed": replayed,
        "fast_skipped": fast_skipped,
        "skipped_settling": skipped_settling,
        "failed": failed,
        "items": items,
    }


_SHORTCUT_NUM_RE = re.compile(r"^\s*([+-]?\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?)")
_SHORTCUT_DMY_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_SHORTCUT_YMD_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _parse_shortcut_number(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    m = _SHORTCUT_NUM_RE.match(text)
    if not m:
        return None
    num_str = re.sub(r"[\s\u00a0\u202f]+", "", m.group(1)).replace(",", ".")
    try:
        parsed = float(num_str)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _parse_shortcut_number_list(raw: Any) -> tuple[list[float], int]:
    """Parse a scalar, list, or newline/semicolon-separated iOS Shortcuts string into finite numbers.

    Returns (valid_numbers, unparseable_nonempty_count). Empty strings/None are skipped cleanly.
    """
    if raw is None or isinstance(raw, bool):
        return [], (1 if isinstance(raw, bool) else 0)
    if isinstance(raw, (int, float)):
        val = float(raw)
        return ([val], 0) if math.isfinite(val) else ([], 1)
    tokens: list[Any]
    if isinstance(raw, list):
        tokens = list(raw)
    elif isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return [], 0
        tokens = [part.strip() for part in re.split(r"[\r\n;]+", stripped) if part.strip()]
    else:
        return [], 1

    nums: list[float] = []
    bad = 0
    for tok in tokens:
        if tok is None or (isinstance(tok, str) and not tok.strip()):
            continue
        parsed = _parse_shortcut_number(tok)
        if parsed is None:
            bad += 1
        else:
            nums.append(parsed)
    return nums, bad


def _resolve_shortcut_civil_date(
    raw_date: Any,
    day_offset: Any,
    *,
    tz_offset_minutes: int = 180,
) -> tuple[str, datetime]:
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    now_local = datetime.now(timezone.utc).astimezone(local_tz)

    offset_int = 0
    if day_offset is not None and not (isinstance(day_offset, str) and not day_offset.strip()):
        if isinstance(day_offset, bool):
            raise ValidationError("day_offset must be an integer between -365 and 0")
        try:
            offset_int = int(day_offset)
        except (TypeError, ValueError) as exc:
            raise ValidationError("day_offset must be an integer between -365 and 0") from exc
        if not (-365 <= offset_int <= 0):
            raise ValidationError("day_offset must be between -365 and 0")

    if raw_date is None or (isinstance(raw_date, str) and not raw_date.strip()):
        eff_dt = now_local + timedelta(days=offset_int)
        return eff_dt.date().isoformat(), eff_dt

    if not isinstance(raw_date, str):
        raise ValidationError("date must be a string (YYYY-MM-DD, DD.MM.YYYY, or ISO datetime)")

    text = raw_date.strip()
    m_ymd = _SHORTCUT_YMD_RE.match(text)
    if m_ymd:
        try:
            parsed_d = datetime(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)), 12, 0, tzinfo=local_tz)
        except ValueError as exc:
            raise ValidationError(f"Invalid date: {text!r}") from exc
        eff_dt = parsed_d + timedelta(days=offset_int)
        return eff_dt.date().isoformat(), eff_dt

    m_dmy = _SHORTCUT_DMY_RE.match(text)
    if m_dmy:
        try:
            parsed_d = datetime(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)), 12, 0, tzinfo=local_tz)
        except ValueError as exc:
            raise ValidationError(f"Invalid date: {text!r}") from exc
        eff_dt = parsed_d + timedelta(days=offset_int)
        return eff_dt.date().isoformat(), eff_dt

    dt = _parse_flexible_datetime(text, tz_offset_minutes=tz_offset_minutes)
    if dt is None:
        raise ValidationError(f"Unrecognized date format: {text!r}")
    eff_dt = dt + timedelta(days=offset_int)
    return eff_dt.date().isoformat(), eff_dt


def ingest_shortcut_payload(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    delivery_id: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Idempotently ingest a flat, free iOS Apple Shortcuts JSON payload into `health_live.db`.

    Designed for zero-subscription iPhone sync: accepts simple flat fields (including Russian
    comma-decimals, spaces as thousand separators, or newline-separated Apple Health sample lists),
    ignores empty fields (`missing != 0`), enforces physiological bounds, and returns a human-readable
    Russian confirmation message (`message_ru`).
    """
    if not isinstance(payload, Mapping):
        raise ValidationError("Shortcut payload must be a JSON object")

    canonical_bytes = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(canonical_bytes) > MAX_JSON_PAYLOAD_BYTES:
        raise ValidationError("Shortcut payload exceeds maximum size limit")
    payload_sha = hashlib.sha256(canonical_bytes).hexdigest()

    civil_date, eff_dt = _resolve_shortcut_civil_date(
        payload.get("date"),
        payload.get("day_offset"),
        tz_offset_minutes=tz_offset_minutes,
    )
    raw_date_val = payload.get("date")
    has_explicit_date = bool(raw_date_val.strip() if isinstance(raw_date_val, str) else raw_date_val)
    eff_delivery_id = (
        delivery_id.strip()
        if isinstance(delivery_id, str) and delivery_id.strip()
        else (
            f"shortcut:{payload_sha[:24]}"
            if has_explicit_date
            else f"shortcut:{civil_date}:{payload_sha[:20]}"
        )
    )
    if len(eff_delivery_id) > 128:
        raise ValidationError("delivery_id exceeds maximum length (128)")
    now_iso = utc_now_iso()
    available_iso = eff_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    raw_src = str(payload.get("source") or "iPhone").strip()[:80]
    src_slug = _normalize_source_id(raw_src, default="apple_health_iphone")
    if src_slug in ("iphone", "apple_health", "apple_health_iphone", "shortcuts", "ios_shortcut"):
        source_id = "apple_health_iphone"
        device_name = "iPhone (Apple Shortcuts)"
    else:
        source_id = src_slug
        device_name = raw_src or source_id

    # Cumulative daily metrics (sum newline lists; update upward if intraday total grows)
    cumulative_specs: tuple[tuple[tuple[str, ...], str, str, float, float, str], ...] = (
        (("steps", "step_count"), "steps", "count", 0.001, 200_000.0, "шаги"),
        (("distance_km", "distance"), "distance_km", "km", 0.001, 250.0, "дистанция"),
        (("active_energy_kcal", "active_energy"), "active_energy_kcal", "kcal", 0.001, 15_000.0, "энергия"),
    )
    # Latest-reading daily metrics (last valid positive value in list)
    point_specs: tuple[tuple[tuple[str, ...], str, str, float, float, str], ...] = (
        (("resting_hr", "resting_heart_rate", "resting_heart_rate_bpm"), "resting_heart_rate_bpm", "bpm", 25.0, 220.0, "пульс покоя"),
        (("hrv_ms", "hrv", "hrv_avg_ms"), "hrv_avg_ms", "ms", 1.0, 500.0, "HRV"),
        (("weight_kg", "weight"), "weight_kg", "kg", 25.0, 300.0, "вес"),
        (("respiratory_rate", "respiratory_rate_bpm"), "respiratory_rate", "count/min", 4.0, 60.0, "дыхание"),
        (("blood_oxygen_pct", "spo2"), "blood_oxygen_pct", "%", 50.0, 100.0, "SpO2"),
    )

    daily_candidates: list[tuple[str, str, float, str, bool, str]] = []  # (metric, unit, val, dedup_key, monotonic_up, label_ru)
    rejected = 0
    metrics_seen: set[str] = set()

    def _first_present(keys: tuple[str, ...]) -> tuple[str | None, Any]:
        for k in keys:
            if k in payload:
                val = payload[k]
                if val is not None and not (isinstance(val, str) and not val.strip()):
                    return k, val
        return None, None

    for keys, metric_name, unit, lo, hi, label_ru in cumulative_specs:
        found_key, raw_val = _first_present(keys)
        if found_key is None:
            continue
        nums, bad = _parse_shortcut_number_list(raw_val)
        rejected += bad
        pos_nums = [n for n in nums if n > 0.0]
        rejected += len(nums) - len(pos_nums)
        if not pos_nums:
            continue
        total = round(sum(pos_nums), 3)
        if metric_name == "distance_km" and isinstance(raw_val, str) and re.search(r"(?:^|\s)м(?:$|\s|\.)", raw_val.lower()) and total > 100.0:
            total = round(total / 1000.0, 3)
        if not (lo <= total <= hi):
            rejected += 1
            continue
        dkey = hashlib.sha256(f"daily|{source_id}|{metric_name}|{civil_date}".encode("utf-8")).hexdigest()
        daily_candidates.append((metric_name, unit, total, dkey, True, label_ru))
        metrics_seen.add(metric_name)

    # Sleep (accepts sleep_minutes or sleep_hours)
    sleep_key, raw_sleep = _first_present(("sleep_minutes", "sleep_duration_minutes", "sleep_hours"))
    if sleep_key is not None:
        nums, bad = _parse_shortcut_number_list(raw_sleep)
        rejected += bad
        pos_nums = [n for n in nums if n > 0.0]
        rejected += len(nums) - len(pos_nums)
        if pos_nums:
            total_sleep = sum(pos_nums)
            if sleep_key == "sleep_hours":
                total_sleep = total_sleep * 60.0
            total_sleep = round(total_sleep, 1)
            if 1.0 <= total_sleep <= 1440.0:
                dkey = hashlib.sha256(f"daily|{source_id}|sleep_duration_minutes|{civil_date}".encode("utf-8")).hexdigest()
                daily_candidates.append(("sleep_duration_minutes", "min", total_sleep, dkey, True, "сон"))
                metrics_seen.add("sleep_duration_minutes")
            else:
                rejected += 1

    for keys, metric_name, unit, lo, hi, label_ru in point_specs:
        found_key, raw_val = _first_present(keys)
        if found_key is None:
            continue
        nums, bad = _parse_shortcut_number_list(raw_val)
        rejected += bad
        pos_nums = [n for n in nums if n > 0.0]
        rejected += len(nums) - len(pos_nums)
        if not pos_nums:
            continue
        chosen = round(pos_nums[-1], 3)
        if metric_name == "blood_oxygen_pct" and 0.5 <= chosen <= 1.0:
            chosen = round(chosen * 100.0, 2)
        if not (lo <= chosen <= hi):
            rejected += 1
            continue
        dkey = hashlib.sha256(f"daily|{source_id}|{metric_name}|{civil_date}".encode("utf-8")).hexdigest()
        daily_candidates.append((metric_name, unit, chosen, dkey, False, label_ru))
        metrics_seen.add(metric_name)

    # Optional blood pressure (OMRON on-demand; skipped silently if empty)
    bp_row: tuple[str, str, str, float, float, float | None, str, str, str, str, str] | None = None
    _, raw_sys = _first_present(("bp_sys", "systolic", "systolic_mmhg"))
    _, raw_dia = _first_present(("bp_dia", "diastolic", "diastolic_mmhg"))
    _, raw_bp_pulse = _first_present(("bp_pulse", "pulse_bpm"))
    if raw_sys is not None or raw_dia is not None:
        sys_nums, bad_s = _parse_shortcut_number_list(raw_sys)
        dia_nums, bad_d = _parse_shortcut_number_list(raw_dia)
        pulse_nums, bad_p = _parse_shortcut_number_list(raw_bp_pulse) if raw_bp_pulse is not None else ([], 0)
        rejected += bad_s + bad_d + bad_p
        if sys_nums and dia_nums:
            sys_v = round(sys_nums[-1], 1)
            dia_v = round(dia_nums[-1], 1)
            pulse_v = round(pulse_nums[-1], 1) if pulse_nums else None
            if raw_bp_pulse is not None and not pulse_nums:
                rejected += 1
            elif _plausible_blood_pressure(sys_v, dia_v, pulse_v):
                bp_src_raw = str(payload.get("bp_source") or "OMRON connect").strip()[:80]
                bp_src_id = _normalize_source_id(bp_src_raw, default="omron_connect")
                minute_utc = eff_dt.astimezone(timezone.utc).replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%MZ")
                bp_key = hashlib.sha256(f"bp|{bp_src_id}|{minute_utc}".encode("utf-8")).hexdigest()
                bp_row = (
                    bp_key,
                    civil_date,
                    eff_dt.isoformat(),
                    sys_v,
                    dia_v,
                    pulse_v,
                    bp_src_id,
                    bp_src_raw or "OMRON connect",
                    available_iso,
                    now_iso,
                    eff_delivery_id,
                )
                metrics_seen.add("blood_pressure")
            else:
                rejected += 1
        else:
            rejected += 1

    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM ingest_receipts WHERE delivery_id = ?",
            (eff_delivery_id,),
        ).fetchone()
        if existing is not None:
            conn.execute("ROLLBACK")
            if existing["payload_sha256"] != payload_sha:
                raise ValidationError(
                    "delivery_id conflict: different payload submitted under existing delivery_id"
                )
            resp = _receipt_response(existing, resolved_db=resolved_db, replayed=True)
            resp["message_ru"] = f"ЯМИР ({civil_date}): эти данные уже в базе (повторный пакет)."
            return resp

        accepted = 0
        skipped_dup = 0
        accepted_labels: list[str] = []

        for metric_name, unit, val, dkey, monotonic_up, label_ru in daily_candidates:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO health_daily_metrics (
                    dedup_key, date, metric_name, value, unit,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dkey,
                    civil_date,
                    metric_name,
                    float(val),
                    unit,
                    source_id,
                    device_name,
                    available_iso,
                    now_iso,
                    eff_delivery_id,
                ),
            )
            if cur.rowcount == 1:
                accepted += 1
                accepted_labels.append(f"{label_ru} {val:g}")
            else:
                if monotonic_up:
                    upd = conn.execute(
                        """
                        UPDATE health_daily_metrics
                        SET value = ?, available_at = ?, ingested_at = ?, delivery_id = ?
                        WHERE dedup_key = ? AND value < ?
                        """,
                        (float(val), available_iso, now_iso, eff_delivery_id, dkey, float(val)),
                    )
                else:
                    upd = conn.execute(
                        """
                        UPDATE health_daily_metrics
                        SET value = ?, available_at = ?, ingested_at = ?, delivery_id = ?
                        WHERE dedup_key = ? AND value != ?
                        """,
                        (float(val), available_iso, now_iso, eff_delivery_id, dkey, float(val)),
                    )
                if upd.rowcount == 1:
                    accepted += 1
                    accepted_labels.append(f"{label_ru} {val:g}")
                else:
                    skipped_dup += 1

        if bp_row is not None:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO health_blood_pressure (
                    dedup_key, date, measured_at, systolic_mmhg, diastolic_mmhg, pulse_bpm,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                bp_row,
            )
            if cur.rowcount == 1:
                accepted += 1
                accepted_labels.append(f"АД {bp_row[3]:g}/{bp_row[4]:g}")
            else:
                skipped_dup += 1

        status = "imported" if accepted > 0 or skipped_dup > 0 else "empty"
        details = {
            "date": civil_date,
            "source_id": source_id,
            "metrics_seen": sorted(metrics_seen),
        }
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eff_delivery_id,
                "ios_shortcut",
                status,
                accepted,
                skipped_dup,
                rejected,
                payload_sha,
                now_iso,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    if accepted_labels:
        msg_ru = f"ЯМИР ({civil_date}): принято — {', '.join(accepted_labels)}."
    elif skipped_dup > 0:
        msg_ru = f"ЯМИР ({civil_date}): актуальные данные уже в базе."
    else:
        msg_ru = f"ЯМИР ({civil_date}): новых значений за день пока нет."

    return {
        "ok": True,
        "replayed": False,
        "delivery_id": eff_delivery_id,
        "source_kind": "ios_shortcut",
        "date": civil_date,
        "source_id": source_id,
        "status": status,
        "records_accepted": accepted,
        "records_skipped_duplicate": skipped_dup,
        "records_rejected": rejected,
        "metrics_seen": sorted(metrics_seen),
        "message_ru": msg_ru,
        "payload_sha256": payload_sha,
        "received_at": now_iso,
        "live_db": str(resolved_db),
    }


_NEUROLAB_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{3,120}$")
_NEUROLAB_FLAG_RE = re.compile(r"[^a-z0-9_:-]+")
_NEUROLAB_ALLOWED_STATUSES: frozenset[str] = frozenset(
    {"completed", "stopped", "disconnected", "recording", "interrupted_recovered"}
)
_ALLOWED_MUSE_PRESETS: frozenset[str] = frozenset({"p1041", "p1031", "p1033", "p1035", "p1021"})
_ALLOWED_SLEEP_POSTURES: frozenset[str] = frozenset(
    {"supine", "left_side", "right_side", "prone", "upright", "unknown"}
)


def _safe_nonneg_int(raw: Any, *, maximum: int = 100_000_000, default: int = 0) -> int:
    if isinstance(raw, bool) or raw is None:
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(0, min(maximum, val))


def _safe_bounded_float(raw: Any, *, lo: float, hi: float, default: float = 0.0) -> float:
    if isinstance(raw, bool) or raw is None:
        return default
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(val):
        return default
    return max(lo, min(hi, val))


def _sanitize_neurolab_slug(raw: Any, *, default: str = "session", max_len: int = 48) -> str:
    text = str(raw or "").strip().lower()
    slug = _NEUROLAB_FLAG_RE.sub("_", text).strip("_:-")
    return (slug or default)[:max_len]


def ingest_neurolab_session_payload(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    delivery_id: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Idempotently ingest strictly technical NeuroLab Muse session metadata into `health_live.db`.

    Privacy invariant (fail-closed): free-text user fields (`reflection_note`, `prompt_text`,
    `notes`, raw waveform arrays) are explicitly ignored and NEVER stored or hashed.
    Synthetic demo runs (`connector_id == 'synthetic'`) are rejected unless explicitly opted-in.
    """
    if not isinstance(payload, Mapping):
        raise ValidationError("NeuroLab session payload must be a JSON object")

    raw_sid = str(payload.get("session_id") or "").strip()
    if not raw_sid or ".." in raw_sid or not _NEUROLAB_SESSION_ID_RE.fullmatch(raw_sid):
        raise ValidationError("session_id must be 3..120 safe ASCII chars ([A-Za-z0-9._-])")
    session_id = raw_sid if raw_sid.startswith("neurolab-") else f"neurolab-{raw_sid}"
    if len(session_id) > 128:
        raise ValidationError("Canonical session_id exceeds 128 characters")

    connector_id = _sanitize_neurolab_slug(payload.get("connector_id") or "muse_athena", default="muse_athena", max_len=40)
    if connector_id == "synthetic" and not bool(payload.get("allow_synthetic")):
        raise ValidationError("Synthetic NeuroLab sessions are rejected from live health DB")

    started_raw = payload.get("started_at_utc") or payload.get("started_at")
    started_dt = _parse_flexible_datetime(started_raw, tz_offset_minutes=tz_offset_minutes)
    if started_dt is None:
        raise ValidationError("started_at_utc (or started_at) must be a valid ISO timestamp")
    started_utc = started_dt.astimezone(timezone.utc)
    started_iso = started_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    ended_raw = payload.get("ended_at_utc") or payload.get("ended_at")
    ended_dt = _parse_flexible_datetime(ended_raw, tz_offset_minutes=tz_offset_minutes) if ended_raw else None
    ended_utc = ended_dt.astimezone(timezone.utc) if ended_dt is not None else started_utc
    if ended_utc < started_utc:
        ended_utc = started_utc
    ended_iso = ended_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    local_date = (started_utc + timedelta(minutes=tz_offset_minutes)).strftime("%Y-%m-%d")

    raw_duration = payload.get("duration_sec")
    if raw_duration is None:
        raw_duration = payload.get("duration_seconds_actual")
    if raw_duration is None:
        raw_duration = payload.get("duration_seconds")
    if raw_duration is None:
        raw_duration = max(0.0, (ended_utc - started_utc).total_seconds())
    duration_sec = round(_safe_bounded_float(raw_duration, lo=0.0, hi=86400.0, default=0.0), 2)

    raw_status = str(payload.get("recording_status") or payload.get("status") or "completed").strip().lower()
    recording_status = raw_status if raw_status in _NEUROLAB_ALLOWED_STATUSES else "completed"

    eeg_samples = _safe_nonneg_int(payload.get("total_eeg_samples", payload.get("eeg_samples")), default=0)
    opt_samples = _safe_nonneg_int(payload.get("total_opt_samples", payload.get("optics_samples")), default=0)
    mot_samples = _safe_nonneg_int(payload.get("total_mot_samples", payload.get("motion_samples")), default=0)
    reconnect_count = _safe_nonneg_int(payload.get("reconnect_count"), maximum=10_000, default=0)

    segments_raw = payload.get("segments")
    if isinstance(segments_raw, list) and segments_raw:
        chunks_flushed = max(1, min(10_000, len(segments_raw)))
    else:
        raw_chunks = payload.get("segments_count")
        if raw_chunks is None:
            raw_chunks = payload.get("chunks_flushed")
        chunks_flushed = max(1, _safe_nonneg_int(raw_chunks, maximum=10_000, default=1))

    clean = _safe_float(payload.get("clean_pct"))
    clean_pct = round(clean, 1) if clean is not None and 0 <= clean <= 100 else None
    coverage = _safe_float(payload.get("eeg_coverage_pct"))
    if coverage is not None and 0 <= coverage <= 100:
        eeg_cov = round(coverage, 1)
    elif duration_sec > 0 and eeg_samples > 0:
        eeg_cov = round(min(100.0, 100.0 * eeg_samples / (duration_sec * 256.0)), 1)
    else:
        eeg_cov = None
    if ("total_eeg_samples" in payload or "eeg_samples" in payload) and eeg_samples == 0:
        clean_pct = None

    if payload.get("motion_coverage_pct") is not None:
        mot_cov = round(_safe_bounded_float(payload.get("motion_coverage_pct"), lo=0.0, hi=100.0), 1)
    elif duration_sec > 0.0 and mot_samples > 0:
        mot_cov = round(min(100.0, max(0.0, 100.0 * mot_samples / (duration_sec * 52.0))), 1)
    else:
        mot_cov = 0.0

    if payload.get("optics_coverage_pct") is not None:
        opt_cov = round(_safe_bounded_float(payload.get("optics_coverage_pct"), lo=0.0, hi=100.0), 1)
    elif duration_sec > 0.0 and opt_samples > 0:
        opt_cov = round(min(100.0, max(0.0, 100.0 * opt_samples / (duration_sec * 64.0))), 1)
    else:
        opt_cov = 0.0

    template_id = _sanitize_neurolab_slug(payload.get("template_id") or payload.get("label") or "session", default="session", max_len=48)
    hypothesis_id = (
        _sanitize_neurolab_slug(payload.get("hypothesis_id"), default="", max_len=48)
        if payload.get("hypothesis_id")
        else ""
    )

    device = (
        str(payload.get("device") or payload.get("device_name") or "Muse S Athena (NeuroLab)").strip()[:80]
        or "Muse S Athena (NeuroLab)"
    )
    preset = f"neurolab:{connector_id}"[:64]

    flags: list[str] = ["neurolab_bridge", f"template:{template_id}"]
    if hypothesis_id:
        flags.append(f"hypothesis:{hypothesis_id}")
    if opt_samples > 0:
        flags.append("has_optics")
    if reconnect_count > 0:
        flags.append("ble_reconnected")
    if eeg_samples == 0:
        flags.append("no_eeg_samples")
    elif eeg_cov is not None and eeg_cov < 60.0:
        flags.append("low_eeg_coverage")
    raw_flags = payload.get("quality_flags")
    if isinstance(raw_flags, list):
        for item in raw_flags[:16]:
            cleaned_flag = _sanitize_neurolab_slug(item, default="", max_len=48)
            if cleaned_flag and cleaned_flag not in flags:
                flags.append(cleaned_flag)

    subj_before_raw = payload.get("subjective_before")
    subj_after_raw = payload.get("subjective_after")
    subj_before = (
        int(subj_before_raw)
        if isinstance(subj_before_raw, int) and not isinstance(subj_before_raw, bool) and 1 <= subj_before_raw <= 10
        else None
    )
    subj_after = (
        int(subj_after_raw)
        if isinstance(subj_after_raw, int) and not isinstance(subj_after_raw, bool) and 1 <= subj_after_raw <= 10
        else None
    )

    raw_summary = payload.get("summary")
    sanitized_summary = sanitize_sensor_summary(raw_summary) if isinstance(raw_summary, Mapping) else {}
    top_preset = str(payload.get("muse_preset") or "").strip().lower()
    if top_preset in _ALLOWED_MUSE_PRESETS:
        sanitized_summary.setdefault("muse_preset", top_preset)
        p_flag = f"preset:{top_preset}"
        if p_flag not in flags:
            flags.append(p_flag)
    elif isinstance(sanitized_summary.get("muse_preset"), str):
        p_flag = f"preset:{sanitized_summary['muse_preset']}"
        if p_flag not in flags:
            flags.append(p_flag)
    if (sanitized_summary.get("ble_disconnect_count") or 0) > 0 and "ble_disconnected_mid_night" not in flags:
        flags.append("ble_disconnected_mid_night")
    if subj_before is not None and "subjective_before" not in sanitized_summary:
        sanitized_summary["subjective_before"] = subj_before
    if subj_after is not None and "subjective_after" not in sanitized_summary:
        sanitized_summary["subjective_after"] = subj_after

    clean_epochs = sanitize_sensor_epochs(payload.get("epochs"), tz_offset_minutes=tz_offset_minutes)
    raw_markers_src = payload.get("phase_markers")
    if not isinstance(raw_markers_src, list) and isinstance(raw_summary, Mapping):
        raw_markers_src = raw_summary.get("phase_markers")
    clean_markers = sanitize_phase_markers(raw_markers_src, tz_offset_minutes=tz_offset_minutes, default_source="live")
    if not clean_markers and isinstance(sanitized_summary.get("session_tags"), list):
        clean_markers = _extract_markers_from_session_tags(sanitized_summary.get("session_tags"))

    # Strictly sanitized technical manifest — zero personal free-text notes
    clean_manifest: dict[str, Any] = {
        "schema_version": 1,
        "source_kind": "neurolab_session",
        "session_id": session_id,
        "date": local_date,
        "device": device,
        "preset": preset,
        "label": template_id,
        "started_at": started_iso,
        "ended_at": ended_iso,
        "duration_seconds": duration_sec,
        "recording_status": recording_status,
        "chunks_flushed": chunks_flushed,
        "eeg_samples": eeg_samples,
        "motion_samples": mot_samples,
        "optics_samples": opt_samples,
        "eeg_coverage_pct": eeg_cov,
        "clean_pct": clean_pct,
        "motion_coverage_pct": mot_cov,
        "optics_coverage_pct": opt_cov,
        "reconnect_count": reconnect_count,
        "subjective_before": subj_before,
        "subjective_after": subj_after,
        "quality_flags": flags,
    }
    if isinstance(raw_summary, Mapping) and sanitized_summary:
        clean_manifest["summary"] = sanitized_summary
    if clean_epochs:
        clean_manifest["epochs"] = clean_epochs
    if clean_markers:
        clean_manifest["phase_markers"] = clean_markers
    manifest_bytes = json.dumps(clean_manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload_sha = hashlib.sha256(manifest_bytes).hexdigest()

    eff_delivery_id = (
        delivery_id.strip()
        if isinstance(delivery_id, str) and delivery_id.strip()
        else f"neurolab:{session_id}:{payload_sha[:16]}"
    )
    if len(eff_delivery_id) > 128:
        raise ValidationError("delivery_id exceeds maximum length (128)")

    trial_id = (
        _sanitize_neurolab_slug(payload.get("trial_id"), default="", max_len=64)
        if payload.get("trial_id")
        else None
    ) or None

    now_iso = utc_now_iso()
    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM ingest_receipts WHERE delivery_id = ?",
            (eff_delivery_id,),
        ).fetchone()
        if existing is not None:
            conn.execute("ROLLBACK")
            if existing["payload_sha256"] != payload_sha:
                raise ValidationError(
                    "delivery_id conflict: different NeuroLab payload submitted under existing delivery_id"
                )
            resp = _receipt_response(existing, resolved_db=resolved_db, replayed=True)
            resp["session_id"] = session_id
            resp["date"] = local_date
            return resp

        existing_sess = conn.execute(
            "SELECT manifest_sha256 FROM muse_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()

        conn.execute(
            """
            INSERT OR REPLACE INTO muse_sessions (
                session_id, date, device, preset, label, started_at, ended_at,
                duration_seconds, recording_status, chunks_flushed,
                eeg_samples, motion_samples, optics_samples,
                eeg_coverage_pct, motion_coverage_pct, optics_coverage_pct,
                quality_flags_json, manifest_sha256, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                local_date,
                device,
                preset,
                template_id,
                started_iso,
                ended_iso,
                duration_sec,
                recording_status,
                chunks_flushed,
                eeg_samples,
                mot_samples,
                opt_samples,
                eeg_cov,
                mot_cov,
                opt_cov,
                json.dumps(flags, ensure_ascii=False),
                payload_sha,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO sensor_sessions (
                session_id, date, device_family, source_id, device_name,
                template_id, hypothesis_id, trial_id, started_at, ended_at,
                duration_seconds, clean_pct, recording_status, summary_json,
                manifest_sha256, recorded_at
            ) VALUES (?, ?, 'muse_athena', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                local_date,
                f"neurolab_{connector_id}"[:64],
                device,
                template_id,
                hypothesis_id or None,
                trial_id,
                started_iso,
                ended_iso,
                duration_sec,
                clean_pct,
                recording_status,
                json.dumps(sanitized_summary, ensure_ascii=False, sort_keys=True),
                payload_sha,
                now_iso,
            ),
        )
        epochs_saved = _upsert_session_epochs_tx(
            conn,
            session_id=session_id,
            epochs=clean_epochs,
            now_iso=now_iso,
        )
        markers_saved = _upsert_session_markers_tx(
            conn,
            session_id=session_id,
            markers=clean_markers,
            now_iso=now_iso,
            replace=False,
        )
        was_same = existing_sess is not None and existing_sess["manifest_sha256"] == payload_sha
        accepted = 0 if was_same else 1
        skipped_dup = 1 if was_same else 0
        details = {
            "session_id": session_id,
            "date": local_date,
            "template_id": template_id,
            "duration_seconds": duration_sec,
            "eeg_samples": eeg_samples,
            "optics_samples": opt_samples,
            "eeg_coverage_pct": eeg_cov,
            "clean_pct": clean_pct,
            "subjective_before": subj_before,
            "subjective_after": subj_after,
            "epochs_saved": epochs_saved,
            "markers_saved": markers_saved,
        }
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eff_delivery_id,
                "neurolab_session",
                "imported",
                accepted,
                skipped_dup,
                0,
                payload_sha,
                now_iso,
                json.dumps(details, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "replayed": False,
        "delivery_id": eff_delivery_id,
        "source_kind": "neurolab_session",
        "session_id": session_id,
        "date": local_date,
        "status": "imported",
        "records_accepted": accepted,
        "records_skipped_duplicate": skipped_dup,
        "records_rejected": 0,
        "eeg_samples": eeg_samples,
        "optics_samples": opt_samples,
        "eeg_coverage_pct": eeg_cov,
        "clean_pct": clean_pct,
        "quality_flags": flags,
        "epochs_saved": epochs_saved,
        "markers_saved": markers_saved,
        "payload_sha256": payload_sha,
        "received_at": now_iso,
        "live_db": str(resolved_db),
    }


def get_ingest_status(live_db_path: Path | str) -> dict[str, Any]:
    """Return read-only, content-free operational status of `health_live.db` ingest pipelines."""
    resolved = validate_safe_health_db_path(live_db_path)
    if not resolved.is_file():
        return {
            "ok": True,
            "live_db_exists": False,
            "receipts_total": 0,
            "latest_by_source": {},
            "counts": {
                "daily_metrics": 0,
                "hr_minutes": 0,
                "blood_pressure": 0,
                "muse_sessions": 0,
            },
        }

    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")

        def _table_exists(name: str) -> bool:
            return (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (name,),
                ).fetchone()
                is not None
            )

        receipts_total = 0
        latest_by_source: dict[str, dict[str, Any]] = {}
        if _table_exists("ingest_receipts"):
            receipts_total = int(conn.execute("SELECT COUNT(*) FROM ingest_receipts").fetchone()[0])
            for row in conn.execute(
                """
                SELECT r.source_kind, r.delivery_id, r.status, r.records_accepted, r.received_at
                FROM ingest_receipts r
                INNER JOIN (
                    SELECT source_kind, MAX(received_at) AS max_ts
                    FROM ingest_receipts
                    GROUP BY source_kind
                ) latest ON r.source_kind = latest.source_kind AND r.received_at = latest.max_ts
                """
            ).fetchall():
                latest_by_source[str(row["source_kind"])] = {
                    "delivery_id": row["delivery_id"],
                    "status": row["status"],
                    "records_accepted": int(row["records_accepted"]),
                    "received_at": row["received_at"],
                }

        daily_count = (
            int(conn.execute("SELECT COUNT(*) FROM health_daily_metrics").fetchone()[0])
            if _table_exists("health_daily_metrics")
            else 0
        )
        hr_count = (
            int(conn.execute("SELECT COUNT(*) FROM health_hr_minutes").fetchone()[0])
            if _table_exists("health_hr_minutes")
            else 0
        )
        bp_count = (
            int(conn.execute("SELECT COUNT(*) FROM health_blood_pressure").fetchone()[0])
            if _table_exists("health_blood_pressure")
            else 0
        )
        muse_count = (
            int(conn.execute("SELECT COUNT(*) FROM muse_sessions").fetchone()[0])
            if _table_exists("muse_sessions")
            else 0
        )
        sensor_sessions_count = (
            int(conn.execute("SELECT COUNT(*) FROM sensor_sessions").fetchone()[0])
            if _table_exists("sensor_sessions")
            else 0
        )
        assessments_count = (
            int(conn.execute("SELECT COUNT(*) FROM cognitive_assessments").fetchone()[0])
            if _table_exists("cognitive_assessments")
            else 0
        )
    finally:
        conn.close()

    return {
        "ok": True,
        "live_db_exists": True,
        "receipts_total": receipts_total,
        "latest_by_source": latest_by_source,
        "counts": {
            "daily_metrics": daily_count,
            "hr_minutes": hr_count,
            "blood_pressure": bp_count,
            "muse_sessions": muse_count,
            "sensor_sessions": sensor_sessions_count,
            "cognitive_assessments": assessments_count,
        },
    }


_ALLOWED_DEVICE_FAMILIES: frozenset[str] = frozenset(
    {"muse_athena", "polar_ble", "ble_bp", "ble_spo2", "ble_env", "custom_ble"}
)
_ALLOWED_ASSESSMENT_KINDS: frozenset[str] = frozenset(
    {"pvt_60s", "go_no_go_60s", "dsst_60s", "kss_clarity", "breath_hrr"}
)
_SENSOR_SUMMARY_FLOAT_BOUNDS: dict[str, tuple[float, float]] = {
    "alpha_open": (0.0, 100.0),
    "alpha_closed": (0.0, 100.0),
    "engagement_mean": (0.0, 25.0),
    "focus_pct": (0.0, 100.0),
    "fatigue_pct": (0.0, 100.0),
    "overload_pct": (0.0, 100.0),
    "dmn_pct": (0.0, 100.0),
    "speech_pct": (0.0, 100.0),
    "artifact_pct": (0.0, 100.0),
    "theta_nd_pct": (0.0, 100.0),
    "alpha_nd_pct": (0.0, 100.0),
    "beta_nd_pct": (0.0, 100.0),
    "gamma_nd_pct": (0.0, 100.0),
    "fnirs_delta": (-5000.0, 5000.0),
    "aperiodic_chi_mean": (-2.0, 6.0),
    "aperiodic_chi_early": (-2.0, 6.0),
    "aperiodic_chi_late": (-2.0, 6.0),
    "aperiodic_drift_10m": (-5.0, 5.0),
    "max_focus_streak_min": (0.0, 600.0),
    "max_overload_streak_min": (0.0, 600.0),
    "first_fatigue_onset_min": (0.0, 600.0),
    "hr_mean_bpm": (25.0, 250.0),
    "hr_peak_bpm": (25.0, 260.0),
    "hr_min_bpm": (20.0, 240.0),
    "rmssd_ms": (1.0, 500.0),
    "sdnn_ms": (1.0, 500.0),
    "hrr_60s_bpm": (-100.0, 150.0),
    "bp_sys_mmhg": (50.0, 260.0),
    "bp_dia_mmhg": (30.0, 180.0),
    "spo2_pct": (50.0, 100.0),
    # Overnight sleep, accelerometer posture, and battery µA fuel-gauge telemetry (Y2.11)
    "delta_raw_pct": (0.0, 100.0),
    "posture_supine_pct": (0.0, 100.0),
    "posture_left_pct": (0.0, 100.0),
    "posture_right_pct": (0.0, 100.0),
    "posture_prone_pct": (0.0, 100.0),
    "posture_upright_pct": (0.0, 100.0),
    "stillness_pct": (0.0, 100.0),
    "battery_start_pct": (0.0, 100.0),
    "battery_end_pct": (0.0, 100.0),
    "battery_drain_pct_per_hr": (0.0, 100.0),
    "battery_current_ua_mean": (-500000.0, 500000.0),
    "battery_current_ua_abs_mean": (0.0, 500000.0),
    "battery_current_ua_min": (-500000.0, 500000.0),
    "battery_current_ua_max": (-500000.0, 500000.0),
    "battery_mv_mean": (2500.0, 5000.0),
    "battery_temp_c_mean": (-10.0, 70.0),
    "battery_tte_hours_est": (0.0, 100.0),
    "battery_remaining_mah": (0.0, 5000.0),
    "battery_capacity_mah": (0.0, 5000.0),
    "ble_first_drop_elapsed_sec": (0.0, 86400.0),
    "ble_first_drop_battery_pct": (0.0, 100.0),
    "ble_last_recovery_gap_sec": (0.0, 86400.0),
    "ble_last_discovered_age_sec": (0.0, 86400.0),
    "ble_last_rssi": (-127.0, 20.0),
}
_ALLOWED_BLE_DROP_REASONS: frozenset[str] = frozenset(
    {
        "none",
        "recovered",
        "headband_disappeared_from_ble",
        "headband_seen_not_connecting",
        "connect_timeout_loop",
        "silent_stream_watchdog",
        "preset_switch_timeout",
        "gatt_error",
        "disconnect_unknown",
    }
)
_ALLOWED_BLE_ALERT_MODES: frozenset[str] = frozenset({"quiet", "alarm", "off"})
_SAFE_HW_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_APNS_HEX_RE = re.compile(r"^[0-9a-fA-F]{32,200}$")
_MAX_SESSION_EPOCHS = 1800
_MAX_SESSION_MARKERS = 64
_ALLOWED_EPOCH_STATES: frozenset[str] = frozenset(
    {"focus", "fatigue", "overload", "dmn_rest", "speech_blink", "artifact", "neutral"}
)
_ALLOWED_PHASE_ROLES: frozenset[str] = frozenset({"start", "stop", "point"})
_ALLOWED_MARKER_SOURCES: frozenset[str] = frozenset({"live", "retroactive", "imported"})
_EPOCH_FLOAT_BOUNDS: dict[str, tuple[float, float]] = {
    "elapsed_sec": (0.0, 86400.0),
    "clean_pct": (0.0, 100.0),
    "contact_ok_pct": (0.0, 100.0),
    "stillness_ok_pct": (0.0, 100.0),
    "stillness_pct": (0.0, 100.0),
    "delta_raw_pct": (0.0, 100.0),
    "theta_nd_pct": (0.0, 100.0),
    "alpha_nd_pct": (0.0, 100.0),
    "beta_nd_pct": (0.0, 100.0),
    "gamma_nd_pct": (0.0, 100.0),
    "engagement_mean": (0.0, 25.0),
    "aperiodic_chi_mean": (-2.0, 6.0),
    "fnirs_mean": (-5000.0, 5000.0),
    "hr_bpm": (25.0, 250.0),
    "rmssd_ms": (1.0, 500.0),
    "battery_pct": (0.0, 100.0),
    "battery_current_ua": (-500000.0, 500000.0),
    "battery_mv": (2500.0, 5000.0),
    "battery_temp_c": (-10.0, 70.0),
    "battery_tte_hours": (0.0, 100.0),
    "posture_upright_pct": (0.0, 100.0),
    "posture_supine_pct": (0.0, 100.0),
    "posture_left_pct": (0.0, 100.0),
    "posture_right_pct": (0.0, 100.0),
    "posture_prone_pct": (0.0, 100.0),
    "accel_dyn_g_mean": (0.0, 10.0),
}
_TAG_ELAPSED_RE = re.compile(r"^#?([A-Za-z0-9_.-]{1,48})\s*\((\d{1,3}):(\d{2})")


def sanitize_sensor_epochs(
    raw_epochs: Any,
    *,
    tz_offset_minutes: int = 180,
    max_epochs: int = _MAX_SESSION_EPOCHS,
) -> list[dict[str, Any]]:
    """Allowlist strictly numeric/enum 30-second epoch summaries (zero free-text, zero raw waveforms)."""
    if not isinstance(raw_epochs, list) or not raw_epochs:
        return []
    cap = max(1, min(_MAX_SESSION_EPOCHS, int(max_epochs)))
    items = raw_epochs
    if len(items) > cap:
        step = len(items) / float(cap)
        items = [items[min(len(items) - 1, int(i * step))] for i in range(cap)]

    out: list[dict[str, Any]] = []
    for idx, raw in enumerate(items):
        if not isinstance(raw, Mapping):
            continue
        ts_raw = raw.get("ts_utc") or raw.get("ts")
        dt = _parse_flexible_datetime(ts_raw, tz_offset_minutes=tz_offset_minutes) if ts_raw else None
        ts_iso = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if dt is not None else ""

        el_val = _safe_float(raw.get("elapsed_sec"))
        if el_val is None or el_val < 0.0 or el_val > 86400.0:
            el_val = float((idx + 1) * 30)
        el_val = round(el_val, 1)

        metrics: dict[str, Any] = {}
        for f_key, (lo, hi) in _EPOCH_FLOAT_BOUNDS.items():
            if f_key == "elapsed_sec" or f_key not in raw or raw[f_key] is None:
                continue
            fv = _safe_float(raw[f_key])
            if fv is not None and lo <= fv <= hi:
                metrics[f_key] = round(fv, 3)

        for i_key, hi_val in (
            ("windows", 100_000),
            ("eeg_samples_total", 1_000_000_000),
            ("optics_samples_total", 1_000_000_000),
            ("posture_turns", 10_000),
            ("ble_live", 1),
            ("reconnect_attempts", 10_000),
        ):
            iv = raw.get(i_key)
            if isinstance(iv, bool):
                if i_key == "ble_live":
                    metrics[i_key] = 1 if iv else 0
            elif isinstance(iv, int) and 0 <= iv <= hi_val:
                metrics[i_key] = int(iv)
        if "posture_turns" not in metrics:
            raw_turns = raw.get("turns_in_epoch")
            if isinstance(raw_turns, int) and not isinstance(raw_turns, bool) and 0 <= raw_turns <= 10_000:
                metrics["posture_turns"] = int(raw_turns)

        dom_state = str(raw.get("dominant_state") or "").strip().lower()
        if dom_state in _ALLOWED_EPOCH_STATES:
            metrics["dominant_state"] = dom_state

        dom_pos = str(raw.get("dominant_posture") or raw.get("posture") or "").strip().lower()
        if dom_pos in _ALLOWED_SLEEP_POSTURES:
            metrics["dominant_posture"] = dom_pos

        preset = str(raw.get("muse_preset") or "").strip().lower()
        if preset in _ALLOWED_MUSE_PRESETS:
            metrics["muse_preset"] = preset

        if isinstance(raw.get("led_indicator_enabled"), bool):
            metrics["led_indicator_enabled"] = bool(raw["led_indicator_enabled"])

        out.append(
            {
                "epoch_idx": len(out),
                "ts_utc": ts_iso,
                "elapsed_sec": el_val,
                "metrics": metrics,
            }
        )
    return out


def _infer_phase_role(tag: str, explicit_role: Any = None) -> str:
    role = str(explicit_role or "").strip().lower()
    if role in _ALLOWED_PHASE_ROLES:
        return role
    low = tag.lower()
    if low.endswith("_start") or low.endswith("_on") or low.endswith("_begin") or low in ("start", "neem_on", "neem_start"):
        return "start"
    if low.endswith("_stop") or low.endswith("_off") or low.endswith("_end") or low in ("stop", "neem_off", "neem_stop"):
        return "stop"
    return "point"


def _default_marker_label_ru(tag: str, phase_role: str) -> str:
    low = tag.lower()
    if "neem" in low:
        if phase_role == "start":
            return "Старт NEEM"
        if phase_role == "stop":
            return "Стоп NEEM"
        return "NEEM"
    if phase_role == "start":
        return "Старт воздействия"
    if phase_role == "stop":
        return "Стоп воздействия"
    return tag.replace("_", " ").strip()[:48] or "Метка"


def sanitize_phase_markers(
    raw_markers: Any,
    *,
    tz_offset_minutes: int = 180,
    default_source: str = "live",
) -> list[dict[str, Any]]:
    """Allowlist bounded phase/event markers (`start`/`stop`/`point`) attached to a sensor session."""
    if not isinstance(raw_markers, list) or not raw_markers:
        return []
    eff_default_src = default_source if default_source in _ALLOWED_MARKER_SOURCES else "live"
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_markers[:_MAX_SESSION_MARKERS]:
        if not isinstance(item, Mapping):
            continue
        raw_tag = str(item.get("tag") or "").strip().lstrip("#")
        tag = _sanitize_neurolab_slug(raw_tag, default="", max_len=48)
        if not tag:
            continue
        el = _safe_float(item.get("elapsed_sec"))
        if el is None:
            el_min = _safe_float(item.get("elapsed_min"))
            if el_min is not None:
                el = el_min * 60.0
        if el is None or el < 0.0 or el > 86400.0:
            continue
        el = round(el, 1)
        role = _infer_phase_role(tag, item.get("phase_role") or item.get("kind"))
        raw_lbl = str(item.get("label_ru") or item.get("label") or "").strip()
        clean_lbl = re.sub(r"[\x00-\x1f\x7f<>]", "", raw_lbl).strip()[:64]
        if not clean_lbl or detect_text_red_flags(clean_lbl):
            clean_lbl = _default_marker_label_ru(tag, role)
        ts_raw = item.get("ts_utc") or item.get("ts")
        dt = _parse_flexible_datetime(ts_raw, tz_offset_minutes=tz_offset_minutes) if ts_raw else None
        ts_iso = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ") if dt is not None else None
        src = str(item.get("source") or eff_default_src).strip().lower()
        if src not in _ALLOWED_MARKER_SOURCES:
            src = eff_default_src
        raw_mid = str(item.get("marker_id") or "").strip()
        marker_id = (
            _sanitize_neurolab_slug(raw_mid, default="", max_len=64)
            if raw_mid
            else f"{tag}:{int(round(el))}"
        ) or f"{tag}:{int(round(el))}"
        if marker_id in seen_ids:
            continue
        seen_ids.add(marker_id)
        out.append(
            {
                "marker_id": marker_id,
                "tag": tag,
                "label_ru": clean_lbl,
                "phase_role": role,
                "elapsed_sec": el,
                "ts_utc": ts_iso,
                "source": src,
            }
        )
    out.sort(key=lambda m: (m["elapsed_sec"], m["marker_id"]))
    return out


def _extract_markers_from_session_tags(raw_tags: Any) -> list[dict[str, Any]]:
    """Fallback parser for `#tag (MM:SS · HH:MM)` entries in `summary.session_tags`."""
    if not isinstance(raw_tags, list):
        return []
    parsed: list[dict[str, Any]] = []
    for item in raw_tags[:_MAX_SESSION_MARKERS]:
        if isinstance(item, Mapping):
            parsed.append(dict(item))
            continue
        if not isinstance(item, str):
            continue
        m = _TAG_ELAPSED_RE.match(item.strip())
        if not m:
            continue
        tag = m.group(1)
        mm = int(m.group(2))
        ss = int(m.group(3))
        if 0 <= ss < 60:
            parsed.append(
                {
                    "tag": tag,
                    "elapsed_sec": float(mm * 60 + ss),
                    "source": "live",
                }
            )
    return sanitize_phase_markers(parsed, default_source="live")


def _upsert_session_epochs_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    epochs: list[dict[str, Any]],
    now_iso: str,
) -> int:
    if not epochs:
        return 0
    conn.execute("DELETE FROM sensor_session_epochs WHERE session_id = ?", (session_id,))
    conn.executemany(
        """
        INSERT INTO sensor_session_epochs (
            session_id, epoch_idx, ts_utc, elapsed_sec, metrics_json, recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                session_id,
                int(ep["epoch_idx"]),
                str(ep["ts_utc"] or now_iso),
                float(ep["elapsed_sec"]),
                json.dumps(ep["metrics"], ensure_ascii=False, sort_keys=True),
                now_iso,
            )
            for ep in epochs
        ],
    )
    return len(epochs)


def _upsert_session_markers_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    markers: list[dict[str, Any]],
    now_iso: str,
    replace: bool = False,
) -> int:
    if replace:
        conn.execute("DELETE FROM sensor_session_markers WHERE session_id = ?", (session_id,))
    if not markers:
        return 0
    conn.executemany(
        """
        INSERT OR REPLACE INTO sensor_session_markers (
            session_id, marker_id, tag, label_ru, phase_role,
            elapsed_sec, ts_utc, source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                session_id,
                str(m["marker_id"]),
                str(m["tag"]),
                str(m["label_ru"]),
                str(m["phase_role"]),
                float(m["elapsed_sec"]),
                m["ts_utc"],
                str(m["source"]),
                now_iso,
            )
            for m in markers
        ],
    )
    return len(markers)


def sanitize_sensor_summary(raw_summary: Mapping[str, Any] | None) -> dict[str, Any]:
    """Allowlist strictly numeric/boolean physiological summary keys plus bounded safe tag slugs."""
    if not isinstance(raw_summary, Mapping):
        return {}
    out: dict[str, Any] = {}
    if isinstance(raw_summary.get("berger_detected"), bool):
        out["berger_detected"] = bool(raw_summary["berger_detected"])
    if isinstance(raw_summary.get("led_indicator_enabled"), bool):
        out["led_indicator_enabled"] = bool(raw_summary["led_indicator_enabled"])
    for int_key in (
        "subjective_before",
        "subjective_after",
        "aperiodic_windows",
        "rr_beats_count",
        "posture_turns_count",
        "battery_current_samples",
        "disk_flushes_count",
        "ble_disconnect_count",
        "ble_reconnect_count",
        "ble_reconnect_attempts_total",
        "ble_scan_starts",
        "ble_scan_sightings_after_drop",
        "ble_connect_timeouts",
        "ble_watchdog_nudges",
        "ble_watchdog_reconnects",
        "ble_preset_timeouts",
        "ble_error_count",
        "ble_last_error_code",
        "ble_protocol_version",
    ):
        val = raw_summary.get(int_key)
        if isinstance(val, int) and not isinstance(val, bool) and 0 <= val <= 1_000_000:
            out[int_key] = int(val)
    raw_preset = raw_summary.get("muse_preset")
    if isinstance(raw_preset, str):
        clean_preset = raw_preset.strip().lower()
        if clean_preset in _ALLOWED_MUSE_PRESETS:
            out["muse_preset"] = clean_preset
    raw_posture = raw_summary.get("dominant_posture")
    if isinstance(raw_posture, str):
        clean_posture = raw_posture.strip().lower()
        if clean_posture in _ALLOWED_SLEEP_POSTURES:
            out["dominant_posture"] = clean_posture
    raw_drop_pos = raw_summary.get("ble_last_drop_posture")
    if isinstance(raw_drop_pos, str):
        clean_dp = raw_drop_pos.strip().lower()
        if clean_dp in _ALLOWED_SLEEP_POSTURES:
            out["ble_last_drop_posture"] = clean_dp
    raw_drop_reason = raw_summary.get("ble_drop_reason")
    if isinstance(raw_drop_reason, str):
        clean_dr = raw_drop_reason.strip().lower()
        if clean_dr in _ALLOWED_BLE_DROP_REASONS:
            out["ble_drop_reason"] = clean_dr
    raw_alert_mode = raw_summary.get("ble_alert_mode")
    if isinstance(raw_alert_mode, str):
        clean_am = raw_alert_mode.strip().lower()
        if clean_am in _ALLOWED_BLE_ALERT_MODES:
            out["ble_alert_mode"] = clean_am
    for ver_key in ("muse_fw_version", "muse_ble_fw_version", "muse_hw_version", "ble_last_error_type"):
        rv = raw_summary.get(ver_key)
        if isinstance(rv, str):
            sv = rv.strip()
            if sv and _SAFE_HW_VERSION_RE.fullmatch(sv):
                out[ver_key] = sv
    for f_key, (lo, hi) in _SENSOR_SUMMARY_FLOAT_BOUNDS.items():
        if f_key not in raw_summary or raw_summary[f_key] is None:
            continue
        fv = _safe_float(raw_summary[f_key])
        if fv is not None and lo <= fv <= hi:
            out[f_key] = round(fv, 3)
    raw_tags = raw_summary.get("session_tags")
    if isinstance(raw_tags, list):
        clean_tags: list[str] = []
        for item in raw_tags[:20]:
            tag_raw = item.get("tag") if isinstance(item, Mapping) else item
            if not isinstance(tag_raw, str):
                continue
            cleaned = re.sub(r"[\x00-\x1f\x7f<>]", "", tag_raw).strip()[:40]
            if cleaned and not detect_text_red_flags(cleaned):
                clean_tags.append(cleaned)
        if clean_tags:
            out["session_tags"] = clean_tags
    raw_tpl_ru = raw_summary.get("template_label_ru")
    if isinstance(raw_tpl_ru, str) and raw_tpl_ru.strip():
        cleaned_lbl = re.sub(r"[\x00-\x1f\x7f<>]", "", raw_tpl_ru).strip()[:64]
        if cleaned_lbl and not detect_text_red_flags(cleaned_lbl):
            out["template_label_ru"] = cleaned_lbl
    return out


def ingest_sensor_session_payload(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    delivery_id: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Ingest a multi-device SensorLab session (`muse_athena`, `polar_ble`, `ble_bp`, etc.)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Sensor session payload must be a JSON object")

    family = str(payload.get("device_family") or "muse_athena").strip().lower()
    if family not in _ALLOWED_DEVICE_FAMILIES:
        raise ValidationError(f"device_family must be one of {sorted(_ALLOWED_DEVICE_FAMILIES)}")

    if family == "muse_athena":
        return ingest_neurolab_session_payload(
            live_db_path,
            payload,
            delivery_id=delivery_id,
            tz_offset_minutes=tz_offset_minutes,
        )

    raw_sid = str(payload.get("session_id") or "").strip()
    if not raw_sid or ".." in raw_sid or not _NEUROLAB_SESSION_ID_RE.fullmatch(raw_sid):
        raise ValidationError("session_id must be 3..120 safe ASCII chars ([A-Za-z0-9._-])")
    prefix = f"{family}-"
    session_id = raw_sid if raw_sid.startswith(prefix) else f"{prefix}{raw_sid}"
    if len(session_id) > 128:
        raise ValidationError("Canonical session_id exceeds 128 characters")

    source_id = _normalize_source_id(payload.get("source_id") or family, default=family)
    if source_id == "synthetic" and not bool(payload.get("allow_synthetic")):
        raise ValidationError("Synthetic sensor sessions are rejected from live health DB")

    started_raw = payload.get("started_at_utc") or payload.get("started_at")
    started_dt = _parse_flexible_datetime(started_raw, tz_offset_minutes=tz_offset_minutes)
    if started_dt is None:
        raise ValidationError("started_at_utc (or started_at) must be a valid ISO timestamp")
    started_utc = started_dt.astimezone(timezone.utc)
    started_iso = started_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    ended_raw = payload.get("ended_at_utc") or payload.get("ended_at")
    ended_dt = _parse_flexible_datetime(ended_raw, tz_offset_minutes=tz_offset_minutes) if ended_raw else None
    ended_utc = ended_dt.astimezone(timezone.utc) if ended_dt is not None else started_utc
    if ended_utc < started_utc:
        ended_utc = started_utc
    ended_iso = ended_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    local_date = (started_utc + timedelta(minutes=tz_offset_minutes)).strftime("%Y-%m-%d")

    raw_dur = payload.get("duration_sec", payload.get("duration_seconds"))
    if raw_dur is None:
        raw_dur = max(0.0, (ended_utc - started_utc).total_seconds())
    duration_sec = round(_safe_bounded_float(raw_dur, lo=0.0, hi=86400.0, default=0.0), 2)
    raw_clean_pct = _safe_float(payload.get("clean_pct"))
    clean_pct = round(raw_clean_pct, 1) if raw_clean_pct is not None and 0.0 <= raw_clean_pct <= 100.0 else None
    raw_status = str(payload.get("recording_status") or payload.get("status") or "completed").strip().lower()
    recording_status = raw_status if raw_status in _NEUROLAB_ALLOWED_STATUSES else "completed"

    device_name = str(payload.get("device_name") or payload.get("device") or family).strip()[:80] or family
    template_id = _sanitize_neurolab_slug(payload.get("template_id") or "session", default="session", max_len=48)
    hypothesis_id = (
        _sanitize_neurolab_slug(payload.get("hypothesis_id"), default="", max_len=48)
        if payload.get("hypothesis_id")
        else None
    ) or None
    trial_id = (
        _sanitize_neurolab_slug(payload.get("trial_id"), default="", max_len=64)
        if payload.get("trial_id")
        else None
    ) or None

    summary = sanitize_sensor_summary(payload.get("summary") if isinstance(payload.get("summary"), Mapping) else payload)
    clean_epochs = sanitize_sensor_epochs(payload.get("epochs"), tz_offset_minutes=tz_offset_minutes)
    raw_markers_src = payload.get("phase_markers")
    if not isinstance(raw_markers_src, list) and isinstance(payload.get("summary"), Mapping):
        raw_markers_src = payload["summary"].get("phase_markers")
    clean_markers = sanitize_phase_markers(raw_markers_src, tz_offset_minutes=tz_offset_minutes, default_source="live")
    if not clean_markers and isinstance(summary.get("session_tags"), list):
        clean_markers = _extract_markers_from_session_tags(summary.get("session_tags"))

    clean_doc = {
        "schema_version": 1,
        "source_kind": "sensor_session",
        "session_id": session_id,
        "date": local_date,
        "device_family": family,
        "source_id": source_id,
        "device_name": device_name,
        "template_id": template_id,
        "hypothesis_id": hypothesis_id,
        "trial_id": trial_id,
        "started_at": started_iso,
        "ended_at": ended_iso,
        "duration_seconds": duration_sec,
        "clean_pct": clean_pct,
        "recording_status": recording_status,
        "summary": summary,
    }
    if clean_epochs:
        clean_doc["epochs"] = clean_epochs
    if clean_markers:
        clean_doc["phase_markers"] = clean_markers
    manifest_bytes = json.dumps(clean_doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload_sha = hashlib.sha256(manifest_bytes).hexdigest()
    eff_delivery_id = (
        delivery_id.strip()
        if isinstance(delivery_id, str) and delivery_id.strip()
        else f"sensor:{session_id}:{payload_sha[:16]}"
    )
    if len(eff_delivery_id) > 128:
        raise ValidationError("delivery_id exceeds maximum length (128)")

    now_iso = utc_now_iso()
    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM ingest_receipts WHERE delivery_id = ?",
            (eff_delivery_id,),
        ).fetchone()
        if existing is not None:
            conn.execute("ROLLBACK")
            if existing["payload_sha256"] != payload_sha:
                raise ValidationError("delivery_id conflict: different sensor session payload submitted")
            resp = _receipt_response(existing, resolved_db=resolved_db, replayed=True)
            resp["session_id"] = session_id
            resp["date"] = local_date
            return resp

        prev = conn.execute(
            "SELECT manifest_sha256 FROM sensor_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        conn.execute(
            """
            INSERT OR REPLACE INTO sensor_sessions (
                session_id, date, device_family, source_id, device_name,
                template_id, hypothesis_id, trial_id, started_at, ended_at,
                duration_seconds, clean_pct, recording_status, summary_json,
                manifest_sha256, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                local_date,
                family,
                source_id,
                device_name,
                template_id,
                hypothesis_id,
                trial_id,
                started_iso,
                ended_iso,
                duration_sec,
                clean_pct,
                recording_status,
                json.dumps(summary, ensure_ascii=False, sort_keys=True),
                payload_sha,
                now_iso,
            ),
        )
        epochs_saved = _upsert_session_epochs_tx(conn, session_id=session_id, epochs=clean_epochs, now_iso=now_iso)
        markers_saved = _upsert_session_markers_tx(
            conn,
            session_id=session_id,
            markers=clean_markers,
            now_iso=now_iso,
            replace=False,
        )
        was_same = prev is not None and prev["manifest_sha256"] == payload_sha
        accepted = 0 if was_same else 1
        skipped_dup = 1 if was_same else 0
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, 'sensor_session', 'imported', ?, ?, 0, ?, ?, ?)
            """,
            (
                eff_delivery_id,
                accepted,
                skipped_dup,
                payload_sha,
                now_iso,
                json.dumps(
                    {
                        "session_id": session_id,
                        "device_family": family,
                        "date": local_date,
                        "duration_seconds": duration_sec,
                        "epochs_saved": epochs_saved,
                        "markers_saved": markers_saved,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "replayed": False,
        "delivery_id": eff_delivery_id,
        "source_kind": "sensor_session",
        "session_id": session_id,
        "device_family": family,
        "date": local_date,
        "status": "imported",
        "records_accepted": accepted,
        "records_skipped_duplicate": skipped_dup,
        "records_rejected": 0,
        "epochs_saved": epochs_saved,
        "markers_saved": markers_saved,
        "summary": summary,
        "payload_sha256": payload_sha,
        "received_at": now_iso,
    }


def _resolve_existing_sensor_session_id(conn: sqlite3.Connection, raw_sid: str) -> str | None:
    if raw_sid == "latest":
        row = conn.execute(
            "SELECT session_id FROM sensor_sessions WHERE device_family IN ('muse_athena', 'muse') ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        if row is not None:
            return str(row[0])
        row = conn.execute("SELECT session_id FROM muse_sessions ORDER BY started_at DESC LIMIT 1").fetchone()
        return str(row[0]) if row is not None else None

    candidates = [raw_sid]
    if not raw_sid.startswith("neurolab-"):
        candidates.append(f"neurolab-{raw_sid}")
    else:
        candidates.append(raw_sid[len("neurolab-") :])

    for cand in candidates:
        row = conn.execute("SELECT session_id FROM sensor_sessions WHERE session_id = ? LIMIT 1", (cand,)).fetchone()
        if row is not None:
            return str(row[0])
    for cand in candidates:
        row = conn.execute("SELECT session_id FROM muse_sessions WHERE session_id = ? LIMIT 1", (cand,)).fetchone()
        if row is not None:
            return str(row[0])
    return None


def ingest_sensor_session_epochs_payload(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Idempotently backfill 30s epochs (and optional phase markers) for an already-ingested session."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Sensor epochs payload must be a JSON object")
    raw_sid = str(payload.get("session_id") or "").strip()
    if raw_sid != "latest" and (not raw_sid or ".." in raw_sid or not _NEUROLAB_SESSION_ID_RE.fullmatch(raw_sid)):
        raise ValidationError("session_id must be 3..120 safe ASCII chars ([A-Za-z0-9._-]) or 'latest'")

    clean_epochs = sanitize_sensor_epochs(payload.get("epochs"), tz_offset_minutes=tz_offset_minutes)
    clean_markers = sanitize_phase_markers(
        payload.get("phase_markers"),
        tz_offset_minutes=tz_offset_minutes,
        default_source="imported",
    )
    if not clean_epochs and not clean_markers:
        raise ValidationError("At least one valid epoch or phase marker is required")

    now_iso = utc_now_iso()
    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        eff_sid = _resolve_existing_sensor_session_id(conn, raw_sid)
        if eff_sid is None:
            conn.execute("ROLLBACK")
            raise ValidationError(f"Sensor session not found: {raw_sid!r}")

        epochs_saved = _upsert_session_epochs_tx(conn, session_id=eff_sid, epochs=clean_epochs, now_iso=now_iso)
        markers_saved = _upsert_session_markers_tx(
            conn,
            session_id=eff_sid,
            markers=clean_markers,
            now_iso=now_iso,
            replace=False,
        )
        total_epochs = int(
            conn.execute("SELECT COUNT(*) FROM sensor_session_epochs WHERE session_id = ?", (eff_sid,)).fetchone()[0]
        )
        total_markers = int(
            conn.execute("SELECT COUNT(*) FROM sensor_session_markers WHERE session_id = ?", (eff_sid,)).fetchone()[0]
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "session_id": eff_sid,
        "epochs_saved": epochs_saved,
        "markers_saved": markers_saved,
        "total_epochs": total_epochs,
        "total_markers": total_markers,
        "received_at": now_iso,
    }


def upsert_sensor_session_markers(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Attach or update phase markers (and optional subjective before/after scores) on a saved sensor session."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Session markers payload must be a JSON object")
    raw_sid = str(payload.get("session_id") or "latest").strip()
    if raw_sid != "latest" and (not raw_sid or ".." in raw_sid or not _NEUROLAB_SESSION_ID_RE.fullmatch(raw_sid)):
        raise ValidationError("session_id must be 3..120 safe ASCII chars ([A-Za-z0-9._-]) or 'latest'")

    raw_markers = payload.get("markers")
    if raw_markers is None:
        raw_markers = payload.get("phase_markers")

    # Convenience start_min / stop_min shorthand for UI phase-marking form
    derived_markers: list[dict[str, Any]] = []
    start_min = _safe_float(payload.get("start_min"))
    stop_min = _safe_float(payload.get("stop_min"))
    if raw_markers is None and (start_min is not None or stop_min is not None):
        tag_prefix = _sanitize_neurolab_slug(payload.get("tag_prefix") or "neem", default="neem", max_len=24)
        base_lbl = re.sub(r"[\x00-\x1f\x7f<>]", "", str(payload.get("label_ru") or "NEEM")).strip()[:32] or "NEEM"
        if detect_text_red_flags(base_lbl):
            base_lbl = "Воздействие"
        if start_min is not None and 0.0 <= start_min <= 1440.0:
            derived_markers.append(
                {
                    "tag": f"{tag_prefix}_start",
                    "label_ru": f"Старт {base_lbl}",
                    "phase_role": "start",
                    "elapsed_sec": round(start_min * 60.0, 1),
                    "source": "retroactive",
                }
            )
        if stop_min is not None and 0.0 <= stop_min <= 1440.0:
            derived_markers.append(
                {
                    "tag": f"{tag_prefix}_stop",
                    "label_ru": f"Стоп {base_lbl}",
                    "phase_role": "stop",
                    "elapsed_sec": round(stop_min * 60.0, 1),
                    "source": "retroactive",
                }
            )
        raw_markers = derived_markers

    replace = bool(payload.get("replace", False))
    clean_markers = sanitize_phase_markers(
        raw_markers if isinstance(raw_markers, list) else [],
        tz_offset_minutes=tz_offset_minutes,
        default_source="retroactive",
    )

    subj_b_raw = payload.get("subjective_before")
    subj_a_raw = payload.get("subjective_after")
    subj_b = (
        int(subj_b_raw)
        if isinstance(subj_b_raw, int) and not isinstance(subj_b_raw, bool) and 1 <= subj_b_raw <= 10
        else None
    )
    subj_a = (
        int(subj_a_raw)
        if isinstance(subj_a_raw, int) and not isinstance(subj_a_raw, bool) and 1 <= subj_a_raw <= 10
        else None
    )

    if not clean_markers and not replace and subj_b is None and subj_a is None:
        raise ValidationError("Provide at least one valid marker, replace=true, or subjective score")

    now_iso = utc_now_iso()
    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        eff_sid = _resolve_existing_sensor_session_id(conn, raw_sid)
        if eff_sid is None:
            conn.execute("ROLLBACK")
            raise ValidationError(f"Sensor session not found: {raw_sid!r}")

        row = conn.execute(
            "SELECT started_at, summary_json FROM sensor_sessions WHERE session_id = ? LIMIT 1",
            (eff_sid,),
        ).fetchone()
        started_dt = _parse_flexible_datetime(row["started_at"], tz_offset_minutes=tz_offset_minutes) if row else None
        if started_dt is not None:
            started_utc = started_dt.astimezone(timezone.utc)
            for m in clean_markers:
                if not m.get("ts_utc"):
                    m["ts_utc"] = (started_utc + timedelta(seconds=float(m["elapsed_sec"]))).strftime(
                        "%Y-%m-%dT%H:%M:%S.%fZ"
                    )

        markers_saved = _upsert_session_markers_tx(
            conn,
            session_id=eff_sid,
            markers=clean_markers,
            now_iso=now_iso,
            replace=replace,
        )

        if row is not None and (subj_b is not None or subj_a is not None):
            try:
                cur_sm = json.loads(str(row["summary_json"] or "{}"))
                if not isinstance(cur_sm, dict):
                    cur_sm = {}
            except ValueError:
                cur_sm = {}
            if subj_b is not None:
                cur_sm["subjective_before"] = subj_b
            if subj_a is not None:
                cur_sm["subjective_after"] = subj_a
            conn.execute(
                "UPDATE sensor_sessions SET summary_json = ? WHERE session_id = ?",
                (json.dumps(cur_sm, ensure_ascii=False, sort_keys=True), eff_sid),
            )

        all_rows = conn.execute(
            """
            SELECT marker_id, tag, label_ru, phase_role, elapsed_sec, ts_utc, source
            FROM sensor_session_markers
            WHERE session_id = ?
            ORDER BY elapsed_sec ASC, marker_id ASC
            """,
            (eff_sid,),
        ).fetchall()
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "session_id": eff_sid,
        "markers_saved": markers_saved,
        "markers": [dict(r) for r in all_rows],
        "subjective_before": subj_b,
        "subjective_after": subj_a,
    }


def ingest_cognitive_assessment_payload(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
    *,
    delivery_id: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Record a validated micro-assessment (`pvt_60s`, `kss_clarity`, `breath_hrr`) into `health_live.db`."""
    if not isinstance(payload, Mapping):
        raise ValidationError("Assessment payload must be a JSON object")

    kind = str(payload.get("kind") or "pvt_60s").strip().lower()
    if kind not in _ALLOWED_ASSESSMENT_KINDS:
        raise ValidationError(f"kind must be one of {sorted(_ALLOWED_ASSESSMENT_KINDS)}")

    measured_raw = payload.get("measured_at") or payload.get("measured_at_utc") or utc_now_iso()
    measured_dt = _parse_flexible_datetime(measured_raw, tz_offset_minutes=tz_offset_minutes)
    if measured_dt is None:
        raise ValidationError("measured_at must be a valid ISO timestamp")
    measured_utc = measured_dt.astimezone(timezone.utc)
    measured_iso = measured_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    local_date = (measured_utc + timedelta(minutes=tz_offset_minutes)).strftime("%Y-%m-%d")

    score = _safe_float(payload.get("primary_score"))
    if score is None:
        raise ValidationError("primary_score must be a finite number")

    if payload.get("completed") is False or str(payload.get("status") or "").strip().lower() in ("aborted", "cancelled", "warmup"):
        raise ValidationError("Only completed diagnostic cognitive assessments may be persisted")

    metrics: dict[str, Any] = {}
    raw_m = payload.get("metrics") if isinstance(payload.get("metrics"), Mapping) else payload
    raw_proto = str(raw_m.get("protocol_version") or payload.get("protocol_version") or "").strip()[:32]
    if raw_proto:
        metrics["protocol_version"] = re.sub(r"[^A-Za-z0-9._-]", "", raw_proto) or "1.0"
    if kind == "pvt_60s":
        if not (80.0 <= score <= 3000.0):
            raise ValidationError("PVT median reaction time must be between 80 and 3000 ms")
        primary_unit = "ms"
        metrics.setdefault("protocol_version", "pvt_lite_v1")
        for k, (lo, hi) in (
            ("median_rt_ms", (80.0, 3000.0)),
            ("mean_rt_ms", (80.0, 3000.0)),
            ("fastest_10pct_ms", (80.0, 2000.0)),
            ("slowest_10pct_ms", (80.0, 5000.0)),
            ("duration_sec", (10.0, 300.0)),
        ):
            fv = _safe_float(raw_m.get(k))
            if fv is not None and lo <= fv <= hi:
                metrics[k] = round(fv, 1)
        for ik in ("lapses_count", "false_starts", "misses", "trials_count"):
            iv = raw_m.get(ik)
            if isinstance(iv, int) and not isinstance(iv, bool) and 0 <= iv <= 500:
                metrics[ik] = int(iv)
    elif kind == "go_no_go_60s":
        if not (0.0 <= score <= 100.0):
            raise ValidationError("go_no_go_60s primary_score (accuracy %) must be between 0 and 100")
        primary_unit = "%"
        metrics.setdefault("protocol_version", "go_no_go_v1")
        for k, (lo, hi) in (
            ("median_rt_ms", (80.0, 3000.0)),
            ("duration_sec", (10.0, 300.0)),
        ):
            fv = _safe_float(raw_m.get(k))
            if fv is not None and lo <= fv <= hi:
                metrics[k] = round(fv, 1)
        for ik in ("correct_count", "false_alarms", "misses", "errors_count", "trials_count"):
            iv = raw_m.get(ik)
            if isinstance(iv, int) and not isinstance(iv, bool) and 0 <= iv <= 500:
                metrics[ik] = int(iv)
    elif kind == "dsst_60s":
        if not (0.0 <= score <= 300.0):
            raise ValidationError("dsst_60s primary_score (correct responses) must be between 0 and 300")
        primary_unit = "верно"
        metrics.setdefault("protocol_version", "dsst_lite_v1")
        for k, (lo, hi) in (
            ("accuracy_pct", (0.0, 100.0)),
            ("duration_sec", (10.0, 300.0)),
        ):
            fv = _safe_float(raw_m.get(k))
            if fv is not None and lo <= fv <= hi:
                metrics[k] = round(fv, 1)
        for ik in ("correct_count", "errors_count", "trials_count"):
            iv = raw_m.get(ik)
            if isinstance(iv, int) and not isinstance(iv, bool) and 0 <= iv <= 500:
                metrics[ik] = int(iv)
    elif kind == "kss_clarity":
        if not (1.0 <= score <= 9.0):
            raise ValidationError("kss_clarity primary_score must be between 1 and 9")
        primary_unit = "score"
        for ik in ("clarity_1_5", "energy_1_5", "tension_1_5", "kss_1_9"):
            iv = raw_m.get(ik)
            if isinstance(iv, int) and not isinstance(iv, bool) and 1 <= iv <= 9:
                metrics[ik] = int(iv)
    else:  # breath_hrr
        if not (-80.0 <= score <= 150.0):
            raise ValidationError("breath_hrr primary_score must be between -80 and 150 bpm")
        primary_unit = "bpm"
        for k, (lo, hi) in (
            ("hr_before_bpm", (30.0, 240.0)),
            ("hr_after_bpm", (30.0, 240.0)),
            ("rmssd_before_ms", (1.0, 400.0)),
            ("rmssd_after_ms", (1.0, 400.0)),
        ):
            fv = _safe_float(raw_m.get(k))
            if fv is not None and lo <= fv <= hi:
                metrics[k] = round(fv, 2)

    raw_aid = str(payload.get("assessment_id") or "").strip()
    if raw_aid:
        if ".." in raw_aid or not _NEUROLAB_SESSION_ID_RE.fullmatch(raw_aid):
            raise ValidationError("Invalid assessment_id format")
        assessment_id = raw_aid[:96]
    else:
        digest = hashlib.sha256(f"{kind}|{measured_iso}|{round(score, 2)}".encode("utf-8")).hexdigest()[:16]
        assessment_id = f"asmt-{kind}-{digest}"

    linked_sid = (
        _sanitize_neurolab_slug(payload.get("linked_session_id"), default="", max_len=96)
        if payload.get("linked_session_id")
        else None
    ) or None
    linked_tid = (
        _sanitize_neurolab_slug(payload.get("linked_trial_id"), default="", max_len=64)
        if payload.get("linked_trial_id")
        else None
    ) or None
    source_id = _normalize_source_id(payload.get("source_id") or "yamir_app", default="yamir_app")

    now_iso = utc_now_iso()
    payload_sha = hashlib.sha256(
        json.dumps(
            {
                "assessment_id": assessment_id,
                "kind": kind,
                "measured_at": measured_iso,
                "primary_score": round(score, 2),
                "metrics": metrics,
                "linked_session_id": linked_sid,
                "linked_trial_id": linked_tid,
                "source_id": source_id,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    eff_delivery_id = (
        delivery_id.strip()
        if isinstance(delivery_id, str) and delivery_id.strip()
        else f"asmt:{assessment_id}:{payload_sha[:12]}"
    )
    if len(eff_delivery_id) > 128:
        raise ValidationError("delivery_id exceeds maximum length (128)")

    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM ingest_receipts WHERE delivery_id = ?",
            (eff_delivery_id,),
        ).fetchone()
        if existing is not None:
            conn.execute("ROLLBACK")
            if existing["payload_sha256"] != payload_sha:
                raise ValidationError(
                    "delivery_id conflict: different cognitive assessment payload submitted under existing delivery_id"
                )
            resp = _receipt_response(existing, resolved_db=resolved_db, replayed=True)
            resp.update(
                {
                    "assessment_id": assessment_id,
                    "date": local_date,
                    "kind": kind,
                    "measured_at": measured_iso,
                    "primary_score": round(score, 2),
                    "primary_unit": primary_unit,
                    "metrics": metrics,
                    "linked_session_id": linked_sid,
                    "linked_trial_id": linked_tid,
                    "not_a_diagnosis": True,
                }
            )
            return resp
        conn.execute(
            """
            INSERT OR REPLACE INTO cognitive_assessments (
                assessment_id, date, kind, measured_at, linked_session_id, linked_trial_id,
                primary_score, primary_unit, metrics_json, source_id, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assessment_id,
                local_date,
                kind,
                measured_iso,
                linked_sid,
                linked_tid,
                round(score, 2),
                primary_unit,
                json.dumps(metrics, ensure_ascii=False, sort_keys=True),
                source_id,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, 'cognitive_assessment', 'imported', 1, 0, 0, ?, ?, ?)
            """,
            (
                eff_delivery_id,
                payload_sha,
                now_iso,
                json.dumps({"assessment_id": assessment_id, "kind": kind, "date": local_date}, sort_keys=True),
            ),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "replayed": False,
        "delivery_id": eff_delivery_id,
        "payload_sha256": payload_sha,
        "assessment_id": assessment_id,
        "date": local_date,
        "kind": kind,
        "measured_at": measured_iso,
        "primary_score": round(score, 2),
        "primary_unit": primary_unit,
        "metrics": metrics,
        "linked_session_id": linked_sid,
        "linked_trial_id": linked_tid,
        "not_a_diagnosis": True,
    }


def register_apns_device(
    live_db_path: Path | str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Register or refresh an owner iOS APNs token in `health_live.db` (`0600`)."""
    if not isinstance(payload, Mapping):
        raise ValidationError("APNs registration payload must be a JSON object")
    raw_token = str(payload.get("token_hex") or payload.get("device_token") or "").strip().replace(" ", "")
    if not _APNS_HEX_RE.fullmatch(raw_token):
        raise ValidationError("token_hex must be 32..200 hex characters")
    env = str(payload.get("environment") or "sandbox").strip().lower()
    if env not in ("sandbox", "production"):
        raise ValidationError("environment must be 'sandbox' or 'production'")
    enabled = 1 if bool(payload.get("enabled", True)) else 0

    tok_lower = raw_token.lower()
    tok_sha = hashlib.sha256(tok_lower.encode("ascii")).hexdigest()
    raw_did = str(payload.get("device_id") or "").strip()
    device_id = (
        _sanitize_neurolab_slug(raw_did, default="", max_len=64) if raw_did else f"ios-{tok_sha[:16]}"
    ) or f"ios-{tok_sha[:16]}"

    now_iso = utc_now_iso()
    conn, resolved_db = _open_rw_live_db(live_db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT OR REPLACE INTO apns_devices (
                device_id, token_hex, token_sha256, environment, platform, enabled, updated_at
            ) VALUES (?, ?, ?, ?, 'ios', ?, ?)
            """,
            (device_id, tok_lower, tok_sha, env, enabled, now_iso),
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()

    _chmod_0600_best_effort(resolved_db)
    return {
        "ok": True,
        "device_id": device_id,
        "token_sha256": tok_sha,
        "environment": env,
        "enabled": bool(enabled),
        "updated_at": now_iso,
    }
