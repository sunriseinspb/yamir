"""White-box biophysical ODE core for YAMIR 2.0 (0 MB weights, pure Python 3.12 stdlib, MIT)."""
from __future__ import annotations
from dataclasses import dataclass
import math
from statistics import median
import time
from typing import Any, Mapping, Sequence

_PARAM_BOUNDS = {"tau_r": (12.0, 26.0), "tau_d": (2.2, 7.0), "tau_c": (23.4, 24.9), "caff_half_life_h": (2.5, 9.0), "tau_hrr_min": (0.5, 8.0)}
_CAL_NAMES = ("tau_r", "tau_d")
_CAL_STDS = (2.8, 1.0)
_HALTON_BASES = (2, 3)
_SPREAD_THRESHOLD = 0.04

def _req_num(name: str, val: Any, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a real finite number, got {val!r}")
    fv = float(val)
    if not math.isfinite(fv) or (lo is not None and fv < lo) or (hi is not None and fv > hi):
        raise ValueError(f"{name} invalid or out of bounds [{lo}, {hi}]: {fv}")
    return fv

def _hhmm(hour: float) -> str:
    m = int(round((hour % 24.0) * 60.0)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"

def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)

@dataclass(frozen=True)
class BiophysicsParams:
    """Bounded physiological parameters for the YAMIR white-box ODE suite."""
    tau_r: float = 18.2
    tau_d: float = 4.2
    tau_c: float = 24.2
    caff_half_life_h: float = 5.0
    tau_hrr_min: float = 2.0
    def __post_init__(self) -> None:
        for k, (lo, hi) in _PARAM_BOUNDS.items():
            object.__setattr__(self, k, _req_num(k, getattr(self, k), lo, hi))

DEFAULT_BIOPHYSICS_PARAMS = BiophysicsParams()


def _step_exp(s: float, duration_h: float, dt_h: float, tau: float, *, wake: bool) -> float:
    rem = max(0.0, duration_h)
    while rem > 1e-12:
        step = dt_h if rem > dt_h else rem
        d = math.exp(-step / tau)
        s = (1.0 - (1.0 - s) * d) if wake else (s * d)
        rem -= step
    return _clamp(s, 0.0, 1.0)


def simulate_borbely_sleep_pressure(
    sleep_episodes: Sequence[Mapping[str, Any]], *, dt_minutes: float = 5.0,
    params: BiophysicsParams = DEFAULT_BIOPHYSICS_PARAMS, corridor_sleep_hours: tuple[float, float] = (6.0, 8.5), s0: float = 0.20,
) -> dict[str, Any]:
    """Simulate Borbely Process S with exact exponential steps and missing-sleep uncertainty cone."""
    dt_h = _req_num("dt_minutes", dt_minutes, 1.0, 15.0) / 60.0
    s_min = s_max = _req_num("s0", s0, 0.0, 1.0)
    if not isinstance(corridor_sleep_hours, (tuple, list)) or len(corridor_sleep_hours) != 2:
        raise ValueError("corridor_sleep_hours must be a 2-tuple (p10_hours, p90_hours)")
    c_lo = _req_num("corridor_sleep_hours[0]", corridor_sleep_hours[0], 0.0, 14.0)
    c_hi = _req_num("corridor_sleep_hours[1]", corridor_sleep_hours[1], c_lo, 14.0)
    if c_lo <= 0.0:
        raise ValueError("corridor_sleep_hours[0] must be > 0.0")

    missing_nights, days = 0, []
    for ep in sleep_episodes:
        d_iso, status = str(ep.get("date", "")), str(ep.get("status", "missing"))
        raw_st, raw_en = ep.get("sleep_start_hour"), ep.get("sleep_end_hour")
        if status == "observed" and raw_st is not None and raw_en is not None:
            st, en = _req_num("sleep_start_hour", raw_st, 0.0, 24.0), _req_num("sleep_end_hour", raw_en, 0.0, 24.0)
            sleep_h = (en - st) % 24.0
            if sleep_h <= 0.0 or sleep_h > 18.0:
                raise ValueError(f"Invalid sleep episode duration {sleep_h}h on {d_iso}")
            wake_h = max(0.0, 24.0 - sleep_h)
            w_min = _step_exp(s_min, sleep_h, dt_h, params.tau_d, wake=False)
            w_max = _step_exp(s_max, sleep_h, dt_h, params.tau_d, wake=False)
            s_min, s_max = _step_exp(w_min, wake_h, dt_h, params.tau_r, wake=True), _step_exp(w_max, wake_h, dt_h, params.tau_r, wake=True)
            s_wake_out, s_bed_out = round(0.5 * (w_min + w_max), 4), round(0.5 * (s_min + s_max), 4)
        else:
            missing_nights += 1
            # Missing != 0: lower envelope uses p90 longer sleep, upper envelope uses p10 shorter sleep.
            s_min = _step_exp(_step_exp(s_min, c_hi, dt_h, params.tau_d, wake=False), 24.0 - c_hi, dt_h, params.tau_r, wake=True)
            s_max = _step_exp(_step_exp(s_max, c_lo, dt_h, params.tau_d, wake=False), 24.0 - c_lo, dt_h, params.tau_r, wake=True)
            if s_min > s_max:
                s_min, s_max = s_max, s_min
            s_wake_out = s_bed_out = None
        cert = "uncertain_missing_sleep" if (s_max - s_min) >= _SPREAD_THRESHOLD else "observed"
        days.append({"date": d_iso, "s_wake": s_wake_out, "s_bed": s_bed_out, "s_min": round(s_min, 4), "s_max": round(s_max, 4), "state_certainty": cert})
    final_cert = "uncertain_missing_sleep" if (s_max - s_min) >= _SPREAD_THRESHOLD else "observed"
    return {"days": days, "s_current": round(0.5 * (s_min + s_max), 4), "s_min": round(s_min, 4), "s_max": round(s_max, 4), "state_certainty": final_cert, "missing_nights": missing_nights, "not_a_diagnosis": True}


def _synthesize_solar_lux(solar_days: Sequence[Mapping[str, Any]], dt_minutes: float) -> list[float]:
    steps_per_day = max(1, int(round(1440.0 / dt_minutes)))
    lux: list[float] = []
    for sd in solar_days:
        polar = str(sd.get("polar_state", "normal"))
        sr, ss = sd.get("sunrise_minutes"), sd.get("sunset_minutes")
        sr_m = float(sr) if isinstance(sr, (int, float)) and not isinstance(sr, bool) and math.isfinite(float(sr)) else None
        ss_m = float(ss) if isinstance(ss, (int, float)) and not isinstance(ss, bool) and math.isfinite(float(ss)) else None
        for i in range(steps_per_day):
            m, h = i * dt_minutes, (i * dt_minutes) / 60.0
            if h >= 23.0 or h < 7.0:
                lux.append(0.0)
            elif h >= 21.0:
                lux.append(20.0)
            elif polar == "polar_night":
                lux.append(150.0)
            elif polar == "polar_day":
                lux.append(1000.0 + 3000.0 * math.sin(math.pi * (h - 7.0) / 14.0))
            elif sr_m is not None and ss_m is not None and ss_m > sr_m and sr_m <= m <= ss_m:
                lux.append(1000.0 + 3000.0 * math.sin(math.pi * (m - sr_m) / (ss_m - sr_m)))
            else:
                lux.append(150.0)
    return lux


def simulate_fjk99_circadian(
    light_profile_lux: Sequence[float] | None = None, *, solar_days: Sequence[Mapping[str, Any]] | None = None,
    dt_minutes: float = 5.0, params: BiophysicsParams = DEFAULT_BIOPHYSICS_PARAMS, light_source: str = "solar_proxy",
) -> dict[str, Any]:
    """Integrate the Forger-Jewett-Kronauer (1999) circadian oscillator using classical RK4.

    Note: The photic drive ``alpha`` multiplies the standard FJK-99 power law
    ``0.05 * sqrt(I / 9500)`` by a smooth low-light damping factor ``I / (I + 100)``
    to attenuate twilight / dim indoor lighting for low-lux RK4 stability.
    """
    dt_m = _req_num("dt_minutes", dt_minutes, 1.0, 15.0)
    dt_h = dt_m / 60.0
    if light_profile_lux is None:
        if not solar_days:
            raise ValueError("Provide either light_profile_lux or non-empty solar_days")
        profile = _synthesize_solar_lux(solar_days, dt_m)
    else:
        profile = [max(0.0, _req_num("light_profile_lux", v)) for v in light_profile_lux]
        if not profile:
            raise ValueError("light_profile_lux must be non-empty")

    pi_12, omega_sq = math.pi / 12.0, (24.0 / (0.99729 * params.tau_c)) ** 2

    def _deriv(x: float, xc: float, eta: float, lv: float) -> tuple[float, float, float]:
        iv = max(0.0, lv)
        # Smooth low-light damping I / (I + 100) attenuates twilight/dim indoor drive vs pure FJK-99 power law.
        alpha = 0.05 * math.sqrt(iv / 9500.0) * (iv / (iv + 100.0))
        ec = _clamp(eta, 0.0, 1.0)
        b = 33.75 * (1.0 - ec) * alpha * (1.0 - 0.4 * x) * (1.0 - 0.4 * xc)
        return (pi_12 * (xc + b), pi_12 * (0.23 * (xc - (4.0 / 3.0) * (xc ** 3)) - x * (omega_sq + 0.55 * b)), 60.0 * (alpha * (1.0 - ec) - 0.0075 * ec))

    x, xc, eta, xs = -0.1, -1.1, 0.0, []
    for lv in profile:
        k1 = _deriv(x, xc, eta, lv)
        k2 = _deriv(x + 0.5 * dt_h * k1[0], xc + 0.5 * dt_h * k1[1], eta + 0.5 * dt_h * k1[2], lv)
        k3 = _deriv(x + 0.5 * dt_h * k2[0], xc + 0.5 * dt_h * k2[1], eta + 0.5 * dt_h * k2[2], lv)
        k4 = _deriv(x + dt_h * k3[0], xc + dt_h * k3[1], eta + dt_h * k3[2], lv)
        x += (dt_h / 6.0) * (k1[0] + 2.0 * k2[0] + 2.0 * k3[0] + k4[0])
        xc += (dt_h / 6.0) * (k1[1] + 2.0 * k2[1] + 2.0 * k3[1] + k4[1])
        eta = _clamp(eta + (dt_h / 6.0) * (k1[2] + 2.0 * k2[2] + 2.0 * k3[2] + k4[2]), 0.0, 1.0)
        xs.append(x)

    tail_len = min(len(xs), max(1, int(round(1440.0 / dt_m))))
    tail_start = len(xs) - tail_len
    min_rel = min(range(tail_len), key=lambda idx: xs[tail_start + idx])
    cbt_h = ((tail_start + min_rel) * dt_h) % 24.0
    dlmo_h = (cbt_h - 7.0) % 24.0
    return {"cbt_min_hour": round(cbt_h, 2) % 24.0, "dlmo_proxy_hour": round(dlmo_h, 2) % 24.0, "advance_window_local": f"{_hhmm(cbt_h + 2.0)}-{_hhmm(cbt_h + 6.0)}", "delay_caution_local": f"{_hhmm(dlmo_h - 1.0)}-{_hhmm(cbt_h - 1.0)}", "evidence_level": "C2", "proxy_disclaimer": "C2 ODE proxy != lab DLMO", "light_source": str(light_source), "not_a_diagnosis": True}


def _caff_single(mg: float, dt_h: float, ka: float, ke: float) -> float:
    if dt_h < 0.0 or mg <= 0.0:
        return 0.0
    return max(0.0, mg * ka * dt_h * math.exp(-ke * dt_h) if abs(ka - ke) < 1e-6 else mg * (ka / (ka - ke)) * (math.exp(-ke * dt_h) - math.exp(-ka * dt_h)))


def compute_caffeine_pk(
    doses: Sequence[Mapping[str, Any]], *, eval_hours: Sequence[float], bedtime_hour: float = 23.0,
    target_bedtime_mg_cap: float = 35.0, reference_cup_mg: float = 100.0,
    sleep_pressure_s: float | None = None, params: BiophysicsParams = DEFAULT_BIOPHYSICS_PARAMS,
) -> dict[str, Any]:
    """One-compartment oral caffeine PK with Process S adenosine modulation."""
    parsed = [(_req_num("dose.hour", d["hour"], 0.0), _req_num("dose.mg", d["mg"], 0.0)) for d in doses]
    if not eval_hours:
        raise ValueError("eval_hours must be non-empty")
    hours = [_req_num("eval_hours", h, 0.0) for h in eval_hours]
    bed_h = _req_num("bedtime_hour", bedtime_hour, 0.0)
    cap_mg = _req_num("target_bedtime_mg_cap", target_bedtime_mg_cap, 1e-6)
    ref_mg = _req_num("reference_cup_mg", reference_cup_mg, 1e-6)
    s_base = None if sleep_pressure_s is None else _req_num("sleep_pressure_s", sleep_pressure_s, 0.0, 1.0)
    ka, ke = math.log(2.0) / 0.35, math.log(2.0) / params.caff_half_life_h
    t_peak = (1.0 / ke) if abs(ka - ke) < 1e-6 else math.log(ka / ke) / (ka - ke)
    trajectory = []
    for h in hours:
        c = sum(_caff_single(mg, h - d_h, ka, ke) for d_h, mg in parsed)
        trajectory.append({"hour": h, "mg": round(c, 3), "s_effective": None if s_base is None else round(s_base * (1.0 - 0.45 * c / (100.0 + c)), 4)})
    bedtime_mg = sum(_caff_single(mg, bed_h - d_h, ka, ke) for d_h, mg in parsed)
    cutoff_h: float | None = None
    if bed_h >= t_peak:
        for mins in range(int(math.floor((bed_h - t_peak) * 60.0)), -1, -1):
            cand = mins / 60.0
            if _caff_single(ref_mg, bed_h - cand, ka, ke) <= cap_mg:
                cutoff_h = math.floor(cand * 100.0) / 100.0
                break
    return {"trajectory": trajectory, "bedtime_residual_mg": round(bedtime_mg, 3), "recommended_cutoff_hour": cutoff_h, "recommended_cutoff_local": _hhmm(cutoff_h) if cutoff_h is not None else None, "not_a_diagnosis": True}


def fit_autonomic_hr_recovery(samples: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Fit mono-exponential HR recovery tau_hrr strictly on sedentary, motion-free samples."""
    clean: list[tuple[float, float]] = []
    rejected = 0
    for s in samples:
        steps, still, t_r, hr_r = s.get("steps"), s.get("stillness_ok"), s.get("t_min"), s.get("hr_bpm")
        ok = (not isinstance(steps, bool) and isinstance(steps, (int, float)) and steps == 0 and still is True
              and not isinstance(t_r, bool) and isinstance(t_r, (int, float)) and math.isfinite(float(t_r))
              and not isinstance(hr_r, bool) and isinstance(hr_r, (int, float)) and math.isfinite(float(hr_r)) and float(hr_r) > 0.0)
        if ok:
            clean.append((float(t_r), float(hr_r)))
        else:
            rejected += 1
    empty = {"tau_hrr_min": None, "hr_inf": None, "delta_hr0": None, "r_squared": None, "clean_points": len(clean), "rejected_motion_points": rejected, "not_a_diagnosis": True}
    if len(clean) < 4:
        return {"status": "insufficient_sedentary_data", **empty}
    clean.sort(key=lambda pair: pair[0])
    t0, ys = clean[0][0], [p[1] for p in clean]
    y_mean = sum(ys) / len(ys)
    sst = sum((y - y_mean) ** 2 for y in ys)
    best: tuple[float, float, float, float] | None = None
    for idx in range(76):
        tau = 0.5 + 0.1 * idx
        zs = [math.exp(-(t - t0) / tau) for t, _ in clean]
        z_mean = sum(zs) / len(zs)
        szz = sum((z - z_mean) ** 2 for z in zs)
        if szz <= 1e-12:
            continue
        delta = sum((z - z_mean) * (y - y_mean) for z, y in zip(zs, ys)) / szz
        hr_inf = y_mean - delta * z_mean
        sse = sum((y - (hr_inf + delta * z)) ** 2 for z, y in zip(zs, ys))
        if best is None or sse < best[3]:
            best = (tau, hr_inf, delta, sse)
    if best is None or best[2] <= 0.0:
        return {"status": "no_monotone_decay", **empty}
    tau_b, hr_inf_b, delta_b, sse_b = best
    r2 = 1.0 - sse_b / sst if sst > 1e-12 else 0.0
    return {"status": "fitted", "tau_hrr_min": round(tau_b, 2), "hr_inf": round(hr_inf_b, 2), "delta_hr0": round(delta_b, 2), "r_squared": round(_clamp(r2, -1.0, 1.0), 4), "clean_points": len(clean), "rejected_motion_points": rejected, "not_a_diagnosis": True}


def _halton(index: int, base: int) -> float:
    f, r, i = 1.0, 0.0, index
    while i > 0:
        f /= base
        r += f * (i % base)
        i //= base
    return r


def _inv_norm(p: float) -> float:
    p = _clamp(p, 1e-6, 1.0 - 1e-6)
    t = math.sqrt(-2.0 * math.log(p if p < 0.5 else 1.0 - p))
    z = t - (2.515517 + 0.802853 * t + 0.010328 * t * t) / (1.0 + 1.432788 * t + 0.189269 * t * t + 0.001308 * t * t * t)
    return -z if p < 0.5 else z


def _weighted_quantile(values: list[float], weights: list[float], q: float) -> float:
    pairs = sorted(zip(values, weights), key=lambda pair: pair[0])
    cum = 0.0
    for val, w in pairs:
        cum += w
        if cum >= q:
            return val
    return pairs[-1][0]


def _step_day_exact(s: float, sleep_h: float, tau_r: float, tau_d: float) -> float:
    return _clamp(1.0 - (1.0 - s * math.exp(-sleep_h / tau_d)) * math.exp(-max(0.0, 24.0 - sleep_h) / tau_r), 0.0, 1.0)


def _norm_weights(log_likes: list[float]) -> list[float]:
    m = max(log_likes)
    raw = [math.exp(ll - m) for ll in log_likes]
    tot = sum(raw)
    return [w / tot for w in raw]


def calibrate_personal_biophysics(
    observations: Sequence[Mapping[str, Any]], *, prior: BiophysicsParams = DEFAULT_BIOPHYSICS_PARAMS,
    min_observed_days: int = 14, min_mae_improvement_pct: float = 10.0, num_particles: int = 256,
    corridor_sleep_hours: tuple[float, float] = (6.0, 8.5),
) -> dict[str, Any]:
    """Deterministic Halton Bayesian filter with strict no-future-leakage 1-step-ahead MAE.

    Note: ``rolling_mae_a033_p50`` evaluates against the expanding median of all past
    observed outcomes (``median(past_y)``), not a fixed-length sliding window.
    """
    t0 = time.perf_counter()
    if (
        isinstance(min_observed_days, bool) or not isinstance(min_observed_days, int) or min_observed_days < 1
        or isinstance(num_particles, bool) or not isinstance(num_particles, int) or num_particles < 16
    ):
        raise ValueError("min_observed_days (int >= 1) and num_particles (int >= 16) required")
    min_imp = _req_num("min_mae_improvement_pct", min_mae_improvement_pct, 0.0, 100.0)
    if not isinstance(corridor_sleep_hours, (tuple, list)) or len(corridor_sleep_hours) != 2:
        raise ValueError("corridor_sleep_hours must be a 2-tuple (p10_hours, p90_hours)")
    c_lo = _req_num("corridor_sleep_hours[0]", corridor_sleep_hours[0], 0.0, 18.0)
    c_hi = _req_num("corridor_sleep_hours[1]", corridor_sleep_hours[1], c_lo, 18.0)
    if c_lo <= 0.0:
        raise ValueError("corridor_sleep_hours[0] must be > 0.0")
    corridor_mid_h = 0.5 * (c_lo + c_hi)
    prior_vec = (prior.tau_r, prior.tau_d)
    particles = [
        tuple(_clamp(prior_vec[d] + _CAL_STDS[d] * _inv_norm(_halton(idx, _HALTON_BASES[d])), *_PARAM_BOUNDS[_CAL_NAMES[d]]) for d in (0, 1))
        for idx in range(1, num_particles + 1)
    ]
    s_parts, log_likes, s_prior = [0.20] * num_particles, [0.0] * num_particles, 0.20
    past_y, residuals, err_cal, err_pri, err_med = [], [], [], [], []
    observed_days, sigma = 0, 0.03

    for obs in observations:
        st, en, y_raw = obs.get("sleep_start_hour"), obs.get("sleep_end_hour"), obs.get("observed_outcome")
        if str(obs.get("status", "missing")) == "observed" and st is not None and en is not None:
            sh = (_req_num("sleep_end_hour", en, 0.0, 24.0) - _req_num("sleep_start_hour", st, 0.0, 24.0)) % 24.0
            if sh <= 0.0 or sh > 18.0:
                raise ValueError(f"Invalid observed sleep duration {sh}h on {obs.get('date', '')}")
            sleep_h = sh
        else:
            sleep_h = corridor_mid_h  # missing != 0: corridor midpoint, never 0h sleep
        y_val = _req_num("observed_outcome", y_raw, 0.0, 1.0) if y_raw is not None else None
        next_s = [_step_day_exact(s_parts[idx], sleep_h, p[0], p[1]) for idx, p in enumerate(particles)]

        if y_val is not None and len(past_y) >= 3:
            weights = _norm_weights(log_likes)
            p_cal = sum(w * ns for w, ns in zip(weights, next_s))
            p_pri, p_med = _step_day_exact(s_prior, sleep_h, prior.tau_r, prior.tau_d), float(median(past_y))
            err_cal.append(abs(y_val - p_cal))
            err_pri.append(abs(y_val - p_pri))
            err_med.append(abs(y_val - p_med))
            residuals.append({"date": str(obs.get("date", "")), "observed": round(y_val, 4), "pred_calibrated": round(p_cal, 4), "pred_prior": round(p_pri, 4), "pred_a033_p50": round(p_med, 4), "residual": round(y_val - p_cal, 4)})

        s_parts = next_s
        if y_val is not None:
            for idx, s_next in enumerate(next_s):
                log_likes[idx] += -0.5 * ((y_val - s_next) / sigma) ** 2
            past_y.append(y_val)
            observed_days += 1
        s_prior = _step_day_exact(s_prior, sleep_h, prior.tau_r, prior.tau_d)

    weights = _norm_weights(log_likes)
    shrink = observed_days / (observed_days + 14.0)
    mae_cal = round(sum(err_cal) / len(err_cal), 5) if err_cal else None
    mae_pri = round(sum(err_pri) / len(err_pri), 5) if err_pri else None
    mae_med = round(sum(err_med) / len(err_med), 5) if err_med else None  # expanding median(past_y), not fixed window
    imp_pct = round(((mae_med - mae_cal) / mae_med) * 100.0, 2) if (mae_med and mae_cal is not None and mae_med > 1e-12) else 0.0
    active = observed_days >= min_observed_days and mae_cal is not None and mae_med is not None and mae_pri is not None and imp_pct >= min_imp and mae_cal <= mae_pri
    if active:
        shrunk = [[_clamp(prior_vec[d] + shrink * (p[d] - prior_vec[d]), *_PARAM_BOUNDS[_CAL_NAMES[d]]) for p in particles] for d in (0, 1)]
        final_params = BiophysicsParams(tau_r=round(_weighted_quantile(shrunk[0], weights, 0.50), 4), tau_d=round(_weighted_quantile(shrunk[1], weights, 0.50), 4), tau_c=prior.tau_c, caff_half_life_h=prior.caff_half_life_h, tau_hrr_min=prior.tau_hrr_min)
        ci80 = {_CAL_NAMES[d]: [round(_weighted_quantile(shrunk[d], weights, 0.10), 4), round(_weighted_quantile(shrunk[d], weights, 0.90), 4)] for d in (0, 1)}
    else:
        unif = [1.0 / num_particles] * num_particles
        final_params = prior
        ci80 = {_CAL_NAMES[d]: [round(min(_weighted_quantile([p[d] for p in particles], unif, 0.10), prior_vec[d]), 4), round(max(_weighted_quantile([p[d] for p in particles], unif, 0.90), prior_vec[d]), 4)] for d in (0, 1)}
    return {"status": "calibrated" if active else "prior_kept_kill_criterion", "calibration_active": active, "observed_days": observed_days, "params": final_params, "credible_intervals_80": ci80, "rolling_mae_calibrated": mae_cal, "rolling_mae_a033_p50": mae_med, "rolling_mae_prior": mae_pri, "mae_improvement_pct": imp_pct, "residuals": residuals, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "nocebo_guarded": True, "not_a_diagnosis": True}
