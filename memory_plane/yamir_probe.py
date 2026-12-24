"""Pure stdlib Yamir semantic core: honest freshness, sustained episodes, and 1-question-or-silence.

Read-only over existing health SQLite stores (``mode=ro`` / ``immutable=1``), strictly aggregate/summary:
- never reads raw lab PDFs, journal free text, secrets, or blocked private directories;
- never confuses ``missing`` with ``0``;
- never diagnoses or prescribes (labels observations ``C1``/``C2``);
- short-circuits on red flags to professional medical care;
- enforces 24h cooldown / 4h snooze with ``0600`` atomic JSON state.
"""

from __future__ import annotations

from bisect import bisect_left, insort
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import tempfile
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from .types import ValidationError, normalize_iso_utc, utc_now_iso, validate_non_empty_str
from .yamir_runtime_config import (
    check_blocked_path_parts,
    get_yamir_host_profile,
    is_forbidden_system_db_path,
    resolve_allowed_db_roots,
)

YAMIR_PROJECT_ID = "health-data"
DEFAULT_FRESH_HOURS = 36.0
DEFAULT_COOLDOWN_SECONDS = 24 * 3600
DEFAULT_SNOOZE_SECONDS = 4 * 3600

MIN_EPISODE_MINUTES = 5
MAX_GAP_MINUTES = 2
MIN_ABSOLUTE_BPM = 85.0
MIN_EXCESS_BPM = 12.0

ALLOWED_CONTEXT_TAGS: tuple[str, ...] = (
    # YAMIR 2.0 base 1-tap tags (owner-approved 2026-12-13)
    "work_task",
    "focus",
    "meeting",
    "call",
    "interruption",
    "break",
    "coffee",
    "meal",
    "walk",
    "fatigue",
    "tension",
    # Contour C actuators / neuromodulation (Healbe NEEM taVNS)
    "neem_balance",
    "neem_appetite",
    # Episode & signal context tags (Y2.6A)
    "commute_walk",
    "workout",
    "stress_call",
    "caffeine",
    "late_sleep",
    "unexplained",
    # Backward-compatible legacy tags
    "movement",
    "food_caffeine",
    "emotion",
    "sleep",
    "energy",
    "experiment",
    "unknown",
)

_CUSTOM_CONTEXT_TAG_RE = re.compile(r"^custom:[a-z0-9_-]{2,24}$")


def validate_context_tag(
    raw_tag: Any,
    *,
    allowed_custom_tags: frozenset[str] | set[str] | tuple[str, ...] = (),
) -> str:
    """Validate built-in or owner-registered `custom:<slug>` context tag."""
    tag = str(raw_tag or "unknown").strip().lower()
    if tag in ALLOWED_CONTEXT_TAGS:
        return tag
    custom_set = {str(x).strip().lower() for x in allowed_custom_tags}
    if _CUSTOM_CONTEXT_TAG_RE.fullmatch(tag) and tag in custom_set:
        return tag
    raise ValidationError(f"tag must be one of {ALLOWED_CONTEXT_TAGS} or a registered custom:<slug> tag")

ALLOWED_OBSERVATION_KINDS: tuple[str, ...] = (
    "subjective_perception",
    "open_question",
)

_ALLOWED_HEALTH_DB_ROOTS: tuple[str, ...] = get_yamir_host_profile().allowed_db_roots
_INITIAL_ALLOWED_HEALTH_DB_ROOTS: tuple[str, ...] = _ALLOWED_HEALTH_DB_ROOTS

_BLOCKED_SUBSTRING_SEGMENTS: tuple[str, ...] = (
    "secret", "token", "cookie", "auth", "keychain",
    "credential", "password", "passwd", "shadow",
)

_CIVIL_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

_METRIC_FAMILIES: dict[str, tuple[str, ...]] = {
    "sleep": ("sleep_duration_minutes", "sleep_minutes_asleep", "sleep_minutes", "sleep_hours"),
    "steps": ("steps", "steps_total", "step_count", "steps_daily"),
    "resting_hr": ("resting_heart_rate_bpm", "resting_hr_bpm", "resting_hr", "resting_heart_rate"),
    "hrv": ("hrv_avg_ms", "hrv_rmssd_ms", "hrv_ms"),
    "hr_minute": ("heart_rate_bpm_minute", "heart_rate_bpm_sample", "heart_rate_bpm_5min", "heart_rate"),
}

_DAILY_ALLOWED_METRICS: tuple[str, ...] = tuple(
    metric
    for fam in ("sleep", "steps", "resting_hr", "hrv")
    for metric in _METRIC_FAMILIES[fam]
)

_ALL_ALLOWED_METRICS: tuple[str, ...] = tuple(
    metric for group in _METRIC_FAMILIES.values() for metric in group
)

_METRIC_TO_FAMILY: dict[str, str] = {
    metric: family for family, metrics in _METRIC_FAMILIES.items() for metric in metrics
}

_RED_FLAG_TEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bбол[ьияе]\w*\s+в\s+груди\b", re.IGNORECASE),
    re.compile(r"\b(?:дави\w*|сдавлива\w*)\s+в\s+груди\b", re.IGNORECASE),
    re.compile(r"\bchest\s+pain\b", re.IGNORECASE),
    re.compile(r"\bобморок\w*\b|\bпотер[яь]\w*\s+сознан", re.IGNORECASE),
    re.compile(r"\bfainting\b|\bpassed\s+out\b", re.IGNORECASE),
    re.compile(r"\bудушь\w*\b|\bзадыха\w*\b", re.IGNORECASE),
    re.compile(r"\bсуицид\w*\b|\bне\s+хочу\s+жить\b", re.IGNORECASE),
)

RED_FLAG_GUIDANCE = (
    "Зафиксирован потенциально опасный симптом или критический показатель. "
    "Ямир не ставит диагноз и не анализирует такие состояния — пожалуйста, "
    "обратись за очной медицинской помощью или вызови скорую при ухудшении."
)


def _check_blocked_path_parts(parts: tuple[str, ...]) -> None:
    check_blocked_path_parts(parts, get_yamir_host_profile().extra_blocked_path_segment_fn)


def validate_safe_health_db_path(raw_path: Path | str) -> Path:
    """Validate an explicit absolute local path under safe roots without secrets or blocked folders."""
    if not isinstance(raw_path, (Path, str)):
        raise ValidationError("Path must be a non-empty Path or str")
    raw_str = str(raw_path)
    if not raw_str.strip() or "\x00" in raw_str:
        raise ValidationError("Path must be a non-empty string without null bytes")
    try:
        raw = Path(raw_str).expanduser()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValidationError(f"Invalid path: {exc}") from exc
    if not raw.is_absolute():
        raise ValidationError("Path must be an absolute path")
    if ".." in raw.parts:
        raise ValidationError("Path must not contain parent traversal '..' segments")

    _check_blocked_path_parts(raw.parts)

    try:
        if raw.is_symlink():
            # Verify symlink loops fail closed even under strict=False in Python 3.14+
            raw.stat()
        resolved = raw.resolve(strict=False)
    except FileNotFoundError:
        resolved = raw.resolve(strict=False)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValidationError(f"Cannot resolve path safely: {exc}") from exc

    resolved_str = str(resolved)
    if "\x00" in resolved_str:
        raise ValidationError("Resolved path contains null bytes")
    if is_forbidden_system_db_path(resolved, is_data_root=False):
        raise ValidationError("Path points into a forbidden system or bare home root")
    if _ALLOWED_HEALTH_DB_ROOTS is _INITIAL_ALLOWED_HEALTH_DB_ROOTS:
        effective_roots = resolve_allowed_db_roots()
    else:
        effective_roots = tuple(_ALLOWED_HEALTH_DB_ROOTS)
    if not any(
        resolved_str == prefix or resolved_str.startswith(f"{prefix}/")
        for prefix in effective_roots
    ):
        raise ValidationError("Path is outside allowed data roots")

    _check_blocked_path_parts(resolved.parts)
    return resolved


