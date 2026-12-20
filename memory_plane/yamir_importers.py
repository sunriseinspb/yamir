"""Pure-stdlib local wearable archive importer (Oura Ring, WHOOP, Garmin, Health Connect -> health_daily_metrics)."""
from __future__ import annotations
import argparse, csv, hashlib, io, json, math, os, re, sqlite3, stat
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from .muse_tracker import _ensure_private_dir
from .types import ValidationError, utc_now_iso
from .yamir_activity import validate_no_symlink_health_db_path
from .yamir_environment import validate_civil_date_str
from .yamir_ingest import _chmod_0600_best_effort
from .yamir_runtime_config import check_blocked_path_parts, get_yamir_host_profile, is_forbidden_system_db_path

MAX_IMPORT_BYTES = 32 * 1024 * 1024
ALLOWED_PROVIDERS: frozenset[str] = frozenset({"auto", "oura", "whoop", "garmin", "health_connect", "generic_csv"})
_PROVIDER_META: dict[str, tuple[str, str]] = {"oura": ("oura_ring", "Oura Ring"), "whoop": ("whoop_strap", "WHOOP"), "garmin": ("garmin_connect", "Garmin"), "health_connect": ("health_connect", "Health Connect"), "generic_csv": ("health_connect", "Health Connect")}
_HMS_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_HM_TEXT_RE = re.compile(r"^(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in)?s?)?$", re.IGNORECASE)
_ALLOWED_ROOT_SYMLINKS: frozenset[str] = frozenset({"/tmp", "/var"})

