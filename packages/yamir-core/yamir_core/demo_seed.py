"""Deterministic 35-day synthetic demo database generator for YAMIR Core (MIT, zero real data)."""
from __future__ import annotations
from datetime import timedelta
import hashlib, os, sqlite3
from pathlib import Path
from typing import Any
from .engine import init_yamir_schema, validate_iso_date

DEFAULT_DEMO_ANCHOR_DATE, DEMO_SPAN_DAYS = "2026-12-07", 35


def _dk(parts: str) -> str:
    return hashlib.sha256(parts.encode("utf-8")).hexdigest()


def seed_hub_demo_extras(db_path: Path | str, *, anchor_date: str = DEFAULT_DEMO_ANCHOR_DATE, locale: str = "ru") -> int:  # noqa: ARG001
    """Seed 5 diagnostic `cognitive_assessments` (`pvt_60s` 334 ms vs 248 ms baseline, `dsst_60s`, `go_no_go_60s`)."""
    anchor, p = validate_iso_date(anchor_date), Path(db_path)
    if p.is_symlink() or (p.parent.is_symlink() and not (p.parent == Path("/tmp") and os.readlink(p.parent) in ("private/tmp", "/private/tmp"))) or Path(f"{p}-wal").is_symlink() or Path(f"{p}-shm").is_symlink():
        raise ValueError(f"Refusing symlink database path: {p}")
    conn = sqlite3.connect(str(p), timeout=5.0)
    rows = (
        (0, "pvt_60s", "07:45:00Z", 334.0, "ms", '{"protocol_version":"pvt_lite_v1","median_rt_ms":334.0,"lapses_count":2,"false_starts":0,"trials_count":18,"duration_sec":60}'),
        (1, "pvt_60s", "07:45:00Z", 248.0, "ms", '{"protocol_version":"pvt_lite_v1","median_rt_ms":248.0,"lapses_count":0,"false_starts":0,"trials_count":18,"duration_sec":60}'),
        (2, "pvt_60s", "07:45:00Z", 244.0, "ms", '{"protocol_version":"pvt_lite_v1","median_rt_ms":244.0,"lapses_count":0,"false_starts":0,"trials_count":18,"duration_sec":60}'),
        (1, "dsst_60s", "08:10:00Z", 38.0, "correct", '{"protocol_version":"dsst_lite_v1","correct_count":38,"errors_count":1,"trials_count":39,"accuracy_pct":97.4,"duration_sec":60}'),
        (0, "go_no_go_60s", "11:20:00Z", 92.0, "%", '{"protocol_version":"go_no_go_v1","trials_count":25,"correct_count":23,"false_alarms":1,"misses":1,"median_rt_ms":338.0,"duration_sec":60}'),
    )
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS cognitive_assessments (assessment_id TEXT PRIMARY KEY, date TEXT NOT NULL, kind TEXT NOT NULL, measured_at TEXT NOT NULL, linked_session_id TEXT, linked_trial_id TEXT, primary_score REAL NOT NULL, primary_unit TEXT NOT NULL, metrics_json TEXT NOT NULL DEFAULT '{}', source_id TEXT NOT NULL, recorded_at TEXT NOT NULL)")
        for off, kind, t_sfx, score, unit, m_json in rows:
            d_iso = (anchor - timedelta(days=off)).isoformat()
            conn.execute("INSERT OR REPLACE INTO cognitive_assessments VALUES (?, ?, ?, ?, NULL, NULL, ?, ?, ?, 'yamir_hub', ?)", (f"demo-cog-{kind}-{d_iso}", d_iso, kind, f"{d_iso}T{t_sfx}", score, unit, m_json, f"{d_iso}T{t_sfx}"))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return len(rows)


