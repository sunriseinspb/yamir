"""Standalone pure-stdlib YAMIR Core engine (MIT, zero external dependencies).

Enforces core epistemic invariants:
- `not_a_diagnosis: True` on every response.
- `missing != 0`: missing calendar days remain `None`; timelines never interpolate.
- Device isolation: distinct `source_id` values are never blended or summed together.
- `A-033` personal baselines require >= 24 observed days out of the preceding 30 days
  (strictly excluding `target_date`).
- `R-01Q` N-of-1 trials separate `planned`, `performed`, and `skipped` (`skipped != 0`).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import math
import os
from pathlib import Path
import sqlite3
from statistics import median
from typing import Any, Mapping

from .biophysics import compute_caffeine_pk, simulate_borbely_sleep_pressure, simulate_fjk99_circadian
from .config import YamirConfig
from .solar import build_adaptive_circadian_windows, compute_solar_day

CORE_CONTRACT_ID = "yamir.core/1"
A033_WINDOW_DAYS = 30
A033_MIN_OBSERVED_DAYS = 24
MAX_TIMELINE_DAYS = 180

LAB_SPECS: dict[str, dict[str, Any]] = {
    "ferritin": {"label": "Ferritin", "unit": "ng/mL", "lab_low": 20.0, "lab_high": 250.0, "opt_low": 50.0, "opt_high": 150.0, "alt_units": {"ug/l": 1.0}},
    "vitamin_d_25oh": {"label": "25-OH Vitamin D", "unit": "ng/mL", "lab_low": 30.0, "lab_high": 100.0, "opt_low": 40.0, "opt_high": 60.0, "alt_units": {"nmol/l": 1.0 / 2.496}},
    "fasting_glucose": {"label": "Fasting Glucose", "unit": "mmol/L", "lab_low": 3.9, "lab_high": 5.9, "opt_low": 4.2, "opt_high": 5.0, "alt_units": {"mg/dl": 1.0 / 18.0182}},
    "fasting_insulin": {"label": "Fasting Insulin", "unit": "uIU/mL", "lab_low": 2.6, "lab_high": 24.9, "opt_low": 3.0, "opt_high": 8.0, "alt_units": {"miu/l": 1.0, "pmol/l": 1.0 / 6.945}},
    "triglycerides": {"label": "Triglycerides", "unit": "mmol/L", "lab_low": 0.0, "lab_high": 1.7, "opt_low": 0.4, "opt_high": 1.1, "alt_units": {"mg/dl": 1.0 / 88.57}},
    "hdl_cholesterol": {"label": "HDL Cholesterol", "unit": "mmol/L", "lab_low": 1.0, "lab_high": 2.5, "opt_low": 1.3, "opt_high": 2.2, "alt_units": {"mg/dl": 1.0 / 38.67}},
    "total_cholesterol": {"label": "Total Cholesterol", "unit": "mmol/L", "lab_low": 3.0, "lab_high": 5.2, "opt_low": 3.5, "opt_high": 5.0, "alt_units": {"mg/dl": 1.0 / 38.67}},
    "tsh": {"label": "TSH", "unit": "mIU/L", "lab_low": 0.4, "lab_high": 4.0, "opt_low": 0.8, "opt_high": 2.2, "alt_units": {"uiu/ml": 1.0}},
}

_SOURCE_PRECEDENCE = ("wearable_watch", "chest_strap", "phone_pedometer")


def validate_iso_date(raw: str) -> date:
    if not isinstance(raw, str) or len(raw.strip()) != 10:
        raise ValueError(f"Expected YYYY-MM-DD date, got {raw!r}")
    return date.fromisoformat(raw.strip())


def _chmod_0600_best_effort(path: Path) -> None:
    try:
        if path.exists() and not path.is_symlink():
            os.chmod(path, 0o600)
    except OSError:
        pass


def init_yamir_schema(db_path: Path | str) -> Path:
    """Create the clean standalone YAMIR SQLite schema (`WAL`, `0600`, refusing symlinks)."""
    p = Path(db_path)
    if p.is_symlink():
        raise ValueError(f"Refusing to open symlink database path: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.parent.is_symlink():
        raise ValueError(f"Refusing to write inside symlink parent directory: {p.parent}")
    # Pre-create regular file with 0600 permissions before sqlite3 opens it
    if not p.exists():
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(str(p), flags, 0o600)
        os.close(fd)
    conn = sqlite3.connect(str(p), timeout=5.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(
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
            );
            CREATE INDEX IF NOT EXISTS idx_hdm_date_metric ON health_daily_metrics(date, metric_name);

            CREATE TABLE IF NOT EXISTS environment_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                observed_at TEXT NOT NULL,
                date TEXT NOT NULL,
                room TEXT NOT NULL,
                sensor_kind TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                value_num REAL,
                value_text TEXT,
                unit TEXT,
                source TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_env_date_room ON environment_snapshots(date, room);

            CREATE TABLE IF NOT EXISTS muse_sessions (
                session_id TEXT PRIMARY KEY,
                date TEXT NOT NULL,
                device TEXT NOT NULL,
                label TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL,
                eeg_coverage_pct REAL,
                optics_coverage_pct REAL
            );

            CREATE TABLE IF NOT EXISTS body_lab_observations (
                obs_id TEXT PRIMARY KEY,
                marker_key TEXT NOT NULL,
                collected_date TEXT NOT NULL,
                value REAL NOT NULL,
                unit TEXT NOT NULL,
                lab_ref_low REAL,
                lab_ref_high REAL,
                source_label TEXT NOT NULL,
                owner_confirmed INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS body_interventions (
                intervention_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                dosage TEXT NOT NULL,
                schedule TEXT NOT NULL,
                status TEXT NOT NULL,
                started_date TEXT NOT NULL,
                ended_date TEXT
            );

            CREATE TABLE IF NOT EXISTS research_trials (
                trial_id TEXT PRIMARY KEY,
                question TEXT NOT NULL,
                planned_action TEXT NOT NULL,
                comparison_condition TEXT NOT NULL,
                status TEXT NOT NULL,
                started_date TEXT NOT NULL,
                duration_days INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS research_trial_cases (
                case_id TEXT PRIMARY KEY,
                trial_id TEXT NOT NULL,
                case_date TEXT NOT NULL,
                planned_arm TEXT NOT NULL,
                execution_status TEXT NOT NULL,
                outcome_score REAL
            );

            CREATE TABLE IF NOT EXISTS science_radar_items (
                external_id TEXT PRIMARY KEY,
                source_db TEXT NOT NULL,
                topic TEXT NOT NULL,
                title TEXT NOT NULL,
                published_date TEXT NOT NULL,
                bucket TEXT NOT NULL,
                evidence_level TEXT NOT NULL,
                limitations TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS yamir_day_events (
                event_id TEXT PRIMARY KEY,
                date TEXT NOT NULL,
                start_local TEXT,
                end_local TEXT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'demo'
            );
            """
        )
        conn.commit()
    finally:
        conn.close()
    _chmod_0600_best_effort(p)
    return p


