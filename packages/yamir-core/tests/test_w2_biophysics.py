"""Wave W2 unit & EXP-2 benchmark tests for YAMIR 2.0 white-box biophysical ODE core."""
from __future__ import annotations

from datetime import date, timedelta
import math
from pathlib import Path
import tempfile
import time
import unittest

from yamir_core import (
    DEFAULT_BIOPHYSICS_PARAMS,
    DEFAULT_DEMO_ANCHOR_DATE,
    BiophysicsParams,
    calibrate_personal_biophysics,
    compute_caffeine_pk,
    compute_solar_day,
    fit_autonomic_hr_recovery,
    get_demo_today_snapshot,
    seed_demo_database,
    simulate_borbely_sleep_pressure,
    simulate_fjk99_circadian,
)
from yamir_core.biophysics import _caff_single, _step_exp

_FORBIDDEN_NOCEBO_KEYS = {"readiness_score", "fatigue_pct", "recovery_score", "bad_day_warning"}


def _assert_no_nocebo(testcase: unittest.TestCase, obj: object) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            testcase.assertNotIn(k, _FORBIDDEN_NOCEBO_KEYS)
            _assert_no_nocebo(testcase, v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _assert_no_nocebo(testcase, item)


def _make_35d_sleep_series(anchor: date = date(2026, 12, 7)) -> list[dict]:
    durs = [7.5, 6.2, 8.8, 5.8, 8.2, 7.0, 9.0]
    eps = []
    for i in range(35):
        d = (anchor - timedelta(days=34 - i)).isoformat()
        dur = durs[i % len(durs)]
        eps.append({"date": d, "sleep_start_hour": (7.0 - dur) % 24.0, "sleep_end_hour": 7.0, "status": "observed"})
    return eps


class TestW2Biophysics(unittest.TestCase):
    def test_params_validation_and_defaults(self) -> None:
        self.assertEqual(DEFAULT_BIOPHYSICS_PARAMS.tau_r, 18.2)
        self.assertEqual(DEFAULT_BIOPHYSICS_PARAMS.tau_d, 4.2)
        for bad in (
            {"tau_r": True}, {"tau_r": math.nan}, {"tau_r": math.inf}, {"tau_r": 11.9},
            {"tau_d": 7.1}, {"tau_c": 23.0}, {"caff_half_life_h": False}, {"tau_hrr_min": 0.4},
        ):
            with self.assertRaises(ValueError):
                BiophysicsParams(**bad)  # type: ignore[arg-type]

    def test_borbely_midnight_wrap_and_missing_cone(self) -> None:
        res_obs = simulate_borbely_sleep_pressure(
            [{"date": "2026-12-01", "sleep_start_hour": 23.5, "sleep_end_hour": 7.0, "status": "observed"}],
            s0=0.40,
        )
        self.assertTrue(res_obs["not_a_diagnosis"])
        self.assertEqual(res_obs["state_certainty"], "observed")
        self.assertEqual(res_obs["missing_nights"], 0)
        d0 = res_obs["days"][0]
        self.assertLess(d0["s_wake"], 0.40)
        self.assertGreater(d0["s_bed"], d0["s_wake"])
        self.assertAlmostEqual(d0["s_min"], d0["s_max"], places=4)
        _assert_no_nocebo(self, res_obs)

        # Missing night must widen [s_min, s_max] without substituting 0h sleep, then decay back to observed
        eps = [
            {"date": "2026-12-01", "sleep_start_hour": 23.0, "sleep_end_hour": 7.0, "status": "observed"},
            {"date": "2026-12-02", "sleep_start_hour": None, "sleep_end_hour": None, "status": "missing"},
            {"date": "2026-12-03", "sleep_start_hour": 23.0, "sleep_end_hour": 7.0, "status": "observed"},
            {"date": "2026-12-04", "sleep_start_hour": 23.0, "sleep_end_hour": 7.0, "status": "observed"},
        ]
        res_gap = simulate_borbely_sleep_pressure(eps, corridor_sleep_hours=(6.0, 8.5), s0=0.20)
        self.assertEqual(res_gap["missing_nights"], 1)
        gap_day = res_gap["days"][1]
        self.assertIsNone(gap_day["s_wake"])
        self.assertIsNone(gap_day["s_bed"])
        self.assertEqual(gap_day["state_certainty"], "uncertain_missing_sleep")
        self.assertGreaterEqual(gap_day["s_max"] - gap_day["s_min"], 0.04)
        # Verify missing != 0h sleep (24h pure wake from ~0.60 would exceed 0.89)
        s_all_nighter = 1.0 - (1.0 - res_gap["days"][0]["s_bed"]) * math.exp(-24.0 / 18.2)
        self.assertLess(gap_day["s_max"], s_all_nighter - 0.10)
        self.assertEqual(res_gap["days"][-1]["state_certainty"], "observed")
        self.assertEqual(res_gap["state_certainty"], "observed")

        with self.assertRaises(ValueError):
            simulate_borbely_sleep_pressure([], dt_minutes=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            simulate_borbely_sleep_pressure([], corridor_sleep_hours=(8.5, 6.0))
        with self.assertRaises(ValueError):
            simulate_borbely_sleep_pressure([], s0=1.2)

    def test_fjk99_spb_winter_white_nights_and_polar_states(self) -> None:
        winter = compute_solar_day(date(2026, 12, 21), lat=60.1699, lon=24.9384, tz_offset_minutes=120, location_label="Helsinki")
        summer = compute_solar_day(date(2026, 6, 21), lat=60.1699, lon=24.9384, tz_offset_minutes=120, location_label="Helsinki")
        r_win = simulate_fjk99_circadian(solar_days=[winter] * 3)
        r_sum = simulate_fjk99_circadian(solar_days=[summer] * 3)
        for r in (r_win, r_sum):
            self.assertTrue(r["not_a_diagnosis"])
            self.assertEqual(r["evidence_level"], "C2")
            self.assertEqual(r["proxy_disclaimer"], "C2 ODE proxy != lab DLMO")
            self.assertTrue(math.isfinite(r["cbt_min_hour"]))
            self.assertTrue(math.isfinite(r["dlmo_proxy_hour"]))
            self.assertIn("-", r["advance_window_local"])
            self.assertIn("-", r["delay_caution_local"])
            _assert_no_nocebo(self, r)
        self.assertNotEqual(r_win["cbt_min_hour"], r_sum["cbt_min_hour"])

        # Polar night & polar day must run without NaN
        for polar_state in ("polar_night", "polar_day"):
            rp = simulate_fjk99_circadian(solar_days=[{"polar_state": polar_state, "sunrise_minutes": None, "sunset_minutes": None}])
            self.assertTrue(math.isfinite(rp["cbt_min_hour"]))
            self.assertTrue(math.isfinite(rp["dlmo_proxy_hour"]))

        r_lux = simulate_fjk99_circadian(light_profile_lux=[0.0] * 96 + [2000.0] * 144 + [20.0] * 48, light_source="sensor_lux")
        self.assertEqual(r_lux["light_source"], "sensor_lux")
        with self.assertRaises(ValueError):
            simulate_fjk99_circadian()
        with self.assertRaises(ValueError):
            simulate_fjk99_circadian(light_profile_lux=[math.nan])

    def test_caffeine_pk_cutoff_and_singularity(self) -> None:
        res = compute_caffeine_pk(
            [{"hour": 9.0, "mg": 120.0}, {"hour": 16.0, "mg": 100.0}],
            eval_hours=(8.0, 10.0, 17.0, 23.0),
            bedtime_hour=23.0, target_bedtime_mg_cap=35.0, reference_cup_mg=100.0,
            sleep_pressure_s=0.65,
        )
        self.assertTrue(res["not_a_diagnosis"])
        self.assertEqual(res["trajectory"][0]["mg"], 0.0)
        self.assertGreater(res["bedtime_residual_mg"], 35.0)
        self.assertLess(res["trajectory"][2]["s_effective"], 0.65)
        cut = res["recommended_cutoff_hour"]
        self.assertIsNotNone(cut)
        self.assertLess(cut, 21.0)
        check_cut = compute_caffeine_pk([{"hour": cut, "mg": 100.0}], eval_hours=(23.0,), bedtime_hour=23.0)
        self.assertLessEqual(check_cut["bedtime_residual_mg"], 35.0)
        _assert_no_nocebo(self, res)

        # Equal ka == ke singularity branch must stay finite and non-negative
        k = math.log(2.0) / 0.35
        self.assertGreater(_caff_single(100.0, 0.5, k, k), 0.0)
        with self.assertRaises(ValueError):
            compute_caffeine_pk([{"hour": 9.0, "mg": -5.0}], eval_hours=(10.0,))

    def test_hr_recovery_sedentary_filter_and_fit(self) -> None:
        true_tau, hr_inf, d0 = 2.4, 58.0, 52.0
        samples = [
            {"t_min": t, "hr_bpm": hr_inf + d0 * math.exp(-t / true_tau), "steps": 0, "stillness_ok": True}
            for t in (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0)
        ] + [
            {"t_min": 1.2, "hr_bpm": 145.0, "steps": 12, "stillness_ok": True},
            {"t_min": 2.2, "hr_bpm": 130.0, "steps": 0, "stillness_ok": False},
            {"t_min": 3.2, "hr_bpm": 120.0, "steps": False, "stillness_ok": True},
        ]
        fit = fit_autonomic_hr_recovery(samples)
        self.assertTrue(fit["not_a_diagnosis"])
        self.assertEqual(fit["status"], "fitted")
        self.assertEqual(fit["clean_points"], 8)
        self.assertEqual(fit["rejected_motion_points"], 3)
        self.assertAlmostEqual(fit["tau_hrr_min"], true_tau, delta=0.15)
        self.assertGreater(fit["r_squared"], 0.999)
        _assert_no_nocebo(self, fit)

        low = fit_autonomic_hr_recovery(samples[:3])
        self.assertEqual(low["status"], "insufficient_sedentary_data")
        self.assertIsNone(low["tau_hrr_min"])

        rising = [{"t_min": float(i), "hr_bpm": 60.0 + i * 2.0, "steps": 0, "stillness_ok": True} for i in range(6)]
        self.assertEqual(fit_autonomic_hr_recovery(rising)["status"], "no_monotone_decay")

    def test_exp2_calibration_no_leakage_and_kill_criterion(self) -> None:
        eps = _make_35d_sleep_series()
        true_p = BiophysicsParams(tau_r=13.2, tau_d=2.8)
        sim = simulate_borbely_sleep_pressure(eps, params=true_p, s0=0.20)
        obs = [{**ep, "observed_outcome": d["s_bed"]} for ep, d in zip(eps, sim["days"])]

        cal1 = calibrate_personal_biophysics(obs)
        cal2 = calibrate_personal_biophysics(obs)
        self.assertEqual(cal1["params"], cal2["params"])  # deterministic Halton
        self.assertTrue(cal1["not_a_diagnosis"])
        self.assertTrue(cal1["nocebo_guarded"])
        self.assertTrue(cal1["calibration_active"])
        self.assertEqual(cal1["status"], "calibrated")
        self.assertGreaterEqual(cal1["mae_improvement_pct"], 10.0)
        self.assertLessEqual(cal1["rolling_mae_calibrated"], cal1["rolling_mae_prior"])
        self.assertLess(cal1["elapsed_ms"], 2000.0)
        self.assertEqual(set(cal1["credible_intervals_80"].keys()), {"tau_r", "tau_d"})
        for k, ci in cal1["credible_intervals_80"].items():
            self.assertTrue(ci[0] <= getattr(cal1["params"], k) <= ci[1], (k, getattr(cal1["params"], k), ci))
        pr = DEFAULT_BIOPHYSICS_PARAMS
        self.assertEqual((cal1["params"].tau_c, cal1["params"].caff_half_life_h, cal1["params"].tau_hrr_min), (pr.tau_c, pr.caff_half_life_h, pr.tau_hrr_min))
        self.assertLess(abs(cal1["params"].tau_r - true_p.tau_r), abs(pr.tau_r - true_p.tau_r))
        self.assertLess(abs(cal1["params"].tau_d - true_p.tau_d), abs(pr.tau_d - true_p.tau_d))
        _assert_no_nocebo(self, cal1)

        obs_pert = [dict(r) for r in obs]
        obs_pert[-1]["observed_outcome"] = 0.99
        cal_p = calibrate_personal_biophysics(obs_pert)
        self.assertEqual(cal1["residuals"][:-1], cal_p["residuals"][:-1])
        self.assertEqual(cal1["residuals"][-1]["pred_calibrated"], cal_p["residuals"][-1]["pred_calibrated"])
        self.assertEqual(cal1["residuals"][-1]["pred_prior"], cal_p["residuals"][-1]["pred_prior"])
        self.assertEqual(cal1["residuals"][-1]["pred_a033_p50"], cal_p["residuals"][-1]["pred_a033_p50"])

        flat_obs = [{**ep, "observed_outcome": 0.50 + (0.01 if i % 2 == 0 else -0.01)} for i, ep in enumerate(eps)]
        cal_kill = calibrate_personal_biophysics(flat_obs)
        self.assertFalse(cal_kill["calibration_active"])
        self.assertEqual(cal_kill["status"], "prior_kept_kill_criterion")
        self.assertEqual(cal_kill["params"], pr)
        for k, ci in cal_kill["credible_intervals_80"].items():
            self.assertTrue(ci[0] <= getattr(cal_kill["params"], k) <= ci[1])
        cal_short = calibrate_personal_biophysics(obs[:10])
        self.assertFalse(cal_short["calibration_active"])
        self.assertEqual(cal_short["params"], pr)

    def test_calibration_strict_validation_and_corridor(self) -> None:
        base_ep = {"date": "2026-12-01", "sleep_start_hour": 23.0, "sleep_end_hour": 7.0, "status": "observed", "observed_outcome": 0.55}
        for bad_kw in (
            {"min_observed_days": 14.0}, {"min_observed_days": True}, {"min_observed_days": 0},
            {"num_particles": 64.0}, {"num_particles": False}, {"num_particles": 15},
            {"corridor_sleep_hours": (0.0, 8.5)}, {"corridor_sleep_hours": (9.0, 6.0)},
            {"corridor_sleep_hours": (6.0, 18.5)}, {"corridor_sleep_hours": (math.nan, 8.5)},
        ):
            with self.assertRaises(ValueError):
                calibrate_personal_biophysics([base_ep], **bad_kw)  # type: ignore[arg-type]

        for bad_obs in (
            {**base_ep, "sleep_start_hour": 7.0, "sleep_end_hour": 7.0},  # 0.0h observed
            {**base_ep, "sleep_start_hour": 7.0, "sleep_end_hour": 2.0},  # 19.0h observed (> 18h)
            {**base_ep, "observed_outcome": -0.01},
            {**base_ep, "observed_outcome": 1.01},
            {**base_ep, "observed_outcome": math.nan},
            {**base_ep, "observed_outcome": True},
        ):
            with self.assertRaises(ValueError):
                calibrate_personal_biophysics([bad_obs])

        seq = [
            {"date": f"2026-12-0{i}", "sleep_start_hour": 23.0, "sleep_end_hour": 7.0, "status": "observed", "observed_outcome": 0.55}
            for i in range(1, 5)
        ] + [{"date": "2026-12-05", "sleep_start_hour": None, "sleep_end_hour": None, "status": "missing", "observed_outcome": 0.55}]
        cal_short_c = calibrate_personal_biophysics(seq, corridor_sleep_hours=(5.0, 6.0))
        cal_long_c = calibrate_personal_biophysics(seq, corridor_sleep_hours=(9.0, 10.0))
        self.assertGreater(cal_short_c["residuals"][-1]["pred_prior"], cal_long_c["residuals"][-1]["pred_prior"])
        self.assertGreater(cal_short_c["residuals"][-1]["pred_calibrated"], cal_long_c["residuals"][-1]["pred_calibrated"])

    def test_snapshot_integration_and_gap_iso(self) -> None:
        with tempfile.TemporaryDirectory(prefix="yamir-w2-", dir="/tmp") as td:
            db = Path(td) / "demo.db"
            seeded = seed_demo_database(db, anchor_date=DEFAULT_DEMO_ANCHOR_DATE)
            gap_iso = seeded["intentional_gap_date"]

            snap = get_demo_today_snapshot(db, target_date=DEFAULT_DEMO_ANCHOR_DATE)
            self.assertIn("biophysics", snap)
            bio = snap["biophysics"]
            self.assertTrue(bio["not_a_diagnosis"])
            self.assertEqual(bio["evidence_level"], "C2")
            self.assertEqual(bio["sleep_end_hour_assumed"], 7.0)
            self.assertIn("sleep_pressure", bio)
            self.assertIn("circadian", bio)
            expected_circ = simulate_fjk99_circadian(solar_days=[snap["solar"]] * 3)
            self.assertEqual(bio["circadian"], expected_circ)
            self.assertTrue(math.isfinite(bio["circadian"]["cbt_min_hour"]))
            self.assertTrue(math.isfinite(bio["circadian"]["dlmo_proxy_hour"]))
            self.assertIsNotNone(bio["caffeine_cutoff_local"])
            _assert_no_nocebo(self, bio)

            gap_snap = get_demo_today_snapshot(db, target_date=gap_iso)
            sp_gap = gap_snap["biophysics"]["sleep_pressure"]
            self.assertGreaterEqual(sp_gap["missing_nights"], 1)
            self.assertIsNone(sp_gap["days"][-1]["s_wake"])
            self.assertIsNone(sp_gap["days"][-1]["s_bed"])
            self.assertGreater(sp_gap["s_max"], sp_gap["s_min"])
            _assert_no_nocebo(self, gap_snap["biophysics"])

    def test_step_exp_closed_form_equivalence(self) -> None:
        def _ref_step_exp(s: float, duration_h: float, dt_h: float, tau: float, *, wake: bool) -> float:
            rem = max(0.0, duration_h)
            while rem > 1e-12:
                step = dt_h if rem > dt_h else rem
                d = math.exp(-step / tau)
                s = (1.0 - (1.0 - s) * d) if wake else (s * d)
                rem -= step
            return 0.0 if s < 0.0 else (1.0 if s > 1.0 else s)

        for wake, tau in ((False, 2.2), (False, 4.2), (True, 18.2), (True, 26.0)):
            for s in (0.0, 0.2, 0.5, 0.85, 1.0):
                for duration_h in (-1.0, 0.0, 1e-13, 0.25, 4.2, 7.5, 16.5, 24.0):
                    for dt_h in (1.0 / 60.0, 5.0 / 60.0, 15.0 / 60.0):
                        got = _step_exp(s, duration_h, dt_h, tau, wake=wake)
                        ref = _ref_step_exp(s, duration_h, dt_h, tau, wake=wake)
                        self.assertLess(
                            abs(got - ref),
                            1e-12,
                            f"mismatch for wake={wake}, tau={tau}, s={s}, dur={duration_h}, dt_h={dt_h}: {got} vs {ref}",
                        )

    def test_borbely_365d_speed_sanity(self) -> None:
        anchor = date(2026, 12, 7)
        durs = [7.5, 6.2, 8.8, 5.8, 8.2, 7.0, 9.0]
        eps = [
            {
                "date": (anchor - timedelta(days=364 - i)).isoformat(),
                "sleep_start_hour": (7.0 - durs[i % len(durs)]) % 24.0,
                "sleep_end_hour": 7.0,
                "status": "missing" if i % 30 == 15 else "observed",
            }
            for i in range(365)
        ]
        t0 = time.perf_counter()
        res = simulate_borbely_sleep_pressure(eps, dt_minutes=5.0, s0=0.20)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(len(res["days"]), 365)
        self.assertLess(elapsed_ms, 500.0)


if __name__ == "__main__":
    unittest.main()
