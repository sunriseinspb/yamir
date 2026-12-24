"""Deterministic pure-stdlib biosignal DSP for Muse S Athena (MBLL+SCR, PPG, IMU/Resp/BCG, REM/N2)."""
from __future__ import annotations

import math
from statistics import median
from typing import Any, Mapping, Sequence

from .biosignal_ring import MUSE_PRESET_SPECS

_E_O730, _E_R730, _E_O850, _E_R850 = 0.41, 1.30, 1.06, 0.69
_L_OUTER_CM, _L_INNER_CM, _DPF_730, _DPF_850, _MIN_I = 3.0, 1.0, 6.5, 5.5, 1e-6
_Q_BUTTER, _LOG4 = 0.7071067811865476, math.log(4.0)
_STAGE_CLASSES = ("wake", "n1_n2_light", "rem", "n3_deep")

def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

def _pos_float(v: Any, name: str) -> float:
    if not _is_num(v) or float(v) <= 0.0:
        raise ValueError(f"{name} must be a finite positive number")
    return float(v)

def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)

def _std(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))

def _mad(xs: Sequence[float]) -> float:
    if not xs:
        return 0.0
    m = float(median(xs))
    return float(median([abs(x - m) for x in xs])) * 1.4826

def _pair_mean(a: float | None, b: float | None) -> float | None:
    return b if a is None else (a if b is None else 0.5 * (a + b))

def _sub_amb(val: float | None, amb: float | None) -> float | None:
    if val is None:
        return None
    net = val - (0.0 if amb is None else amb)
    return net if net > 0.0 else None

def _biquad_coeffs(kind: str, cutoff_hz: float, fs: float, q: float = _Q_BUTTER) -> tuple[float, float, float, float, float]:
    fc = max(1e-4, min(cutoff_hz, 0.45 * fs))
    w0 = 2.0 * math.pi * fc / fs
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2.0 * q)
    b0, b1, b2 = (0.5 * (1.0 - cw), 1.0 - cw, 0.5 * (1.0 - cw)) if kind == "lowpass" else (0.5 * (1.0 + cw), -(1.0 + cw), 0.5 * (1.0 + cw))
    a0 = 1.0 + alpha
    return b0 / a0, b1 / a0, b2 / a0, (-2.0 * cw) / a0, (1.0 - alpha) / a0

def _biquad_pass(x: Sequence[float], c: tuple[float, float, float, float, float]) -> list[float]:
    b0, b1, b2, a1, a2 = c
    z1 = z2 = 0.0
    out: list[float] = []
    for v in x:
        y = b0 * v + z1
        z1, z2 = b1 * v - a1 * y + z2, b2 * v - a2 * y
        out.append(y)
    return out

def _filtfilt_bandpass(x: Sequence[float], low_hz: float, high_hz: float, fs: float) -> list[float]:
    n = len(x)
    if n < 6:
        return list(x)
    pad = min(n - 1, max(3, int(round(fs * 2.0))))
    y = [2.0 * x[0] - x[i] for i in range(pad, 0, -1)] + list(x) + [2.0 * x[-1] - x[n - 2 - i] for i in range(pad)]
    for c in (_biquad_coeffs("highpass", min(low_hz, 0.40 * fs), fs), _biquad_coeffs("lowpass", min(high_hz, 0.45 * fs), fs)):
        y = _biquad_pass(y, c); y.reverse()
        y = _biquad_pass(y, c); y.reverse()
    return y[pad : pad + n]

def _detect_peaks(sig: Sequence[float], fs: float, min_dist_s: float, thresh: float) -> list[int]:
    min_dist, peaks = max(1, int(math.ceil(min_dist_s * fs))), []
    for i in range(1, len(sig) - 1):
        v = sig[i]
        if v >= thresh and v >= sig[i - 1] and v > sig[i + 1]:
            if peaks and (i - peaks[-1]) < min_dist:
                if v > sig[peaks[-1]]:
                    peaks[-1] = i
            else:
                peaks.append(i)
    return peaks

def _dod_series(vals: Sequence[float | None], base_n: int, mask: Sequence[bool] | None) -> list[float | None] | None:
    base_vals = [float(v) for i, v in enumerate(vals) if v is not None and v > 0.0 and (mask is None or mask[i])][:base_n]
    if not base_vals:
        return None
    i0 = max(_MIN_I, float(median(base_vals)))
    return [None if (v is None or v <= 0.0) else -math.log(v / i0) for v in vals]

