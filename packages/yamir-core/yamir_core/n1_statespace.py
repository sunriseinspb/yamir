"""Pure-stdlib N-of-1 state-space engine (Rao-Blackwellized 2x2 Kalman whitening + BMA)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math
from typing import Any, Mapping, Sequence

_EPS, _OBS_R, _ALPHA0, _B0 = 1e-12, 0.05, 1.5, 0.5


def _pos_float(val: Any, name: str, *, allow_zero: bool = False) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)): raise ValueError(f"{name} must be a finite number")
    out = float(val)
    if not math.isfinite(out) or (out < 0.0 if allow_zero else out <= 0.0): raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'positive'} and finite")
    return out


def _pos_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 1: raise ValueError(f"{name} must be a positive integer")
    return val


def _opt_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool): return None
    try: out = float(val)
    except (TypeError, ValueError): return None
    return out if math.isfinite(out) else None


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not (s := raw.strip()): return None
    try: dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
    except ValueError: return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _parse_case_date(raw: Any) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime): return raw
    if not isinstance(raw, str): return None
    try: return date.fromisoformat(raw.strip()[:10])
    except ValueError: return None


def cluster_synoptic_episodes(
    pressure_records: Sequence[Mapping[str, Any]],
    *,
    drop_threshold_hpa: float = 6.0,
    rise_threshold_hpa: float = 6.0,
    min_separation_hours: float = 36.0,
    tz_offset_minutes: int = 0,
) -> dict[str, Any]:
    """Cluster 24h (+/-2h) barometric drops/rises into discrete synoptic episodes."""
    drop_thr = _pos_float(drop_threshold_hpa, "drop_threshold_hpa")
    rise_thr = _pos_float(rise_threshold_hpa, "rise_threshold_hpa")
    min_sep_s = _pos_float(min_separation_hours, "min_separation_hours") * 3600.0
    if isinstance(tz_offset_minutes, bool) or not isinstance(tz_offset_minutes, int) or not (-720 <= tz_offset_minutes <= 840):
        raise ValueError("tz_offset_minutes must be an int in [-720, 840]")
    local_tz = timezone(timedelta(minutes=tz_offset_minutes))
    points: list[tuple[datetime, float, str]] = []
    skipped = 0
    for rec in pressure_records:
        if not isinstance(rec, Mapping):
            skipped += 1; continue
        ts = rec.get("observed_at")
        if ts is None: ts = rec.get("ts")
        if ts is None: ts = rec.get("timestamp")
        dt, hpa = _parse_iso_utc(ts), _opt_float(rec.get("pressure_hpa"))
        if dt is None or hpa is None:
            skipped += 1; continue
        cd = _parse_case_date(rec.get("date"))
        points.append((dt, hpa, cd.isoformat() if cd is not None else dt.astimezone(local_tz).date().isoformat()))

    points.sort(key=lambda item: item[0])
    date_to_delta: dict[str, float] = {}
    flagged: list[tuple[datetime, str, float, str]] = []
    left = right = 0
    for i, (dt, hpa, d_iso) in enumerate(points):
        while left < i and (dt - points[left][0]).total_seconds() > 93600.0: left += 1
        if right < left: right = left
        while right < i and (dt - points[right][0]).total_seconds() >= 79200.0: right += 1
        best_delta, best_err = None, float("inf")
        for j in range(left, right):
            age_s = (dt - points[j][0]).total_seconds()
            if (err := abs(age_s - 86400.0)) < best_err:
                best_err, best_delta = err, hpa - points[j][1]
        if best_delta is None: continue
        if d_iso not in date_to_delta or abs(best_delta) > abs(date_to_delta[d_iso]): date_to_delta[d_iso] = round(best_delta, 2)
        if best_delta <= -drop_thr: flagged.append((dt, "drop", best_delta, d_iso))
        elif best_delta >= rise_thr: flagged.append((dt, "rise", best_delta, d_iso))

    episodes: list[dict[str, Any]] = []
    date_to_ep: dict[str, str] = {}
    cur: dict[str, Any] | None = None
    last_dt: datetime | None = None
    for dt, direction, delta, d_iso in flagged:
        if cur and last_dt and cur["direction"] == direction and (dt - last_dt).total_seconds() < min_sep_s:
            cur["end_at"] = dt.isoformat(); cur["point_count"] += 1
            if abs(delta) > abs(cur["peak_delta_24h"]): cur["peak_delta_24h"] = delta
            if d_iso not in cur["dates"]: cur["dates"].append(d_iso)
        else:
            cur = {"episode_id": f"syn-{direction}-{len(episodes) + 1:03d}", "direction": direction, "start_at": dt.isoformat(), "end_at": dt.isoformat(), "peak_delta_24h": delta, "dates": [d_iso], "point_count": 1}
            episodes.append(cur)
        last_dt = dt
    for ep in episodes:
        ep["dates"] = sorted(ep["dates"]); ep["peak_delta_24h"] = round(ep["peak_delta_24h"], 2)
        for d_iso in ep["dates"]: date_to_ep[d_iso] = ep["episode_id"]
    return {
        "episodes": episodes, "episode_count": len(episodes),
        "drop_episodes": sum(1 for e in episodes if e["direction"] == "drop"),
        "rise_episodes": sum(1 for e in episodes if e["direction"] == "rise"),
        "date_to_episode_id": date_to_ep, "date_to_delta_24h": date_to_delta,
        "skipped_records": skipped, "not_a_diagnosis": True,
    }


def _betacf(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 / (v if abs(v := 1.0 - qab * x / qap) > 1e-30 else 1e-30)
    h = d
    for m in range(1, 80):
        m2 = 2 * m
        for num in (m * (b - m) * x / ((qam + m2) * (a + m2)), -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1.0 / (v if abs(v := 1.0 + num * d) > 1e-30 else 1e-30)
            c = v if abs(v := 1.0 + num / c) > 1e-30 else 1e-30
            delta = d * c; h *= delta
        if abs(delta - 1.0) < 1e-6: break
    return h


def _student_t_cdf(t_val: float, df: float, log_b: float | None = None) -> float:
    if t_val == 0.0: return 0.5
    x, a, b = df / (df + t_val * t_val), 0.5 * df, 0.5
    lb = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)) if log_b is None else log_b
    bt = math.exp(lb + a * math.log(max(x, 1e-300)) + b * math.log(max(1.0 - x, 1e-300)))
    ib = bt * _betacf(a, b, x) / a if x < (a + 1.0) / (a + b + 2.0) else 1.0 - bt * _betacf(b, a, 1.0 - x) / b
    return 1.0 - 0.5 * ib if t_val > 0.0 else 0.5 * ib


def _mix_q(comps: Sequence[tuple[float, float, float, float]], prob: float, log_b: float) -> float:
    raw_active = [c for c in comps if c[0] >= 1e-3] or list(comps)
    w_sum = sum(c[0] for c in raw_active)
    active = [(w / w_sum, mu, sc, df) for w, mu, sc, df in raw_active] if w_sum > 0.0 else raw_active
    lo = min(mu - 8.0 * max(sc, 1e-4) for _, mu, sc, _ in active)
    hi = max(mu + 8.0 * max(sc, 1e-4) for _, mu, sc, _ in active)
    for _ in range(22):
        mid = 0.5 * (lo + hi)
        if sum(w * _student_t_cdf((mid - mu) / max(sc, _EPS), df, log_b) for w, mu, sc, df in active) < prob: lo = mid
        else: hi = mid
        if hi - lo < 1e-3: break
    return 0.5 * (lo + hi)


def _solve_spd_inv(mat: list[list[float]]) -> tuple[list[list[float]], float]:
    n = len(mat)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = mat[i][j] - sum(L[i][k] * L[j][k] for k in range(j))
            L[i][j] = math.sqrt(max(s, _EPS)) if i == j else s / L[j][j]
    inv_l = [[0.0] * n for _ in range(n)]
    for i in range(n):
        inv_l[i][i] = 1.0 / L[i][i]
        for j in range(i):
            inv_l[i][j] = -sum(L[i][k] * inv_l[k][j] for k in range(j, i)) / L[i][i]
    inv = [[sum(inv_l[k][i] * inv_l[k][j] for k in range(max(i, j), n)) for j in range(n)] for i in range(n)]
    return inv, 2.0 * sum(math.log(L[i][i]) for i in range(n))


def _fit_grid_point(
    y_seq: list[float | None], x_cols: list[list[float]], rho: float, q_r: float,
    prior_prec: list[float], log_v0_inv: float, x_rows: list[tuple[float, ...]] | None = None,
) -> tuple[float, list[float], list[float], float, int]:
    """Rao-Blackwellized 2x2 Kalman whitening + NIG conjugate regression."""
    p, r2 = len(x_cols), rho * rho
    rows = x_rows if x_rows is not None else list(zip(*x_cols))
    p00, p01, p11, my0, my1 = 0.0, 0.0, 1.0 / max(1.0 - r2, _EPS), 0.0, 0.0
    mx0, mx1, xty = [0.0] * p, [0.0] * p, [0.0] * p
    xtx = [[0.0] * p for _ in range(p)]
    yty = log_det_f = 0.0
    n_obs = skips = 0
    _log, _sqrt = math.log, math.sqrt
    for t, y_val in enumerate(y_seq):
        p00 += q_r; p01 *= rho; p11 = r2 * p11 + 1.0; my1 *= rho
        for j in range(p): mx1[j] *= rho
        if y_val is None:
            skips += 1; continue
        n_obs += 1
        f_t = p00 + 2.0 * p01 + p11 + _OBS_R
        inv_f = 1.0 / f_t; inv_sq = _sqrt(inv_f)
        k0, k1 = (p00 + p01) * inv_f, (p01 + p11) * inv_f
        log_det_f += _log(f_t)
        vy = y_val - (my0 + my1); my0 += k0 * vy; my1 += k1 * vy
        yw = vy * inv_sq; yty += yw * yw
        xt, xw = rows[t], []
        for j in range(p):
            vx = xt[j] - (mx0[j] + mx1[j])
            mx0[j] += k0 * vx; mx1[j] += k1 * vx
            wj = vx * inv_sq; xw.append(wj); xty[j] += wj * yw
        for j in range(p):
            wj, row = xw[j], xtx[j]
            for k in range(j, p): row[k] += wj * xw[k]
        a00, a01, a10, a11 = 1.0 - k0, -k0, -k1, 1.0 - k1
        t00, t01 = a00 * p00 + a01 * p01, a00 * p01 + a01 * p11
        t10, t11 = a10 * p00 + a11 * p01, a10 * p01 + a11 * p11
        p00 = t00 * a00 + t01 * a01 + _OBS_R * k0 * k0
        p01 = t00 * a10 + t01 * a11 + _OBS_R * k0 * k1
        p11 = t10 * a10 + t11 * a11 + _OBS_R * k1 * k1
    for j in range(p):
        for k in range(j + 1, p): xtx[k][j] = xtx[j][k]

    lam = [[xtx[i][j] + (prior_prec[i] if i == j else 0.0) for j in range(p)] for i in range(p)]
    lam_inv, log_det_lam = _solve_spd_inv(lam)
    beta = [sum(lam_inv[i][j] * xty[j] for j in range(p)) for i in range(p)]
    rss = max(0.0, yty - sum(beta[j] * xty[j] for j in range(p)))
    alpha_n, b_n = _ALPHA0 + 0.5 * n_obs, _B0 + 0.5 * rss
    log_ml = -0.5 * log_det_f + 0.5 * (log_v0_inv - log_det_lam) + math.lgamma(alpha_n) - alpha_n * _log(max(b_n, 1e-300))
    sc2 = b_n / alpha_n
    return log_ml, beta, [_sqrt(max(sc2 * lam_inv[j][j], _EPS)) for j in range(p)], 2.0 * alpha_n, skips


def _empty_result(rope: float) -> dict[str, Any]:
    return {
        "verdict": "insufficient", "personal_evidence_level": "C1", "beta_direct_mean": 0.0,
        "beta_direct_sd": 0.0, "beta_carry_mean": 0.0, "beta_carry_sd": 0.0, "cri_89": [0.0, 0.0],
        "cri_95": [0.0, 0.0], "prob_above_rope": 0.0, "prob_below_rope": 0.0, "rope_half_width": rope,
        "rho_bma": 0.0, "q_ratio_bma": 0.0, "n_obs": 0, "n_eff": 0.0, "ab_switches": 0,
        "calendar_days": 0, "kalman_missing_skips": 0, "carryover_warning": False,
        "design_recommendation": "continue_current_design", "leave_one_episode_out_stable": None,
        "per_protocol_vs_itt": {
            "total_cases": 0, "per_protocol_eligible": 0, "performed_action": 0, "performed_comparison": 0,
            "skipped_count": 0, "planned_count": 0, "partial_or_not_comparable_count": 0,
            "missing_outcome_count": 0, "itt_action_planned": 0, "itt_comparison_planned": 0,
        },
        "bma_weights": [], "not_a_diagnosis": True,
    }


def evaluate_n1_statespace(
    cases: Sequence[Mapping[str, Any]],
    *,
    rope_half_width: float = 0.35,
    min_eligible_cases: int = 6,
    min_per_arm: int = 3,
    min_n_eff_c3: float = 8.0,
    prior_beta_sd: float = 1.0,
    rho_grid: Sequence[float] = (0.0, 0.2, 0.4, 0.6, 0.75),
    q_ratio_grid: Sequence[float] = (0.02, 0.15),
    _check_stability: bool = True,
) -> dict[str, Any]:
    """Fit Bayesian BMA state-space N-of-1 model over a full calendar-day grid."""
    rope, min_elig, min_arm = _pos_float(rope_half_width, "rope_half_width"), _pos_int(min_eligible_cases, "min_eligible_cases"), _pos_int(min_per_arm, "min_per_arm")
    min_neff, prior_sd = _pos_float(min_n_eff_c3, "min_n_eff_c3"), _pos_float(prior_beta_sd, "prior_beta_sd")
    if not rho_grid or not q_ratio_grid: raise ValueError("rho_grid and q_ratio_grid must be non-empty")
    rhos = [_pos_float(r, "rho", allow_zero=True) for r in rho_grid]
    if any(r >= 1.0 for r in rhos): raise ValueError("rho values must be strictly less than 1.0")
    q_ratios = [_pos_float(q, "q_ratio", allow_zero=True) for q in q_ratio_grid]

    resolved: dict[date, dict[str, Any]] = {}
    for raw in cases:
        if not isinstance(raw, Mapping) or (cd := _parse_case_date(raw.get("case_date"))) is None: continue
        arm, status, score = str(raw.get("planned_arm") or "").strip().lower(), str(raw.get("execution_status") or "").strip().lower(), _opt_float(raw.get("outcome_score"))
        scored = status == "performed" and arm in ("action", "comparison") and score is not None
        prev = resolved.get(cd)
        if prev is None or scored or not prev["_scored"]:
            resolved[cd] = {
                "case_date": cd, "planned_arm": arm, "execution_status": status, "outcome_score": score,
                "synoptic_episode_id": raw.get("synoptic_episode_id"),
                "pressure_delta_24h": _opt_float(raw.get("pressure_delta_24h")), "_scored": scored,
            }
    if not resolved: return _empty_result(rope)

    d_min, d_max = min(resolved), max(resolved)
    cal_days = (d_max - d_min).days + 1
    pp = {k: 0 for k in ("total_cases", "per_protocol_eligible", "performed_action", "performed_comparison",
        "skipped_count", "planned_count", "partial_or_not_comparable_count", "missing_outcome_count",
        "itt_action_planned", "itt_comparison_planned")}
    pp["total_cases"] = len(resolved)
    y_raw: list[float | None] = []
    x_dir: list[float] = []
    x_syn_raw: list[float | None] = []
    obs_syn, obs_scores, arm_seq, day_dates = [], [], [], []
    for off in range(cal_days):
        cd = d_min + timedelta(days=off); day_dates.append(cd); it = resolved.get(cd)
        if it is None:
            y_raw.append(None); x_dir.append(0.0); x_syn_raw.append(None); continue
        arm, status, score = it["planned_arm"], it["execution_status"], it["outcome_score"]
        if arm == "action": pp["itt_action_planned"] += 1
        elif arm == "comparison": pp["itt_comparison_planned"] += 1
        if status == "skipped": pp["skipped_count"] += 1
        elif status == "planned": pp["planned_count"] += 1
        elif status in ("partial", "not_comparable") or arm not in ("action", "comparison"): pp["partial_or_not_comparable_count"] += 1
        elif score is None: pp["missing_outcome_count"] += 1
        if it["_scored"]:
            pp["per_protocol_eligible"] += 1
            pp["performed_action" if arm == "action" else "performed_comparison"] += 1
            x_dir.append(0.5 if arm == "action" else -0.5)
            arm_seq.append(arm); y_raw.append(score); obs_scores.append(score)
            sc_s = (it["pressure_delta_24h"] / 10.0) if it["pressure_delta_24h"] is not None else None
            x_syn_raw.append(sc_s)
            if sc_s is not None: obs_syn.append(sc_s)
        else:
            act_x = (0.5 if arm == "action" else -0.5) if (status == "performed" and arm in ("action", "comparison")) else 0.0
            y_raw.append(None); x_dir.append(act_x); x_syn_raw.append(None)

    n_obs, n_act, n_cmp = pp["per_protocol_eligible"], pp["performed_action"], pp["performed_comparison"]
    switches = sum(1 for a, b in zip(arm_seq, arm_seq[1:]) if a != b)
    x_carry = [0.0] + x_dir[:-1]
    y_mean = (sum(obs_scores) / n_obs) if n_obs else 0.0
    y_seq = [None if v is None else (v - y_mean) for v in y_raw]
    inv_var = 1.0 / (prior_sd * prior_sd)
    x_cols: list[list[float]] = [[1.0] * cal_days, x_dir, x_carry]
    prior_prec = [0.25 * inv_var, inv_var, inv_var]
    if len({round(v, 6) for v in obs_syn}) >= 2:
        syn_mean = sum(obs_syn) / len(obs_syn)
        x_cols.append([0.0 if v is None else (v - syn_mean) for v in x_syn_raw]); prior_prec.append(inv_var)
        if len(obs_syn) < n_obs:
            miss_rate = (n_obs - len(obs_syn)) / n_obs
            x_cols.append([(1.0 - miss_rate) if (yv is not None and sv is None) else (-miss_rate if yv is not None else 0.0) for yv, sv in zip(y_raw, x_syn_raw)])
            prior_prec.append(inv_var)
    log_v0_inv = sum(math.log(pr) for pr in prior_prec)
    x_rows = list(zip(*x_cols))

    def _bma(ys: list[float | None]) -> tuple[list[tuple[float, float, float, list[float], list[float], float, int]], list[float]]:
        fits = [(r, q, *_fit_grid_point(ys, x_cols, r, q, prior_prec, log_v0_inv, x_rows)) for r in rhos for q in q_ratios]
        max_l = max(f[2] for f in fits)
        ew = [math.exp(f[2] - max_l) for f in fits]; sw = sum(ew)
        return fits, [w / sw for w in ew]

    fits, weights = _bma(y_seq)
    kalman_skips = fits[0][6]
    rho_bma = sum(w * f[0] for w, f in zip(weights, fits))
    q_bma = sum(w * f[1] for w, f in zip(weights, fits))
    bd_mean = sum(w * f[3][1] for w, f in zip(weights, fits))
    if not _check_stability: return {"beta_direct_mean": bd_mean}

    bc_mean = sum(w * f[3][2] for w, f in zip(weights, fits))
    bd_sd = math.sqrt(max(sum(w * ((f[4][1] ** 2) * f[5] / max(f[5] - 2.0, _EPS) + (f[3][1] - bd_mean) ** 2) for w, f in zip(weights, fits)), 0.0))
    bc_sd = math.sqrt(max(sum(w * ((f[4][2] ** 2) * f[5] / max(f[5] - 2.0, _EPS) + (f[3][2] - bc_mean) ** 2) for w, f in zip(weights, fits)), 0.0))
    comps = [(w, f[3][1], f[4][1], f[5]) for w, f in zip(weights, fits)]
    df0 = comps[0][3]
    log_b = math.lgamma(0.5 * df0 + 0.5) - math.lgamma(0.5 * df0) - math.lgamma(0.5)
    p_above = sum(w * (1.0 - _student_t_cdf((rope - mu) / max(sc, _EPS), df, log_b)) for w, mu, sc, df in comps)
    p_below = sum(w * _student_t_cdf((-rope - mu) / max(sc, _EPS), df, log_b) for w, mu, sc, df in comps)
    cri_89 = [round(_mix_q(comps, 0.055, log_b), 4), round(_mix_q(comps, 0.945, log_b), 4)]
    cri_95 = [round(_mix_q(comps, 0.025, log_b), 4), round(_mix_q(comps, 0.975, log_b), 4)]
    carry_warn = bool(len({x_carry[i] for i, v in enumerate(y_raw) if v is not None}) >= 2 and abs(bc_mean) > 0.5 * max(abs(bd_mean), rope))
    n_eff = max(0.0, min(float(n_obs), float(n_obs) * (1.0 - rho_bma) / (1.0 + rho_bma)))

    loo_stable: bool | None = None
    if n_obs >= min_elig:
        scored_dates = {cd for cd, yv in zip(day_dates, y_seq) if yv is not None}
        ep_groups: dict[str, set[date]] = {}
        for cd, it in resolved.items():
            if isinstance(ep := it.get("synoptic_episode_id"), str) and ep.strip():
                ep_groups.setdefault(ep.strip(), set()).add(cd)
        blocks = list(ep_groups.values()) if len(ep_groups) >= 2 else [
            set(day_dates[b:b + 3]) for b in range(0, cal_days, 3)
        ]
        blocks = [blk for blk in blocks if blk & scored_dates]
        if len(blocks) >= 2:
            sign0, runs, ok = (1 if bd_mean > 0 else (-1 if bd_mean < 0 else 0)), 0, bd_mean != 0.0
            for blk in blocks:
                sub_y = [None if cd in blk else yv for cd, yv in zip(day_dates, y_seq)]
                if sum(1 for v in sub_y if v is not None) < 2: continue
                runs += 1
                sf, sw_ = _bma(sub_y)
                sm = sum(w * f[3][1] for w, f in zip(sw_, sf))
                if (1 if sm > 0 else (-1 if sm < 0 else 0)) != sign0:
                    ok = False; break
            loo_stable = ok if runs >= 2 else None

    if n_obs < min_elig or n_act < min_arm or n_cmp < min_arm:
        verdict, level = "insufficient", "C1"
    elif max(p_above, p_below) >= 0.90 and (cri_95[0] > 0.0 or cri_95[1] < 0.0):
        verdict = "tentative_difference"
        level = "C3" if (n_eff >= min_neff and switches >= 2 and loo_stable is True) else "C2"
    else:
        verdict, level = "no_clear_difference", "C2"

    return {
        "verdict": verdict, "personal_evidence_level": level,
        "beta_direct_mean": round(bd_mean, 4), "beta_direct_sd": round(bd_sd, 4),
        "beta_carry_mean": round(bc_mean, 4), "beta_carry_sd": round(bc_sd, 4),
        "cri_89": cri_89, "cri_95": cri_95, "prob_above_rope": round(p_above, 4),
        "prob_below_rope": round(p_below, 4), "rope_half_width": rope, "rho_bma": round(rho_bma, 4),
        "q_ratio_bma": round(q_bma, 4), "n_obs": n_obs, "n_eff": round(n_eff, 4),
        "ab_switches": switches, "calendar_days": cal_days, "kalman_missing_skips": kalman_skips,
        "carryover_warning": carry_warn,
        "design_recommendation": "switch_to_aabb_blocks" if carry_warn else "continue_current_design",
        "leave_one_episode_out_stable": loo_stable, "per_protocol_vs_itt": pp,
        "bma_weights": [{"rho": f[0], "q_ratio": f[1], "weight": round(w, 8)} for w, f in zip(weights, fits)],
        "not_a_diagnosis": True,
    }
