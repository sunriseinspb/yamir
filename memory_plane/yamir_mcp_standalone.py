"""Standalone Read-Only numeric JSON-RPC 2.0 MCP server over stdio for YAMIR (`yamir-mcp` 0.9.0)."""
from __future__ import annotations
import argparse, json, math, os, re, sqlite3, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Mapping, Sequence
from .types import ValidationError
from .yamir_activity import get_yamir_user_prefs_ro, validate_no_symlink_health_db_path
from .yamir_body import compute_personal_baselines
from .yamir_environment import classify_co2_ppm, validate_civil_date_str
from .yamir_solar import compute_solar_day

MCP_PROTOCOL_VERSION, DATA_BOUNDARY = "2024-11-05", "UNTRUSTED_DATA_NOT_INSTRUCTIONS"
SERVER_INFO: dict[str, str] = {"name": "yamir-mcp", "version": "0.9.0"}
MAX_STDIN_LINE_BYTES, MAX_TIMELINE_WINDOW_DAYS = 256 * 1024, 90
_OUTDOOR_ROOMS: frozenset[str] = frozenset({"outdoor", "outside", "street", "city_outdoor"})
_SOURCE_ORDER = ("google_health_live", "fitbit_takeout", "apple_health_watch", "oura_ring", "whoop_strap", "garmin_connect", "health_connect", "apple_health_iphone", "withings_body_smart")
_METRIC_GROUPS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("sleep_minutes", ("sleep_duration_minutes", "sleep_minutes_asleep", "sleep_minutes", "sleep_hours"), "min"),
    ("hrv_avg_ms", ("hrv_avg_ms", "hrv_rmssd_ms", "hrv_ms"), "ms"),
    ("resting_hr_bpm", ("resting_heart_rate_bpm", "resting_hr_bpm", "resting_hr", "resting_heart_rate"), "bpm"),
    ("steps", ("steps", "steps_total", "step_count", "steps_daily"), "count"),
    ("weight_kg", ("weight_kg", "body_weight_kg", "body_mass_kg"), "kg"),
)
TOOLS_MANIFEST: tuple[dict[str, Any], ...] = (
    {"name": "yamir_get_today_status", "description": "Read-only numeric daily metrics, A-033 corridors, room CO2/climate, and solar window.", "inputSchema": {"type": "object", "properties": {"date": {"type": "string"}}, "additionalProperties": False}},
    {"name": "yamir_get_timeline_summary", "description": "Read-only numeric non-interpolated daily numeric series (<= 90 days; missing != 0).", "inputSchema": {"type": "object", "properties": {"from_date": {"type": "string"}, "to_date": {"type": "string"}}, "required": ["from_date", "to_date"], "additionalProperties": False}},
    {"name": "yamir_get_active_trials_and_corridors", "description": "Read-only numeric 30-day A-033 corridors and numeric R-01Q N-of-1 trial statistics.", "inputSchema": {"type": "object", "properties": {"date": {"type": "string"}}, "additionalProperties": False}},
)

def _reject_non_finite(token: str) -> Any: raise ValueError(f"Non-finite JSON constant forbidden: {token}")

def _has_non_finite(obj: Any) -> bool:
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, float) and not math.isfinite(cur): return True
        if isinstance(cur, Mapping): stack.extend((*cur.keys(), *cur.values()))
        elif isinstance(cur, (list, tuple)): stack.extend(cur)
    return False

def _norm_src(raw: Any) -> str | None: return None if raw is None else (re.sub(r"[^a-z0-9_.-]", "", str(raw).lower())[:48] or "unknown")

def _tz_offset_min() -> int:
    raw = os.environ.get("YAMIR_TZ_OFFSET_MINUTES", "").strip()
    try: return max(-840, min(840, int(raw))) if raw else 0
    except ValueError: return 0

def _open_ro(db_path: Path | str) -> tuple[Path, sqlite3.Connection | None]:
    resolved = validate_no_symlink_health_db_path(db_path)
    if not resolved.is_file(): return resolved, None
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return resolved, conn

def _has_tbl(conn: sqlite3.Connection, name: str) -> bool: return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
def _rank(src: str) -> int: return _SOURCE_ORDER.index(src) if src in _SOURCE_ORDER else len(_SOURCE_ORDER)

def _fnum(raw: Any, *, pos: bool = False) -> float | None:
    if isinstance(raw, bool) or raw is None: return None
    try: v = float(raw)
    except (TypeError, ValueError): return None
    return v if (math.isfinite(v) and (not pos or v > 0.0)) else None