def _solve_mbll(d730: Sequence[float | None], d850: Sequence[float | None], path_cm: float) -> tuple[list[float | None], list[float | None]]:
    a11, a12 = _E_O730 * path_cm * _DPF_730, _E_R730 * path_cm * _DPF_730
    a21, a22 = _E_O850 * path_cm * _DPF_850, _E_R850 * path_cm * _DPF_850
    det = a11 * a22 - a12 * a21
    hbo2: list[float | None] = []
    hbr: list[float | None] = []
    for o1, o2 in zip(d730, d850):
        if o1 is None or o2 is None:
            hbo2.append(None); hbr.append(None)
        else:
            hbo2.append((a22 * o1 - a12 * o2) / det); hbr.append((-a21 * o1 + a11 * o2) / det)
    return hbo2, hbr

def _scr_regress(outer: Sequence[float | None], inner: Sequence[float | None], mask: Sequence[bool] | None) -> tuple[list[float | None], float] | None:
    pairs = [(float(o), float(s)) for i, (o, s) in enumerate(zip(outer, inner)) if o is not None and s is not None and (mask is None or mask[i])]
    if len(pairs) < 2:
        return None
    mo, mi = _mean([p[0] for p in pairs]), _mean([p[1] for p in pairs])
    cov = sum((o - mo) * (s - mi) for o, s in pairs) / len(pairs)
    var = sum((s - mi) ** 2 for _, s in pairs) / len(pairs)
    alpha = cov / (var + 1e-9)
    return [None if (o is None or s is None) else (o - alpha * s) for o, s in zip(outer, inner)], alpha

def _fnirs_empty(status: str, preset: str, role: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "status": status, "preset": preset, "fnirs_cortical_valid": False, "channel_role": role,
        "delta_hbo2_cort": None, "delta_hbr_cort": None, "alpha_hbo2": None,
        "alpha_hbr": None, "mean_delta_hbo2_cort": None, "not_a_diagnosis": True,
    }
    out.update(extra)
    return out

