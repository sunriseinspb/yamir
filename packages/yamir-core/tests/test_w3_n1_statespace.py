"""Tests for Wave W3: N-of-1 state-space engine, synoptic clustering, integrations, and EXP-3."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import random
import sqlite3
from statistics import median
import sys
import tempfile
import time
import unittest

from yamir_core import cluster_synoptic_episodes, evaluate_n1_statespace
from yamir_core.n1_statespace import _fit_grid_point, _mix_q

_ANTI_NOCEBO = {"readiness_score", "fatigue_pct", "recovery_score", "bad_day_warning"}


def _assert_no_nocebo(tc: unittest.TestCase, obj: object) -> None:
    if isinstance(obj, dict):
        tc.assertFalse(_ANTI_NOCEBO & set(obj.keys()), f"Anti-nocebo key leaked: {_ANTI_NOCEBO & set(obj.keys())}")
        for v in obj.values(): _assert_no_nocebo(tc, v)
    elif isinstance(obj, list):
        for v in obj: _assert_no_nocebo(tc, v)


def _mk_series(rng: random.Random, beta_dir: float, beta_carry: float = 0.0, sigma_u: float = 0.65) -> tuple[list[dict], bool]:
    n, start = rng.randint(14, 28), date(2026, 11, 1)
    cyc_start, u, prev_x = rng.randint(3, max(3, n - 5)), 0.0, 0.0
    blk, phase = rng.choice([2, 3]), rng.choice([0, 1])
    cases, act_s, cmp_s = [], [], []
    for t in range(n):
        arm = "action" if ((t // blk) + phase) % 2 == 0 else "comparison"
        is_cyc = cyc_start <= t < cyc_start + 3
        delta_hpa = -20.0 if is_cyc else rng.gauss(0.0, 2.0)
        u = 0.40 * u + rng.gauss(0.0, sigma_u)
        x_dir = 0.5 if arm == "action" else -0.5
        y = max(1.0, min(5.0, 3.0 + beta_dir * x_dir + beta_carry * prev_x + 0.35 * (delta_hpa / 10.0) + u + rng.gauss(0.0, 0.15)))
        if rng.random() < 0.20:
            status, score, prev_x = "skipped", None, 0.0
        else:
            status, score, prev_x = "performed", round(y, 2), x_dir
            (act_s if arm == "action" else cmp_s).append(score)
        cases.append({"case_date": (start + timedelta(days=t)).isoformat(), "planned_arm": arm, "execution_status": status, "outcome_score": score, "synoptic_episode_id": "syn-drop-001" if is_cyc else None, "pressure_delta_24h": round(delta_hpa, 2)})
    return cases, (len(act_s) >= 3 and len(cmp_s) >= 3 and abs(median(act_s) - median(cmp_s)) >= 0.5)


class TestW3N1StateSpace(unittest.TestCase):
    def test_validation_and_empty(self) -> None:
        empty = evaluate_n1_statespace([])
        self.assertEqual(empty["verdict"], "insufficient")
        self.assertEqual(empty["personal_evidence_level"], "C1")
        self.assertEqual(empty["kalman_missing_skips"], 0)
        self.assertTrue(empty["not_a_diagnosis"])
        _assert_no_nocebo(self, empty)
        for bad in (True, 0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                cluster_synoptic_episodes([], drop_threshold_hpa=bad)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                evaluate_n1_statespace([], rope_half_width=bad)  # type: ignore[arg-type]
        for bad_int in (True, 0, 1.5):
            with self.assertRaises(ValueError):
                evaluate_n1_statespace([], min_eligible_cases=bad_int)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            evaluate_n1_statespace([], rho_grid=(1.0,))
        with self.assertRaises(ValueError):
            evaluate_n1_statespace([], q_ratio_grid=(-0.1,))

    def test_missing_days_never_zero_filled(self) -> None:
        start = date(2026, 12, 1)
        cases = []
        for t in range(14):
            d = (start + timedelta(days=t)).isoformat()
            arm = "action" if t % 2 == 0 else "comparison"
            if t == 2:
                cases.append({"case_date": d, "planned_arm": arm, "execution_status": "skipped", "outcome_score": None})
            elif t == 5:
                cases.append({"case_date": d, "planned_arm": arm, "execution_status": "partial", "outcome_score": 1.0})
            elif t == 7:
                cases.append({"case_date": d, "planned_arm": arm, "execution_status": "planned", "outcome_score": None})
            elif t == 9:
                cases.append({"case_date": d, "planned_arm": arm, "execution_status": "performed", "outcome_score": True})
            elif t == 11:
                continue  # calendar gap
            else:
                score = 4.6 if arm == "action" else 3.2
                cases.append({"case_date": d, "planned_arm": arm, "execution_status": "performed", "outcome_score": score})
        # Duplicate date prefers performed scored case
        cases.append({"case_date": start.isoformat(), "planned_arm": "action", "execution_status": "skipped", "outcome_score": None})
        res = evaluate_n1_statespace(cases)
        self.assertEqual(res["calendar_days"], 14)
        self.assertEqual(res["n_obs"], 9)
        self.assertEqual(res["kalman_missing_skips"], 5)
        self.assertGreater(res["beta_direct_mean"], 0.7)
        self.assertEqual(res["per_protocol_vs_itt"]["skipped_count"], 1)
        self.assertEqual(res["per_protocol_vs_itt"]["partial_or_not_comparable_count"], 1)
        self.assertEqual(res["per_protocol_vs_itt"]["planned_count"], 1)
        self.assertEqual(res["per_protocol_vs_itt"]["missing_outcome_count"], 1)
        self.assertTrue(res["not_a_diagnosis"])
        self.assertLessEqual(res["cri_95"][0], res["cri_89"][0])
        self.assertLessEqual(res["cri_89"][0], res["beta_direct_mean"])
        self.assertLessEqual(res["beta_direct_mean"], res["cri_89"][1])
        self.assertLessEqual(res["cri_89"][1], res["cri_95"][1])
        self.assertLess(abs(sum(w["weight"] for w in res["bma_weights"]) - 1.0), 1e-6)
        # Direct K_t=0 invariance: removing skipped day (t=2) leaves posterior and skips identical
        res_no_skip = evaluate_n1_statespace([c for c in cases if c["case_date"] != (start + timedelta(days=2)).isoformat()])
        self.assertEqual((res_no_skip["beta_direct_mean"], res_no_skip["cri_89"], res_no_skip["cri_95"], res_no_skip["kalman_missing_skips"]), (res["beta_direct_mean"], res["cri_89"], res["cri_95"], res["kalman_missing_skips"]))
        # _mix_q weight renormalization: dropped <1e-3 tail mass must not skew upper quantile
        lb = math.lgamma(5.5) - math.lgamma(5.0) - math.lgamma(0.5)
        self.assertAlmostEqual(_mix_q([(0.95, 0.0, 1.0, 10.0), *([(0.0005, 0.0, 1.0, 10.0)] * 100)], 0.975, lb), _mix_q([(1.0, 0.0, 1.0, 10.0)], 0.975, lb), delta=2e-3)
        # Performed day with missing outcome still propagates actual arm (+/-0.5) to next day's x_carry
        carry_cases = [
            {"case_date": (start + timedelta(days=t)).isoformat(), "planned_arm": "action" if t % 2 == 0 else "comparison",
             "execution_status": "performed", "outcome_score": None if t in (1, 5) else (4.0 if t % 2 == 0 else 2.5),
             "pressure_delta_24h": None if t in (2, 6) else (-10.0 if t == 3 else 0.5)}
            for t in range(10)
        ]
        self.assertEqual(evaluate_n1_statespace(carry_cases)["n_obs"], 8)
        # Direct K_t=0 invariance check on missing observation
        y_seq = [1.0, None, None, -1.0, 1.0]
        x_cols = [[1.0] * 5, [0.5, -0.5, 0.5, -0.5, 0.5], [0.0, 0.5, -0.5, 0.5, -0.5]]
        _, _, _, _, skips = _fit_grid_point(y_seq, x_cols, 0.4, 0.02, [0.25, 1.0, 1.0], math.log(0.25))
        self.assertEqual(skips, 2)
        _assert_no_nocebo(self, res)

    def test_carryover_detection(self) -> None:
        start = date(2026, 12, 1)
        cases = []
        prev_x = 0.0
        for t in range(20):
            arm = "action" if (t // 2) % 2 == 0 else "comparison"
            x_dir = 0.5 if arm == "action" else -0.5
            score = round(3.0 + 0.4 * x_dir + 1.4 * prev_x, 2)
            prev_x = x_dir
            cases.append({"case_date": (start + timedelta(days=t)).isoformat(), "planned_arm": arm, "execution_status": "performed", "outcome_score": score})
        res = evaluate_n1_statespace(cases)
        self.assertTrue(res["carryover_warning"])
        self.assertEqual(res["design_recommendation"], "switch_to_aabb_blocks")
        self.assertGreater(res["beta_carry_mean"], 0.6)
        _assert_no_nocebo(self, res)

    def test_synoptic_episode_clustering(self) -> None:
        t0 = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
        recs: list[dict] = []
        # Stable baseline then continuous 50h drop: 1019.7 -> 999.9 hPa (every 6h)
        for h, p in [(0, 1019.7), (6, 1019.7), (12, 1019.7), (18, 1019.7), (24, 1012.0), (30, 1009.0), (36, 1006.0), (42, 1003.0), (48, 1000.5), (50, 999.9)]:
            recs.append({"observed_at": (t0 + timedelta(hours=h)).isoformat().replace("+00:00", "Z"), "pressure_hpa": p})
        # Plateau >= 48h, then 2nd drop front starting 48h after last flagged point (h=50 -> h=98)
        for h, p in [(74, 1015.0), (80, 1015.0), (98, 1005.0), (104, 1002.0)]:
            recs.append({"ts": (t0 + timedelta(hours=h)).isoformat(), "pressure_hpa": p})
        # Invalid rows that must be skipped without zero-fill
        recs.extend([
            {"observed_at": (t0 + timedelta(hours=10)).isoformat(), "pressure_hpa": None},
            {"observed_at": (t0 + timedelta(hours=11)).isoformat(), "pressure_hpa": True},
            {"observed_at": (t0 + timedelta(hours=12)).isoformat(), "pressure_hpa": float("nan")},
            {"observed_at": "bad-ts", "pressure_hpa": 1000.0},
        ])
        out = cluster_synoptic_episodes(recs)
        # Drop #1 (h=24..50), opposite-direction rise (h=74, +15.1 hPa), Drop #2 (h=98..104)
        self.assertEqual(out["episode_count"], 3)
        self.assertEqual(out["drop_episodes"], 2)
        self.assertEqual(out["rise_episodes"], 1)
        self.assertEqual(out["skipped_records"], 4)
        self.assertLessEqual(out["episodes"][0]["peak_delta_24h"], -15.0)
        self.assertTrue(out["not_a_diagnosis"])
        # Civil date shift with tz_offset_minutes=180 (MSK) maps 22:00 UTC to next civil date
        msk_out = cluster_synoptic_episodes([
            {"observed_at": "2026-12-01T22:00:00Z", "pressure_hpa": 1020.0},
            {"observed_at": "2026-12-02T22:00:00Z", "pressure_hpa": 1010.0},
        ], tz_offset_minutes=180)
        self.assertIn("2026-12-03", msk_out["date_to_episode_id"])
        _assert_no_nocebo(self, out)

    def test_loo_sparse_and_unscored_episode_guards(self) -> None:
        start = date(2026, 12, 1)
        # 3 scored cases on days 0..2 and 1 scored case on day 60, no synoptic_episode_id.
        # Only 1 non-empty 3-day block leaves >= 2 scored observations when dropped -> must be None, not True / C3.
        sparse_cases = [
            {"case_date": (start + timedelta(days=0)).isoformat(), "planned_arm": "action", "execution_status": "performed", "outcome_score": 5.0},
            {"case_date": (start + timedelta(days=1)).isoformat(), "planned_arm": "comparison", "execution_status": "performed", "outcome_score": 1.0},
            {"case_date": (start + timedelta(days=2)).isoformat(), "planned_arm": "action", "execution_status": "performed", "outcome_score": 5.0},
            {"case_date": (start + timedelta(days=60)).isoformat(), "planned_arm": "comparison", "execution_status": "performed", "outcome_score": 1.0},
        ]
        res_sparse = evaluate_n1_statespace(sparse_cases, min_eligible_cases=4)
        self.assertIsNone(res_sparse["leave_one_episode_out_stable"])
        self.assertNotEqual(res_sparse["personal_evidence_level"], "C3")

        # Two synoptic_episode_id groups where one contains only skipped/unscored days -> must be None.
        ep_cases = [
            {"case_date": (start + timedelta(days=0)).isoformat(), "planned_arm": "action", "execution_status": "performed", "outcome_score": 4.8, "synoptic_episode_id": "syn-drop-001"},
            {"case_date": (start + timedelta(days=1)).isoformat(), "planned_arm": "comparison", "execution_status": "performed", "outcome_score": 2.0, "synoptic_episode_id": "syn-drop-001"},
            {"case_date": (start + timedelta(days=2)).isoformat(), "planned_arm": "action", "execution_status": "performed", "outcome_score": 4.9, "synoptic_episode_id": "syn-drop-001"},
            {"case_date": (start + timedelta(days=3)).isoformat(), "planned_arm": "comparison", "execution_status": "performed", "outcome_score": 1.9, "synoptic_episode_id": "syn-drop-001"},
            {"case_date": (start + timedelta(days=4)).isoformat(), "planned_arm": "action", "execution_status": "skipped", "outcome_score": None, "synoptic_episode_id": "syn-rise-001"},
            {"case_date": (start + timedelta(days=5)).isoformat(), "planned_arm": "comparison", "execution_status": "planned", "outcome_score": None, "synoptic_episode_id": "syn-rise-001"},
        ]
        res_ep = evaluate_n1_statespace(ep_cases, min_eligible_cases=4)
        self.assertIsNone(res_ep["leave_one_episode_out_stable"])
        self.assertNotEqual(res_ep["personal_evidence_level"], "C3")

    def test_synoptic_clustering_two_pointer_parity_and_speed(self) -> None:
        t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
        n_pts = 30 * 24 * 12  # 30 days at 5-minute intervals = 8,640 points
        recs = [
            {
                "observed_at": (t0 + timedelta(minutes=5 * k)).isoformat().replace("+00:00", "Z"),
                "pressure_hpa": round(1013.0 + 10.0 * math.sin(2.0 * math.pi * k / 576.0) - 6.0 * math.cos(2.0 * math.pi * k / 1440.0), 3),
            }
            for k in range(n_pts)
        ]

        # Brute-force reference matching the original trailing-26h scan semantics.
        pts = sorted(
            (datetime.fromisoformat(r["observed_at"].replace("Z", "+00:00")), float(r["pressure_hpa"]), datetime.fromisoformat(r["observed_at"].replace("Z", "+00:00")).date().isoformat())
            for r in recs
        )
        ref_date_to_delta: dict[str, float] = {}
        ref_flagged: list[tuple[datetime, str, float, str]] = []
        left = 0
        for i, (dt, hpa, d_iso) in enumerate(pts):
            while left < i and (dt - pts[left][0]).total_seconds() > 93600.0:
                left += 1
            best_delta, best_err = None, float("inf")
            for j in range(left, i):
                age_s = (dt - pts[j][0]).total_seconds()
                if 79200.0 <= age_s <= 93600.0 and (err := abs(age_s - 86400.0)) < best_err:
                    best_err, best_delta = err, hpa - pts[j][1]
            if best_delta is None:
                continue
            if d_iso not in ref_date_to_delta or abs(best_delta) > abs(ref_date_to_delta[d_iso]):
                ref_date_to_delta[d_iso] = round(best_delta, 2)
            if best_delta <= -6.0:
                ref_flagged.append((dt, "drop", best_delta, d_iso))
            elif best_delta >= 6.0:
                ref_flagged.append((dt, "rise", best_delta, d_iso))
        ref_eps: list[dict] = []
        ref_date_to_ep: dict[str, str] = {}
        cur = None
        last_dt = None
        for dt, direction, delta, d_iso in ref_flagged:
            if cur and last_dt and cur["direction"] == direction and (dt - last_dt).total_seconds() < 36.0 * 3600.0:
                cur["end_at"] = dt.isoformat(); cur["point_count"] += 1
                if abs(delta) > abs(cur["peak_delta_24h"]): cur["peak_delta_24h"] = delta
                if d_iso not in cur["dates"]: cur["dates"].append(d_iso)
            else:
                cur = {"episode_id": f"syn-{direction}-{len(ref_eps) + 1:03d}", "direction": direction, "start_at": dt.isoformat(), "end_at": dt.isoformat(), "peak_delta_24h": delta, "dates": [d_iso], "point_count": 1}
                ref_eps.append(cur)
            last_dt = dt
        for ep in ref_eps:
            ep["dates"] = sorted(ep["dates"]); ep["peak_delta_24h"] = round(ep["peak_delta_24h"], 2)
            for d_iso in ep["dates"]: ref_date_to_ep[d_iso] = ep["episode_id"]

        t_start = time.perf_counter()
        out = cluster_synoptic_episodes(recs)
        elapsed_ms = (time.perf_counter() - t_start) * 1000.0
        print(f"\nSynoptic 8640-pt clustering elapsed={elapsed_ms:.2f}ms episodes={out['episode_count']}")

        self.assertEqual(out["episodes"], ref_eps)
        self.assertEqual(out["date_to_episode_id"], ref_date_to_ep)
        self.assertEqual(out["date_to_delta_24h"], ref_date_to_delta)
        self.assertGreater(out["episode_count"], 0)
        self.assertLess(elapsed_ms, 5000.0)

    def test_exp3_monte_carlo_calibration(self) -> None:
        rng = random.Random(20261220)
        t0 = time.perf_counter()
        null_flat_fp = null_ss_fp = null_ss_c3 = alt_tp = 0
        for _ in range(500):
            cases, ffp = _mk_series(rng, 0.0)
            if ffp:
                null_flat_fp += 1
            r = evaluate_n1_statespace(cases)
            if r["verdict"] == "tentative_difference":
                null_ss_fp += 1
            if r["personal_evidence_level"] == "C3":
                null_ss_c3 += 1
        for _ in range(500):
            cases, _ = _mk_series(rng, 1.2)
            if evaluate_n1_statespace(cases)["verdict"] == "tentative_difference":
                alt_tp += 1
        elapsed = time.perf_counter() - t0
        carry_rng = random.Random(20261221)
        carry_hits = sum(1 for _ in range(100) if evaluate_n1_statespace(_mk_series(carry_rng, 0.8, beta_carry=1.0)[0])["carryover_warning"])
        print(
            f"\nEXP-3: elapsed={elapsed:.2f}s null_flat_fp={null_flat_fp/500:.3f} "
            f"null_ss_fp={null_ss_fp/500:.3f} null_ss_c3={null_ss_c3/500:.3f} "
            f"alt_power={alt_tp/500:.3f} carry_det={carry_hits/100:.2f}"
        )
        self.assertGreaterEqual(null_flat_fp / 500, 0.12)
        self.assertLessEqual(null_ss_fp / 500, 0.06)
        self.assertLessEqual(null_ss_c3 / 500, 0.02)
        self.assertGreaterEqual(alt_tp / 500, 0.40)
        self.assertGreaterEqual(carry_hits / 100, 0.50)
        self.assertLess(elapsed, 30.0)


if __name__ == "__main__":
    unittest.main()