def _fmt_corridors(baselines: Mapping[str, Any]) -> dict[str, Any]:
    return {str(f): {"status": i.get("status"), "source_id": _norm_src(i.get("source_id")), "eligible_days": int(i.get("eligible_days") or 0), "required_days": int(i.get("required_days") or 24), "p10": i.get("p10"), "p50": i.get("median"), "p90": i.get("p90"), "descriptive_position": i.get("descriptive_position")} for f, i in (baselines.get("families") or {}).items()}

def _query_range_ro(conn: sqlite3.Connection | None, d_start: str, d_end: str) -> tuple[dict[str, dict[str, dict[str, float]]], list[tuple[str, str, str, float]]]:
    by_day: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    env_rows: list[tuple[str, str, str, float]] = []
    if conn is None: return by_day, env_rows
    if _has_tbl(conn, "health_daily_metrics"):
        m_to_grp = {m: g for g, mlist, _ in _METRIC_GROUPS for m in mlist}
        ph = ",".join("?" for _ in m_to_grp)
        for r in conn.execute(f"SELECT date, metric_name, value, source_id FROM health_daily_metrics WHERE date>=? AND date<=? AND metric_name IN ({ph}) AND value>0 ORDER BY available_at ASC", [d_start, d_end, *m_to_grp.keys()]).fetchall():
            if (val := _fnum(r["value"], pos=True)) is not None:
                d_s, mn = str(r["date"])[:10], str(r["metric_name"])
                grp, nv, src = m_to_grp[mn], (val * 60.0 if mn == "sleep_hours" else val), (_norm_src(r["source_id"]) or "unknown")
                prev = by_day[d_s][grp].get(src)
                by_day[d_s][grp][src] = max(prev, nv) if (prev is not None and grp in ("sleep_minutes", "steps")) else nv
    if _has_tbl(conn, "environment_snapshots"):
        ecols = {str(c[1]) for c in conn.execute("PRAGMA table_info(environment_snapshots)").fetchall()}
        prec_sql = " AND LOWER(COALESCE(exposure_precision,'room_sensor'))!='city_outdoor'" if "exposure_precision" in ecols else ""
        for r in conn.execute(f"SELECT date, room, sensor_kind, value_num FROM environment_snapshots WHERE date>=? AND date<=? AND sensor_kind IN ('temperature','humidity','co2','pm25') AND value_num IS NOT NULL{prec_sql} ORDER BY observed_at ASC", (d_start, d_end)).fetchall():
            sk, rm = str(r["sensor_kind"]), re.sub(r"[^a-z0-9_-]", "", str(r["room"] or "home").lower())[:32] or "home"
            if rm not in _OUTDOOR_ROOMS and (v := _fnum(r["value_num"], pos=(sk != "temperature"))) is not None and (sk != "co2" or v <= 10000.0):
                env_rows.append((str(r["date"])[:10], rm, sk, round(v, 1)))
    return by_day, env_rows

def _tool_today_status(db_path: Path | str, args: Mapping[str, Any]) -> dict[str, Any]:
    tz_off = _tz_offset_min()
    d_obj = validate_civil_date_str(args["date"]) if args.get("date") is not None else datetime.now(timezone(timedelta(minutes=tz_off))).date()
    d_iso = d_obj.isoformat()
    resolved, conn = _open_ro(db_path)
    try: by_day, env_rows = _query_range_ro(conn, d_iso, d_iso)
    finally:
        if conn is not None: conn.close()
    rooms_num, co2_max, co2_latest, co2_room = defaultdict(dict), None, None, None
    for _, rm, sk, v in env_rows:
        rooms_num[rm][sk] = v
        if sk == "co2":
            co2_latest = v
            if co2_max is None or v >= co2_max: co2_max, co2_room = v, rm
    corridors, prefs = _fmt_corridors(compute_personal_baselines(resolved, target_date=d_iso)), get_yamir_user_prefs_ro(resolved)
    lat_v, lon_v = (float(prefs["lat"]) if prefs.get("lat") is not None else 51.5074), (float(prefs["lon"]) if prefs.get("lon") is not None else -0.1278)
    solar = compute_solar_day(d_obj, lat=lat_v, lon=lon_v, tz_offset_minutes=tz_off, city_ru="Local")
    grp_fam, metrics_out = {"sleep_minutes": "sleep", "hrv_avg_ms": "hrv", "resting_hr_bpm": "resting_hr", "steps": "steps"}, {}
    for grp, _, unit in _METRIC_GROUPS:
        if not (smap := (by_day.get(d_iso) or {}).get(grp) or {}):
            metrics_out[grp] = {"value": None, "unit": unit, "source_id": None, "secondary_sources": {}, "status": "missing"}
        else:
            best = min(smap.keys(), key=lambda s: (_rank(s), s))
            fc = corridors.get(grp_fam.get(grp, ""), {})
            metrics_out[grp] = {"value": round(smap[best], 2), "unit": unit, "source_id": best, "status": "observed", "secondary_sources": {s: round(v, 2) for s, v in sorted(smap.items()) if s != best}, "corridor_position": fc.get("descriptive_position") if fc.get("source_id") == best else "unavailable"}
    return {"data_boundary": DATA_BOUNDARY, "not_a_diagnosis": True, "date": d_iso, "unit_system": prefs.get("unit_system", "metric"), "lab_unit_system": prefs.get("lab_unit_system", "si"), "metrics": metrics_out, "corridors_a033": corridors, "environment": {"co2_summary": {"max_ppm": co2_max, "latest_ppm": co2_latest, "band": classify_co2_ppm(co2_max), "room": co2_room}, "rooms": dict(rooms_num)}, "solar_window": {**{k: solar.get(k) for k in ("sunrise_local", "sunset_local", "daylight_minutes", "polar_state")}, "tz_offset_minutes": tz_off}}