def compute_fnirs_mbll_scr(
    optics_channels: Sequence[Sequence[float | int | None]], *, preset: str = "p1033",
    sample_rate_hz: float = 64.0, baseline_samples: int | None = None, stillness_mask: Sequence[bool] | None = None,
) -> dict[str, Any]:
    """Compute MBLL ΔHbO2/ΔHbR with Short-Channel Regression (strictly gated on preset)."""
    if preset not in MUSE_PRESET_SPECS:
        raise ValueError(f"Unsupported Muse preset: {preset}")
    fs = _pos_float(sample_rate_hz, "sample_rate_hz")
    if baseline_samples is not None and (isinstance(baseline_samples, bool) or not isinstance(baseline_samples, int) or baseline_samples < 1):
        raise ValueError("baseline_samples must be a strict int >= 1")
    spec = MUSE_PRESET_SPECS[preset]
    n_ch = int(spec["optics_channels"])
    if n_ch == 0:
        return _fnirs_empty("no_optics", preset, "none")
    if not isinstance(optics_channels, Sequence) or isinstance(optics_channels, (str, bytes)):
        raise ValueError("optics_channels must be a sequence of rows")
    if stillness_mask is not None and (len(stillness_mask) != len(optics_channels) or not all(isinstance(b, bool) for b in stillness_mask)):
        raise ValueError("stillness_mask must be a bool sequence matching optics_channels")
    rows: list[list[float | None]] = []
    for row in optics_channels:
        if not isinstance(row, Sequence) or isinstance(row, (str, bytes)) or len(row) < n_ch:
            raise ValueError(f"Each optics row for {preset} must have >= {n_ch} channels")
        if any(v is not None and not _is_num(v) for v in row[:n_ch]):
            raise ValueError("Optics samples must be finite numbers or None")
        rows.append([None if v is None else float(v) for v in row[:n_ch]])
    has_outer, has_amb = bool(spec["has_outer_optics"]), bool(spec["has_ambient"])
    base_n = baseline_samples if baseline_samples is not None else min(max(1, len(rows)), max(1, int(10.0 * fs)))
    if has_outer:
        sub = _sub_amb
        d_o730 = _dod_series([_pair_mean(sub(r[0], r[10] if has_amb else None), sub(r[1], r[11] if has_amb else None)) for r in rows], base_n, stillness_mask)
        d_o850 = _dod_series([_pair_mean(sub(r[2], r[10] if has_amb else None), sub(r[3], r[11] if has_amb else None)) for r in rows], base_n, stillness_mask)
        d_i730 = _dod_series([_pair_mean(sub(r[4], r[14] if has_amb else None), sub(r[5], r[15] if has_amb else None)) for r in rows], base_n, stillness_mask)
        d_i850 = _dod_series([_pair_mean(sub(r[6], r[14] if has_amb else None), sub(r[7], r[15] if has_amb else None)) for r in rows], base_n, stillness_mask)
        if None in (d_o730, d_o850, d_i730, d_i850):
            return _fnirs_empty("insufficient_data", preset, "cortical_scr")
        ohbo2, ohbr = _solve_mbll(d_o730, d_o850, _L_OUTER_CM)  # type: ignore[arg-type]
        ihbo2, ihbr = _solve_mbll(d_i730, d_i850, _L_INNER_CM)  # type: ignore[arg-type]
        r_o2, r_h = _scr_regress(ohbo2, ihbo2, stillness_mask), _scr_regress(ohbr, ihbr, stillness_mask)
        if r_o2 is None or r_h is None:
            return _fnirs_empty("insufficient_data", preset, "cortical_scr")
        c_hbo2, alpha_o2 = r_o2
        c_hbr, alpha_h = r_h
        valid_o2 = [v for i, v in enumerate(c_hbo2) if v is not None and (stillness_mask is None or stillness_mask[i])]
        return {
            "status": "ok", "preset": preset, "fnirs_cortical_valid": True, "channel_role": "cortical_scr",
            "delta_hbo2_cort": c_hbo2, "delta_hbr_cort": c_hbr, "alpha_hbo2": round(alpha_o2, 6),
            "alpha_hbr": round(alpha_h, 6), "mean_delta_hbo2_cort": round(_mean(valid_o2), 8) if valid_o2 else None,
            "not_a_diagnosis": True,
        }
    # p1035: 4ch inner-only — strictly non-cortical scalp vasomotor proxy.
    d_s730 = _dod_series([_pair_mean(_sub_amb(r[0], None), _sub_amb(r[1], None)) for r in rows], base_n, stillness_mask)
    d_s850 = _dod_series([_pair_mean(_sub_amb(r[2], None), _sub_amb(r[3], None)) for r in rows], base_n, stillness_mask)
    if d_s730 is None or d_s850 is None:
        return _fnirs_empty("insufficient_data", preset, "scalp_vasomotor_proxy", scalp_hbo2_proxy=None, scalp_hbr_proxy=None)
    shbo2, shbr = _solve_mbll(d_s730, d_s850, _L_INNER_CM)
    return _fnirs_empty("ok" if any(v is not None for v in shbo2) else "insufficient_data", preset, "scalp_vasomotor_proxy", scalp_hbo2_proxy=shbo2, scalp_hbr_proxy=shbr)