def _open_ro(db_path: Path | str) -> sqlite3.Connection | None:
    p = Path(db_path)
    if not p.is_file():
        return None
    conn = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=3.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
    except Exception:
        conn.close()
        raise
    return conn


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * pct
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _source_rank(source_id: str) -> int:
    try:
        return _SOURCE_PRECEDENCE.index(source_id)
    except ValueError:
        return len(_SOURCE_PRECEDENCE)


def compute_a033_baselines(
    db_path: Path | str,
    *,
    target_date: str,
) -> dict[str, Any]:
    """Compute rolling 30-day A-033 corridors strictly excluding `target_date` and never blending sources."""
    ref_d = validate_iso_date(target_date)
    win_end = (ref_d - timedelta(days=1)).isoformat()
    win_start = (ref_d - timedelta(days=A033_WINDOW_DAYS)).isoformat()
    metrics = ("sleep_duration_minutes", "hrv_avg_ms", "resting_heart_rate_bpm", "steps")

    conn = _open_ro(db_path)
    per_metric_source: dict[str, dict[str, dict[str, float]]] = {
        m: defaultdict(dict) for m in metrics
    }
    if conn is not None:
        try:
            placeholders = ",".join("?" for _ in metrics)
            rows = conn.execute(
                f"""
                SELECT date, metric_name, value, source_id
                FROM health_daily_metrics
                WHERE date >= ? AND date <= ?
                  AND metric_name IN ({placeholders})
                  AND value IS NOT NULL AND value > 0
                ORDER BY date ASC, available_at ASC, source_id ASC
                """,
                (win_start, win_end, *metrics),
            ).fetchall()
            for r in rows:
                val = float(r["value"])
                if math.isfinite(val) and val > 0:
                    per_metric_source[str(r["metric_name"])][str(r["source_id"])][str(r["date"])] = val
        finally:
            conn.close()

    result: dict[str, Any] = {}
    for m in metrics:
        sources_map = per_metric_source[m]
        if not sources_map:
            result[m] = {
                "status": "abstention",
                "observed_days": 0,
                "required_days": A033_MIN_OBSERVED_DAYS,
                "source_id": None,
                "p10": None,
                "p50": None,
                "p90": None,
            }
            continue
        best_src = max(sources_map.keys(), key=lambda s: (len(sources_map[s]), -_source_rank(s), s))
        vals = sorted(sources_map[best_src].values())
        if len(vals) >= A033_MIN_OBSERVED_DAYS:
            result[m] = {
                "status": "eligible",
                "observed_days": len(vals),
                "required_days": A033_MIN_OBSERVED_DAYS,
                "source_id": best_src,
                "p10": round(_percentile(vals, 0.10), 2),
                "p50": round(_percentile(vals, 0.50), 2),
                "p90": round(_percentile(vals, 0.90), 2),
            }
        else:
            result[m] = {
                "status": "abstention",
                "observed_days": len(vals),
                "required_days": A033_MIN_OBSERVED_DAYS,
                "source_id": best_src,
                "p10": None,
                "p50": None,
                "p90": None,
            }

    return {
        "contract_id": CORE_CONTRACT_ID,
        "target_date": ref_d.isoformat(),
        "window_start": win_start,
        "window_end": win_end,
        "not_a_diagnosis": True,
        "baselines": result,
    }


