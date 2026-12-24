"""Standalone unit tests for MIT `yamir-core` (zero external or private dependencies)."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import unittest

from yamir_core import (
    DEFAULT_DEMO_ANCHOR_DATE,
    YamirConfig,
    compute_a033_baselines,
    compute_solar_day,
    evaluate_dual_verdict_labs,
    evaluate_r01q_trials,
    get_demo_timeline,
    get_demo_today_snapshot,
    init_yamir_schema,
    seed_demo_database,
)
from yamir_core.cli import build_demo_handler, create_demo_server


def _socketpair_http(handler_cls: type, method: str, path: str, *, host: str = "127.0.0.1") -> tuple[int, dict[str, str], bytes]:
    c_sock, s_sock = socket.socketpair()
    c_sock.settimeout(5.0)
    s_sock.settimeout(5.0)

    class _Stub:
        RequestHandlerClass = handler_cls

    def _serve() -> None:
        try:
            handler_cls(s_sock, ("127.0.0.1", 55555), _Stub())
        finally:
            try:
                s_sock.close()
            except OSError:
                pass

    th = threading.Thread(target=_serve, daemon=True)
    th.start()
    c_sock.sendall(f"{method} {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode("ascii"))
    chunks: list[bytes] = []
    while True:
        part = c_sock.recv(65536)
        if not part:
            break
        chunks.append(part)
    c_sock.close()
    th.join(timeout=5.0)
    raw = b"".join(chunks)
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("utf-8", errors="replace").split("\r\n")
    code = int(lines[0].split()[1])
    hdrs: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    return code, hdrs, body


def _socketpair_get(handler_cls: type, path: str) -> tuple[int, dict[str, str], bytes]:
    return _socketpair_http(handler_cls, "GET", path)


class TestYamirCoreMIT(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="yamir-core-mit-", dir="/tmp")
        self.db_path = Path(self._tmp.name) / "demo.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_35_day_synthetic_demo_invariants(self) -> None:
        seeded = seed_demo_database(self.db_path, anchor_date=DEFAULT_DEMO_ANCHOR_DATE)
        self.assertTrue(seeded["ok"])
        self.assertTrue(seeded["synthetic_demo_only"])
        self.assertEqual(seeded["span_days"], 35)
        gap_iso = seeded["intentional_gap_date"]

        # A-033 baselines must be eligible (>= 24/30) and exclude target_date
        base = compute_a033_baselines(self.db_path, target_date=DEFAULT_DEMO_ANCHOR_DATE)
        self.assertTrue(base["not_a_diagnosis"])
        for metric in ("sleep_duration_minutes", "hrv_avg_ms", "resting_heart_rate_bpm", "steps"):
            b = base["baselines"][metric]
            self.assertEqual(b["status"], "eligible")
            self.assertGreaterEqual(b["observed_days"], 24)
            self.assertEqual(b["source_id"], "wearable_watch")

        # Today snapshot: phone_pedometer kept in secondary_sources, NEVER summed into watch steps
        snap = get_demo_today_snapshot(self.db_path, target_date=DEFAULT_DEMO_ANCHOR_DATE)
        self.assertTrue(snap["not_a_diagnosis"])
        cards = {c["metric"]: c for c in snap["metrics_cards"]}
        self.assertEqual(cards["steps"]["source_id"], "wearable_watch")
        self.assertIn("phone_pedometer", cards["steps"]["secondary_sources"])

        # Intentional gap day must be strictly None (missing != 0) on both Today and Timeline
        gap_snap = get_demo_today_snapshot(self.db_path, target_date=gap_iso)
        for c in gap_snap["metrics_cards"]:
            self.assertIsNone(c["value"])
            self.assertEqual(c["status"], "missing")

        tl = get_demo_timeline(self.db_path, from_date="2026-11-28", to_date=DEFAULT_DEMO_ANCHOR_DATE)
        self.assertEqual(tl["interpolation"], "none")
        by_d = {p["date"]: p for p in tl["points"]}
        self.assertIsNone(by_d[gap_iso]["sleep_minutes"])
        self.assertIsNone(by_d[gap_iso]["steps"])

    def test_dual_verdict_labs_and_r01q_skipped_not_zero(self) -> None:
        seed_demo_database(self.db_path, anchor_date=DEFAULT_DEMO_ANCHOR_DATE)
        labs = evaluate_dual_verdict_labs(self.db_path)
        self.assertTrue(labs["not_a_diagnosis"])
        by_key = {m["marker_key"]: m for m in labs["markers"]}
        # Ferritin 38 is within lab ref (20..250) yet below preventive optimum (50..150)
        self.assertEqual(by_key["ferritin"]["lab_verdict"], "within_lab_ref")
        self.assertEqual(by_key["ferritin"]["optimum_verdict"], "below_optimum")
        self.assertIn("homa_ir", labs["derived_ratios"])
        self.assertIn("tg_hdl_ratio", labs["derived_ratios"])
        self.assertIn("non_hdl_mmol_l", labs["derived_ratios"])

        trials = evaluate_r01q_trials(self.db_path)
        self.assertEqual(len(trials), 1)
        t = trials[0]
        self.assertEqual(t["performed_cases"], 6)
        self.assertEqual(t["skipped_cases"], 1)
        self.assertEqual(t["verdict"], "tentative_difference")
        # Arm B has scores [3, 3, 2] -> median 3.0 (skipped day was NOT coerced to 0!)
        self.assertEqual(t["arm_outcome_medians"]["B"], 3.0)

    def test_solar_config_and_loopback_demo_server(self) -> None:
        solar = compute_solar_day(date(2026, 12, 7), lat=51.5074, lon=-0.1278, tz_offset_minutes=0, location_label="London")
        self.assertEqual(solar["polar_state"], "normal")
        self.assertIsNotNone(solar["sunrise_local"])
        self.assertIsNotNone(solar["sunset_local"])

        with self.assertRaises(ValueError):
            YamirConfig.from_env(db_path="../escape.db")
        with self.assertRaises(ValueError):
            create_demo_server(db_path=self.db_path, host="0.0.0.0", port=0)

        seed_demo_database(self.db_path, anchor_date=DEFAULT_DEMO_ANCHOR_DATE)
        handler_cls = build_demo_handler(db_path=self.db_path)

        code_api, hdrs_api, body_api = _socketpair_get(handler_cls, "/api/today")
        self.assertEqual(code_api, 200)
        self.assertEqual(hdrs_api.get("cache-control"), "no-store")
        self.assertEqual(hdrs_api.get("x-content-type-options"), "nosniff")
        parsed = json.loads(body_api.decode("utf-8"))
        self.assertTrue(parsed["ok"])
        self.assertTrue(parsed["not_a_diagnosis"])

        code_html, _, body_html = _socketpair_get(handler_cls, "/")
        self.assertEqual(code_html, 200)
        html = body_html.decode("utf-8")
        self.assertIn("YAMIR Core", html)
        self.assertNotIn("innerHTML", html)

        code_bad, _, _ = _socketpair_get(handler_cls, "/api/today?date=2026-02-31")
        self.assertEqual(code_bad, 400)

        # P2 #2 hardening: DNS-rebinding Host header rejected (403), unsupported method -> JSON 405, X-Frame-Options: DENY
        self.assertEqual(hdrs_api.get("x-frame-options"), "DENY")
        code_host, _, _ = _socketpair_http(handler_cls, "GET", "/api/today", host="evil.example")
        self.assertEqual(code_host, 403)
        code_post, _, body_post = _socketpair_http(handler_cls, "POST", "/api/today")
        self.assertEqual(code_post, 405)
        self.assertEqual(json.loads(body_post.decode("utf-8"))["error"], "method_not_allowed")

        # GH-2 + P2 #2 hardening: valid US Conventional mg/dL converts to canonical mmol/L; truly invalid unit fails closed
        import sqlite3
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                "UPDATE body_lab_observations SET value = 90.0, unit = 'mg/dL', lab_ref_low = 70.0, lab_ref_high = 99.0 WHERE marker_key = 'fasting_glucose'"
            )
            conn.execute(
                "INSERT INTO body_lab_observations VALUES ('neg-obs','ferritin','2099-01-01',-2.0,'ng/mL',20.0,250.0,'bad',1)"
            )
            conn.commit()
        finally:
            conn.close()
        labs_us = evaluate_dual_verdict_labs(self.db_path)
        glu_us = next(m for m in labs_us["markers"] if m["marker_key"] == "fasting_glucose")
        self.assertTrue(glu_us["unit_matches_canonical"])
        self.assertEqual((glu_us["unit"], glu_us["lab_verdict"], glu_us["optimum_verdict"]), ("mmol/L", "within_lab_ref", "within_optimum"))
        self.assertAlmostEqual(glu_us["value"], 4.995, delta=0.01)
        self.assertEqual((glu_us["raw_value"], glu_us["raw_unit"]), (90.0, "mg/dL"))
        self.assertIn("homa_ir", labs_us["derived_ratios"])
        self.assertGreater(next(m for m in labs_us["markers"] if m["marker_key"] == "ferritin")["value"], 0.0)

        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                "UPDATE body_lab_observations SET value = 90.0, unit = 'g/dL', lab_ref_low = NULL, lab_ref_high = NULL WHERE marker_key = 'fasting_glucose'"
            )
            conn.commit()
        finally:
            conn.close()
        labs_mm = evaluate_dual_verdict_labs(self.db_path)
        glu_mm = next(m for m in labs_mm["markers"] if m["marker_key"] == "fasting_glucose")
        self.assertFalse(glu_mm["unit_matches_canonical"])
        self.assertEqual(glu_mm["optimum_verdict"], "unit_mismatch_needs_review")
        self.assertEqual(glu_mm["lab_verdict"], "unverified_unit")
        self.assertNotIn("homa_ir", labs_mm["derived_ratios"])

    def test_sleep_pressure_and_primary_src_baseline_binding(self) -> None:
        target = date.fromisoformat(DEFAULT_DEMO_ANCHOR_DATE)

        def _insert_sleep(db_p: Path, rows: list[tuple[date, str, float]]) -> None:
            init_yamir_schema(db_p)
            conn = sqlite3.connect(str(db_p))
            try:
                for idx, (d_obj, src, val) in enumerate(rows):
                    d_iso = d_obj.isoformat()
                    ts = f"{d_iso}T08:00:00Z"
                    conn.execute(
                        "INSERT INTO health_daily_metrics VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (f"k-{idx}-{src}-{d_iso}", d_iso, "sleep_duration_minutes", val, "min", src, src, ts, ts, "dlv"),
                    )
                conn.commit()
            finally:
                conn.close()

        # 5 historical chest_strap rows in [target - 30, target - 7] + 7 recent wearable_watch rows in [target - 6, target]
        rows_5 = [(target - timedelta(days=30 - i), "chest_strap", 420.0) for i in range(5)]
        rows_5 += [(target - timedelta(days=i), "wearable_watch", 450.0) for i in range(7)]
        db_5 = Path(self._tmp.name) / "sleep_5.db"
        _insert_sleep(db_5, rows_5)
        snap_5 = get_demo_today_snapshot(db_5, target_date=DEFAULT_DEMO_ANCHOR_DATE)
        self.assertEqual(snap_5["biophysics"]["sleep_pressure"]["missing_nights"], 0)

        # 7 historical chest_strap rows strictly force slp_base["source_id"] == "chest_strap" (7 > 6 in A-033 window);
        # because chest_strap is absent in recent_sleep, sleep_pressure must fall back to wearable_watch (0 missing nights)
        rows_7 = [(target - timedelta(days=30 - i), "chest_strap", 420.0) for i in range(7)]
        rows_7 += [(target - timedelta(days=i), "wearable_watch", 450.0) for i in range(7)]
        db_7 = Path(self._tmp.name) / "sleep_7.db"
        _insert_sleep(db_7, rows_7)
        base_7 = compute_a033_baselines(db_7, target_date=DEFAULT_DEMO_ANCHOR_DATE)["baselines"]["sleep_duration_minutes"]
        self.assertEqual(base_7["source_id"], "chest_strap")
        self.assertEqual(base_7["status"], "abstention")
        snap_7 = get_demo_today_snapshot(db_7, target_date=DEFAULT_DEMO_ANCHOR_DATE)
        self.assertEqual(snap_7["biophysics"]["sleep_pressure"]["missing_nights"], 0)

        # Eligible higher-count baseline source present on target_date must not emit source_mismatch against itself
        rows_el = [(target - timedelta(days=30 - i), "chest_strap", 430.0) for i in range(24)]
        rows_el.append((target, "chest_strap", 430.0))
        rows_el += [(target - timedelta(days=i), "wearable_watch", 450.0) for i in range(7)]
        db_el = Path(self._tmp.name) / "sleep_el.db"
        _insert_sleep(db_el, rows_el)
        snap_el = get_demo_today_snapshot(db_el, target_date=DEFAULT_DEMO_ANCHOR_DATE)
        slp_card = next(c for c in snap_el["metrics_cards"] if c["metric"] == "sleep_duration_minutes")
        self.assertEqual(slp_card["source_id"], "chest_strap")
        self.assertEqual(slp_card["position"], "in_corridor")
        self.assertIn("wearable_watch", slp_card["secondary_sources"])


if __name__ == "__main__":
    unittest.main()
