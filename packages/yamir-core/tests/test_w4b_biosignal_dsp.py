"""Deterministic W4b tests: MBLL+SCR, frontal PPG, IMU/Resp/BCG, multimodal REM/N2 & EXP-1."""
from __future__ import annotations

import json, math, random, sqlite3, sys, time, unittest
from pathlib import Path

def _legacy_classify_muse_epoch(mj: dict[str, object]) -> str | None:
    if not mj.get("windows"):
        return None
    d, c, e = mj.get("delta_raw_pct"), mj.get("aperiodic_chi_mean"), mj.get("engagement_mean")
    if (isinstance(e, (int, float)) and e >= 0.85) or (isinstance(c, (int, float)) and c < 1.0 and (d is None or (isinstance(d, (int, float)) and d < 35.0))):
        return "wake"
    if isinstance(d, (int, float)) and d >= 45.0 and (c is None or (isinstance(c, (int, float)) and c >= 1.40)) and (e is None or (isinstance(e, (int, float)) and e <= 0.45)):
        return "deep_n3"
    return "light_rem"


from yamir_core import (
    compute_fnirs_mbll_scr, extract_frontal_ppg_features,
    extract_imu_posture_resp_bcg, score_sleep_epoch_multimodal,
)

FORBIDDEN_KEYS = {"readiness_score", "fatigue_pct", "recovery_score", "bad_day_warning"}

def _pearson(xs: list[float], ys: list[float]) -> float:
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx, dy = math.sqrt(sum((x - mx) ** 2 for x in xs)), math.sqrt(sum((y - my) ** 2 for y in ys))
    return num / (dx * dy) if dx > 0 and dy > 0 else 0.0

def _std(xs: list[float]) -> float:
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))

def _assert_no_anti_nocebo(tc: unittest.TestCase, obj: object) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            tc.assertNotIn(k, FORBIDDEN_KEYS); _assert_no_anti_nocebo(tc, v)
    elif isinstance(obj, (list, tuple)):
        for x in obj: _assert_no_anti_nocebo(tc, x)

def _synth_mbll_rows(preset: str, *, fs: float = 64.0, dur_s: float = 40.0, amb_outer: float = 0.0, amb_inner: float = 0.0) -> tuple[list[list[float | None]], list[float]]:
    i0, e_o730, e_r730, e_o850, e_r850, d730, d850 = 1000.0, 0.41, 1.30, 1.06, 0.69, 6.5, 5.5
    truth_cort: list[float] = []
    rows: list[list[float | None]] = []
    for k in range(int(fs * dur_s)):
        t = k / fs
        mayer = 0.015 * math.sin(2.0 * math.pi * 0.10 * t)
        cort_o2, cort_r = (0.008, -0.002) if (15.0 <= t < 30.0) else (0.0, 0.0)
        truth_cort.append(cort_o2)
        scalp_o2, scalp_r = mayer, -0.2 * mayer
        if preset == "p1035":
            o730 = i0 * math.exp(-(e_o730 * scalp_o2 + e_r730 * scalp_r) * 1.0 * d730)
            o850 = i0 * math.exp(-(e_o850 * scalp_o2 + e_r850 * scalp_r) * 1.0 * d850)
            rows.append([o730, o730, o850, o850]); continue
        out_o2, out_r = cort_o2 + 2.4 * scalp_o2, cort_r + 2.4 * scalp_r
        o730 = i0 * math.exp(-(e_o730 * out_o2 + e_r730 * out_r) * 3.0 * d730) + amb_outer
        o850 = i0 * math.exp(-(e_o850 * out_o2 + e_r850 * out_r) * 3.0 * d850) + amb_outer
        in730 = i0 * math.exp(-(e_o730 * scalp_o2 + e_r730 * scalp_r) * 1.0 * d730) + amb_inner
        in850 = i0 * math.exp(-(e_o850 * scalp_o2 + e_r850 * scalp_r) * 1.0 * d850) + amb_inner
        base: list[float | None] = [o730, o730, o850, o850, in730, in730, in850, in850]
        rows.append(base + [0.0, 0.0, amb_outer, amb_outer, 0.0, 0.0, amb_inner, amb_inner] if preset in ("p1041", "p1031") else base)
    return rows, truth_cort