def _norm_unit(raw: str | None) -> str:
    return "".join(str(raw or "").strip().lower().replace("µ", "u").replace("μ", "u").split())


def evaluate_dual_verdict_labs(db_path: Path | str) -> dict[str, Any]:
    """Evaluate stored blood biomarkers with Lab Reference vs Preventive Optimum (C3-C4) + derived ratios."""
    conn = _open_ro(db_path)
    latest_by_marker: dict[str, dict[str, Any]] = {}
    if conn is not None:
        try:
            rows = conn.execute(
                """
                SELECT marker_key, collected_date, value, unit, lab_ref_low, lab_ref_high, source_label
                FROM body_lab_observations
                WHERE owner_confirmed = 1
                ORDER BY collected_date ASC, obs_id ASC
                """
            ).fetchall()
            for r in rows:
                mk = str(r["marker_key"])
                raw_val = float(r["value"])
                if not math.isfinite(raw_val) or raw_val < 0.0:
                    continue
                spec = LAB_SPECS.get(mk)
                raw_unit = str(r["unit"] or "").strip()
                norm_u = _norm_unit(raw_unit)
                conv_factor: float | None = None
                if spec is not None:
                    if norm_u == _norm_unit(spec["unit"]):
                        conv_factor = 1.0
                    elif norm_u in (spec.get("alt_units") or {}):
                        conv_factor = float(spec["alt_units"][norm_u])
                unit_matches_spec = conv_factor is not None
                val = raw_val * conv_factor if conv_factor is not None else raw_val
                eff_unit = str(spec["unit"]) if (spec is not None and unit_matches_spec) else raw_unit

                row_lo = float(r["lab_ref_low"]) if r["lab_ref_low"] is not None else None
                row_hi = float(r["lab_ref_high"]) if r["lab_ref_high"] is not None else None
                if row_lo is not None and not math.isfinite(row_lo):
                    row_lo = None
                elif row_lo is not None and conv_factor is not None:
                    row_lo = row_lo * conv_factor
                if row_hi is not None and not math.isfinite(row_hi):
                    row_hi = None
                elif row_hi is not None and conv_factor is not None:
                    row_hi = row_hi * conv_factor
                ref_lo = row_lo if row_lo is not None else (spec["lab_low"] if unit_matches_spec else None)
                ref_hi = row_hi if row_hi is not None else (spec["lab_high"] if unit_matches_spec else None)

                if ref_lo is None and ref_hi is None:
                    lab_verdict = "unverified_unit"
                elif ref_lo is not None and val < ref_lo:
                    lab_verdict = "below_lab_ref"
                elif ref_hi is not None and val > ref_hi:
                    lab_verdict = "above_lab_ref"
                else:
                    lab_verdict = "within_lab_ref"

                if spec is None:
                    opt_verdict = "unmapped"
                elif not unit_matches_spec:
                    opt_verdict = "unit_mismatch_needs_review"
                elif val < spec["opt_low"]:
                    opt_verdict = "below_optimum"
                elif val > spec["opt_high"]:
                    opt_verdict = "above_optimum"
                else:
                    opt_verdict = "within_optimum"

                latest_by_marker[mk] = {
                    "marker_key": mk,
                    "label": spec["label"] if spec else mk,
                    "collected_date": str(r["collected_date"]),
                    "value": round(val, 3),
                    "unit": eff_unit,
                    "raw_value": round(raw_val, 3),
                    "raw_unit": raw_unit,
                    "unit_matches_canonical": unit_matches_spec,
                    "lab_verdict": lab_verdict,
                    "optimum_verdict": opt_verdict,
                    "evidence_level": "C3",
                    "source_label": str(r["source_label"]),
                }
        finally:
            conn.close()

    derived: dict[str, Any] = {}
    glu = latest_by_marker.get("fasting_glucose")
    ins = latest_by_marker.get("fasting_insulin")
    if glu and ins and glu["unit_matches_canonical"] and ins["unit_matches_canonical"]:
        homa = round((glu["value"] * ins["value"]) / 22.5, 2)
        if math.isfinite(homa):
            derived["homa_ir"] = {"value": homa, "optimum_max": 1.8, "evidence_level": "C3"}
    tg = latest_by_marker.get("triglycerides")
    hdl = latest_by_marker.get("hdl_cholesterol")
    if tg and hdl and tg["unit_matches_canonical"] and hdl["unit_matches_canonical"] and hdl["value"] > 0:
        ratio = round(tg["value"] / hdl["value"], 2)
        if math.isfinite(ratio):
            derived["tg_hdl_ratio"] = {"value": ratio, "optimum_max": 1.0, "evidence_level": "C3"}
    tc = latest_by_marker.get("total_cholesterol")
    if tc and hdl and tc["unit_matches_canonical"] and hdl["unit_matches_canonical"]:
        non_hdl = round(tc["value"] - hdl["value"], 2)
        if math.isfinite(non_hdl):
            derived["non_hdl_mmol_l"] = {"value": non_hdl, "optimum_max": 3.4, "evidence_level": "C3"}

    return {
        "contract_id": CORE_CONTRACT_ID,
        "not_a_diagnosis": True,
        "markers": sorted(latest_by_marker.values(), key=lambda x: x["marker_key"]),
        "derived_ratios": derived,
    }