def seed_demo_database(db_path: Path | str, *, anchor_date: str = DEFAULT_DEMO_ANCHOR_DATE, locale: str = "ru") -> dict[str, Any]:
    """Generate a realistic 35-day synthetic dataset demonstrating every YAMIR invariant."""
    is_en, anchor = str(locale or "ru").strip().lower().startswith("en"), validate_iso_date(anchor_date)
    start_d, gap_day, spike2_day = anchor - timedelta(days=DEMO_SPAN_DAYS - 1), anchor - timedelta(days=3), anchor - timedelta(days=4)
    resolved = init_yamir_schema(db_path)
    conn, metric_rows = sqlite3.connect(str(resolved), timeout=5.0), 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        for idx in range(DEMO_SPAN_DAYS):
            cur = start_d + timedelta(days=idx)
            if cur == gap_day:
                continue
            d_iso, avail, is_spike = cur.isoformat(), f"{cur.isoformat()}T07:00:00Z", cur in (anchor, spike2_day)
            daily_specs: list[tuple[str, float, str, str, str]] = [
                ("sleep_duration_minutes", 355.0 if is_spike else 435.0 + ((idx * 11) % 31), "min", "wearable_watch", "Demo Watch"),
                ("hrv_avg_ms", 34.0 if is_spike else 48.0 + ((idx * 5) % 7), "ms", "wearable_watch", "Demo Watch"),
                ("resting_heart_rate_bpm", 62.0 if is_spike else 55.0 + (idx % 4), "bpm", "wearable_watch", "Demo Watch"),
                ("steps", 7600.0 + ((idx * 389) % 3200), "count", "wearable_watch", "Demo Watch"),
                ("steps", 7200.0 + ((idx * 313) % 2800), "count", "oura_ring", "Demo Smart Ring"),
            ]
            if idx >= DEMO_SPAN_DAYS - 7:
                daily_specs.append(("steps", 4900.0 + ((idx * 211) % 1800), "count", "phone_pedometer", "Demo Phone"))
            if idx % 2 == 0 or cur == anchor:
                daily_specs.append(("weight_kg", 78.2 - idx * 0.03 + ((idx % 3) - 1) * 0.08, "kg", "withings_scale", "Demo Scale"))
            if idx % 5 == 0 or cur in (anchor, anchor - timedelta(days=2)):
                daily_specs.extend((("blood_pressure_systolic_mmhg", 118.0 + (idx % 5), "mmHg", "omron_bp", "Demo BP Monitor"), ("blood_pressure_diastolic_mmhg", 76.0 + (idx % 4), "mmHg", "omron_bp", "Demo BP Monitor")))
            for metric, val, unit, src_id, dev_name in daily_specs:
                conn.execute("INSERT OR REPLACE INTO health_daily_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'demo_seed')", (_dk(f"demo|{src_id}|{metric}|{d_iso}"), d_iso, metric, round(val, 2), unit, src_id, dev_name, avail, avail))
                metric_rows += 1
        for e_off in range(14):
            ed = anchor - timedelta(days=e_off)
            if ed == gap_day:
                continue
            ed_iso, ed_spike = ed.isoformat(), ed in (anchor, spike2_day)
            bed_co2 = 1380.0 if ed == anchor else (1340.0 if ed == spike2_day else 590.0 + ((e_off * 19) % 90))
            for room, kind, eid, val_num, unit, env_ts in (("bedroom", "co2", "sensor.demo_bedroom_co2", bed_co2, "ppm", f"{ed_iso}T03:20:00Z"), ("bedroom", "co2", "sensor.demo_bedroom_co2", bed_co2, "ppm", f"{ed_iso}T06:20:00Z"), ("bedroom", "co2", "sensor.demo_bedroom_co2", 640.0, "ppm", f"{ed_iso}T07:55:00Z"), ("bedroom", "temperature", "sensor.demo_bedroom_temp", 21.4 if ed_spike else 19.4, "°C", f"{ed_iso}T06:20:00Z"), ("bedroom", "humidity", "sensor.demo_bedroom_humidity", 37.0 if ed_spike else 45.0, "%", f"{ed_iso}T06:20:00Z"), ("living_room", "temperature", "sensor.demo_living_temp", 21.2, "°C", f"{ed_iso}T09:00:00Z"), ("living_room", "pm25", "sensor.demo_living_pm25", 4.0, "µg/m³", f"{ed_iso}T09:00:00Z"), ("living_room", "co2", "sensor.demo_living_co2", 620.0 + (e_off % 4) * 15.0, "ppm", f"{ed_iso}T09:00:00Z")):
                conn.execute("INSERT OR REPLACE INTO environment_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'demo_sensor')", (_dk(f"env|{env_ts}|{room}|{kind}")[:24], env_ts, ed_iso, room, kind, eid, val_num, str(val_num), unit))
        for s_idx, offset in enumerate((0, 2, 5), start=1):
            sd = (anchor - timedelta(days=offset)).isoformat()
            conn.execute("INSERT OR REPLACE INTO muse_sessions (session_id, date, device, label, started_at, ended_at, duration_seconds, eeg_coverage_pct, optics_coverage_pct) VALUES (?, ?, 'Demo EEG Headband', 'deep_focus', ?, ?, ?, ?, ?)", (f"demo-eeg-{s_idx}", sd, f"{sd}T10:00:00Z", f"{sd}T10:45:00Z", 2700.0, 88.5 + s_idx, 92.0))
        lab_date = (anchor - timedelta(days=12)).isoformat()
        for mk, val, unit, lo, hi in (("ferritin", 38.0, "ng/mL", 20.0, 250.0), ("vitamin_d_25oh", 34.0, "ng/mL", 30.0, 100.0), ("fasting_glucose", 4.9, "mmol/L", 3.9, 5.9), ("fasting_insulin", 6.2, "uIU/mL", 2.6, 24.9), ("triglycerides", 1.05, "mmol/L", 0.0, 1.7), ("hdl_cholesterol", 1.45, "mmol/L", 1.0, 2.5), ("total_cholesterol", 4.6, "mmol/L", 3.0, 5.2)):
            conn.execute("INSERT OR REPLACE INTO body_lab_observations (obs_id, marker_key, collected_date, value, unit, lab_ref_low, lab_ref_high, source_label, owner_confirmed) VALUES (?, ?, ?, ?, ?, ?, ?, 'Demo Synthetic Panel', 1)", (f"demo-lab-{mk}", mk, lab_date, val, unit, lo, hi))
        int_specs = ((("demo-int-1", "Magnesium Glycinate", "supplement", "200 mg", "evening"), ("demo-int-2", "Morning Outdoor Walk", "habit", "20 min", "morning")) if is_en else (("demo-int-1", "Магния бисглицинат", "supplement", "200 мг", "evening"), ("demo-int-2", "Утренняя прогулка на свете", "habit", "20 мин", "morning")))
        for iid, name, kind, dosage, sched in int_specs:
            conn.execute("INSERT OR REPLACE INTO body_interventions (intervention_id, name, kind, dosage, schedule, status, started_date, ended_date) VALUES (?, ?, ?, ?, ?, 'active', ?, NULL)", (iid, name, kind, dosage, sched, (anchor - timedelta(days=20)).isoformat()))
        tr_q, tr_a, tr_b = (("Does warm dim lighting 90 minutes before bed improve next-morning clarity?", "Switch to warm dim lights 90 min before bed", "Usual indoor lighting") if is_en else ("Улучшает ли тёплый приглушённый свет за 90 минут до сна утреннюю ясность?", "Тёплый приглушённый свет за 90 мин до сна", "Обычное вечернее освещение"))
        conn.execute("INSERT OR REPLACE INTO research_trials (trial_id, question, planned_action, comparison_condition, status, started_date, duration_days) VALUES ('demo-trial-light', ?, ?, ?, 'active', ?, 14)", (tr_q, tr_a, tr_b, (anchor - timedelta(days=8)).isoformat()))
        for offset, arm, status, score in ((7, "A", "performed", 4.0), (6, "A", "performed", 5.0), (5, "A", "performed", 4.0), (4, "B", "performed", 3.0), (3, "B", "skipped", None), (2, "B", "performed", 3.0), (1, "B", "performed", 2.0)):
            cd = (anchor - timedelta(days=offset)).isoformat()
            conn.execute("INSERT OR REPLACE INTO research_trial_cases (case_id, trial_id, case_date, planned_arm, execution_status, outcome_score) VALUES (?, 'demo-trial-light', ?, ?, ?, ?)", (f"demo-case-{cd}", cd, arm, status, score))
        for ext_id, topic, title, bucket, grade, lim in (("DEMO:001", "circadian", "Morning bright light and circadian phase stability", "verified_science", "C4", "Healthy adult cohorts"), ("DEMO:002", "indoor_air", "Bedroom ventilation, CO2 levels, and sleep efficiency", "verified_science", "C3", "Short multi-night crossover"), ("DEMO:003", "hrv", "Paced breathing effects on nocturnal HRV recovery", "emerging_pilot", "C2", "Small sample pilot"), ("DEMO:004", "eeg", "Wearable dry-electrode EEG markers of cognitive fatigue", "emerging_pilot", "C2", "Task-specific calibration")):
            conn.execute("INSERT OR REPLACE INTO science_radar_items (external_id, source_db, topic, title, published_date, bucket, evidence_level, limitations) VALUES (?, 'demo_catalog', ?, ?, ?, ?, ?, ?)", (ext_id, topic, title, (anchor - timedelta(days=10)).isoformat(), bucket, grade, lim))
        ev_specs = ((("demo-ev-1", "09:30", "11:00", "Deep focus block", "focus"), ("demo-ev-2", "13:00", "13:30", "Outdoor daylight walk", "habit"), ("demo-ev-3", "16:00", "16:45", "Planning review", "meeting")) if is_en else (("demo-ev-1", "09:30", "11:00", "Глубокий фокус-блок", "focus"), ("demo-ev-2", "13:00", "13:30", "Дневная прогулка на свете", "habit"), ("demo-ev-3", "16:00", "16:45", "Обзор планирования", "meeting")))
        for eid, st_t, en_t, title, cat in ev_specs:
            conn.execute("INSERT OR REPLACE INTO yamir_day_events (event_id, date, start_local, end_local, title, category, source) VALUES (?, ?, ?, ?, ?, ?, 'demo')", (eid, anchor.isoformat(), st_t, en_t, title, cat))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    cog_rows = seed_hub_demo_extras(resolved, anchor_date=anchor.isoformat(), locale="en" if is_en else "ru")
    return {"ok": True, "db_path": str(resolved), "anchor_date": anchor.isoformat(), "locale": "en" if is_en else "ru", "span_days": DEMO_SPAN_DAYS, "intentional_gap_date": gap_day.isoformat(), "metric_rows_inserted": metric_rows, "cognitive_rows_inserted": cog_rows, "synthetic_demo_only": True}