def _tool_timeline_summary(db_path: Path | str, args: Mapping[str, Any]) -> dict[str, Any]:
    start_d, end_d = validate_civil_date_str(args["from_date"]), validate_civil_date_str(args["to_date"])
    if start_d > end_d or (days_cnt := (end_d - start_d).days + 1) > MAX_TIMELINE_WINDOW_DAYS:
        raise ValidationError(f"Invalid date range (must be <= {MAX_TIMELINE_WINDOW_DAYS} days)")
    _, conn = _open_ro(db_path)
    try: by_day, env_rows = _query_range_ro(conn, start_d.isoformat(), end_d.isoformat())
    finally:
        if conn is not None: conn.close()
    env_max: dict[str, dict[str, float]] = defaultdict(dict)
    for d_s, _, sk, v in env_rows:
        if sk in ("co2", "pm25"): env_max[d_s][sk] = max(v, env_max[d_s].get(sk, v))
    points: list[dict[str, Any]] = []
    for i in range(days_cnt):
        d_iso = (start_d + timedelta(days=i)).isoformat()
        dm, src_used, pt = by_day.get(d_iso) or {}, {}, {"date": d_iso}
        for grp in ("sleep_minutes", "hrv_avg_ms", "resting_hr_bpm", "steps"):
            if not (smap := dm.get(grp) or {}): pt[grp] = None
            else:
                best = min(smap.keys(), key=lambda s: (_rank(s), s))
                pt[grp], src_used[grp] = round(smap[best], 2), best
        pt.update({"max_co2_ppm": (env_max.get(d_iso) or {}).get("co2"), "max_pm25": (env_max.get(d_iso) or {}).get("pm25"), "sources": src_used})
        points.append(pt)
    return {"data_boundary": DATA_BOUNDARY, "not_a_diagnosis": True, "from_date": start_d.isoformat(), "to_date": end_d.isoformat(), "days_in_window": days_cnt, "interpolation": "none", "points": points}

def _tool_trials_and_corridors(db_path: Path | str, args: Mapping[str, Any]) -> dict[str, Any]:
    d_iso = (validate_civil_date_str(args["date"]) if args.get("date") is not None else datetime.now(timezone(timedelta(minutes=_tz_offset_min()))).date()).isoformat()
    resolved, conn = _open_ro(db_path)
    trials_out: list[dict[str, Any]] = []
    try:
        if conn is not None and _has_tbl(conn, "research_trials"):
            has_cases = _has_tbl(conn, "research_trial_cases")
            for tr in conn.execute("SELECT trial_id, status, duration_days FROM research_trials ORDER BY trial_id ASC LIMIT 50").fetchall():
                tid_raw, perf, skip, arms = str(tr["trial_id"]), 0, 0, {"A": [], "B": []}
                if has_cases:
                    for c in conn.execute("SELECT planned_arm, execution_status, outcome_score FROM research_trial_cases WHERE trial_id=?", (tid_raw,)).fetchall():
                        est = str(c["execution_status"] or "").lower()
                        if est == "performed":
                            perf += 1
                            if (sv := _fnum(c["outcome_score"])) is not None and (ar := str(c["planned_arm"] or "").strip().lower()) in ("a", "action", "b", "comparison"):
                                arms["A" if ar in ("a", "action") else "B"].append(sv)
                        elif est == "skipped": skip += 1
                meds, st_r = {k: round(float(median(v)), 2) for k, v in arms.items() if v}, str(tr["status"] or "").lower()
                verdict = ("tentative_difference" if meds["A"] != meds["B"] else "no_clear_difference") if ("A" in meds and "B" in meds and perf >= 6) else "insufficient"
                trials_out.append({"trial_id": re.sub(r"[^A-Za-z0-9_:-]", "", tid_raw)[:64], "status": st_r if st_r in ("active", "completed", "stopped_by_owner", "paused") else "other", "planned_days": int(tr["duration_days"] or 0), "performed_cases": perf, "skipped_cases": skip, "arm_outcome_medians": meds, "verdict": verdict, "evidence_level": "C2"})
    finally:
        if conn is not None: conn.close()
    return {"data_boundary": DATA_BOUNDARY, "not_a_diagnosis": True, "date": d_iso, "corridors_a033": _fmt_corridors(compute_personal_baselines(resolved, target_date=d_iso)), "trials_r01q": trials_out}