def evaluate_r01q_trials(db_path: Path | str) -> list[dict[str, Any]]:
    """Summarize R-01Q N-of-1 trials preserving planned != performed != skipped (`skipped != 0`)."""
    conn = _open_ro(db_path)
    if conn is None:
        return []
    out: list[dict[str, Any]] = []
    try:
        trials = conn.execute("SELECT * FROM research_trials ORDER BY started_date DESC, trial_id ASC").fetchall()
        for t in trials:
            cases = conn.execute(
                "SELECT planned_arm, execution_status, outcome_score FROM research_trial_cases WHERE trial_id = ?",
                (t["trial_id"],),
            ).fetchall()
            performed_scores: dict[str, list[float]] = defaultdict(list)
            performed_cnt = 0
            skipped_cnt = 0
            for c in cases:
                st = str(c["execution_status"])
                if st == "performed":
                    performed_cnt += 1
                    if c["outcome_score"] is not None:
                        sc_val = float(c["outcome_score"])
                        if math.isfinite(sc_val):
                            performed_scores[str(c["planned_arm"])].append(sc_val)
                elif st == "skipped":
                    skipped_cnt += 1
            arm_medians = {
                arm: round(float(median(vals)), 2) for arm, vals in sorted(performed_scores.items()) if vals
            }
            out.append(
                {
                    "trial_id": str(t["trial_id"]),
                    "question": str(t["question"]),
                    "status": str(t["status"]),
                    "planned_days": int(t["duration_days"]),
                    "performed_cases": performed_cnt,
                    "skipped_cases": skipped_cnt,
                    "arm_outcome_medians": arm_medians,
                    "verdict": "tentative_difference" if len(arm_medians) >= 2 and performed_cnt >= 6 else "insufficient",
                    "evidence_level": "C2",
                }
            )
    finally:
        conn.close()
    return out