def detect_text_red_flags(text: str) -> list[str]:
    """Return matched safety red-flag pattern keys for immediate clinical referral."""
    if not isinstance(text, str) or not text.strip():
        return []
    hits: list[str] = []
    for idx, pattern in enumerate(_RED_FLAG_TEXT_PATTERNS):
        if pattern.search(text):
            hits.append(f"symptom_red_flag_{idx + 1}")
    return hits


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _is_plausible_daily_value(family: str, val: float) -> bool:
    if family == "steps":
        return 0.0 <= val <= 200_000.0
    if family == "sleep":
        return 0.0 <= val <= 1440.0
    if family == "resting_hr":
        return 20.0 <= val <= 240.0
    if family == "hrv":
        return 1.0 <= val <= 500.0
    return False


def _parse_iso_dt(value: Any, *, tz_offset_minutes: int = 180) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    target_tz = timezone(timedelta(minutes=tz_offset_minutes))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return parsed.replace(tzinfo=target_tz)
    return parsed.astimezone(target_tz)


def _parse_civil_date(value: Any, *, strict: bool = False) -> date | None:
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if strict:
        if not _CIVIL_DATE_RE.fullmatch(trimmed):
            return None
        candidate = trimmed
    else:
        candidate = trimmed[:10]
        if not _CIVIL_DATE_RE.fullmatch(candidate):
            return None
    try:
        return datetime.strptime(candidate, "%Y-%m-%d").date()
    except ValueError:
        return None


def _atomic_write_json_0600(path: Path, payload: Mapping[str, Any]) -> None:
    parent = path.parent
    missing_parents: list[Path] = []
    probe = parent
    while not probe.exists() and probe != probe.parent:
        missing_parents.append(probe)
        probe = probe.parent

    parent.mkdir(parents=True, exist_ok=True)
    for created_dir in reversed(missing_parents):
        try:
            os.chmod(created_dir, 0o700)
        except OSError:
            pass

    tmp_path: Path | None = None
    data = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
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


def _open_readonly_sqlite(db_path: Path, *, prefer_immutable: bool = False) -> tuple[sqlite3.Connection | None, str | None]:
    resolved = validate_safe_health_db_path(db_path)
    if not resolved.is_file():
        return None, "file_not_found"

    wal_path = Path(f"{resolved}-wal")
    has_active_wal = False
    try:
        has_active_wal = wal_path.is_file() and wal_path.stat().st_size > 0
    except OSError:
        has_active_wal = False

    use_immutable = prefer_immutable and not has_active_wal
    query_suffix = "?mode=ro&immutable=1" if use_immutable else "?mode=ro"
    uri = f"file:{quote(str(resolved))}{query_suffix}"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn, None
    except sqlite3.Error:
        return None, "sqlite_open_error"


def _table_or_view_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (name,),
    ).fetchone()
    return row is not None