def _read_safe_bytes(input_path: Path | str) -> tuple[Path, bytes]:
    raw_str = str(input_path or "").strip()
    if not raw_str or "\x00" in raw_str: raise ValidationError("input_path must be a valid non-empty path")
    p = Path(raw_str).expanduser()
    if ".." in p.parts: raise ValidationError("Path traversal '..' is forbidden in input_path")
    extra_fn = get_yamir_host_profile().extra_blocked_path_segment_fn
    check_blocked_path_parts(p.parts, extra_fn)
    abs_p = Path(os.path.abspath(str(p)))
    if p.is_symlink() or abs_p.is_symlink() or any(anc.is_symlink() and str(anc) not in _ALLOWED_ROOT_SYMLINKS for anc in (*p.parents, *abs_p.parents)):
        raise ValidationError("input_path or ancestor directory must not be a symlink")
    resolved = p.resolve(strict=False)
    if is_forbidden_system_db_path(resolved, is_data_root=False): raise ValidationError("input_path points into a forbidden system or bare home path")
    check_blocked_path_parts(resolved.parts, extra_fn)
    try: fd = os.open(str(p), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc: raise ValidationError(f"Cannot open input_path: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_IMPORT_BYTES: raise ValidationError("input_path must be a regular file <= 32 MiB")
        try: res_st = os.stat(str(resolved), follow_symlinks=False)
        except OSError as exc: raise ValidationError(f"Cannot verify input_path stat: {exc}") from exc
        if not os.path.samestat(st, res_st): raise ValidationError("input_path failed samestat verification")
        chunks, total = [], 0
        while chunk := os.read(fd, 65536):
            total += len(chunk)
            if total > MAX_IMPORT_BYTES: raise ValidationError("input_path exceeds 32 MiB limit")
            chunks.append(chunk)
        return p, b"".join(chunks)
    finally: os.close(fd)

def _num(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None: return None
    if isinstance(raw, str):
        if not (s := raw.strip()) or s.lower() in ("--", "n/a", "na", "null", "none"): return None
        raw = s
    try: return float(raw)
    except (TypeError, ValueError, OverflowError): return float("nan")

def _sec_to_min(raw: Any) -> float | None:
    return None if (v := _num(raw)) is None else (v / 60.0 if math.isfinite(v) else v)

def _garmin_sleep(raw: Any) -> float | None:
    if isinstance(raw, str):
        s = raw.strip()
        if m := _HMS_RE.fullmatch(s):
            mm, ss = int(m.group(2)), int(m.group(3) or 0)
            return float("nan") if (mm >= 60 or ss >= 60) else (int(m.group(1)) * 60.0 + mm + ss / 60.0)
        if (m2 := _HM_TEXT_RE.fullmatch(s)) and (m2.group(1) or m2.group(2)):
            return float(m2.group(1) or 0.0) * 60.0 + float(m2.group(2) or 0.0)
    v = _num(raw)
    return v if (v is None or not math.isfinite(v)) else (v / 60.0 if v > 1440.0 else (v * 60.0 if 0.0 < v <= 16.0 else v))

FieldSpec = tuple[tuple[str, ...], str, str, float, float, Callable[[Any], float | None] | None]
_SPECS: dict[str, tuple[tuple[str, ...], tuple[FieldSpec, ...]]] = {
    "oura": (("day", "date", "summary_date", "bedtime_end"), (
        (("total_sleep_duration",), "sleep_duration_minutes", "min", 30.0, 1200.0, _sec_to_min),
        (("sleep_duration_minutes", "total_sleep"), "sleep_duration_minutes", "min", 30.0, 1200.0, None),
        (("average_hrv", "rmssd", "hrv_avg_ms"), "hrv_avg_ms", "ms", 5.0, 300.0, None),
        (("lowest_heart_rate", "resting_heart_rate", "resting_heart_rate_bpm"), "resting_heart_rate_bpm", "bpm", 25.0, 150.0, None),
        (("steps",), "steps", "count", 1.0, 150000.0, None),
        (("active_calories", "cal_active", "active_energy_kcal"), "active_energy_kcal", "kcal", 1.0, 15000.0, None),
    )),
    "whoop": (("date", "cycle start time", "wake onset"), (
        (("resting heart rate (bpm)", "resting_heart_rate_bpm"), "resting_heart_rate_bpm", "bpm", 20.0, 240.0, None),
        (("heart rate variability (ms)", "hrv_avg_ms"), "hrv_avg_ms", "ms", 1.0, 400.0, None),
        (("asleep duration (min)", "sleep_duration_minutes"), "sleep_duration_minutes", "min", 1.0, 1440.0, None),
        (("energy burned (cal)",), "active_energy_kcal", "kcal", 1.0, 15000.0, None),
    )),
    "garmin": (("date", "calendardate", "calendar date"), (
        (("steps", "totalsteps", "total steps"), "steps", "count", 1.0, 200000.0, None),
        (("resting heart rate", "restingheartrate", "resting hr"), "resting_heart_rate_bpm", "bpm", 20.0, 240.0, None),
        (("sleepingseconds", "sleeptimeseconds"), "sleep_duration_minutes", "min", 1.0, 1440.0, _sec_to_min),
        (("sleep_duration_minutes",), "sleep_duration_minutes", "min", 1.0, 1440.0, None),
        (("sleep duration",), "sleep_duration_minutes", "min", 1.0, 1440.0, _garmin_sleep),
        (("hrv", "hrvweeklyavg", "lastnightavg"), "hrv_avg_ms", "ms", 1.0, 400.0, None),
        (("active calories", "activekilocalories"), "active_energy_kcal", "kcal", 1.0, 15000.0, None),
    )),
    "health_connect": (("date", "day", "start_time"), (
        (("sleep_minutes", "sleep_duration_minutes"), "sleep_duration_minutes", "min", 1.0, 1440.0, None),
        (("hrv_ms", "hrv_avg_ms"), "hrv_avg_ms", "ms", 1.0, 400.0, None),
        (("resting_hr_bpm", "resting_heart_rate_bpm"), "resting_heart_rate_bpm", "bpm", 20.0, 240.0, None),
        (("steps", "step_count"), "steps", "count", 1.0, 200000.0, None),
        (("weight_kg", "body_mass_kg"), "weight_kg", "kg", 20.0, 350.0, None),
        (("active_energy_kcal", "active_calories"), "active_energy_kcal", "kcal", 1.0, 15000.0, None),
    )),
}

def _detect_provider(records: list[dict[str, Any]], top_keys: set[str]) -> str:
    keys = set(top_keys).union(*(r.keys() for r in records[:20]))
    if keys & {"cycle start time", "heart rate variability (ms)", "asleep duration (min)", "day strain"}: return "whoop"
    if keys & {"daily_sleep", "daily_activity", "daily_readiness", "total_sleep_duration", "lowest_heart_rate", "average_hrv"}: return "oura"
    return "garmin" if (keys & {"calendardate", "totalsteps", "resting heart rate", "restingheartrate", "sleepingseconds", "activekilocalories"}) else "health_connect"

def import_wearable_archive(live_db_path: Path | str, input_path: Path | str, *, provider: str = "auto") -> dict[str, Any]:
    req_prov = str(provider or "auto").strip().lower()
    if req_prov not in ALLOWED_PROVIDERS: raise ValidationError(f"Unsupported provider: {provider!r}")
    p, raw_bytes = _read_safe_bytes(input_path)
    resolved_db = validate_no_symlink_health_db_path(live_db_path)
    try: text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc: raise ValidationError("Wearable archive must be valid UTF-8 text") from exc
    records, top_keys, stripped = [], set(), text.lstrip()
    if p.suffix.lower() == ".json" or stripped.startswith(("{", "[")):
        try: decoded = json.loads(stripped or "[]")
        except (ValueError, RecursionError) as exc: raise ValidationError(f"Invalid wearable JSON: {exc}") from exc
        if isinstance(decoded, list):
            records = [{str(k).strip().lower(): v for k, v in it.items() if k is not None} for it in decoded if isinstance(it, Mapping)]
        elif isinstance(decoded, Mapping):
            top_keys = {str(k).strip().lower() for k in decoded.keys()}
            for sec in ("sleep", "daily_sleep", "daily_activity", "daily_readiness", "dailies", "records", "data", "items"):
                if isinstance(decoded.get(sec), list):
                    records.extend({str(k).strip().lower(): v for k, v in it.items() if k is not None} for it in decoded[sec] if isinstance(it, Mapping))
            if not records: records = [{str(k).strip().lower(): v for k, v in decoded.items() if k is not None}]
        else: raise ValidationError("JSON root must be an object or array")
    elif stripped:
        try: records = [{str(k).strip().lower(): v for k, v in row.items() if k is not None} for row in csv.DictReader(io.StringIO(text))]
        except csv.Error as exc: raise ValidationError(f"Invalid wearable CSV: {exc}") from exc
    eff_prov = _detect_provider(records, top_keys) if req_prov == "auto" else ("health_connect" if req_prov == "generic_csv" else req_prov)
    source_id, device_name = _PROVIDER_META["generic_csv" if req_prov == "generic_csv" else eff_prov]
    date_keys, field_specs = _SPECS[eff_prov]
    staged: dict[tuple[str, str], tuple[float, str]] = {}
    skipped_rows = 0
    for row in records:
        d_iso = None
        for dk in date_keys:
            if isinstance(row.get(dk), str) and len(row[dk].strip()) >= 10:
                try:
                    d_iso = validate_civil_date_str(row[dk].strip()[:10].replace("/", "-")).isoformat()
                    break
                except ValidationError: continue
        if d_iso is None:
            skipped_rows += 1
            continue
        row_valid, row_rejected, seen_m = 0, False, set()
        for keys, mname, unit, lo, hi, fn in field_specs:
            if mname in seen_m or not (pkeys := [k for k in keys if k in row]): continue
            raw_v = next((row[k] for k in pkeys if row[k] not in (None, "")), row[pkeys[0]])
            if (val := fn(raw_v) if fn is not None else _num(raw_v)) is None: continue
            if not math.isfinite(val) or val <= 0.0 or not (lo <= val <= hi):
                row_rejected = True
                continue
            seen_m.add(mname)
            row_valid += 1
            prev = staged.get((d_iso, mname))
            if prev is None or (mname in ("sleep_duration_minutes", "steps", "active_energy_kcal") and val > prev[0]) or mname not in ("sleep_duration_minutes", "steps", "active_energy_kcal"):
                staged[(d_iso, mname)] = (round(val, 2), unit)
        if row_rejected or row_valid == 0: skipped_rows += 1
    now_iso, delivery_id = utc_now_iso(), "imp-" + hashlib.sha256(raw_bytes).hexdigest()[:16]
    _ensure_private_dir(resolved_db.parent)
    conn = sqlite3.connect(str(resolved_db), timeout=5.0, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("CREATE TABLE IF NOT EXISTS health_daily_metrics (dedup_key TEXT PRIMARY KEY, date TEXT NOT NULL, metric_name TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL, source_id TEXT NOT NULL, device_name TEXT NOT NULL, available_at TEXT NOT NULL, ingested_at TEXT NOT NULL, delivery_id TEXT NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_hdm_metric_date ON health_daily_metrics(metric_name, date)")
        conn.execute("BEGIN IMMEDIATE")
        for (d_iso, mname), (val, unit) in sorted(staged.items()):
            dkey = hashlib.sha256(f"imp|{source_id}|{d_iso}|{mname}".encode("utf-8")).hexdigest()
            conn.execute("INSERT INTO health_daily_metrics VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dedup_key) DO UPDATE SET value=excluded.value, unit=excluded.unit, device_name=excluded.device_name, available_at=excluded.available_at, ingested_at=excluded.ingested_at, delivery_id=excluded.delivery_id", (dkey, d_iso, mname, val, unit, source_id, device_name, f"{d_iso}T12:00:00.000000Z", now_iso, delivery_id))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction: conn.execute("ROLLBACK")
        raise
    finally:
        _chmod_0600_best_effort(resolved_db)
        conn.close()
    return {"ok": True, "provider": "generic_csv" if req_prov == "generic_csv" else eff_prov, "source_id": source_id, "device_name": device_name, "imported_metrics": len(staged), "imported_days": len({d for d, _ in staged}), "skipped_rows": skipped_rows, "not_a_diagnosis": True}

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="yamir_importers", allow_abbrev=False)
    parser.add_argument("--db", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--provider", default="auto", choices=sorted(ALLOWED_PROVIDERS))
    args = parser.parse_args(argv)
    print(json.dumps(import_wearable_archive(args.db, args.input, provider=args.provider), ensure_ascii=False))
    return 0

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