def get_demo_today_snapshot(
    db_path: Path | str,
    *,
    target_date: str,
    config: YamirConfig | None = None,
) -> dict[str, Any]:
    """Build a complete Today snapshot honoring strict selected-day freshness and device separation."""
    ref_d = validate_iso_date(target_date)
    ref_iso = ref_d.isoformat()
    cfg = config or YamirConfig.from_env(db_path=db_path)
    solar = compute_solar_day(
        ref_d,
        lat=cfg.lat,
        lon=cfg.lon,
        tz_offset_minutes=cfg.tz_offset_minutes,
        location_label=cfg.location_label,
    )
    baselines_pkg = compute_a033_baselines(db_path, target_date=ref_iso)
    baselines = baselines_pkg["baselines"]

    conn = _open_ro(db_path)
    day_metrics: dict[str, dict[str, float]] = defaultdict(dict)
    env_rooms: dict[str, dict[str, float]] = defaultdict(dict)
    day_events: list[dict[str, Any]] = []
    recent_sleep: dict[str, dict[str, float]] = defaultdict(dict)
    radar_count = 0
    if conn is not None:
        try:
            for r in conn.execute(
                """
                SELECT date, value, source_id FROM health_daily_metrics
                WHERE metric_name = 'sleep_duration_minutes' AND date >= ? AND date <= ?
                  AND value IS NOT NULL AND value > 0
                ORDER BY date ASC, available_at ASC, source_id ASC
                """,
                ((ref_d - timedelta(days=6)).isoformat(), ref_iso),
            ).fetchall():
                sv = float(r["value"])
                if math.isfinite(sv) and sv > 0:
                    recent_sleep[str(r["date"])][str(r["source_id"])] = sv
            for r in conn.execute(
                """
                SELECT metric_name, value, source_id
                FROM health_daily_metrics
                WHERE date = ? AND value IS NOT NULL AND value > 0
                ORDER BY available_at ASC, source_id ASC
                """,
                (ref_iso,),
            ).fetchall():
                val = float(r["value"])
                if math.isfinite(val) and val > 0:
                    day_metrics[str(r["metric_name"])][str(r["source_id"])] = val

            for r in conn.execute(
                """
                SELECT room, sensor_kind, value_num
                FROM environment_snapshots
                WHERE date = ? AND value_num IS NOT NULL
                ORDER BY observed_at ASC
                """,
                (ref_iso,),
            ).fetchall():
                val_num = float(r["value_num"])
                if math.isfinite(val_num):
                    env_rooms[str(r["room"])][str(r["sensor_kind"])] = val_num

            for r in conn.execute(
                "SELECT event_id, start_local, end_local, title, category, source FROM yamir_day_events WHERE date = ? ORDER BY start_local ASC",
                (ref_iso,),
            ).fetchall():
                day_events.append(dict(r))

            row_rad = conn.execute("SELECT COUNT(*) AS cnt FROM science_radar_items").fetchone()
            radar_count = int(row_rad["cnt"] or 0) if row_rad else 0
        finally:
            conn.close()

    cards: list[dict[str, Any]] = []
    for metric_key in ("sleep_duration_minutes", "hrv_avg_ms", "resting_heart_rate_bpm", "steps"):
        src_map = day_metrics.get(metric_key) or {}
        base = baselines[metric_key]
        if not src_map:
            cards.append(
                {
                    "metric": metric_key,
                    "value": None,
                    "source_id": None,
                    "secondary_sources": {},
                    "status": "missing",
                    "position": "missing",
                    "baseline": base,
                }
            )
            continue
        primary_src = (
            base["source_id"]
            if base["status"] == "eligible" and base["source_id"] in src_map
            else min(src_map.keys(), key=lambda s: (_source_rank(s), s))
        )
        val = src_map[primary_src]
        secondary = {s: v for s, v in sorted(src_map.items()) if s != primary_src}
        if base["status"] != "eligible":
            pos = "abstention"
        elif base["source_id"] != primary_src:
            pos = "source_mismatch"
        elif val < base["p10"]:
            pos = "below_corridor"
        elif val > base["p90"]:
            pos = "above_corridor"
        else:
            pos = "in_corridor"
        cards.append(
            {
                "metric": metric_key,
                "value": round(val, 2),
                "source_id": primary_src,
                "secondary_sources": secondary,
                "status": "observed",
                "position": pos,
                "baseline": base,
            }
        )

    slp_base = baselines["sleep_duration_minutes"]
    corridor_h = (max(3.0, min(12.0, slp_base["p10"] / 60.0)), max(3.0, min(12.0, slp_base["p90"] / 60.0))) if slp_base["status"] == "eligible" and slp_base["p10"] and slp_base["p90"] else (6.0, 8.5)
    all_srcs = {s for sm in recent_sleep.values() for s in sm}
    slp_src = (
        slp_base["source_id"]
        if slp_base["source_id"] in all_srcs
        else (min(all_srcs, key=lambda s: (_source_rank(s), s)) if all_srcs else None)
    )
    sleep_end_assumed = 7.0
    sleep_eps: list[dict[str, Any]] = []
    for off in range(6, -1, -1):
        d_s = (ref_d - timedelta(days=off)).isoformat()
        val_m = (recent_sleep.get(d_s) or {}).get(slp_src) if slp_src else None
        if val_m is not None:
            dur_h = min(14.0, max(1.0, val_m / 60.0))
            sleep_eps.append({"date": d_s, "sleep_start_hour": round((sleep_end_assumed - dur_h) % 24.0, 3), "sleep_end_hour": sleep_end_assumed, "status": "observed"})
        else:
            sleep_eps.append({"date": d_s, "sleep_start_hour": None, "sleep_end_hour": None, "status": "missing"})
    bio_summary = {
        "sleep_pressure": simulate_borbely_sleep_pressure(sleep_eps, corridor_sleep_hours=corridor_h),
        "circadian": simulate_fjk99_circadian(solar_days=[solar] * 3),
        "caffeine_cutoff_local": compute_caffeine_pk([], eval_hours=(9.0, 14.0, 23.0))["recommended_cutoff_local"],
        "sleep_end_hour_assumed": sleep_end_assumed,
        "evidence_level": "C2",
        "not_a_diagnosis": True,
    }
    return {
        "ok": True,
        "contract_id": CORE_CONTRACT_ID,
        "date": ref_iso,
        "not_a_diagnosis": True,
        "solar": solar,
        "circadian_windows": build_adaptive_circadian_windows(solar),
        "biophysics": bio_summary,
        "metrics_cards": cards,
        "environment_rooms": dict(env_rooms),
        "day_events": day_events,
        "trials": evaluate_r01q_trials(db_path),
        "labs": evaluate_dual_verdict_labs(db_path),
        "science_radar_count": radar_count,
    }