def _load_metric_observations_from_db(
    db_path: Path,
    *,
    prefer_immutable: bool,
    window_start: date,
    window_end: date,
    tz_offset_minutes: int,
) -> tuple[dict[str, dict[str, list[float]]], dict[str, str], list[tuple[str, datetime, float]], bool, str | None]:
    """Read ONLY allowlisted physiological metric aggregates from a SQLite DB in mode=ro.

    Returns:
      - daily_values[family][YYYY-MM-DD] = list[float] (for window_start..window_end)
      - latest_date_by_family[family] = YYYY-MM-DD (<= window_end, for honest freshness!)
      - hr_minutes: list of (civil_date, local_dt, bpm) for window_start..window_end
      - read_ok: bool
      - error_code: str | None
    """
    daily_values: dict[str, dict[str, list[float]]] = {
        fam: defaultdict(list)
        for fam in (
            *_METRIC_FAMILIES.keys(),
            "muse_duration",
            "muse_coverage",
            "muse_optics",
            "comm_outgoing",
            "comm_quiet_share_pct",
            "comm_deep_work_gap_min",
            "comm_peak_chats",
            "comm_avg_frag_chats",
        )
    }
    latest_date_by_family: dict[str, str] = {}
    hr_minutes: list[tuple[str, datetime, float]] = []

    conn, open_err = _open_readonly_sqlite(db_path, prefer_immutable=prefer_immutable)
    if conn is None:
        return daily_values, latest_date_by_family, hr_minutes, False, open_err

    start_iso = window_start.isoformat()
    end_iso = window_end.isoformat()

    try:
        # 1. Compact health_live.db schema (preferred for Y4 live sync)
        if _table_or_view_exists(conn, "health_daily_metrics"):
            daily_placeholders = ",".join("?" for _ in _DAILY_ALLOWED_METRICS)
            for row in conn.execute(
                f"SELECT metric_name, MAX(date) AS max_date FROM health_daily_metrics "
                f"WHERE metric_name IN ({daily_placeholders}) AND date <= ? GROUP BY metric_name",
                (*_DAILY_ALLOWED_METRICS, end_iso),
            ).fetchall():
                fam = _METRIC_TO_FAMILY.get(str(row["metric_name"] or ""))
                max_d = str(row["max_date"] or "")[:10]
                if fam and _parse_civil_date(max_d):
                    prev = latest_date_by_family.get(fam)
                    if prev is None or max_d > prev:
                        latest_date_by_family[fam] = max_d

            for row in conn.execute(
                f"SELECT date, metric_name, value FROM health_daily_metrics "
                f"WHERE metric_name IN ({daily_placeholders}) AND date >= ? AND date <= ? "
                f"ORDER BY date",
                (*_DAILY_ALLOWED_METRICS, start_iso, end_iso),
            ).fetchall():
                fam = _METRIC_TO_FAMILY.get(str(row["metric_name"] or ""))
                val = _safe_float(row["value"])
                day_str = str(row["date"] or "")[:10]
                if fam and val is not None and _parse_civil_date(day_str):
                    if row["metric_name"] == "sleep_hours":
                        val = val * 60.0
                    if _is_plausible_daily_value(fam, val):
                        daily_values[fam][day_str].append(val)

        if _table_or_view_exists(conn, "health_hr_minutes"):
            row = conn.execute(
                "SELECT MAX(date) AS max_date FROM health_hr_minutes WHERE date <= ?",
                (end_iso,),
            ).fetchone()
            if row and row["max_date"]:
                max_d = str(row["max_date"])[:10]
                if _parse_civil_date(max_d):
                    prev = latest_date_by_family.get("hr_minute")
                    if prev is None or max_d > prev:
                        latest_date_by_family["hr_minute"] = max_d
            for row in conn.execute(
                "SELECT date, minute_iso, bpm FROM health_hr_minutes "
                "WHERE date >= ? AND date <= ? ORDER BY date, minute_iso",
                (start_iso, end_iso),
            ).fetchall():
                day_str = str(row["date"] or "")[:10]
                dt = _parse_iso_dt(row["minute_iso"], tz_offset_minutes=tz_offset_minutes)
                bpm = _safe_float(row["bpm"])
                if dt is not None and bpm is not None and 25.0 <= bpm <= 240.0 and _parse_civil_date(day_str):
                    hr_minutes.append((day_str, dt, bpm))

        if _table_or_view_exists(conn, "muse_sessions"):
            row = conn.execute(
                "SELECT MAX(date) AS max_date FROM muse_sessions WHERE date <= ?",
                (end_iso,),
            ).fetchone()
            if row and row["max_date"]:
                max_d = str(row["max_date"])[:10]
                if _parse_civil_date(max_d):
                    prev = latest_date_by_family.get("muse")
                    if prev is None or max_d > prev:
                        latest_date_by_family["muse"] = max_d
            muse_cols = {
                str(r["name"]) for r in conn.execute("PRAGMA table_info(muse_sessions)").fetchall()
            }
            optics_select = ", optics_samples" if "optics_samples" in muse_cols else ", 0 AS optics_samples"
            for row in conn.execute(
                f"SELECT date, duration_seconds, eeg_coverage_pct{optics_select} FROM muse_sessions "
                "WHERE date >= ? AND date <= ? ORDER BY date, started_at",
                (start_iso, end_iso),
            ).fetchall():
                day_str = str(row["date"] or "")[:10]
                dur = _safe_float(row["duration_seconds"])
                cov = _safe_float(row["eeg_coverage_pct"])
                opt = _safe_float(row["optics_samples"])
                if _parse_civil_date(day_str) and dur is not None and dur >= 0.0:
                    daily_values["muse_duration"][day_str].append(dur)
                    # Preserve the association with the latest session, even when it lacks coverage.
                    daily_values["muse_coverage"][day_str] = [cov] if cov is not None and 0 <= cov <= 100 else []
                    if opt is not None and opt >= 0.0:
                        daily_values["muse_optics"][day_str].append(opt)

        if _table_or_view_exists(conn, "comm_metabolism_daily"):
            row = conn.execute(
                "SELECT MAX(date) AS max_date FROM comm_metabolism_daily WHERE date <= ?",
                (end_iso,),
            ).fetchone()
            if row and row["max_date"]:
                max_d = str(row["max_date"])[:10]
                if _parse_civil_date(max_d):
                    prev = latest_date_by_family.get("comm_metabolism")
                    if prev is None or max_d > prev:
                        latest_date_by_family["comm_metabolism"] = max_d
            for row in conn.execute(
                """
                SELECT date, outgoing_total, quiet_hours_share_pct, deep_work_max_gap_min,
                       peak_hourly_unique_chats, avg_active_hour_unique_chats
                FROM comm_metabolism_daily
                WHERE date >= ? AND date <= ?
                ORDER BY date
                """,
                (start_iso, end_iso),
            ).fetchall():
                day_str = str(row["date"] or "")[:10]
                if not _parse_civil_date(day_str):
                    continue
                out_tot = _safe_float(row["outgoing_total"])
                q_pct = _safe_float(row["quiet_hours_share_pct"])
                dw_gap = _safe_float(row["deep_work_max_gap_min"])
                pk_chats = _safe_float(row["peak_hourly_unique_chats"])
                avg_frag = _safe_float(row["avg_active_hour_unique_chats"])
                if out_tot is not None and 0.0 <= out_tot <= 50_000.0:
                    daily_values["comm_outgoing"][day_str].append(out_tot)
                if out_tot is not None and 0 < out_tot <= 50_000 and q_pct is not None and 0 <= q_pct <= 100:
                    daily_values["comm_quiet_share_pct"][day_str].append(q_pct)
                if dw_gap is not None and 0.0 <= dw_gap <= 1440.0:
                    daily_values["comm_deep_work_gap_min"][day_str].append(dw_gap)
                if pk_chats is not None and 0.0 <= pk_chats <= 1000.0:
                    daily_values["comm_peak_chats"][day_str].append(pk_chats)
                if avg_frag is not None and 0.0 <= avg_frag <= 1000.0:
                    daily_values["comm_avg_frag_chats"][day_str].append(avg_frag)

        # 2. Legacy health_os.sqlite3 schema (`current_record_versions` or `records` view)
        has_crv = _table_or_view_exists(conn, "current_record_versions")
        has_records = _table_or_view_exists(conn, "records")
        if has_crv or has_records:
            placeholders = ",".join("?" for _ in _ALL_ALLOWED_METRICS)
            if has_crv:
                latest_sql = (
                    f"SELECT metric_name, MAX(date) AS max_date FROM current_record_versions "
                    f"WHERE record_type = 'Observation' AND metric_name IN ({placeholders}) "
                    f"AND date <= ? GROUP BY metric_name"
                )
                window_sql = (
                    f"SELECT date, metric_name, canonical_payload_json AS payload_json "
                    f"FROM current_record_versions "
                    f"WHERE record_type = 'Observation' AND metric_name IN ({placeholders}) "
                    f"AND date >= ? AND date <= ? ORDER BY date"
                )
            else:
                latest_sql = (
                    f"SELECT json_extract(payload_json, '$.metric_name') AS metric_name, "
                    f"MAX(date) AS max_date FROM records "
                    f"WHERE record_type = 'Observation' "
                    f"AND json_extract(payload_json, '$.metric_name') IN ({placeholders}) "
                    f"AND date <= ? GROUP BY metric_name"
                )
                window_sql = (
                    f"SELECT date, json_extract(payload_json, '$.metric_name') AS metric_name, "
                    f"payload_json FROM records "
                    f"WHERE record_type = 'Observation' "
                    f"AND json_extract(payload_json, '$.metric_name') IN ({placeholders}) "
                    f"AND date >= ? AND date <= ? ORDER BY date"
                )

            for row in conn.execute(latest_sql, (*_ALL_ALLOWED_METRICS, end_iso)).fetchall():
                metric = str(row["metric_name"] or "")
                fam = _METRIC_TO_FAMILY.get(metric)
                max_d = str(row["max_date"] or "")[:10]
                if fam and _parse_civil_date(max_d):
                    prev = latest_date_by_family.get(fam)
                    if prev is None or max_d > prev:
                        latest_date_by_family[fam] = max_d

            for row in conn.execute(window_sql, (*_ALL_ALLOWED_METRICS, start_iso, end_iso)).fetchall():
                metric = str(row["metric_name"] or "")
                fam = _METRIC_TO_FAMILY.get(metric)
                day_str = str(row["date"] or "")[:10]
                if not fam or not _parse_civil_date(day_str):
                    continue
                try:
                    payload = json.loads(row["payload_json"])
                except (TypeError, ValueError):
                    continue
                if not isinstance(payload, dict):
                    continue
                val = _safe_float(payload.get("value"))
                if val is None:
                    continue

                if fam == "hr_minute":
                    if 25.0 <= val <= 240.0:
                        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
                        ts_raw = payload.get("captured_at") or metadata.get("captured_at")
                        dt = _parse_iso_dt(ts_raw, tz_offset_minutes=tz_offset_minutes)
                        if dt is not None:
                            hr_minutes.append((day_str, dt, val))
                else:
                    if metric == "sleep_hours":
                        val = val * 60.0
                    if _is_plausible_daily_value(fam, val):
                        daily_values[fam][day_str].append(val)
    except sqlite3.Error:
        return daily_values, latest_date_by_family, hr_minutes, False, "sqlite_query_error"
    finally:
        conn.close()

    return daily_values, latest_date_by_family, hr_minutes, True, None


