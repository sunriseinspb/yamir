#!/usr/bin/env python3
"""Pure-stdlib streaming importer for built-in FREE Apple Health `export.zip` / `export.xml`.

Zero paid apps required: exports from iPhone Health app (`Профиль → Экспортировать все медданные`)
stream directly into `health_live.db` (or a staging patch DB) with constant memory, strict source
separation, `missing != 0`, and deterministic `dedup_key`s matching `yamir_ingest.py`.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, BinaryIO

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from memory_plane.types import ValidationError, utc_now_iso
from memory_plane.yamir_ingest import (
    _chmod_0600_best_effort,
    _normalize_source_id,
    _open_rw_live_db,
    _parse_flexible_datetime,
    _plausible_blood_pressure,
    _plausible_metric_value,
    _safe_float,
)
from memory_plane.yamir_probe import validate_safe_health_db_path

MAX_EXPORT_XML_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB streaming cap
_ASLEEP_VALUES: frozenset[str] = frozenset(
    {
        "HKCategoryValueSleepAnalysisAsleep",
        "HKCategoryValueSleepAnalysisAsleepUnspecified",
        "HKCategoryValueSleepAnalysisAsleepCore",
        "HKCategoryValueSleepAnalysisAsleepDeep",
        "HKCategoryValueSleepAnalysisAsleepREM",
    }
)
_EXTERNAL_ENTITY_RE = re.compile(rb"<!ENTITY[^>]+(?:SYSTEM|PUBLIC)", re.IGNORECASE)


def _classify_export_source(raw_source_name: str) -> tuple[str, str]:
    clean = raw_source_name.strip()[:80] or "iPhone"
    low = clean.lower()
    if "polar flow" in low:
        return "polar_flow", clean
    if "polar beat" in low:
        return "polar_beat", clean
    if "omron" in low:
        return "omron_connect", clean
    if "iphone" in low or low in ("health", "здоровье", "apple health"):
        return "apple_health_iphone", clean
    return _normalize_source_id(clean, default="apple_health_iphone"), clean


def _check_safe_xml_header(stream: BinaryIO) -> BinaryIO:
    head = stream.read(65536)
    if _EXTERNAL_ENTITY_RE.search(head):
        raise ValidationError("Refusing XML containing external ENTITY declaration")

    class _PrefixedStream(io.RawIOBase):
        def __init__(self, prefix: bytes, inner: BinaryIO) -> None:
            self._buf = io.BytesIO(prefix)
            self._inner = inner

        def readable(self) -> bool:
            return True

        def read(self, size: int = -1) -> bytes:
            if size is None or size < 0:
                return self._buf.read() + self._inner.read()
            first = self._buf.read(size)
            if len(first) == size:
                return first
            return first + self._inner.read(size - len(first))

    return _PrefixedStream(head, stream)  # type: ignore[return-value]


def import_apple_health_export(
    *,
    export_path: Path | str,
    target_db: Path | str,
    since_date: str | None = None,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Stream-import built-in Apple Health `export.zip` or `export.xml` into `target_db`."""
    from memory_plane.yamir_runtime_config import check_blocked_path_parts, is_forbidden_system_db_path
    src_resolved = Path(export_path).resolve(strict=True)
    check_blocked_path_parts(src_resolved.parts)
    if is_forbidden_system_db_path(src_resolved): raise ValidationError('Invalid input location')
    if not src_resolved.is_file():
        raise ValidationError(f"Apple Health export file not found: {src_resolved}")

    since_iso: str | None = None
    if since_date:
        clean_since = since_date.strip()[:10]
        datetime.strptime(clean_since, "%Y-%m-%d")
        since_iso = clean_since

    step_intervals: dict[tuple[str, str], tuple[str, str, float, str]] = {}
    daily_sums: dict[tuple[str, str, str, str], list[float]] = defaultdict(list)
    daily_sum_avail: dict[tuple[str, str, str], str] = {}
    daily_points: list[tuple[str, str, str, str, float, str, str, str]] = []
    sleep_by_src_day: dict[tuple[str, str, str], tuple[float, str]] = {}
    hr_buckets: dict[tuple[str, str, str, str], list[float]] = defaultdict(list)
    hr_avail: dict[tuple[str, str, str], str] = {}
    bp_pending: dict[tuple[str, str], dict[str, Any]] = {}

    records_scanned = 0
    records_matched_window = 0
    rejected = 0

    def _consume_xml(raw_stream: BinaryIO) -> None:
        nonlocal records_scanned, records_matched_window, rejected
        safe_stream = _check_safe_xml_header(raw_stream)
        for _event, elem in ET.iterparse(safe_stream, events=("end",)):
            if elem.tag != "Record":
                elem.clear()
                continue
            records_scanned += 1
            rec_type = elem.attrib.get("type") or ""
            start_raw = elem.attrib.get("startDate") or ""
            end_raw = elem.attrib.get("endDate") or start_raw
            if since_iso and end_raw[:10] < since_iso:
                elem.clear()
                continue

            if rec_type == "HKCategoryTypeIdentifierSleepAnalysis":
                val_str = elem.attrib.get("value") or ""
                if val_str not in _ASLEEP_VALUES:
                    elem.clear()
                    continue
                dt_start = _parse_flexible_datetime(start_raw, tz_offset_minutes=tz_offset_minutes)
                dt_end = _parse_flexible_datetime(end_raw, tz_offset_minutes=tz_offset_minutes)
                if dt_start is None or dt_end is None or dt_end <= dt_start:
                    rejected += 1
                    elem.clear()
                    continue
                mins = (dt_end - dt_start).total_seconds() / 60.0
                if not (0.5 <= mins <= 1440.0):
                    rejected += 1
                    elem.clear()
                    continue
                records_matched_window += 1
                src_id, dev_name = _classify_export_source(elem.attrib.get("sourceName") or "iPhone")
                wake_date = dt_end.date().isoformat()
                avail = dt_end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                prev_m, prev_av = sleep_by_src_day.get((src_id, dev_name, wake_date), (0.0, avail))
                sleep_by_src_day[(src_id, dev_name, wake_date)] = (prev_m + mins, max(prev_av, avail))
                elem.clear()
                continue

            val = _safe_float(elem.attrib.get("value"))
            unit = (elem.attrib.get("unit") or "").strip()
            dt = _parse_flexible_datetime(end_raw, tz_offset_minutes=tz_offset_minutes)
            if val is None or dt is None:
                elem.clear()
                continue

            civil_date = dt.date().isoformat()
            if since_iso and civil_date < since_iso:
                elem.clear()
                continue

            src_id, dev_name = _classify_export_source(elem.attrib.get("sourceName") or "iPhone")
            utc_dt = dt.astimezone(timezone.utc)
            avail = utc_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            sample_min_utc = utc_dt.replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%MZ")

            if rec_type == "HKQuantityTypeIdentifierStepCount":
                records_matched_window += 1
                if not (0.001 <= val <= 200_000.0):
                    rejected += 1
                else:
                    k = (src_id, sample_min_utc)
                    prev = step_intervals.get(k)
                    if prev is None or val > prev[2]:
                        step_intervals[k] = (dev_name, civil_date, val, avail)
            elif rec_type == "HKQuantityTypeIdentifierDistanceWalkingRunning":
                records_matched_window += 1
                km = val / 1000.0 if unit.lower() in ("m", "meter", "meters") else (val * 1.609344 if unit.lower() in ("mi", "mile", "miles") else val)
                if km > 0.0:
                    daily_sums[(src_id, dev_name, civil_date, "distance_km")].append(km)
                    daily_sum_avail[(src_id, civil_date, "distance_km")] = max(daily_sum_avail.get((src_id, civil_date, "distance_km"), ""), avail)
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierActiveEnergyBurned":
                records_matched_window += 1
                kcal = val / 4.184 if unit.lower() in ("kj", "kilojoule", "kilojoules") else val
                if kcal > 0.0:
                    daily_sums[(src_id, dev_name, civil_date, "active_energy_kcal")].append(kcal)
                    daily_sum_avail[(src_id, civil_date, "active_energy_kcal")] = max(daily_sum_avail.get((src_id, civil_date, "active_energy_kcal"), ""), avail)
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierFlightsClimbed":
                records_matched_window += 1
                if val > 0.0:
                    daily_sums[(src_id, dev_name, civil_date, "flights_climbed")].append(val)
                    daily_sum_avail[(src_id, civil_date, "flights_climbed")] = max(daily_sum_avail.get((src_id, civil_date, "flights_climbed"), ""), avail)
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierHeartRate":
                records_matched_window += 1
                if 25.0 <= val <= 240.0:
                    min_iso = dt.replace(second=0, microsecond=0).isoformat()
                    hr_buckets[(src_id, dev_name, civil_date, min_iso)].append(val)
                    hr_avail[(src_id, civil_date, min_iso)] = max(hr_avail.get((src_id, civil_date, min_iso), ""), avail)
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierRestingHeartRate":
                records_matched_window += 1
                if _plausible_metric_value("resting_heart_rate_bpm", val):
                    daily_points.append((src_id, dev_name, civil_date, "resting_heart_rate_bpm", round(val, 2), "bpm", avail, sample_min_utc))
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierHeartRateVariabilitySDNN":
                records_matched_window += 1
                if _plausible_metric_value("hrv_avg_ms", val):
                    daily_points.append((src_id, dev_name, civil_date, "hrv_avg_ms", round(val, 2), "ms", avail, sample_min_utc))
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierBodyMass":
                records_matched_window += 1
                kg = val * 0.45359237 if unit.lower() in ("lb", "lbs") else val
                if _plausible_metric_value("weight_kg", kg):
                    daily_points.append((src_id, dev_name, civil_date, "weight_kg", round(kg, 3), "kg", avail, sample_min_utc))
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierRespiratoryRate":
                records_matched_window += 1
                if _plausible_metric_value("respiratory_rate", val):
                    daily_points.append((src_id, dev_name, civil_date, "respiratory_rate", round(val, 2), "count/min", avail, sample_min_utc))
                else:
                    rejected += 1
            elif rec_type == "HKQuantityTypeIdentifierOxygenSaturation":
                records_matched_window += 1
                pct = val * 100.0 if 0.5 <= val <= 1.0 else val
                if _plausible_metric_value("blood_oxygen_pct", pct):
                    daily_points.append((src_id, dev_name, civil_date, "blood_oxygen_pct", round(pct, 2), "%", avail, sample_min_utc))
                else:
                    rejected += 1
            elif rec_type in (
                "HKQuantityTypeIdentifierBloodPressureSystolic",
                "HKQuantityTypeIdentifierBloodPressureDiastolic",
            ):
                records_matched_window += 1
                mmhg = round(val * 7.5006156 if unit.lower() == "kpa" else val, 1)
                slot = bp_pending.setdefault(
                    (src_id, sample_min_utc),
                    {"date": civil_date, "measured_at": dt.isoformat(), "device_name": dev_name, "available_at": avail},
                )
                if rec_type.endswith("Systolic"):
                    slot["systolic"] = mmhg
                else:
                    slot["diastolic"] = mmhg

            elem.clear()

    if src_resolved.suffix.lower() == ".zip":
        with zipfile.ZipFile(src_resolved, "r") as zf:
            xml_member = None
            for info in zf.infolist():
                norm_name = info.filename.replace("\\", "/")
                if norm_name.startswith("/") or ".." in norm_name.split("/"):
                    continue
                if norm_name.endswith("export.xml"):
                    xml_member = info
                    break
            if xml_member is None:
                raise ValidationError("No export.xml found inside Apple Health zip archive")
            if xml_member.file_size > MAX_EXPORT_XML_BYTES:
                raise ValidationError("export.xml exceeds 2 GiB streaming safety cap")
            with zf.open(xml_member, "r") as zstream:
                _consume_xml(zstream)
    else:
        if src_resolved.stat().st_size > MAX_EXPORT_XML_BYTES:
            raise ValidationError("export.xml exceeds 2 GiB streaming safety cap")
        with src_resolved.open("rb") as fstream:
            _consume_xml(fstream)

    now_iso = utc_now_iso()
    delivery_id = f"apple_export:{since_iso or 'all'}:{now_iso[:19]}"
    conn, resolved_db = _open_rw_live_db(target_db)
    accepted = 0
    skipped_dup = 0
    try:
        conn.execute("BEGIN IMMEDIATE")

        # 1. Step intervals + per-source daily step totals
        touched_step_days: dict[tuple[str, str], str] = {}
        for (src_id, sample_min_utc), (dev_name, civil_date, qty, avail) in sorted(step_intervals.items()):
            ikey = hashlib.sha256(f"steps|{src_id}|{sample_min_utc}".encode("utf-8")).hexdigest()
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO health_step_intervals (
                    interval_key, source_id, device_name, date,
                    interval_iso, qty, available_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ikey, src_id, dev_name, civil_date, sample_min_utc, round(qty, 2), avail, delivery_id),
            )
            if cur.rowcount == 1:
                accepted += 1
            else:
                skipped_dup += 1
            touched_step_days[(src_id, civil_date)] = dev_name

        for (src_id, civil_date), dev_name in sorted(touched_step_days.items()):
            agg = conn.execute(
                "SELECT SUM(qty) AS s, MAX(available_at) AS a FROM health_step_intervals WHERE source_id=? AND date=?",
                (src_id, civil_date),
            ).fetchone()
            total_steps = round(float(agg["s"]), 1) if agg and agg["s"] is not None else 0.0
            if _plausible_metric_value("steps", total_steps):
                dkey = hashlib.sha256(f"daily|{src_id}|steps|{civil_date}".encode("utf-8")).hexdigest()
                conn.execute(
                    """
                    INSERT INTO health_daily_metrics (
                        dedup_key, date, metric_name, value, unit,
                        source_id, device_name, available_at, ingested_at, delivery_id
                    ) VALUES (?, ?, 'steps', ?, 'count', ?, ?, ?, ?, ?)
                    ON CONFLICT(dedup_key) DO UPDATE SET
                        value = excluded.value,
                        available_at = excluded.available_at,
                        ingested_at = excluded.ingested_at,
                        delivery_id = excluded.delivery_id
                    WHERE excluded.value > health_daily_metrics.value
                    """,
                    (dkey, civil_date, total_steps, src_id, dev_name, str(agg["a"] or now_iso), now_iso, delivery_id),
                )

        # 2. Daily sums (distance, active_energy, flights)
        bounds = {
            "distance_km": ("km", 0.001, 250.0),
            "active_energy_kcal": ("kcal", 0.001, 15_000.0),
            "flights_climbed": ("count", 0.001, 2000.0),
        }
        for (src_id, dev_name, civil_date, metric), vals in sorted(daily_sums.items()):
            tot = round(sum(vals), 3)
            unit, lo, hi = bounds[metric]
            if not (lo <= tot <= hi):
                rejected += 1
                continue
            dkey = hashlib.sha256(f"daily|{src_id}|{metric}|{civil_date}".encode("utf-8")).hexdigest()
            cur = conn.execute(
                """
                INSERT INTO health_daily_metrics (
                    dedup_key, date, metric_name, value, unit,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    value = excluded.value,
                    available_at = excluded.available_at,
                    ingested_at = excluded.ingested_at,
                    delivery_id = excluded.delivery_id
                WHERE excluded.value > health_daily_metrics.value
                """,
                (dkey, civil_date, metric, tot, unit, src_id, dev_name, daily_sum_avail[(src_id, civil_date, metric)], now_iso, delivery_id),
            )
            if cur.rowcount == 1:
                accepted += 1
            else:
                skipped_dup += 1

        # 3. Sleep
        for (src_id, dev_name, wake_date), (mins, avail) in sorted(sleep_by_src_day.items()):
            tot_m = round(mins, 1)
            if not (1.0 <= tot_m <= 1440.0):
                rejected += 1
                continue
            dkey = hashlib.sha256(f"daily|{src_id}|sleep_duration_minutes|{wake_date}".encode("utf-8")).hexdigest()
            cur = conn.execute(
                """
                INSERT INTO health_daily_metrics (
                    dedup_key, date, metric_name, value, unit,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, 'sleep_duration_minutes', ?, 'min', ?, ?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    value = excluded.value,
                    available_at = excluded.available_at,
                    ingested_at = excluded.ingested_at,
                    delivery_id = excluded.delivery_id
                WHERE excluded.value > health_daily_metrics.value
                """,
                (dkey, wake_date, tot_m, src_id, dev_name, avail, now_iso, delivery_id),
            )
            if cur.rowcount == 1:
                accepted += 1
            else:
                skipped_dup += 1

        # 4. Point daily metrics (RHR, HRV, weight, respiratory, SpO2)
        for src_id, dev_name, civil_date, metric, val, unit, avail, sample_min_utc in daily_points:
            dkey = hashlib.sha256(f"daily|{src_id}|{metric}|{sample_min_utc}".encode("utf-8")).hexdigest()
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO health_daily_metrics (
                    dedup_key, date, metric_name, value, unit,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (dkey, civil_date, metric, val, unit, src_id, dev_name, avail, now_iso, delivery_id),
            )
            if cur.rowcount == 1:
                accepted += 1
            else:
                skipped_dup += 1

        # 5. 1-min HR
        for (src_id, dev_name, civil_date, min_iso), bpms in sorted(hr_buckets.items()):
            avg_bpm = round(sum(bpms) / float(len(bpms)), 2)
            if not (25.0 <= avg_bpm <= 240.0):
                rejected += 1
                continue
            dkey = hashlib.sha256(f"hr|{src_id}|{min_iso}".encode("utf-8")).hexdigest()
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO health_hr_minutes (
                    dedup_key, date, minute_iso, bpm,
                    source_id, device_name, available_at, ingested_at, delivery_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (dkey, civil_date, min_iso, avg_bpm, src_id, dev_name, hr_avail[(src_id, civil_date, min_iso)], now_iso, delivery_id),
            )
            if cur.rowcount == 1:
                accepted += 1
            else:
                skipped_dup += 1

        # 6. Paired blood pressure (OMRON)
        for (src_id, sample_min_utc), slot in sorted(bp_pending.items()):
            sys_v = slot.get("systolic")
            dia_v = slot.get("diastolic")
            if isinstance(sys_v, float) and isinstance(dia_v, float) and _plausible_blood_pressure(sys_v, dia_v, None):
                bkey = hashlib.sha256(f"bp|{src_id}|{sample_min_utc}".encode("utf-8")).hexdigest()
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO health_blood_pressure (
                        dedup_key, date, measured_at, systolic_mmhg, diastolic_mmhg, pulse_bpm,
                        source_id, device_name, available_at, ingested_at, delivery_id
                    ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)
                    """,
                    (bkey, slot["date"], slot["measured_at"], sys_v, dia_v, src_id, slot["device_name"], slot["available_at"], now_iso, delivery_id),
                )
                if cur.rowcount == 1:
                    accepted += 1
                else:
                    skipped_dup += 1
            else:
                rejected += 1

        conn.execute(
            """
            INSERT OR IGNORE INTO ingest_receipts (
                delivery_id, source_kind, status,
                records_accepted, records_skipped_duplicate, records_rejected,
                payload_sha256, received_at, details_json
            ) VALUES (?, 'apple_health_export_zip', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                delivery_id,
                "imported" if accepted > 0 or skipped_dup > 0 else "empty",
                accepted,
                skipped_dup,
                rejected,
                hashlib.sha256(f"{src_resolved.name}:{records_scanned}:{since_iso}".encode("utf-8")).hexdigest(),
                now_iso,
                json.dumps({"since": since_iso, "records_scanned": records_scanned, "records_matched_window": records_matched_window}),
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

    return {
        "ok": True,
        "target_db": str(resolved_db),
        "since_date": since_iso,
        "records_scanned": records_scanned,
        "records_matched_window": records_matched_window,
        "records_accepted": accepted,
        "records_skipped_duplicate": skipped_dup,
        "records_rejected": rejected,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Free Apple Health export.zip streaming importer for YAMIR")
    parser.add_argument("--export-path", required=True, help="Path to export.zip or export.xml")
    parser.add_argument("--target-db", required=True, help="Target health_live.db or staging SQLite path")
    parser.add_argument("--since", help="Optional earliest civil date YYYY-MM-DD (e.g. 2026-09-12)")
    parser.add_argument("--tz-offset-minutes", type=int, default=180)
    args = parser.parse_args(argv)
    res = import_apple_health_export(
        export_path=args.export_path,
        target_db=args.target_db,
        since_date=args.since,
        tz_offset_minutes=args.tz_offset_minutes,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