def get_demo_timeline(
    db_path: Path | str,
    *,
    from_date: str,
    to_date: str,
) -> dict[str, Any]:
    """Return non-interpolated chronological daily series (`missing != 0`)."""
    start_d = validate_iso_date(from_date)
    end_d = validate_iso_date(to_date)
    if start_d > end_d:
        raise ValueError("from_date must be <= to_date")
    days_cnt = (end_d - start_d).days + 1
    if days_cnt > MAX_TIMELINE_DAYS:
        raise ValueError(f"Window exceeds {MAX_TIMELINE_DAYS} days")

    conn = _open_ro(db_path)
    by_day: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    if conn is not None:
        try:
            for r in conn.execute(
                """
                SELECT date, metric_name, value, source_id
                FROM health_daily_metrics
                WHERE date >= ? AND date <= ? AND value IS NOT NULL AND value > 0
                ORDER BY date ASC, available_at ASC, source_id ASC
                """,
                (start_d.isoformat(), end_d.isoformat()),
            ).fetchall():
                val = float(r["value"])
                if math.isfinite(val) and val > 0:
                    by_day[str(r["date"])][str(r["metric_name"])][str(r["source_id"])] = val
        finally:
            conn.close()

    points: list[dict[str, Any]] = []
    cur = start_d
    while cur <= end_d:
        iso = cur.isoformat()
        day_m = by_day.get(iso) or {}
        row: dict[str, Any] = {"date": iso}
        for key, out_key in (
            ("sleep_duration_minutes", "sleep_minutes"),
            ("hrv_avg_ms", "hrv_avg_ms"),
            ("resting_heart_rate_bpm", "resting_hr_bpm"),
            ("steps", "steps"),
        ):
            smap = day_m.get(key) or {}
            if not smap:
                row[out_key] = None
            else:
                best = min(smap.keys(), key=lambda s: (_source_rank(s), s))
                row[out_key] = round(smap[best], 2)
        points.append(row)
        cur += timedelta(days=1)

    return {
        "ok": True,
        "contract_id": CORE_CONTRACT_ID,
        "from": start_d.isoformat(),
        "to": end_d.isoformat(),
        "days_in_window": days_cnt,
        "interpolation": "none",
        "not_a_diagnosis": True,
        "points": points,
    }