def detect_sustained_hr_episodes(
    hr_minutes: Sequence[tuple[str, datetime, float]],
    *,
    target_date: str,
) -> list[dict[str, Any]]:
    """Detect sustained (>=5 min) HR elevations over rolling baseline on target_date (stdlib)."""
    per_minute: dict[datetime, list[float]] = defaultdict(list)
    for day_str, dt, bpm in hr_minutes:
        if day_str != target_date:
            continue
        minute_dt = dt.replace(second=0, microsecond=0)
        per_minute[minute_dt].append(bpm)

    if len(per_minute) < 25:
        return []

    points: list[tuple[datetime, float]] = [
        (minute_dt, float(median(vals))) for minute_dt, vals in sorted(per_minute.items())
    ]

    elevated: list[tuple[datetime, float, float]] = []
    win: deque[tuple[datetime, float]] = deque()
    win_sorted: list[float] = []
    cutoff_delta = timedelta(minutes=60)
    for dt, bpm in points:
        cutoff = dt - cutoff_delta
        while win and win[0][0] < cutoff:
            _, old_bpm = win.popleft()
            del win_sorted[bisect_left(win_sorted, old_bpm)]
        if len(win) < 20:
            win.append((dt, bpm))
            insort(win_sorted, bpm)
            continue
        mid = len(win_sorted) // 2
        if len(win_sorted) % 2 == 1:
            baseline = float(win_sorted[mid])
        else:
            baseline = (win_sorted[mid - 1] + win_sorted[mid]) / 2.0
        if bpm >= MIN_ABSOLUTE_BPM and (bpm - baseline) >= MIN_EXCESS_BPM:
            elevated.append((dt, bpm, baseline))
        win.append((dt, bpm))
        insort(win_sorted, bpm)

    if not elevated:
        return []

    episodes: list[dict[str, Any]] = []
    cluster: list[tuple[datetime, float, float]] = [elevated[0]]
    for item in elevated[1:]:
        gap_min = (item[0] - cluster[-1][0]).total_seconds() / 60.0
        if gap_min <= MAX_GAP_MINUTES + 1:
            cluster.append(item)
        else:
            if len(cluster) >= MIN_EPISODE_MINUTES:
                episodes.append(_format_episode(target_date, cluster))
            cluster = [item]
    if len(cluster) >= MIN_EPISODE_MINUTES:
        episodes.append(_format_episode(target_date, cluster))
    return episodes


def step_minutes_ro(conn: sqlite3.Connection, target_date: str, tz_offset_minutes: int,
                    *, confirmed_only: bool = False) -> dict[int, float]:
    """Local interval starts. Multiple devices observing one minute are not additive."""
    minutes: dict[int, float] = {}
    if not _table_or_view_exists(conn, "health_step_intervals"):
        return minutes
    has_duration = any(r[1] == "interval_seconds" for r in conn.execute("PRAGMA table_info(health_step_intervals)"))
    if confirmed_only and not has_duration:
        return minutes
    duration_filter = ""
    if has_duration:
        duration_filter = (" AND interval_seconds = 60" if confirmed_only
                           else " AND (interval_seconds IS NULL OR interval_seconds = 60)")
    for row in conn.execute(
        "SELECT interval_iso, qty FROM health_step_intervals WHERE date = ? AND qty >= 0" + duration_filter,
        (target_date,),
    ):
        raw, value = row
        qty = _safe_float(value)
        if qty is None or qty < 0 or len(str(raw)) <= 10:
            continue
        dt = _parse_iso_dt(raw, tz_offset_minutes=tz_offset_minutes)
        if dt is None or dt.date().isoformat() != target_date or dt.second or dt.microsecond:
            continue
        minute = dt.hour * 60 + dt.minute
        minutes[minute] = max(minutes.get(minute, 0), qty)
    return minutes