def extract_frontal_ppg_features(
    optics_850: Sequence[float | int | None], *, sample_rate_hz: float = 64.0,
    contact_ok: bool = True, stillness_ok: bool = True,
) -> dict[str, Any]:
    """Extract gated frontal PPG HR/IBI/RMSSD/PWA drop features from 850 nm optics."""
    fs = _pos_float(sample_rate_hz, "sample_rate_hz")
    if not isinstance(optics_850, Sequence) or isinstance(optics_850, (str, bytes)):
        raise ValueError("optics_850 must be a sequence")
    gated: dict[str, Any] = {
        "status": "gated_out", "ibi_ms": None, "hr_bpm": None, "rmssd_ms": None, "pwa_mean": None,
        "pwa_drop_events": 0, "pwa_drop_ratio": None, "clean_beats_count": 0, "not_a_diagnosis": True,
    }
    vals: list[float | None] = []
    for v in optics_850:
        if v is None: vals.append(None)
        elif _is_num(v): vals.append(float(v) if float(v) > 0.0 else None)
        else: raise ValueError("optics_850 samples must be finite numbers or None")
    if not contact_ok or not stillness_ok or sum(v is not None for v in vals) < int(4.0 * fs):
        return gated
    # Split into contiguous positive runs so gaps are never zero-filled.
    runs, cur = [], []
    for v in vals:
        if v is None:
            if cur: runs.append(cur); cur = []
        else: cur.append(v)
    if cur: runs.append(cur)
    ibis_ms, sq_diffs, pwas, beats, trough_win = [], [], [], 0, max(1, int(round(0.35 * fs)))
    for run in runs:
        if len(run) < int(2.0 * fs):
            continue
        od = [-math.log(max(_MIN_I, v)) for v in run]
        m = _mean(od)
        filt = _filtfilt_bandpass([x - m for x in od], 0.5, 8.0, fs)
        peaks = _detect_peaks(filt, fs, 0.35, max(0.25 * _std(filt), 0.35 * _mad(filt), 1e-6))
        beats += len(peaks)
        pwas.extend(filt[pk] - min(filt[max(0, pk - trough_win) : pk + 1]) for pk in peaks)
        prev_ibi: float | None = None
        for i in range(1, len(peaks)):
            dt = (peaks[i] - peaks[i - 1]) / fs
            if 0.35 <= dt <= 2.0:
                ibi = dt * 1000.0
                ibis_ms.append(ibi)
                if prev_ibi is not None:
                    sq_diffs.append((ibi - prev_ibi) ** 2)
                prev_ibi = ibi
            else:
                prev_ibi = None
    if beats < 2 or not ibis_ms:
        return gated
    med_ibi, med_pwa = float(median(ibis_ms)), float(median(pwas))
    rmssd = math.sqrt(sum(sq_diffs) / len(sq_diffs)) if sq_diffs else None
    drops = sum(1 for p in pwas if p <= 0.75 * med_pwa)
    return {
        "status": "ok", "ibi_ms": round(med_ibi, 3), "hr_bpm": round(60000.0 / med_ibi, 3),
        "rmssd_ms": round(rmssd, 3) if rmssd is not None else None, "pwa_mean": round(_mean(pwas), 6),
        "pwa_drop_events": drops, "pwa_drop_ratio": round(drops / len(pwas), 4),
        "clean_beats_count": beats, "not_a_diagnosis": True,
    }

def _classify_gravity(gx: float, gy: float, gz: float) -> str:
    norm = math.sqrt(gx * gx + gy * gy + gz * gz)
    if not (0.30 <= norm <= 2.50):
        return "unknown"
    nx, ny, nz = gx / norm, gy / norm, gz / norm
    if nz >= 0.62:
        return "upright"
    if abs(nx) >= abs(ny):
        return "supine" if nx <= -0.45 else ("prone" if nx >= 0.45 else "unknown")
    return "left_side" if ny <= -0.45 else ("right_side" if ny >= 0.45 else "unknown")

