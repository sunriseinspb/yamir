"""Zero-LLM Home Assistant `withings_local` BLE scale poller into `health_live.db`.

Design & safety invariants:
- Pure Python stdlib (zero third-party deps, 0 paid apps, 0 LLM tokens).
- Strictly read-only toward Home Assistant over loopback only (`127.0.0.1`, `localhost`, `::1`);
  reads `HA_TOKEN` strictly from environment — never logged, never echoed, never stored in git.
- Strict explicit entity allowlist anchored to one owner prefix (e.g. `sensor.body_smart_2e_user_1`);
  fail-closed rejects `guest`, wildcard queries, `/api/states` bulk dumps, and blocked domains/fragments.
- Epistemic hygiene:
  * Civil date and `available_at` come strictly from the scale's `last_weigh_in` timestamp — never from
    wall-clock `today()`, so Home Assistant `RestoreSensor` persistence NEVER fabricates phantom days.
  * `missing != 0`: `unavailable`, `unknown`, non-finite, or out-of-range states are skipped cleanly.
  * Source isolation: writes strictly under `source_id='withings_body_smart'`; standing scale pulse is
    stored as `standing_hr_bpm` (NEVER conflated with overnight `resting_heart_rate_bpm`).
  * Atomic idempotent writes with `ingest_receipts` keyed by `last_weigh_in` UTC timestamp.
"""

from __future__ import annotations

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
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .types import ValidationError, utc_now_iso
from .yamir_activity import log_yamir_activity
from .yamir_environment import validate_ha_base_url, validate_ha_token
from .yamir_ingest import _chmod_0600_best_effort, _open_rw_live_db
from .yamir_probe import validate_safe_health_db_path

SOURCE_ID = "withings_body_smart"
DEVICE_NAME = "Withings Body Smart (Local BLE)"
SOURCE_KIND = "withings_local_ha"
DEFAULT_ENTITY_PREFIX = "sensor.body_smart_2e_user_1"
MAX_ENTITY_PREFIXES = 6
SECONDARY_SENSOR_STALE_TOLERANCE_SEC = 15 * 60
DEFAULT_HA_URL = "http://127.0.0.1:8123"
MAX_HTTP_BYTES = 1024 * 1024  # 1 MiB cap per sensor state response
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})

_PREFIX_RE = re.compile(r"^sensor\.[a-z0-9_]{3,80}$")
_BLOCKED_PREFIX_FRAGMENTS: tuple[str, ...] = (
    "guest",
    "camera",
    "lock",
    "alarm",
    "token",
    "secret",
    "password",
    "person",
    "device_tracker",
    "gps",
    "location",
    "microphone",
)
_UNAVAILABLE_STATES: frozenset[str] = frozenset({"", "unavailable", "unknown", "none", "null", "nan"})

# Allowlisted suffix -> (canonical metric_name, canonical unit, min_valid, max_valid)
WITHINGS_LOCAL_METRIC_SPECS: tuple[tuple[str, str, str, float, float], ...] = (
    ("weight", "weight_kg", "kg", 25.0, 300.0),
    ("fat_ratio", "body_fat_pct", "%", 2.0, 75.0),
    ("fat_mass", "fat_mass_kg", "kg", 1.0, 200.0),
    ("fat_free_mass", "fat_free_mass_kg", "kg", 15.0, 200.0),
    ("muscle_mass", "muscle_mass_kg", "kg", 10.0, 150.0),
    ("bone_mass", "bone_mass_kg", "kg", 0.5, 15.0),
    ("water_mass", "water_mass_kg", "kg", 10.0, 150.0),
    ("visceral_fat", "visceral_fat_index", "index", 0.1, 50.0),
    ("basal_metabolic_rate", "bmr_kcal", "kcal", 600.0, 6000.0),
    ("metabolic_age", "metabolic_age_years", "years", 10.0, 120.0),
    ("heart_rate", "standing_hr_bpm", "bpm", 30.0, 220.0),
)