def _synth_ppg(fs: float = 64.0, dur_s: float = 20.0, hr_bpm: float = 60.0, dip_beats: tuple[int, ...] = ()) -> list[float | None]:
    period, out = 60.0 / hr_bpm, []
    for k in range(int(fs * dur_s)):
        t = k / fs
        phase = (t % period) / period
        amp = 0.03 * (0.65 if int(t // period) in dip_beats else 1.0)
        pulse = amp * (math.exp(-((phase - 0.22) / 0.06) ** 2) + 0.35 * math.exp(-((phase - 0.45) / 0.09) ** 2))
        out.append(1000.0 * math.exp(-pulse))
    return out

def _synth_imu(*, fs: float = 52.0, dur_s: float = 40.0, gravity: tuple[float, float, float] = (-1.0, 0.0, 0.0), resp_hz: float = 0.25, resp_jitter: list[float] | None = None, bcg_hz: float = 1.0) -> list[list[float]]:
    gx, gy, gz = gravity
    breath_times, tt, idx = [], 1.0, 0
    while resp_jitter and tt < dur_s:
        breath_times.append(tt); tt += resp_jitter[idx % len(resp_jitter)]; idx += 1
    rows = []
    for k in range(int(fs * dur_s)):
        t = k / fs
        resp = sum(0.04 * math.exp(-((t - bt) / 0.45) ** 2) for bt in breath_times if abs(t - bt) < 2.0) if breath_times else 0.04 * math.sin(2.0 * math.pi * resp_hz * t)
        bcg = 0.025 * math.exp(-((((t * bcg_hz) % 1.0) - 0.25) / 0.045) ** 2)
        rows.append([gx + resp + bcg, gy, gz])
    return rows

class TestW4bBiosignalDsp(unittest.TestCase):
    def test_mbll_scr_p1033_p1041_p1035_p1021(self) -> None:
        rows, truth = _synth_mbll_rows("p1033")
        raw_out = compute_fnirs_mbll_scr([[r[0], r[1], r[2], r[3]] for r in rows], preset="p1035")
        self.assertFalse(raw_out["fnirs_cortical_valid"])
        res = compute_fnirs_mbll_scr(rows, preset="p1033")
        self.assertEqual((res["status"], res["fnirs_cortical_valid"], res["channel_role"]), ("ok", True, "cortical_scr"))
        cort = [float(x) for x in res["delta_hbo2_cort"]]
        self.assertGreaterEqual(_pearson(cort, truth), 0.90)
        self.assertLess(_std([c - tr for c, tr in zip(cort, truth)]), 0.004)
        self.assertTrue(res["not_a_diagnosis"])

        rows_amb, truth_amb = _synth_mbll_rows("p1041", amb_outer=250.0, amb_inner=120.0)
        res_amb = compute_fnirs_mbll_scr(rows_amb, preset="p1041")
        self.assertEqual((res_amb["status"], res_amb["fnirs_cortical_valid"]), ("ok", True))
        self.assertGreaterEqual(_pearson([float(x) for x in res_amb["delta_hbo2_cort"]], truth_amb), 0.90)

        rows_35, _ = _synth_mbll_rows("p1035")
        res_35 = compute_fnirs_mbll_scr(rows_35, preset="p1035")
        self.assertEqual((res_35["fnirs_cortical_valid"], res_35["channel_role"]), (False, "scalp_vasomotor_proxy"))
        self.assertIsNone(res_35["delta_hbo2_cort"]); self.assertIsNone(res_35["delta_hbr_cort"]); self.assertIsNone(res_35["mean_delta_hbo2_cort"])
        self.assertIsNotNone(res_35["scalp_hbo2_proxy"])

        res_21 = compute_fnirs_mbll_scr([], preset="p1021")
        self.assertEqual((res_21["status"], res_21["fnirs_cortical_valid"]), ("no_optics", False))
        # P2 C.1: I <= 0 and I - I_amb <= 0 map to None (no +20.7 dOD clamp spike)
        rows_neg = [list(r) for r in rows_amb]
        rows_neg[500][0], rows_neg[500][1] = 0.0, -5.0  # outer 730 <= 0
        rows_neg[501][2], rows_neg[501][3] = 100.0, 100.0  # < amb_outer=250 -> I - I_amb <= 0
        res_neg = compute_fnirs_mbll_scr(rows_neg, preset="p1041")
        self.assertIsNone(res_neg["delta_hbo2_cort"][500]); self.assertIsNone(res_neg["delta_hbo2_cort"][501])
        self.assertGreaterEqual(_pearson([float(x) for i, x in enumerate(res_neg["delta_hbo2_cort"]) if x is not None], [truth_amb[i] for i, x in enumerate(res_neg["delta_hbo2_cort"]) if x is not None]), 0.90)
        for obj in (res, res_amb, res_35, res_21, res_neg): _assert_no_anti_nocebo(self, obj)

    def test_ppg_64hz_hr_and_pwa_drops_and_gates(self) -> None:
        ppg = _synth_ppg(dip_beats=(4, 9, 14))
        res = extract_frontal_ppg_features(ppg, sample_rate_hz=64.0)
        self.assertEqual(res["status"], "ok")
        self.assertLessEqual(abs(res["hr_bpm"] - 60.0), 2.5)
        self.assertGreaterEqual(res["pwa_drop_events"], 2)
        self.assertIsNotNone(res["rmssd_ms"]); self.assertTrue(res["not_a_diagnosis"])
        self.assertEqual(extract_frontal_ppg_features(ppg, stillness_ok=False)["status"], "gated_out")
        self.assertEqual(extract_frontal_ppg_features(ppg, contact_ok=False)["status"], "gated_out")
        # P2 C.2: RMSSD never diffs across a None gap between two segments of different HR (60 vs 90 bpm)
        ppg_gap = _synth_ppg(dur_s=10.0, hr_bpm=60.0) + [None] * 64 + _synth_ppg(dur_s=10.0, hr_bpm=90.0)
        res_gap = extract_frontal_ppg_features(ppg_gap, sample_rate_hz=64.0)
        self.assertEqual(res_gap["status"], "ok")
        self.assertLess(res_gap["rmssd_ms"], 30.0)
        _assert_no_anti_nocebo(self, res)

    def test_imu_posture_resp_and_head_bcg_no_optics(self) -> None:
        imu_n2 = _synth_imu(gravity=(-1.0, 0.0, 0.0), resp_hz=0.25, bcg_hz=1.0)
        r_n2 = extract_imu_posture_resp_bcg(imu_n2, sample_rate_hz=52.0)
        self.assertEqual((r_n2["status"], r_n2["posture"]), ("ok", "supine"))
        self.assertLessEqual(abs(r_n2["resp_rate_bpm"] - 15.0), 2.0)
        self.assertLessEqual(abs(r_n2["bcg_hr_bpm"] - 60.0), 4.0)

        imu_rem = _synth_imu(gravity=(0.0, -1.0, 0.0), resp_jitter=[2.6, 5.4, 2.8, 6.2, 3.0], bcg_hz=1.0)
        r_rem = extract_imu_posture_resp_bcg(imu_rem, sample_rate_hz=52.0)
        self.assertEqual(r_rem["posture"], "left_side")
        self.assertGreater(r_rem["rr_cv"], r_n2["rr_cv"])
        self.assertEqual(extract_imu_posture_resp_bcg(imu_n2, stillness_ok=False)["status"], "motion_gated")
        # P2 C.3: IMU splits invalid rows into contiguous segments (no cross-gap stitching)
        imu_gap = _synth_imu(dur_s=15.0, resp_hz=0.25, bcg_hz=1.0) + [[None, None, None]] * 52 + _synth_imu(dur_s=15.0, resp_hz=0.25, bcg_hz=1.0)
        r_ig = extract_imu_posture_resp_bcg(imu_gap, sample_rate_hz=52.0)
        self.assertEqual(r_ig["status"], "ok"); self.assertLessEqual(abs(r_ig["resp_rate_bpm"] - 15.0), 2.5)
        imu_frag = [[-1.0, 0.0, 0.0] if i % 60 != 59 else [None, None, None] for i in range(600)]
        self.assertEqual(extract_imu_posture_resp_bcg(imu_frag, sample_rate_hz=52.0)["status"], "motion_gated")
        _assert_no_anti_nocebo(self, r_n2)

    def test_fnirs_mbll_scr_stillness_mask_excludes_masked_spikes(self) -> None:
        rows, _ = _synth_mbll_rows("p1033", fs=64.0, dur_s=40.0)
        n = len(rows)
        tail_start = n - 320
        mask = [i < tail_start for i in range(n)]
        spiked = [list(r) for r in rows]
        for i in range(tail_start, n):
            spiked[i][0] = spiked[i][1] = 10.0
            spiked[i][2] = spiked[i][3] = 5000.0
        res = compute_fnirs_mbll_scr(spiked, preset="p1033", sample_rate_hz=64.0, stillness_mask=mask)
        self.assertEqual((res["status"], res["fnirs_cortical_valid"], res["channel_role"]), ("ok", True, "cortical_scr"))
        self.assertEqual(len(res["delta_hbo2_cort"]), n)
        self.assertEqual(len(res["delta_hbr_cort"]), n)
        unmasked_o2 = [v for i, v in enumerate(res["delta_hbo2_cort"]) if v is not None and mask[i]]
        all_o2 = [v for v in res["delta_hbo2_cort"] if v is not None]
        self.assertAlmostEqual(res["mean_delta_hbo2_cort"], round(sum(unmasked_o2) / len(unmasked_o2), 8), places=8)
        self.assertGreater(abs(res["mean_delta_hbo2_cort"] - (sum(all_o2) / len(all_o2))), 1e-3)
        _assert_no_anti_nocebo(self, res)

    def test_imu_30s_52hz_performance_and_accuracy(self) -> None:
        imu = _synth_imu(fs=52.0, dur_s=30.0, gravity=(-1.0, 0.0, 0.0), resp_hz=0.25, bcg_hz=1.0)
        self.assertEqual(len(imu), 1560)
        t0 = time.perf_counter()
        res = extract_imu_posture_resp_bcg(imu, sample_rate_hz=52.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        print(f"\n[IMU-OPT] n={len(imu)} elapsed_ms={elapsed_ms:.3f}")
        self.assertEqual((res["status"], res["posture"]), ("ok", "supine"))
        self.assertLessEqual(abs(res["resp_rate_bpm"] - 15.0), 2.0)
        self.assertLessEqual(abs(res["bcg_hr_bpm"] - 60.0), 4.0)
        self.assertLess(elapsed_ms, 50.0)
        _assert_no_anti_nocebo(self, res)

    def test_exp1_paired_p1035_vs_p1033_benchmark(self) -> None:
        rng, t0, n_epochs = random.Random(20261220), time.perf_counter(), 240
        tp = fp = fn = n2_rem_ok = n2_rem_tot = amb_abstain = amb_tot = legacy_rem = p1035_violations = 0
        for _ in range(n_epochs):
            kind = rng.choice(("n2", "rem", "amb", "n3"))
            if kind == "n3":
                feat = {"windows": 60, "delta_raw_pct": rng.uniform(50, 68), "aperiodic_chi": rng.uniform(1.5, 1.85), "engagement": rng.uniform(0.28, 0.40), "eog_corr_af7_af8": rng.uniform(0.55, 0.85), "resp_rr_cv": rng.uniform(0.05, 0.10), "fnirs_cortical_valid": True, "delta_hbo2_cort": rng.uniform(-0.2, 0.0)}
            elif kind == "n2":
                feat = {"windows": 60, "delta_raw_pct": rng.uniform(31, 40), "aperiodic_chi": rng.uniform(1.08, 1.32), "engagement": rng.uniform(0.48, 0.62), "eog_corr_af7_af8": rng.uniform(0.52, 0.80), "spindle_burst_rate": rng.uniform(1.6, 3.2), "emg_high_ratio": rng.uniform(0.15, 0.25), "resp_rr_cv": rng.uniform(0.05, 0.11), "ppg_pwa_drop_ratio": rng.uniform(0.0, 0.05), "fnirs_cortical_valid": True, "delta_hbo2_cort": rng.uniform(-0.3, -0.02)}
            elif kind == "rem":
                feat = {"windows": 60, "delta_raw_pct": rng.uniform(30, 39), "aperiodic_chi": rng.uniform(1.05, 1.30), "engagement": rng.uniform(0.48, 0.64), "eog_corr_af7_af8": rng.uniform(-0.88, -0.60), "eog_diff_common_ratio": rng.uniform(1.6, 2.8), "spindle_burst_rate": rng.uniform(0.0, 0.2), "emg_high_ratio": rng.uniform(0.04, 0.11), "resp_rr_cv": rng.uniform(0.20, 0.34), "ppg_pwa_drop_ratio": rng.uniform(0.22, 0.42), "fnirs_cortical_valid": True, "delta_hbo2_cort": rng.uniform(0.15, 0.60)}
            else:
                feat = {"windows": 60, "delta_raw_pct": rng.uniform(32, 39), "aperiodic_chi": rng.uniform(1.10, 1.30), "engagement": rng.uniform(0.50, 0.62), "eog_corr_af7_af8": rng.uniform(-0.20, 0.20), "spindle_burst_rate": rng.uniform(0.4, 0.7), "emg_high_ratio": None, "resp_rr_cv": rng.uniform(0.13, 0.16), "fnirs_cortical_valid": False, "delta_hbo2_cort": 0.9}
            if _legacy_classify_muse_epoch({"windows": 60, "delta_raw_pct": feat["delta_raw_pct"], "aperiodic_chi_mean": feat["aperiodic_chi"], "engagement_mean": feat["engagement"]}) == "rem":
                legacy_rem += 1
            pred33 = score_sleep_epoch_multimodal(feat)
            p_lbl = pred33["stage_label"]
            if kind == "rem" and p_lbl == "rem": tp += 1
            elif kind != "rem" and p_lbl == "rem": fp += 1
            elif kind == "rem" and p_lbl != "rem": fn += 1
            if kind in ("n2", "rem"):
                n2_rem_tot += 1
                n2_rem_ok += int((kind == "rem" and p_lbl == "rem") or (kind == "n2" and p_lbl == "n1_n2_light"))
            if kind == "amb":
                amb_tot += 1; amb_abstain += int(pred33["uncertain_light_rem"])
            pred35 = score_sleep_epoch_multimodal({**feat, "fnirs_cortical_valid": False, "delta_hbo2_cort": 50.0})
            p1035_violations += int(pred35["fnirs_cortical_valid"] or "fnirs_cortical" in pred35["cues_used"])
        elapsed = time.perf_counter() - t0
        rem_f1, sep, abstain = (2.0 * tp) / max(1, 2 * tp + fp + fn), n2_rem_ok / max(1, n2_rem_tot), amb_abstain / max(1, amb_tot)
        print(f"\n[EXP-1] epochs={n_epochs} legacy_rem={legacy_rem} rem_f1={rem_f1:.3f} n2_rem_sep={sep:.3f} abstain={abstain:.3f} p1035_violations={p1035_violations} time={elapsed:.4f}s")
        self.assertEqual((legacy_rem, p1035_violations), (0, 0))
        self.assertGreaterEqual(rem_f1, 0.80); self.assertGreaterEqual(sep, 0.80); self.assertGreaterEqual(abstain, 0.80)
        self.assertLess(elapsed, 2.0)

    def test_strict_validation_and_missing_not_zero(self) -> None:
        with self.assertRaises(ValueError): compute_fnirs_mbll_scr([], preset="p9999")
        with self.assertRaises(ValueError): compute_fnirs_mbll_scr([], preset="p1033", sample_rate_hz=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError): compute_fnirs_mbll_scr([[float("nan")] * 4], preset="p1035")
        with self.assertRaises(ValueError): extract_frontal_ppg_features([True, 1.0], sample_rate_hz=64.0)
        with self.assertRaises(ValueError): extract_frontal_ppg_features([1000.0] * 300, sample_rate_hz=0.0)
        with self.assertRaises(ValueError): extract_imu_posture_resp_bcg([[0, 0, 1]], sample_rate_hz=float("inf"))
        with self.assertRaises(ValueError): score_sleep_epoch_multimodal({}, entropy_abstain_threshold=True)  # type: ignore[arg-type]
        empty = score_sleep_epoch_multimodal({})
        self.assertEqual((empty["cues_used"], empty["stage_label"], empty["uncertain_light_rem"]), ([], "uncertain_light_rem", True))
        self.assertAlmostEqual(sum(empty["probabilities"].values()), 1.0, places=5)
        self.assertTrue(empty["not_a_diagnosis"])

if __name__ == "__main__":
    unittest.main()