def extract_imu_posture_resp_bcg(
    accel_xyz: Sequence[Sequence[float | int | None]], gyro_xyz: Sequence[Sequence[float | int | None]] | None = None,
    *, sample_rate_hz: float = 52.0, stillness_ok: bool = True,
) -> dict[str, Any]:
    """Split IMU into Band 1 (posture), Band 2 (Resp-IMU 0.10-0.50 Hz), Band 3 (Head-BCG 0.70-15 Hz)."""
    del gyro_xyz
    fs = _pos_float(sample_rate_hz, "sample_rate_hz")
    runs: list[list[tuple[float, float, float]]] = []
    cur: list[tuple[float, float, float]] = []
    xyz: list[tuple[float, float, float]] = []
    for r in accel_xyz:
        if isinstance(r, Sequence) and not isinstance(r, (str, bytes)) and len(r) >= 3 and _is_num(r[0]) and _is_num(r[1]) and _is_num(r[2]):
            pt = (float(r[0]), float(r[1]), float(r[2]))
            cur.append(pt); xyz.append(pt)
        elif cur:
            runs.append(cur); cur = []
    if cur:
        runs.append(cur)
    posture = _classify_gravity(_mean([p[0] for p in xyz]), _mean([p[1] for p in xyz]), _mean([p[2] for p in xyz])) if xyz else "unknown"
    if not xyz or not stillness_ok or len(xyz) < int(8.0 * fs) or max((len(run) for run in runs), default=0) < int(4.0 * fs):
        return {"status": "motion_gated", "posture": posture, "resp_rate_bpm": None, "rr_cv": None, "bcg_hr_bpm": None, "bcg_ibi_ms": None, "bcg_beats_count": 0, "not_a_diagnosis": True}
    r_ints: list[float] = []
    b_ibis: list[float] = []
    b_beats = 0
    for run in runs:
        if len(run) >= int(4.0 * fs):
            resp_axes = []
            for ax in range(3):
                ax_vals = [p[ax] for p in run]
                ax_mean = _mean(ax_vals)
                resp_axes.append(_filtfilt_bandpass([v - ax_mean for v in ax_vals], 0.10, 0.50, fs))
            resp_sig = max(resp_axes, key=_std)
            r_peaks = _detect_peaks(resp_sig, fs, 1.4, max(0.25 * _std(resp_sig), 1e-6))
            r_ints.extend(dt for i in range(1, len(r_peaks)) if 1.5 <= (dt := (r_peaks[i] - r_peaks[i - 1]) / fs) <= 10.0)
        if len(run) >= int(2.0 * fs):
            mags = [math.sqrt(x * x + y * y + z * z) for x, y, z in run]
            mm = _mean(mags)
            bcg = _filtfilt_bandpass([v - mm for v in mags], 0.70, min(15.0, 0.45 * fs), fs)
            bcg_pol = bcg if abs(max(bcg)) >= abs(min(bcg)) else [-v for v in bcg]
            b_peaks = _detect_peaks(bcg_pol, fs, 0.40, max(0.80 * _std(bcg_pol), 0.70 * _mad(bcg_pol), 1e-6))
            b_beats += len(b_peaks)
            b_ibis.extend(dt * 1000.0 for i in range(1, len(b_peaks)) if 0.40 <= (dt := (b_peaks[i] - b_peaks[i - 1]) / fs) <= 1.80)
    bcg_ibi = round(float(median(b_ibis)), 3) if b_ibis else None
    return {
        "status": "ok", "posture": posture,
        "resp_rate_bpm": round(60.0 / float(median(r_ints)), 3) if r_ints else None,
        "rr_cv": round(_std(r_ints) / _mean(r_ints), 4) if len(r_ints) >= 2 and _mean(r_ints) > 0.0 else None,
        "bcg_hr_bpm": round(60000.0 / bcg_ibi, 3) if bcg_ibi else None,
        "bcg_ibi_ms": bcg_ibi, "bcg_beats_count": b_beats, "not_a_diagnosis": True,
    }