def _load_step_intervals_for_date_ro(
    db_path: Path | str | None,
    *,
    target_date: str,
    tz_offset_minutes: int = 180,
) -> list[tuple[datetime, float]]:
    """Read intraday step intervals for target_date strictly in `mode=ro` to separate motion HR from rest HR."""
    if db_path is None:
        return []
    validated = validate_safe_health_db_path(db_path)
    if not validated.is_file():
        return []
    conn = sqlite3.connect(f"{validated.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    out: list[tuple[datetime, float]] = []
    try:
        conn.execute("PRAGMA query_only=ON")
        start = _parse_iso_dt(target_date, tz_offset_minutes=tz_offset_minutes)
        if start is not None:
            for minute, qty in step_minutes_ro(conn, target_date, tz_offset_minutes).items():
                out.append((start + timedelta(minutes=minute), qty))
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return out


def annotate_episodes_with_motion(
    episodes: list[dict[str, Any]],
    step_intervals: Sequence[tuple[datetime, float]],
) -> list[dict[str, Any]]:
    """Annotate HR episodes with concurrent step counts so walking/commuting is separated from resting HR spikes."""
    if not episodes:
        return []
    step_mins: list[tuple[int, float]] = [
        (dt.hour * 60 + dt.minute, float(qty)) for dt, qty in step_intervals if qty >= 0
    ]
    annotated: list[dict[str, Any]] = []
    for ep in episodes:
        item = dict(ep)
        try:
            sh, sm = map(int, str(item.get("start_local") or "00:00").split(":"))
            eh, em = map(int, str(item.get("end_local") or "00:00").split(":"))
            st_m = sh * 60 + sm
            en_m = eh * 60 + em
        except ValueError:
            st_m, en_m = -999, -999
        observed = {m: qty for m, qty in step_mins if st_m <= m <= en_m}
        ep_steps = sum(observed.values())
        nearby = sum(qty for m, qty in step_mins if (st_m - 2) <= m <= (en_m + 2))
        dur = max(1, int(item.get("duration_minutes") or 1))
        motion_likely = nearby >= 100.0 or (nearby >= 45.0 and nearby / dur >= 12.0)
        covered = len(observed) >= en_m - st_m + 1 and bool(observed)
        item["step_minutes_observed"] = len(observed)
        item["step_coverage"] = "complete" if covered else "partial" if observed else "missing"
        item["episode_steps"] = int(round(ep_steps)) if observed else None
        item["motion_likely"] = True if motion_likely else False if covered else None
        if motion_likely:
            item["motion_label_ru"] = f"Похоже на движение ({int(round(nearby))} шагов рядом с эпизодом)"
        annotated.append(item)
    return annotated


def detect_nocturnal_hr_fragmentation(
    hr_minutes: Sequence[tuple[str, datetime, float]],
    *,
    target_date: str,
) -> dict[str, Any]:
    """Detect nocturnal wake-like HR bursts (00:00..04:59 local) that flat sleep_duration may mask."""
    per_minute: dict[datetime, list[float]] = defaultdict(list)
    for day_str, dt, bpm in hr_minutes:
        if day_str != target_date:
            continue
        if 0 <= dt.hour < 5:
            minute_dt = dt.replace(second=0, microsecond=0)
            per_minute[minute_dt].append(float(bpm))
    if len(per_minute) < 120:
        return {
            "available": False,
            "fragmented": False,
            "night_minutes": len(per_minute),
            "elevated_minutes": 0,
            "peak_bpm": None,
            "night_median_bpm": None,
            "wake_window_ru": None,
            "summary_ru": None,
        }
    night_pts: list[tuple[datetime, float]] = [
        (minute_dt, float(median(vals))) for minute_dt, vals in sorted(per_minute.items())
    ]
    vals = [v for _, v in night_pts]
    n_med = float(median(vals))
    thresh = max(72.0, n_med + 14.0)
    elev = [(dt, v) for dt, v in night_pts if v >= thresh]
    peak_bpm = max(vals)

    # Cluster elevated nocturnal bursts within 20-minute gaps to find wake/phone windows
    best_cluster: list[tuple[datetime, float]] = []
    if elev:
        cur: list[tuple[datetime, float]] = [elev[0]]
        for pt in elev[1:]:
            if (pt[0] - cur[-1][0]).total_seconds() <= 20 * 60:
                cur.append(pt)
            else:
                if len(cur) > len(best_cluster):
                    best_cluster = cur
                cur = [pt]
        if len(cur) > len(best_cluster):
            best_cluster = cur

    span_min = (
        int(round((best_cluster[-1][0] - best_cluster[0][0]).total_seconds() / 60.0))
        if len(best_cluster) >= 2
        else 0
    )
    fragmented = bool(
        (len(best_cluster) >= 4 and span_min >= 15)
        or (len(elev) >= 10)
        or (peak_bpm >= 95.0 and len(elev) >= 5)
    )
    wake_win_ru = (
        f"{best_cluster[0][0].strftime('%H:%M')}–{best_cluster[-1][0].strftime('%H:%M')}"
        if (fragmented and len(best_cluster) >= 2)
        else None
    )
    summary_ru = None
    if fragmented:
        win_txt = f" (окно {wake_win_ru})" if wake_win_ru else ""
        summary_ru = (
            f"Ночные всплески пульса{win_txt}: {len(elev)} мин ≥ {int(round(thresh))} уд/мин "
            f"(пик {int(round(peak_bpm))}) — сон мог быть фрагментированным (C2)."
        )
    return {
        "available": True,
        "fragmented": fragmented,
        "night_minutes": len(night_pts),
        "elevated_minutes": len(elev),
        "threshold_bpm": round(thresh, 1),
        "peak_bpm": round(peak_bpm, 1),
        "night_median_bpm": round(n_med, 1),
        "wake_window_ru": wake_win_ru,
        "summary_ru": summary_ru,
    }


def _format_episode(target_date: str, cluster: list[tuple[datetime, float, float]]) -> dict[str, Any]:
    start_dt = cluster[0][0]
    end_dt = cluster[-1][0]
    peak_bpm = max(bpm for _, bpm, _ in cluster)
    median_bpm = float(median(bpm for _, bpm, _ in cluster))
    baseline_bpm = float(median(base for _, _, base in cluster))
    raw_key = f"{target_date}|{start_dt.isoformat()}|{end_dt.isoformat()}"
    episode_id = "ep-" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
    return {
        "episode_id": episode_id,
        "date": target_date,
        "start_local": start_dt.strftime("%H:%M"),
        "end_local": end_dt.strftime("%H:%M"),
        "duration_minutes": len(cluster),
        "median_bpm": round(median_bpm, 1),
        "peak_bpm": round(peak_bpm, 1),
        "baseline_bpm": round(baseline_bpm, 1),
        "evidence_level": "C2",
    }


def _fresh_day_threshold(fresh_hours: float) -> int:
    # For 36h default, floor(36/24) = 1 day so 2-day-old (48-72h) data is honestly marked stale.
    return max(1, int(fresh_hours // 24.0))


def _summarize_family(
    family: str,
    day_map: dict[str, list[float]],
    latest_date_str: str | None,
    *,
    reference_date: date,
    fresh_hours: float,
) -> dict[str, Any]:
    """Compute honest summary for one metric family without equating missing with 0."""
    per_day: dict[str, float] = {}
    for day_str, vals in sorted(day_map.items()):
        if not vals:
            continue
        if family == "steps":
            per_day[day_str] = max(vals)
        else:
            per_day[day_str] = float(median(vals))

    age_days: int | None = None
    status = "missing"
    if latest_date_str:
        latest_d = _parse_civil_date(latest_date_str)
        if latest_d is not None:
            age_days = max(0, (reference_date - latest_d).days)
            status = "fresh" if age_days <= _fresh_day_threshold(fresh_hours) else "stale"

    values = list(per_day.values())
    latest_in_window_date = max(per_day.keys()) if per_day else None
    latest_in_window_val = round(per_day[latest_in_window_date], 1) if latest_in_window_date else None

    return {
        "family": family,
        "status": status,
        "latest_date": latest_date_str,
        "age_days": age_days,
        "observed_days_in_window": len(values),
        "latest_in_window_date": latest_in_window_date,
        "latest_in_window_value": latest_in_window_val,
        "window_median": round(float(median(values)), 1) if values else None,
        "window_min": round(min(values), 1) if values else None,
        "window_max": round(max(values), 1) if values else None,
    }


class YamirProbeStateStore:
    """0600 atomic JSON state for Yamir 1-question-or-silence cooldowns and answers."""

    def __init__(self, state_path: Path | str) -> None:
        self.state_path = validate_safe_health_db_path(state_path)

    @staticmethod
    def _empty_state() -> dict[str, Any]:
        return {
            "last_prompt_at": None,
            "last_prompt_fingerprint": None,
            "snooze_until": None,
            "answered_episode_ids": [],
            "blocked_fingerprints": [],
        }

    def load(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return self._empty_state()
        try:
            decoded = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(decoded, dict):
                return self._empty_state()
            raw_answered = decoded.get("answered_episode_ids")
            raw_blocked = decoded.get("blocked_fingerprints")
            answered = (
                [str(x) for x in raw_answered if isinstance(x, str) and x.strip()]
                if isinstance(raw_answered, list)
                else []
            )
            blocked = (
                [str(x) for x in raw_blocked if isinstance(x, str) and x.strip()]
                if isinstance(raw_blocked, list)
                else []
            )
            last_prompt_at = decoded.get("last_prompt_at")
            last_fp = decoded.get("last_prompt_fingerprint")
            snooze_until = decoded.get("snooze_until")
            return {
                "last_prompt_at": last_prompt_at if isinstance(last_prompt_at, str) else None,
                "last_prompt_fingerprint": last_fp if isinstance(last_fp, str) else None,
                "snooze_until": snooze_until if isinstance(snooze_until, str) else None,
                "answered_episode_ids": answered,
                "blocked_fingerprints": blocked,
            }
        except (OSError, ValueError, TypeError):
            return self._empty_state()

    def save(self, state: Mapping[str, Any]) -> None:
        trimmed = dict(state)
        trimmed["answered_episode_ids"] = list(trimmed.get("answered_episode_ids") or [])[-200:]
        trimmed["blocked_fingerprints"] = list(trimmed.get("blocked_fingerprints") or [])[-200:]
        _atomic_write_json_0600(self.state_path, trimmed)

    def record_prompt_sent(self, fingerprint: str, *, now_iso: str | None = None) -> dict[str, Any]:
        state = self.load()
        state["last_prompt_at"] = normalize_iso_utc(now_iso, "now_iso") if now_iso else utc_now_iso()
        state["last_prompt_fingerprint"] = validate_non_empty_str(fingerprint, "fingerprint")
        self.save(state)
        return state

    def record_episode_answered(self, episode_id: str) -> dict[str, Any]:
        state = self.load()
        clean_id = validate_non_empty_str(episode_id, "episode_id")
        answered = list(state.get("answered_episode_ids") or [])
        if clean_id not in answered:
            answered.append(clean_id)
        state["answered_episode_ids"] = answered
        self.save(state)
        return state

    def record_snooze(self, *, now_utc: datetime | None = None, seconds: int = DEFAULT_SNOOZE_SECONDS) -> dict[str, Any]:
        if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0 or seconds > 7 * 86400:
            raise ValidationError("seconds must be an integer between 1 and 604800")
        now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        try:
            target = now + timedelta(seconds=seconds)
        except OverflowError as exc:
            raise ValidationError("snooze timestamp overflow") from exc
        state = self.load()
        state["snooze_until"] = target.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        self.save(state)
        return state


def evaluate_yamir_signal(
    *,
    target_date: str,
    mode: str = "on_demand",
    window_days: int = 14,
    health_db_path: Path | str | None = None,
    health_live_db_path: Path | str | None = None,
    state_store: YamirProbeStateStore | None = None,
    now_utc: datetime | None = None,
    tz_offset_minutes: int = 180,
    fresh_hours: float = DEFAULT_FRESH_HOURS,
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
    allow_evening_checkin_when_stale: bool = True,
    commit_prompt: bool = False,
) -> dict[str, Any]:
    """Evaluate honest freshness, aggregate window, sustained episodes, and 1-question-or-silence."""
    if mode not in ("morning", "evening", "on_demand"):
        raise ValidationError(f"mode must be 'morning', 'evening', or 'on_demand', got {mode!r}")
    ref_date = _parse_civil_date(target_date, strict=True)
    if ref_date is None or not (1900 <= ref_date.year <= 2200):
        raise ValidationError(f"target_date must be a valid YYYY-MM-DD in 1900..2200, got {target_date!r}")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or not (1 <= window_days <= 30):
        raise ValidationError("window_days must be an integer between 1 and 30")
    if (
        isinstance(tz_offset_minutes, bool)
        or not isinstance(tz_offset_minutes, int)
        or not (-14 * 60 <= tz_offset_minutes <= 14 * 60)
    ):
        raise ValidationError("tz_offset_minutes must be an integer between -840 and 840")
    if (
        isinstance(fresh_hours, bool)
        or not isinstance(fresh_hours, (int, float))
        or not math.isfinite(float(fresh_hours))
        or float(fresh_hours) <= 0.0
    ):
        raise ValidationError("fresh_hours must be a finite positive number")
    if (
        isinstance(cooldown_seconds, bool)
        or not isinstance(cooldown_seconds, int)
        or cooldown_seconds < 0
    ):
        raise ValidationError("cooldown_seconds must be a non-negative integer")

    try:
        window_start = ref_date - timedelta(days=window_days - 1)
    except OverflowError as exc:
        raise ValidationError("target_date/window_days out of supported range") from exc

    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)

    merged_daily: dict[str, dict[str, list[float]]] = {
        fam: defaultdict(list)
        for fam in (
            *_METRIC_FAMILIES.keys(),
            "muse_duration",
            "muse_coverage",
            "muse_optics",
            "comm_outgoing",
            "comm_quiet_share_pct",
            "comm_deep_work_gap_min",
            "comm_peak_chats",
            "comm_avg_frag_chats",
        )
    }
    latest_by_family: dict[str, str] = {}
    all_hr_minutes: list[tuple[str, datetime, float]] = []
    sources_checked: list[dict[str, Any]] = []
    unreadable_sources: list[str] = []

    for label, raw_path, prefer_immutable in (
        ("legacy_archive", health_db_path, True),
        ("live_store", health_live_db_path, False),
    ):
        if raw_path is None:
            continue
        validated = validate_safe_health_db_path(raw_path)
        exists = validated.is_file()
        if not exists:
            sources_checked.append({"source": label, "available": False, "readable": False, "error": "file_not_found"})
            continue
        d_vals, l_dates, hr_pts, read_ok, err_code = _load_metric_observations_from_db(
            validated,
            prefer_immutable=prefer_immutable,
            window_start=window_start,
            window_end=ref_date,
            tz_offset_minutes=tz_offset_minutes,
        )
        sources_checked.append(
            {"source": label, "available": True, "readable": read_ok, "error": err_code}
        )
        if not read_ok:
            unreadable_sources.append(label)
            continue
        for fam, day_map in d_vals.items():
            for day_str, vals in day_map.items():
                merged_daily[fam][day_str].extend(vals)
        for fam, max_d in l_dates.items():
            prev = latest_by_family.get(fam)
            if prev is None or max_d > prev:
                latest_by_family[fam] = max_d
        all_hr_minutes.extend(hr_pts)

    summaries: dict[str, dict[str, Any]] = {}
    for fam in ("sleep", "steps", "resting_hr", "hrv"):
        summaries[fam] = _summarize_family(
            fam,
            merged_daily[fam],
            latest_by_family.get(fam),
            reference_date=ref_date,
            fresh_hours=float(fresh_hours),
        )
    hr_latest = latest_by_family.get("hr_minute")
    hr_age_days = None
    hr_status = "missing"
    if hr_latest:
        d_hr = _parse_civil_date(hr_latest)
        if d_hr is not None:
            hr_age_days = max(0, (ref_date - d_hr).days)
            hr_status = "fresh" if hr_age_days <= _fresh_day_threshold(float(fresh_hours)) else "stale"
    summaries["hr_minute"] = {
        "family": "hr_minute",
        "status": hr_status,
        "latest_date": hr_latest,
        "age_days": hr_age_days,
        "observed_points_in_window": len(all_hr_minutes),
    }

    muse_latest = latest_by_family.get("muse")
    muse_age_days = None
    muse_status = "missing"
    if muse_latest:
        d_muse = _parse_civil_date(muse_latest)
        if d_muse is not None:
            muse_age_days = max(0, (ref_date - d_muse).days)
            muse_status = "fresh" if muse_age_days <= _fresh_day_threshold(float(fresh_hours)) else "stale"
    sessions_in_window = sum(len(vals) for vals in merged_daily["muse_duration"].values())
    muse_durs = merged_daily["muse_duration"].get(muse_latest, []) if muse_latest else []
    muse_covs = merged_daily["muse_coverage"].get(muse_latest, []) if muse_latest else []
    muse_opts = merged_daily["muse_optics"].get(muse_latest, []) if muse_latest else []
    summaries["muse"] = {
        "family": "muse",
        "status": muse_status,
        "latest_date": muse_latest,
        "age_days": muse_age_days,
        "sessions_in_window": sessions_in_window,
        "latest_session_duration_sec": round(muse_durs[-1], 1) if muse_durs else None,
        "latest_eeg_coverage_pct": round(muse_covs[-1], 1) if muse_covs else None,
        "latest_optics_samples": int(muse_opts[-1]) if muse_opts else 0,
        "has_optics": bool(muse_opts and muse_opts[-1] > 0),
    }

    comm_latest = latest_by_family.get("comm_metabolism")
    comm_age_days = None
    comm_status = "missing"
    if comm_latest:
        d_comm = _parse_civil_date(comm_latest)
        if d_comm is not None:
            comm_age_days = max(0, (ref_date - d_comm).days)
            comm_status = "fresh" if comm_age_days <= _fresh_day_threshold(float(fresh_hours)) else "stale"
    comm_days = sorted(merged_daily["comm_outgoing"].keys())
    latest_comm_day = comm_days[-1] if comm_days else None
    comm_quiet_vals = [vals[-1] for _, vals in sorted(merged_daily["comm_quiet_share_pct"].items()) if vals]
    comm_gap_vals = [vals[-1] for _, vals in sorted(merged_daily["comm_deep_work_gap_min"].items()) if vals]
    summaries["comm_metabolism"] = {
        "family": "comm_metabolism",
        "status": comm_status,
        "latest_date": comm_latest,
        "age_days": comm_age_days,
        "observed_days_in_window": len(comm_days),
        "latest_in_window_date": latest_comm_day,
        "latest_outgoing_total": int(round(merged_daily["comm_outgoing"][latest_comm_day][-1])) if latest_comm_day else None,
        "latest_quiet_hours_share_pct": (
            round(merged_daily["comm_quiet_share_pct"][latest_comm_day][-1], 1)
            if latest_comm_day and merged_daily["comm_quiet_share_pct"].get(latest_comm_day)
            else None
        ),
        "latest_deep_work_max_gap_min": (
            int(round(merged_daily["comm_deep_work_gap_min"][latest_comm_day][-1]))
            if latest_comm_day and merged_daily["comm_deep_work_gap_min"].get(latest_comm_day)
            else None
        ),
        "latest_peak_hourly_unique_chats": (
            int(round(merged_daily["comm_peak_chats"][latest_comm_day][-1]))
            if latest_comm_day and merged_daily["comm_peak_chats"].get(latest_comm_day)
            else None
        ),
        "window_median_quiet_hours_share_pct": round(float(median(comm_quiet_vals)), 1) if comm_quiet_vals else None,
        "window_median_deep_work_max_gap_min": int(round(float(median(comm_gap_vals)))) if comm_gap_vals else None,
        "gap_basis": "outgoing_messages_and_window_edges",
        "coverage_status": "unknown",
        "focus_observed": None,
        "metadata_only": True,
        "note": "Контекстный цифровой фактор (наблюдение ≠ причинность, без диагнозов).",
    }

    family_statuses = [summaries[k]["status"] for k in ("sleep", "steps", "resting_hr", "hrv", "hr_minute", "muse")]
    if any(s == "fresh" for s in family_statuses):
        overall_freshness = "fresh"
    elif any(s == "stale" for s in family_statuses):
        overall_freshness = "stale"
    elif unreadable_sources:
        overall_freshness = "unreadable"
    else:
        overall_freshness = "missing"

    physio_latest_dates = [d for fam, d in latest_by_family.items() if fam != "comm_metabolism"]
    latest_overall_date = max(physio_latest_dates) if physio_latest_dates else None

    red_flags: list[str] = []
    rhr_latest = summaries["resting_hr"]["latest_in_window_value"]
    if summaries["resting_hr"]["status"] == "fresh" and rhr_latest is not None:
        if rhr_latest >= 110.0:
            red_flags.append("resting_hr_high_threshold")
        elif rhr_latest <= 40.0:
            red_flags.append("resting_hr_low_threshold")

    episodes = detect_sustained_hr_episodes(all_hr_minutes, target_date=target_date)
    step_intervals = _load_step_intervals_for_date_ro(
        health_live_db_path,
        target_date=target_date,
        tz_offset_minutes=tz_offset_minutes,
    )
    episodes = annotate_episodes_with_motion(episodes, step_intervals)
    nocturnal_fragmentation = detect_nocturnal_hr_fragmentation(
        all_hr_minutes,
        target_date=target_date,
    )
    if health_live_db_path is not None:
        ro_sleep_conn, _ = _open_readonly_sqlite(Path(health_live_db_path))
        if ro_sleep_conn is not None:
            try:
                from .yamir_sleep_analysis import analyze_night_sleep_ro

                sa_probe = analyze_night_sleep_ro(
                    ro_sleep_conn,
                    target_date,
                    tz_offset_minutes=tz_offset_minutes,
                )
                if sa_probe.get("available"):
                    q_st = str(sa_probe.get("quality_status") or "")
                    nocturnal_fragmentation["sleep_quality_status"] = q_st
                    nocturnal_fragmentation["sleep_summary_ru"] = sa_probe.get("short_summary_ru")
                    if q_st in ("split_night", "fragmented") and not nocturnal_fragmentation.get("fragmented"):
                        fb_p = sa_probe.get("fitbit") or {}
                        mid_aw = fb_p.get("mid_night_awakenings") or []
                        trail_w = fb_p.get("trailing_awake_window")
                        wake_win = None
                        if mid_aw:
                            wake_win = f"{mid_aw[0]['start_local']}–{mid_aw[0]['end_local']}"
                        elif isinstance(trail_w, Mapping) and trail_w.get("start_local") and trail_w.get("end_local"):
                            wake_win = f"{trail_w['start_local']}–{trail_w['end_local']}"
                        nocturnal_fragmentation["available"] = True
                        nocturnal_fragmentation["fragmented"] = True
                        nocturnal_fragmentation["source"] = "sleep_architecture"
                        if wake_win and not nocturnal_fragmentation.get("wake_window_ru"):
                            nocturnal_fragmentation["wake_window_ru"] = wake_win
                        if not nocturnal_fragmentation.get("summary_ru") and sa_probe.get("short_summary_ru"):
                            nocturnal_fragmentation["summary_ru"] = sa_probe["short_summary_ru"]
            except Exception:
                pass
            finally:
                ro_sleep_conn.close()

    state = state_store.load() if state_store is not None else YamirProbeStateStore._empty_state()
    answered_ids = set(state.get("answered_episode_ids") or [])
    blocked_fps = set(state.get("blocked_fingerprints") or [])
    motion_episodes = [ep for ep in episodes if ep.get("motion_likely")]
    unanswered_episodes = [
        ep
        for ep in episodes
        if ep["episode_id"] not in answered_ids and not ep.get("motion_likely")
    ]

    cooldown_active = False
    snoozed = False
    if state.get("last_prompt_at"):
        last_dt = _parse_iso_dt(state["last_prompt_at"], tz_offset_minutes=0)
        if last_dt is not None and (now - last_dt).total_seconds() < cooldown_seconds:
            cooldown_active = True
    if state.get("snooze_until"):
        snooze_dt = _parse_iso_dt(state["snooze_until"], tz_offset_minutes=0)
        if snooze_dt is not None and now < snooze_dt:
            snoozed = True

    decision = "silence"
    silence_reason: str | None = None
    question_payload: dict[str, Any] | None = None

    if red_flags:
        decision = "red_flag"
        question_payload = {
            "fingerprint": f"red_flag:{target_date}:{','.join(sorted(red_flags))}",
            "kind": "safety_red_flag",
            "evidence_level": "C1",
            "text": RED_FLAG_GUIDANCE,
            "episode_id": None,
        }
    elif mode in ("morning", "evening") and (cooldown_active or snoozed):
        decision = "silence"
        silence_reason = "snoozed" if snoozed else "cooldown_active"
    else:
        candidate: dict[str, Any] | None = None
        if unanswered_episodes and summaries["hr_minute"]["status"] == "fresh":
            top_ep = unanswered_episodes[0]
            fp = f"episode:{top_ep['episode_id']}"
            if fp not in blocked_fps:
                candidate = {
                    "fingerprint": fp,
                    "kind": "sustained_hr_episode",
                    "evidence_level": "C2",
                    "episode_id": top_ep["episode_id"],
                    "text": (
                        f"С {top_ep['start_local']} до {top_ep['end_local']} ({top_ep['duration_minutes']} мин) "
                        f"пульс держался выше обычного фона (медиана {top_ep['median_bpm']} против {top_ep['baseline_bpm']} уд/мин). "
                        f"Что происходило в это время? Можно коротко текстом или голосом — или «не знаю»."
                    ),
                    "suggested_intervention": {
                        "device_id": "healbe_neem",
                        "mode_ru": "Нейробаланс",
                        "tag_key": "neem_balance",
                        "hint_ru": (
                            "Если это рабочее напряжение и сейчас уместно — можно сделать сеанс "
                            "Healbe NEEM «Нейробаланс» и отметить тегом «NEEM · баланс», чтобы позже "
                            "сравнить отклик по ЧСС/HRV (не является медицинским назначением)."
                        ),
                    },
                }
        elif overall_freshness == "fresh":
            sleep_s = summaries["sleep"]
            if (
                sleep_s["status"] == "fresh"
                and sleep_s["latest_in_window_value"] is not None
                and sleep_s["window_median"] is not None
                and sleep_s["observed_days_in_window"] >= 5
                and abs(sleep_s["latest_in_window_value"] - sleep_s["window_median"]) >= 60.0
            ):
                fp = f"sleep_shift:{target_date}"
                if fp not in blocked_fps:
                    hrs_latest = sleep_s["latest_in_window_value"] / 60.0
                    hrs_med = sleep_s["window_median"] / 60.0
                    candidate = {
                        "fingerprint": fp,
                        "kind": "sleep_shift_checkin",
                        "evidence_level": "C2",
                        "episode_id": None,
                        "text": (
                            f"По трекеру последняя запись сна ({hrs_latest:.1f} ч) заметно отличается от "
                            f"медианы окна ({hrs_med:.1f} ч, C2). Как субъективно ощущается ресурс сегодня? "
                            f"Ощущения могут расходиться с трекером — это нормально."
                        ),
                    }
        elif mode == "evening" and allow_evening_checkin_when_stale:
            fp = f"evening_subjective:{target_date}"
            if fp not in blocked_fps:
                stale_note = (
                    f"данные трекера последний раз обновлялись {latest_overall_date}"
                    if latest_overall_date
                    else "источник трекера пока не подключён"
                )
                candidate = {
                    "fingerprint": fp,
                    "kind": "evening_subjective_checkin",
                    "evidence_level": "C1",
                    "episode_id": None,
                    "text": (
                        f"Короткий вечерний вопрос Ямира ({stale_note}): "
                        f"как субъективно ощущался ресурс сегодня и что на него больше всего повлияло? "
                        f"Можно ответить одной фразой/голосом или просто пропустить."
                    ),
                }

        if candidate is not None:
            decision = "question"
            question_payload = candidate
            if commit_prompt and state_store is not None and mode in ("morning", "evening"):
                state_store.record_prompt_sent(candidate["fingerprint"], now_iso=now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
        else:
            decision = "silence"
            if overall_freshness in ("stale", "missing", "unreadable"):
                silence_reason = f"source_{overall_freshness}"
            else:
                silence_reason = "no_material_signal"

    caveats: list[str] = [
        "Данные и вопросы Ямира не являются медицинским диагнозом или назначением.",
        "Отсутствие измерений не равно нулю; субъективное самочувствие учитывается наравне с трекером.",
    ]
    if unreadable_sources:
        caveats.append(
            f"Не удалось безопасно прочитать локальный источник SQLite ({', '.join(unreadable_sources)}); "
            f"это ошибка чтения/доступа, а не отсутствие данных."
        )
    if overall_freshness == "stale" and latest_overall_date:
        caveats.append(
            f"Данные трекера устарели (последняя запись: {latest_overall_date}); "
            f"сводка за окно {window_start.isoformat()}..{ref_date.isoformat()} может быть пустой или неполной."
        )
    elif overall_freshness == "missing":
        caveats.append("Локальные данные трекера не найдены; доступен режим личных отметок (subjective_perception).")

    return {
        "project_id": YAMIR_PROJECT_ID,
        "target_date": target_date,
        "window_days": window_days,
        "window_start": window_start.isoformat(),
        "mode": mode,
        "generated_at": utc_now_iso(),
        "freshness_status": overall_freshness,
        "latest_data_date": latest_overall_date,
        "sources_checked": sources_checked,
        "summaries": summaries,
        "sustained_episodes": unanswered_episodes,
        "motion_hr_episodes": motion_episodes,
        "nocturnal_fragmentation": nocturnal_fragmentation,
        "red_flags": red_flags,
        "decision": decision,
        "dispatched": decision in ("question", "red_flag"),
        "silence_reason": silence_reason,
        "question": question_payload,
        "not_a_diagnosis": True,
        "evidence_level": question_payload["evidence_level"] if question_payload else "C1",
        "caveats": caveats,
    }