BODY_COMPOSITION_METRICS: tuple[str, ...] = (
    "body_fat_pct",
    "fat_mass_kg",
    "fat_free_mass_kg",
    "muscle_mass_kg",
    "bone_mass_kg",
    "water_mass_kg",
    "visceral_fat_index",
    "bmr_kcal",
    "metabolic_age_years",
    "standing_hr_bpm",
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_loopback_ha_url(raw_url: str) -> str:
    """Validate HA base URL and fail-closed unless host is strictly loopback."""
    validated = validate_ha_base_url(raw_url)
    host = (urlparse(validated).hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        raise ValidationError(
            f"yamir_withings_local restricts ha_url strictly to loopback hosts ({', '.join(sorted(LOOPBACK_HOSTS))})"
        )
    return validated


def validate_withings_entity_prefix(raw_prefix: str) -> str:
    """Validate owner sensor prefix fail-closed (never allows guest or sensitive domains)."""
    if not isinstance(raw_prefix, str):
        raise ValidationError("entity_prefix must be a string")
    prefix = raw_prefix.strip().lower().rstrip("_")
    if not _PREFIX_RE.fullmatch(prefix):
        raise ValidationError(f"Invalid Withings HA sensor prefix: {raw_prefix!r}")
    for blocked in _BLOCKED_PREFIX_FRAGMENTS:
        if blocked in prefix:
            raise ValidationError(f"Blocked fragment {blocked!r} in Withings HA sensor prefix")
    return prefix


def parse_withings_entity_prefixes(raw_prefixes: str | Sequence[str]) -> tuple[str, ...]:
    """Validate one or more explicit owner sensor prefixes fail-closed (never allows guest/wildcards)."""
    items: list[str]
    if isinstance(raw_prefixes, str):
        items = [part.strip() for part in raw_prefixes.split(",") if part.strip()]
    elif isinstance(raw_prefixes, Sequence) and not isinstance(raw_prefixes, (bytes, bytearray)):
        items = []
        for entry in raw_prefixes:
            if not isinstance(entry, str):
                raise ValidationError("Each Withings HA sensor prefix must be a string")
            for part in entry.split(","):
                if part.strip():
                    items.append(part.strip())
    else:
        raise ValidationError("entity_prefixes must be a string or sequence of strings")
    if not items:
        raise ValidationError("At least one Withings HA sensor prefix is required")
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        clean = validate_withings_entity_prefix(item)
        if clean not in seen:
            seen.add(clean)
            out.append(clean)
    if len(out) > MAX_ENTITY_PREFIXES:
        raise ValidationError(f"Too many Withings HA sensor prefixes (max {MAX_ENTITY_PREFIXES})")
    return tuple(out)


def _parse_utc_timestamp(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.lower() in _UNAVAILABLE_STATES:
        return None
    iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt.astimezone(timezone.utc)


def _parse_numeric_state(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    text = str(raw).strip()
    if text.lower() in _UNAVAILABLE_STATES:
        return None
    try:
        val = float(text.replace(",", "."))
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _fetch_ha_entity_state(
    *,
    ha_base_url: str,
    ha_token: str,
    entity_id: str,
    opener: Any | None = None,
    timeout: float = 4.0,
) -> tuple[dict[str, Any] | None, str | None]:
    """Read one allowlisted HA entity state. Returns (payload_or_none, error_kind_or_none)."""
    url = f"{ha_base_url}/api/states/{quote(entity_id, safe='.')}"
    req = Request(
        url,
        headers={
            "Authorization": f"Bearer {ha_token}",
            "Accept": "application/json",
            "User-Agent": "yamir-withings-local-sync/1.0",
        },
        method="GET",
    )
    http_opener = opener if opener is not None else build_opener(_NoRedirect())
    try:
        with http_opener.open(req, timeout=timeout) as resp:
            raw_bytes = resp.read(MAX_HTTP_BYTES + 1)
            if len(raw_bytes) > MAX_HTTP_BYTES:
                return None, "response_too_large"
            decoded = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(decoded, dict):
                return None, "invalid_json_shape"
            return decoded, None
    except HTTPError as exc:
        if exc.code == 404:
            return None, "not_found"
        if exc.code in (401, 403):
            return None, f"auth_http_{exc.code}"
        return None, f"http_{exc.code}"
    except URLError:
        return None, "connection_error"
    except (UnicodeDecodeError, json.JSONDecodeError, TimeoutError, OSError):
        return None, "transport_error"


def _extract_doc_reported_utc(doc: Mapping[str, Any]) -> datetime | None:
    """Resolve freshest valid UTC timestamp across last_reported -> last_updated -> last_changed."""
    for field in ("last_reported", "last_updated", "last_changed"):
        parsed = _parse_utc_timestamp(doc.get(field))
        if parsed is not None:
            return parsed
    return None


def _sync_one_withings_prefix(
    *,
    resolved_db: Path,
    validated_url: str,
    ha_token: str,
    prefix: str,
    measured_utc: datetime,
    weigh_in_reported_utc: datetime | None = None,
    tz_offset_minutes: int,
    dry_run: bool,
    opener: Any | None,
    timeout: float,
    source_id: str,
    device_name: str,
) -> dict[str, Any]:
    available_iso = measured_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    local_tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    civil_date = measured_utc.astimezone(local_tz).date().isoformat()
    delivery_id = f"withings-local|{source_id}|{available_iso}"

    # Fetch each allowlisted owner metric sensor individually (no /api/states dump).
    candidates: list[tuple[str, str, float, str]] = []
    metrics_present: list[str] = []
    stale_metrics_skipped: list[str] = []
    rejected = 0
    errors_count = 0

    stale_cutoff = (
        weigh_in_reported_utc - timedelta(seconds=SECONDARY_SENSOR_STALE_TOLERANCE_SEC)
        if weigh_in_reported_utc is not None
        else None
    )

    for suffix, metric_name, unit, lo, hi in WITHINGS_LOCAL_METRIC_SPECS:
        eid = f"{prefix}_{suffix}"
        doc, err = _fetch_ha_entity_state(
            ha_base_url=validated_url,
            ha_token=ha_token,
            entity_id=eid,
            opener=opener,
            timeout=timeout,
        )
        if err == "not_found":
            continue
        if err is not None or doc is None:
            errors_count += 1
            continue
        if metric_name != "weight_kg" and stale_cutoff is not None:
            sensor_reported_utc = _extract_doc_reported_utc(doc)
            if sensor_reported_utc is not None and sensor_reported_utc < stale_cutoff:
                stale_metrics_skipped.append(metric_name)
                continue
        val = _parse_numeric_state(doc.get("state"))
        if val is None:
            continue
        rounded = round(val, 3)
        if not (lo <= rounded <= hi):
            rejected += 1
            continue
        dedup_key = hashlib.sha256(f"daily|{source_id}|{metric_name}|{civil_date}".encode("utf-8")).hexdigest()
        candidates.append((dedup_key, metric_name, rounded, unit))
        metrics_present.append(metric_name)

    if not candidates:
        return {
            "ok": errors_count == 0,
            "status": "no_valid_metrics",
            "civil_date": civil_date,
            "measured_at_utc": available_iso,
            "active_prefix": prefix,
            "dry_run": bool(dry_run),
            "records_accepted": 0,
            "records_skipped_duplicate": 0,
            "records_rejected": rejected,
            "errors_count": errors_count,
            "metrics_present": [],
            "stale_metrics_skipped": sorted(stale_metrics_skipped),
            "not_a_diagnosis": True,
            "polled_at": utc_now_iso(),
        }

    if dry_run:
        return {
            "ok": errors_count == 0,
            "status": "dry_run_ready",
            "civil_date": civil_date,
            "measured_at_utc": available_iso,
            "active_prefix": prefix,
            "dry_run": True,
            "records_accepted": len(candidates),
            "records_skipped_duplicate": 0,
            "records_rejected": rejected,
            "errors_count": errors_count,
            "metrics_present": sorted(metrics_present),
            "stale_metrics_skipped": sorted(stale_metrics_skipped),
            "not_a_diagnosis": True,
            "polled_at": utc_now_iso(),
        }

    # Atomic idempotent write into health_live.db
    now_iso = utc_now_iso()
    payload_fingerprint = hashlib.sha256(
        json.dumps(
            {
                "source_id": source_id,
                "civil_date": civil_date,
                "available_at": available_iso,
                "metrics": sorted((m, u, v) for _, m, v, u in candidates),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    conn, db_path = _open_rw_live_db(resolved_db)
    accepted = 0
    skipped_dup = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing_receipt = conn.execute(
            "SELECT payload_sha256 FROM ingest_receipts WHERE delivery_id = ?",
            (delivery_id,),
        ).fetchone()
        if existing_receipt is not None and str(existing_receipt["payload_sha256"]) == payload_fingerprint:
            conn.execute("ROLLBACK")
            return {
                "ok": True,
                "status": "already_synced",
                "civil_date": civil_date,
                "measured_at_utc": available_iso,
                "active_prefix": prefix,
                "dry_run": False,
                "records_accepted": 0,
                "records_skipped_duplicate": len(candidates),
                "records_rejected": rejected,
                "errors_count": errors_count,
                "metrics_present": sorted(metrics_present),
                "stale_metrics_skipped": sorted(stale_metrics_skipped),
                "not_a_diagnosis": True,
                "polled_at": now_iso,
            }

        for dedup_key, metric_name, rounded, unit in candidates:
            existing = conn.execute(
                "SELECT value, available_at FROM health_daily_metrics WHERE dedup_key = ?",
                (dedup_key,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO health_daily_metrics (
                        dedup_key, date, metric_name, value, unit,
                        source_id, device_name, available_at, ingested_at, delivery_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        dedup_key,
                        civil_date,
                        metric_name,
                        rounded,
                        unit,
                        source_id,
                        device_name,
                        available_iso,
                        now_iso,
                        delivery_id,
                    ),
                )
                accepted += 1
            else:
                prev_avail = str(existing["available_at"] or "")
                prev_val = float(existing["value"])
                # Update only when this weigh-in is newer (or same timestamp with changed value)
                if available_iso > prev_avail or (available_iso == prev_avail and abs(prev_val - rounded) > 1e-6):
                    conn.execute(
                        """
                        UPDATE health_daily_metrics
                        SET value = ?, unit = ?, device_name = ?,
                            available_at = ?, ingested_at = ?, delivery_id = ?
                        WHERE dedup_key = ?
                        """,
                        (rounded, unit, device_name, available_iso, now_iso, delivery_id, dedup_key),
                    )
                    accepted += 1
                else:
                    skipped_dup += 1

        details_json = json.dumps(
            {
                "civil_date": civil_date,
                "source_id": source_id,
                "entity_prefix": prefix,
                "metrics_present": sorted(metrics_present),
                "stale_metrics_skipped": sorted(stale_metrics_skipped),
                "errors_count": errors_count,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                delivery_id, source_kind, status, records_accepted,
                records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, ?, 'accepted', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(delivery_id) DO UPDATE SET
                status = 'accepted',
                records_accepted = excluded.records_accepted,
                records_skipped_duplicate = excluded.records_skipped_duplicate,
                records_rejected = excluded.records_rejected,
                payload_sha256 = excluded.payload_sha256,
                received_at = excluded.received_at,
                details_json = excluded.details_json
            """,
            (
                delivery_id,
                SOURCE_KIND,
                accepted,
                skipped_dup,
                rejected,
                payload_fingerprint,
                now_iso,
                details_json,
            ),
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
        _chmod_0600_best_effort(db_path)

    if accepted > 0:
        try:
            log_yamir_activity(
                resolved_db,
                event_kind="withings_sync",
                status="ok",
                title_ru="Поступил новый замер весов Withings",
                detail_ru=f"Дата замера: {civil_date} · показателей: {len(metrics_present)}",
                count_new=1,
                deep_link="yamir://body",
                event_id=f"withings-{hashlib.sha256(delivery_id.encode('utf-8')).hexdigest()[:14]}",
            )
        except Exception:
            pass

    return {
        "ok": errors_count == 0,
        "status": "synced",
        "civil_date": civil_date,
        "measured_at_utc": available_iso,
        "active_prefix": prefix,
        "dry_run": False,
        "records_accepted": accepted,
        "records_skipped_duplicate": skipped_dup,
        "records_rejected": rejected,
        "errors_count": errors_count,
        "metrics_present": sorted(metrics_present),
        "stale_metrics_skipped": sorted(stale_metrics_skipped),
        "not_a_diagnosis": True,
        "polled_at": now_iso,
    }


def sync_withings_local_ha_to_live_db(
    *,
    live_db_path: Path | str,
    ha_url: str = DEFAULT_HA_URL,
    entity_prefix: str = DEFAULT_ENTITY_PREFIX,
    entity_prefixes: str | Sequence[str] | None = None,
    tz_offset_minutes: int = 180,
    dry_run: bool = False,
    env: Mapping[str, str] | None = None,
    opener: Any | None = None,
    timeout: float = 4.0,
    source_id: str = SOURCE_ID,
    device_name: str = DEVICE_NAME,
) -> dict[str, Any]:
    """Poll allowlisted `withings_local` HA sensors and persist latest weigh-in(s) to `health_live.db`.

    Supports one or multiple explicit owner prefixes (e.g. `user_1,user_2` after profile migration);
    always rejects `guest` and wildcard queries fail-closed.
    Returns strictly content-clean operational metadata (zero tokens, zero raw biometric kg values).
    """
    validated_url = validate_loopback_ha_url(ha_url)
    prefixes = parse_withings_entity_prefixes(entity_prefixes if entity_prefixes is not None else entity_prefix)

    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved_db = validate_safe_health_db_path(live_db_path)

    env_map = env if env is not None else os.environ
    ha_token = validate_ha_token(env_map.get("HA_TOKEN"))
    if not ha_token:
        return {
            "ok": bool(dry_run),
            "status": "not_configured",
            "reason": "missing_ha_token",
            "dry_run": bool(dry_run),
            "records_accepted": 0,
            "records_skipped_duplicate": 0,
            "records_rejected": 0,
            "metrics_present": [],
            "prefixes_checked": list(prefixes),
            "not_a_diagnosis": True,
            "polled_at": utc_now_iso(),
        }

    # 1. Read canonical weigh-in timestamp for each allowlisted owner prefix (oldest -> newest sync).
    ready_prefixes: list[tuple[datetime, str, datetime | None]] = []
    ha_errors: list[str] = []
    saw_not_found = False
    saw_unavailable = False

    for prefix in prefixes:
        ts_entity = f"{prefix}_last_weigh_in"
        ts_doc, ts_err = _fetch_ha_entity_state(
            ha_base_url=validated_url,
            ha_token=ha_token,
            entity_id=ts_entity,
            opener=opener,
            timeout=timeout,
        )
        if ts_err == "not_found":
            saw_not_found = True
            continue
        if ts_err is not None or ts_doc is None:
            ha_errors.append(ts_err or "empty_timestamp_response")
            continue
        measured_utc = _parse_utc_timestamp(ts_doc.get("state"))
        if measured_utc is None:
            saw_unavailable = True
            continue
        ts_reported_utc = _extract_doc_reported_utc(ts_doc)
        ready_prefixes.append((measured_utc, prefix, ts_reported_utc))

    if not ready_prefixes:
        if ha_errors:
            return {
                "ok": False,
                "status": "ha_error",
                "reason": ha_errors[0],
                "dry_run": bool(dry_run),
                "records_accepted": 0,
                "records_skipped_duplicate": 0,
                "records_rejected": 0,
                "metrics_present": [],
                "prefixes_checked": list(prefixes),
                "not_a_diagnosis": True,
                "polled_at": utc_now_iso(),
            }
        reason = "last_weigh_in_unavailable" if saw_unavailable else (
            "last_weigh_in_entity_not_found" if saw_not_found else "last_weigh_in_unavailable"
        )
        return {
            "ok": True,
            "status": "no_weigh_in_yet",
            "reason": reason,
            "dry_run": bool(dry_run),
            "records_accepted": 0,
            "records_skipped_duplicate": 0,
            "records_rejected": 0,
            "metrics_present": [],
            "prefixes_checked": list(prefixes),
            "not_a_diagnosis": True,
            "polled_at": utc_now_iso(),
        }

    ready_prefixes.sort(key=lambda item: (item[0], item[1]))
    results: list[dict[str, Any]] = []
    for measured_utc, prefix, ts_reported_utc in ready_prefixes:
        results.append(
            _sync_one_withings_prefix(
                resolved_db=resolved_db,
                validated_url=validated_url,
                ha_token=ha_token,
                prefix=prefix,
                measured_utc=measured_utc,
                weigh_in_reported_utc=ts_reported_utc,
                tz_offset_minutes=tz_offset_minutes,
                dry_run=dry_run,
                opener=opener,
                timeout=timeout,
                source_id=source_id,
                device_name=device_name,
            )
        )

    latest = results[-1]
    if len(results) == 1 and not ha_errors:
        return {
            **latest,
            "prefixes_checked": list(prefixes),
        }

    total_accepted = sum(int(r.get("records_accepted") or 0) for r in results)
    total_skipped = sum(int(r.get("records_skipped_duplicate") or 0) for r in results)
    total_rejected = sum(int(r.get("records_rejected") or 0) for r in results)
    total_errors = sum(int(r.get("errors_count") or 0) for r in results) + len(ha_errors)
    if dry_run:
        combined_status = "dry_run_ready" if total_accepted > 0 else str(latest.get("status") or "no_valid_metrics")
    elif total_accepted > 0:
        combined_status = "synced"
    elif any(r.get("status") == "already_synced" for r in results):
        combined_status = "already_synced"
    else:
        combined_status = str(latest.get("status") or "no_valid_metrics")

    all_stale_skipped = sorted(
        {
            str(m)
            for r in results
            for m in (r.get("stale_metrics_skipped") or [])
            if str(m)
        }
    )

    return {
        "ok": all(bool(r.get("ok")) for r in results) and not ha_errors,
        "status": combined_status,
        "civil_date": latest.get("civil_date"),
        "measured_at_utc": latest.get("measured_at_utc"),
        "active_prefix": latest.get("active_prefix"),
        "prefixes_checked": list(prefixes),
        "dry_run": bool(dry_run),
        "records_accepted": total_accepted,
        "records_skipped_duplicate": total_skipped,
        "records_rejected": total_rejected,
        "errors_count": total_errors,
        "metrics_present": list(latest.get("metrics_present") or []),
        "stale_metrics_skipped": all_stale_skipped,
        "not_a_diagnosis": True,
        "polled_at": utc_now_iso(),
    }


def _same_scale_session(
    anchor_delivery: str | None,
    anchor_dt: datetime | None,
    cand_delivery: str | None,
    cand_dt: datetime | None,
    *,
    max_skew_seconds: float = 120.0,
) -> bool:
    """Return True strictly when a metric belongs to the exact same weigh-in session."""
    a_del = str(anchor_delivery or "").strip()
    c_del = str(cand_delivery or "").strip()
    if a_del and c_del:
        if a_del == c_del:
            return True
        if anchor_dt is not None and cand_dt is not None:
            return abs((anchor_dt - cand_dt).total_seconds()) <= max_skew_seconds
        return False
    if anchor_dt is not None and cand_dt is not None:
        return abs((anchor_dt - cand_dt).total_seconds()) <= max_skew_seconds
    return False


def read_body_scale_snapshot_ro(
    live_db_path: Path | str | None,
    *,
    target_date: str | None = None,
    source_id: str = SOURCE_ID,
    target_weight_kg: float | None = 78.0,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Read a strictly session-coherent single-source body scale projection (`mode=ro`).

    Invariants (IA_BLUEPRINT section 3 + Slice Y2.1):
    - Anchors strictly to one `source_id` (default `withings_body_smart`); never mixes iPhone weight
      with Withings composition.
    - Joins composition metrics ONLY when they belong to the exact same weigh-in session (`delivery_id`
      or `available_at` within ±120 s); partial sessions emit explicit `None` for absent metrics.
    - `weight_delta_14d_kg` compares strictly `D` and `D - 14` on the same `source_id` (never arbitrary
      nearest day).
    - Weekly BIA medians (`body_fat_pct`, `muscle_mass_kg`, `water_mass_kg`) compare two non-overlapping
      7-day windows `[D-13..D-7]` vs `[D-6..D]`, requiring `>= 3` measured days in each window.
    - `standing_hr_bpm` is kept separate from overnight `resting_heart_rate_bpm`.
    """
    safe_target_wt = _parse_numeric_state(target_weight_kg)
    empty_out: dict[str, Any] = {
        "available": False,
        "session_coherent": True,
        "source_id": source_id,
        "source_label_ru": "Withings Body Smart" if "withings" in source_id else source_id,
        "date": None,
        "measured_at": None,
        "measured_local_hhmm": None,
        "delivery_id": None,
        "weight_kg": None,
        "weight_delta_14d_kg": None,
        "weight_compare_date": None,
        "target_weight_kg": round(safe_target_wt, 1) if safe_target_wt is not None else None,
        "distance_to_goal_kg": None,
        "body_fat_pct": None,
        "muscle_mass_kg": None,
        "water_mass_kg": None,
        "visceral_fat_index": None,
        "fat_mass_kg": None,
        "fat_free_mass_kg": None,
        "bone_mass_kg": None,
        "bmr_kcal": None,
        "metabolic_age_years": None,
        "standing_hr_bpm": None,
        "is_partial_session": False,
        "missing_core_fields": [],
        "weekly_medians": {},
        "not_a_diagnosis": True,
    }
    if live_db_path is None:
        return empty_out
    raw_db = Path(str(live_db_path)).expanduser()
    if raw_db.is_symlink():
        raise ValidationError("live_db_path must not be a symlink")
    resolved = validate_safe_health_db_path(raw_db)
    if resolved.is_symlink() or not resolved.is_file():
        return empty_out

    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='health_daily_metrics'"
        ).fetchone()
        if not has_tbl:
            return empty_out

        params: list[Any] = [source_id]
        date_clause = ""
        if target_date and str(target_date).strip():
            date_clause = " AND date <= ?"
            params.append(str(target_date).strip()[:10])

        # 1. Anchor to the latest weigh-in session strictly on this source_id.
        anchor = conn.execute(
            f"""
            SELECT date, value, available_at, delivery_id, device_name
            FROM health_daily_metrics
            WHERE source_id = ? AND metric_name = 'weight_kg' AND value > 0{date_clause}
            ORDER BY date DESC, available_at DESC
            LIMIT 1
            """,
            params,
        ).fetchone()
        if anchor is None:
            return empty_out

        anchor_date_str = str(anchor["date"])[:10]
        anchor_date = date.fromisoformat(anchor_date_str)
        anchor_avail = str(anchor["available_at"] or "")
        anchor_dt = _parse_utc_timestamp(anchor_avail)
        anchor_delivery = str(anchor["delivery_id"] or "") or None
        weight_val = round(float(anchor["value"]), 2)

        hhmm: str | None = None
        if anchor_dt is not None:
            loc = anchor_dt.astimezone(timezone(timedelta(minutes=int(tz_offset_minutes))))
            hhmm = f"{loc.hour:02d}:{loc.minute:02d}"

        # 2. Fetch same-day metrics strictly for the same source_id and filter strictly by session coherence.
        all_comp = BODY_COMPOSITION_METRICS
        ph = ",".join("?" for _ in all_comp)
        day_rows = conn.execute(
            f"""
            SELECT metric_name, value, available_at, delivery_id
            FROM health_daily_metrics
            WHERE source_id = ? AND date = ? AND metric_name IN ({ph}) AND value > 0
            ORDER BY available_at DESC
            """,
            [source_id, anchor_date_str, *all_comp],
        ).fetchall()

        comp_vals: dict[str, float | None] = {m: None for m in all_comp}
        for r in day_rows:
            mname = str(r["metric_name"])
            if comp_vals[mname] is not None:
                continue
            cand_avail = str(r["available_at"] or "")
            cand_dt = _parse_utc_timestamp(cand_avail)
            cand_delivery = str(r["delivery_id"] or "") or None
            if _same_scale_session(anchor_delivery, anchor_dt, cand_delivery, cand_dt):
                v = _parse_numeric_state(r["value"])
                if v is not None:
                    comp_vals[mname] = round(v, 2)

        # 3. Exact D vs (D - 14) single-source weight delta (no nearest-day fallback!)
        compare_date_str = (anchor_date - timedelta(days=14)).isoformat()
        prev_row = conn.execute(
            """
            SELECT value
            FROM health_daily_metrics
            WHERE source_id = ? AND metric_name = 'weight_kg' AND date = ? AND value > 0
            ORDER BY available_at DESC
            LIMIT 1
            """,
            (source_id, compare_date_str),
        ).fetchone()
        delta_14d: float | None = None
        if prev_row is not None:
            pv = _parse_numeric_state(prev_row["value"])
            if pv is not None:
                delta_14d = round(weight_val - pv, 2)

        # 4. Non-overlapping 7-day medians for core BIA metrics ([D-13..D-7] vs [D-6..D], >=3 days each)
        prev_week_start = (anchor_date - timedelta(days=13)).isoformat()
        prev_week_end = (anchor_date - timedelta(days=7)).isoformat()
        curr_week_start = (anchor_date - timedelta(days=6)).isoformat()
        curr_week_end = anchor_date_str

        bia_keys = ("body_fat_pct", "muscle_mass_kg", "water_mass_kg")
        bia_ph = ",".join("?" for _ in bia_keys)
        hist_rows = conn.execute(
            f"""
            SELECT date, metric_name, value, available_at
            FROM health_daily_metrics
            WHERE source_id = ? AND metric_name IN ({bia_ph})
              AND date >= ? AND date <= ? AND value > 0
            ORDER BY date ASC, available_at DESC
            """,
            [source_id, *bia_keys, prev_week_start, curr_week_end],
        ).fetchall()

        per_metric_day: dict[str, dict[str, float]] = {k: {} for k in bia_keys}
        for r in hist_rows:
            m = str(r["metric_name"])
            d = str(r["date"])[:10]
            if d not in per_metric_day[m]:
                v = _parse_numeric_state(r["value"])
                if v is not None:
                    per_metric_day[m][d] = v

        weekly_medians: dict[str, dict[str, Any]] = {}
        for m in bia_keys:
            older_vals = [v for d, v in per_metric_day[m].items() if prev_week_start <= d <= prev_week_end]
            recent_vals = [v for d, v in per_metric_day[m].items() if curr_week_start <= d <= curr_week_end]
            # Exclude anchor_date if missing in the current partial session
            if anchor_date_str in per_metric_day[m] and comp_vals.get(m) is None:
                recent_vals = [v for d, v in per_metric_day[m].items() if curr_week_start <= d < curr_week_end]
            eligible = len(older_vals) >= 3 and len(recent_vals) >= 3
            older_med = round(float(median(older_vals)), 2) if older_vals else None
            recent_med = round(float(median(recent_vals)), 2) if recent_vals else None
            weekly_medians[m] = {
                "eligible": eligible,
                "previous_week_days": len(older_vals),
                "recent_week_days": len(recent_vals),
                "previous_week_median": older_med if eligible else None,
                "recent_week_median": recent_med if eligible else None,
                "delta": round(recent_med - older_med, 2) if (eligible and older_med is not None and recent_med is not None) else None,
            }

        missing_core = [k for k in ("body_fat_pct", "muscle_mass_kg", "water_mass_kg") if comp_vals.get(k) is None]
        dist_goal = (
            round(weight_val - safe_target_wt, 2)
            if safe_target_wt is not None
            else None
        )

        # 5. Gap-preserving 14-day single-source weight sparkline (no interpolation!)
        series_start = (anchor_date - timedelta(days=13)).isoformat()
        wt_rows = conn.execute(
            """
            SELECT date, value, available_at
            FROM health_daily_metrics
            WHERE source_id = ? AND metric_name = 'weight_kg'
              AND date >= ? AND date <= ? AND value > 0
            ORDER BY date ASC, available_at DESC
            """,
            (source_id, series_start, anchor_date_str),
        ).fetchall()
        wt_by_day: dict[str, float] = {}
        for wr in wt_rows:
            wd = str(wr["date"])[:10]
            if wd not in wt_by_day:
                wv = _parse_numeric_state(wr["value"])
                if wv is not None:
                    wt_by_day[wd] = round(wv, 2)
        weight_series_14d = [
            {
                "date": (anchor_date - timedelta(days=13 - i)).isoformat(),
                "value": wt_by_day.get((anchor_date - timedelta(days=13 - i)).isoformat()),
            }
            for i in range(14)
        ]

        return {
            **empty_out,
            "available": True,
            "date": anchor_date_str,
            "measured_at": anchor_avail or None,
            "measured_local_hhmm": hhmm,
            "delivery_id": anchor_delivery,
            "weight_kg": weight_val,
            "weight_delta_14d_kg": delta_14d,
            "weight_compare_date": compare_date_str,
            "distance_to_goal_kg": dist_goal,
            "body_fat_pct": comp_vals["body_fat_pct"],
            "muscle_mass_kg": comp_vals["muscle_mass_kg"],
            "water_mass_kg": comp_vals["water_mass_kg"],
            "visceral_fat_index": comp_vals["visceral_fat_index"],
            "fat_mass_kg": comp_vals["fat_mass_kg"],
            "fat_free_mass_kg": comp_vals["fat_free_mass_kg"],
            "bone_mass_kg": comp_vals["bone_mass_kg"],
            "bmr_kcal": comp_vals["bmr_kcal"],
            "metabolic_age_years": comp_vals["metabolic_age_years"],
            "standing_hr_bpm": comp_vals["standing_hr_bpm"],
            "is_partial_session": len(missing_core) > 0,
            "missing_core_fields": missing_core,
            "weekly_medians": weekly_medians,
            "weight_series_14d": weight_series_14d,
        }
    except (sqlite3.Error, ValueError):
        return empty_out
    finally:
        conn.close()