def score_sleep_epoch_multimodal(features: Mapping[str, Any], *, entropy_abstain_threshold: float = 0.78) -> dict[str, Any]:
    """Score a 30s sleep epoch into 4-class simplex with honest REM vs N2 abstain gate."""
    if not _is_num(entropy_abstain_threshold) or not (0.0 < float(entropy_abstain_threshold) <= 1.0):
        raise ValueError("entropy_abstain_threshold must be a finite float in (0.0, 1.0]")
    if not isinstance(features, Mapping):
        raise ValueError("features must be a mapping")
    def feat(k: str, alt: str | None = None) -> float | None:
        v = features.get(k)
        return float(v) if _is_num(v) else (float(features[alt]) if alt and _is_num(features.get(alt)) else None)
    logits = {"wake": 0.0, "n1_n2_light": 0.0, "rem": 0.0, "n3_deep": 0.0}
    cues: list[str] = []
    rem_n2_cues = 0
    delta, chi, eng = feat("delta_raw_pct"), feat("aperiodic_chi", "aperiodic_chi_mean"), feat("engagement", "engagement_mean")
    if delta is not None or chi is not None or eng is not None: cues.append("eeg_core")
    if delta is not None:
        if delta >= 45.0: logits["n3_deep"] += 2.2; logits["wake"] -= 1.2
        elif delta >= 28.0: logits["n1_n2_light"] += 0.6; logits["rem"] += 0.6; logits["wake"] -= 0.4
        else: logits["wake"] += 1.0; logits["n3_deep"] -= 1.2
    if chi is not None:
        if chi >= 1.40: logits["n3_deep"] += 1.8; logits["wake"] -= 0.8
        elif chi >= 1.00: logits["n1_n2_light"] += 0.5; logits["rem"] += 0.5
        else: logits["wake"] += 1.6; logits["n3_deep"] -= 1.0
    if eng is not None:
        if eng >= 0.85: logits["wake"] += 2.4; logits["n3_deep"] -= 1.2; logits["rem"] -= 0.6; logits["n1_n2_light"] -= 0.6
        elif eng <= 0.45: logits["n3_deep"] += 1.2; logits["wake"] -= 0.8
        else: logits["n1_n2_light"] += 0.4; logits["rem"] += 0.4; logits["wake"] -= 0.4
    if (eog := feat("eog_corr_af7_af8")) is not None:
        cues.append("eog_lateral"); rem_n2_cues += 1; er = feat("eog_diff_common_ratio")
        if eog < -0.55: logits["rem"] += 1.9 + (0.5 if er is not None and er > 1.5 else 0.0); logits["n1_n2_light"] -= 0.8
        elif eog > 0.50: logits["n3_deep"] += 0.6; logits["n1_n2_light"] += 0.6; logits["rem"] -= 0.8
    if (sp := feat("spindle_burst_rate")) is not None:
        cues.append("spindles"); rem_n2_cues += 1
        if sp >= 1.5: logits["n1_n2_light"] += 1.8; logits["rem"] -= 0.9
        elif sp >= 0.8: logits["n1_n2_light"] += 0.8; logits["rem"] -= 0.3
        elif sp <= 0.25: logits["rem"] += 0.6; logits["n1_n2_light"] -= 0.2
        if (sp_p := feat("spindle_power")) is not None and sp_p >= 1.5: logits["n1_n2_light"] += 0.4
    if (emg := feat("emg_high_ratio")) is not None:
        cues.append("emg_temporal"); rem_n2_cues += 1
        if emg >= 0.35: logits["wake"] += 1.6; logits["rem"] -= 1.0
        elif emg <= 0.12: logits["rem"] += 1.1; logits["wake"] -= 0.6
        else: logits["n1_n2_light"] += 0.35
    if (rr_cv := feat("resp_rr_cv")) is not None:
        cues.append("resp_rr_cv"); rem_n2_cues += 1
        if rr_cv >= 0.18: logits["rem"] += 1.3; logits["n1_n2_light"] -= 0.5
        elif rr_cv < 0.12: logits["n1_n2_light"] += 0.8; logits["n3_deep"] += 0.3; logits["rem"] -= 0.5
    if (pwa := feat("ppg_pwa_drop_ratio")) is not None:
        cues.append("ppg_pwa_drop"); rem_n2_cues += 1
        if pwa >= 0.20: logits["rem"] += 1.2; logits["n1_n2_light"] -= 0.3
        elif pwa <= 0.05: logits["n1_n2_light"] += 0.4; logits["rem"] -= 0.2
    fnirs_valid = features.get("fnirs_cortical_valid") is True
    if fnirs_valid and (dhbo2 := feat("delta_hbo2_cort")) is not None:
        cues.append("fnirs_cortical"); rem_n2_cues += 1
        if dhbo2 > 0.0: logits["rem"] += 1.0; logits["n1_n2_light"] -= 0.3
        elif dhbo2 < 0.0: logits["n1_n2_light"] += 0.3; logits["rem"] -= 0.2
    m = max(logits.values())
    exps = {c: math.exp(logits[c] - m) for c in _STAGE_CLASSES}
    z = sum(exps.values())
    probs = {c: exps[c] / z for c in _STAGE_CLASSES}
    h_norm = max(0.0, min(1.0, -sum(p * math.log(max(p, 1e-15)) for p in probs.values()) / _LOG4))
    ranked = sorted(_STAGE_CLASSES, key=lambda c: (-probs[c], c))
    uncertain = (not cues) or ({ranked[0], ranked[1]} == {"n1_n2_light", "rem"} and (h_norm > float(entropy_abstain_threshold) or abs(probs["rem"] - probs["n1_n2_light"]) < 0.15 or rem_n2_cues < 1))
    return {
        "stage_label": "uncertain_light_rem" if uncertain else ranked[0],
        "probabilities": {c: round(probs[c], 6) for c in _STAGE_CLASSES},
        "normalized_entropy": round(h_norm, 6), "uncertain_light_rem": bool(uncertain),
        "cues_used": cues, "fnirs_cortical_valid": bool(fnirs_valid),
        "evidence_level": "C2", "not_a_diagnosis": True,
    }