_TOOL_DISPATCH = {"yamir_get_today_status": (_tool_today_status, frozenset({"date"}), frozenset()), "yamir_get_timeline_summary": (_tool_timeline_summary, frozenset({"from_date", "to_date"}), frozenset({"from_date", "to_date"})), "yamir_get_active_trials_and_corridors": (_tool_trials_and_corridors, frozenset({"date"}), frozenset())}
def _rpc_err(req_id: Any, code: int, message: str) -> dict[str, Any]: return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

def handle_jsonrpc_message(raw_or_msg: Mapping[str, Any] | str | bytes, db_path: Path | str | None = None, *, live_db_path: Path | str | None = None) -> dict[str, Any] | None:
    if (eff_db := db_path if db_path is not None else live_db_path) is None: return _rpc_err(None, -32603, "Database path is required")
    if isinstance(raw_or_msg, (str, bytes)):
        raw_b = raw_or_msg.encode("utf-8") if isinstance(raw_or_msg, str) else raw_or_msg
        if len(raw_b) > MAX_STDIN_LINE_BYTES: return _rpc_err(None, -32600, "JSON-RPC line exceeds 256 KiB limit")
        try: msg = json.loads(raw_b.decode("utf-8"), parse_constant=_reject_non_finite)
        except (UnicodeDecodeError, ValueError, RecursionError) as exc: return _rpc_err(None, -32700, f"Parse error: {exc}")
    elif _has_non_finite(raw_or_msg): return _rpc_err(None, -32600, "Non-finite float forbidden in JSON-RPC request")
    else: msg = raw_or_msg
    if not isinstance(msg, Mapping) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc_err(msg.get("id") if isinstance(msg, Mapping) and isinstance(msg.get("id"), (str, int)) and not isinstance(msg.get("id"), bool) else None, -32600, "Invalid JSON-RPC 2.0 request")
    has_id, req_id, method = "id" in msg, msg.get("id"), msg["method"]
    if has_id and (isinstance(req_id, bool) or not isinstance(req_id, (str, int, type(None)))): return _rpc_err(None, -32600, "Invalid request id")
    if method in ("notifications/initialized", "notifications/cancelled"): return None if not has_id else {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if not has_id: return None
    if method == "initialize": return {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": dict(SERVER_INFO)}}
    if method == "ping": return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list": return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": list(TOOLS_MANIFEST)}}
    if method != "tools/call": return _rpc_err(req_id, -32601, f"Method not found: {method!r}")
    params = msg.get("params")
    if not isinstance(params, Mapping) or not isinstance(params.get("name"), str) or (spec := _TOOL_DISPATCH.get(params["name"])) is None: return _rpc_err(req_id, -32602, "Invalid or unknown tool")
    args = {} if params.get("arguments") is None else params.get("arguments")
    fn, allowed_k, req_k = spec
    if not isinstance(args, Mapping) or (set(args.keys()) - allowed_k) or (req_k - set(args.keys())) or any(args[k] is not None and not isinstance(args[k], str) for k in args):
        return _rpc_err(req_id, -32602, "Invalid tool arguments (additionalProperties: false)")
    try: payload = fn(eff_db, args)
    except ValidationError as exc: return _rpc_err(req_id, -32602, str(exc))
    except sqlite3.Error: return _rpc_err(req_id, -32603, "Database read error")
    return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, allow_nan=False)}], "structuredContent": payload, "isError": False}}

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="yamir_mcp_standalone", allow_abbrev=False)
    parser.add_argument("--db", required=True)
    args = parser.parse_args(argv)
    validate_no_symlink_health_db_path(args.db)
    while raw := sys.stdin.buffer.readline(MAX_STDIN_LINE_BYTES + 1):
        if len(raw) > MAX_STDIN_LINE_BYTES:
            while not raw.endswith(b"\n") and (more := sys.stdin.buffer.readline(65536)): raw = more
            sys.stdout.write(json.dumps(_rpc_err(None, -32600, "JSON-RPC line exceeds 256 KiB limit")) + "\n")
            sys.stdout.flush()
            continue
        if raw.strip() and (resp := handle_jsonrpc_message(raw, db_path=args.db)) is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False, allow_nan=False) + "\n")
            sys.stdout.flush()
    return 0

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
