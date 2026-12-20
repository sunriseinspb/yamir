"""Markdown session report generator and experiment catalog loaders."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from ..config import EEG_SAMPLE_RATE, EXPERIMENTS_DIR

MIN_TAG_AFTER_SPAN_SEC = 120.0


def _fmt_min_bound(minutes: float) -> str:
    rounded = round(minutes, 1)
    if abs(rounded - round(rounded)) < 0.05:
        return str(int(round(rounded)))
    return f"{rounded:.1f}"


def _fit_aperiodic_chi(freqs: np.ndarray, psd: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    x = np.log10(freqs[mask])
    y = np.log10(np.maximum(psd[mask], 1e-20))
    slope, intercept = np.polyfit(x, y, 1)
    pred = slope * x + intercept
    ss_res = float(np.sum((y - pred) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - ss_res / max(ss_tot, 1e-20)
    return float(-slope), r2


def compute_aperiodic_slope_summary(
    session_dir: Path,
    *,
    has_calibration: bool = False,
) -> Optional[Dict[str, Any]]:
    """Compute frontal (AF7+AF8) 1/f spectral exponent chi (2-40 Hz excl. 8-13 Hz) on pure 2s windows."""
    segments_dir = Path(session_dir) / "segments"
    if not segments_dir.is_dir():
        return None

    win_len = int(EEG_SAMPLE_RATE * 2)  # 512 samples (2.0 s)
    hann = np.hanning(win_len)
    hann_norm = float(np.sum(hann**2) * EEG_SAMPLE_RATE)
    freqs = np.fft.rfftfreq(win_len, d=1.0 / EEG_SAMPLE_RATE)
    mask_broad = ((freqs >= 2.0) & (freqs < 8.0)) | ((freqs > 13.0) & (freqs <= 40.0))

    session_t0: Optional[float] = None
    points: List[tuple[float, float, float]] = []  # (min_from_start, chi, r2)

    for seg in sorted(segments_dir.iterdir()):
        if not seg.is_dir():
            continue
        eeg_path = seg / "eeg.csv"
        metrics_path = seg / "metrics.jsonl"
        if not eeg_path.is_file() or not metrics_path.is_file():
            continue
        seg_metrics = _read_jsonl(metrics_path)
        if len(seg_metrics) < 8:
            continue

        m_ts = [_parse_ts(m.get("ts")) for m in seg_metrics]
        valid_pairs = [(ts, m) for ts, m in zip(m_ts, seg_metrics) if ts is not None]
        if len(valid_pairs) < 8:
            continue
        seg_t0 = valid_pairs[0][0]
        seg_t1 = valid_pairs[-1][0]
        seg_dur = seg_t1 - seg_t0
        if seg_dur < 4.0:
            continue
        if session_t0 is None:
            session_t0 = seg_t0

        try:
            eeg = np.loadtxt(eeg_path, delimiter=",", skiprows=1, dtype=np.float64)
        except Exception:
            continue
        if eeg.ndim != 2 or eeg.shape[1] < 4 or eeg.shape[0] < win_len:
            continue

        n_samples = eeg.shape[0]
        eff_fs = n_samples / seg_dur
        n_wins = n_samples // win_len
        m_idx = 0

        for w in range(n_wins):
            s0 = w * win_len
            s1 = s0 + win_len
            t_start = seg_t0 + (s0 / eff_fs)
            t_stop = seg_t0 + (s1 / eff_fs)
            t_mid = 0.5 * (t_start + t_stop)

            while m_idx < len(valid_pairs) and valid_pairs[m_idx][0] < t_start:
                m_idx += 1
            win_m: List[Dict[str, Any]] = []
            j = m_idx
            while j < len(valid_pairs) and valid_pairs[j][0] <= t_stop:
                win_m.append(valid_pairs[j][1])
                j += 1
            if not win_m:
                continue
            if not all(
                m.get("contact_ok") and m.get("stillness_ok") and not m.get("speech_or_blink_likely")
                for m in win_m
            ):
                continue

            chunk = eeg[s0:s1, :]
            frontal = chunk[:, [1, 2]]  # AF7, AF8
            stds = np.std(frontal - np.mean(frontal, axis=0), axis=0)
            if np.any(stds < 0.5) or np.any(stds > 150.0):
                continue

            psds = []
            for ch in (1, 2):
                sig = chunk[:, ch] - np.mean(chunk[:, ch])
                spec = np.fft.rfft(sig * hann)
                psds.append((np.abs(spec) ** 2) / hann_norm)
            psd_front = 0.5 * (psds[0] + psds[1])
            chi, r2 = _fit_aperiodic_chi(freqs, psd_front, mask_broad)
            points.append(((t_mid - session_t0) / 60.0, chi, r2))

    # Exclude first 2.2 min calibration phase if calibrated and enough working windows remain
    work_pts = [p for p in points if p[0] >= 2.2] if has_calibration else points
    if len(work_pts) < 10:
        work_pts = points
    if len(work_pts) < 10:
        return None

    mins = np.array([p[0] for p in work_pts], dtype=np.float64)
    chis = np.array([p[1] for p in work_pts], dtype=np.float64)
    r2s = np.array([p[2] for p in work_pts], dtype=np.float64)
    mid = len(work_pts) // 2
    early_chi = float(np.mean(chis[:mid]))
    late_chi = float(np.mean(chis[mid:]))
    span_min = float(mins[-1] - mins[0])
    drift_per_10m = float(np.polyfit(mins, chis, 1)[0] * 10.0) if span_min >= 3.0 else 0.0

    return {
        "windows": len(work_pts),
        "mean_chi": round(float(np.mean(chis)), 3),
        "std_chi": round(float(np.std(chis)), 3),
        "mean_r2": round(float(np.mean(r2s)), 2),
        "early_chi": round(early_chi, 3),
        "late_chi": round(late_chi, 3),
        "delta_chi": round(late_chi - early_chi, 3),
        "drift_per_10m": round(drift_per_10m, 3),
    }


def load_templates() -> List[Dict[str, Any]]:
    path = EXPERIMENTS_DIR / "templates.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def load_hypotheses() -> List[Dict[str, Any]]:
    path = EXPERIMENTS_DIR / "hypotheses.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def load_radar_digest() -> Dict[str, Any]:
    path = EXPERIMENTS_DIR / "radar_digest.json"
    if not path.is_file():
        return {"issue_number": 0, "title": "Научный радар Ямира", "items": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _parse_ts(ts_str: Optional[str]) -> Optional[float]:
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _band_nd(row: Dict[str, Any], band: str) -> float:
    bnd = row.get("bands_no_delta")
    if isinstance(bnd, dict) and band in bnd:
        return float(bnd[band])
    bands = row.get("bands") or {}
    if band in bands:
        denom = max(1e-6, 1.0 - float(bands.get("delta", 0.0)))
        return float(bands[band]) / denom
    return 0.0


def _longest_streak_min(
    timestamps: List[float], states: List[str], target_state: str, *, gap_tolerance_sec: float = 15.0
) -> float:
    best_sec = 0.0
    streak_start: Optional[float] = None
    last_match: Optional[float] = None
    for ts, st in zip(timestamps, states):
        if st == target_state:
            if streak_start is None or last_match is None or (ts - last_match) > gap_tolerance_sec:
                streak_start = ts
            last_match = ts
            best_sec = max(best_sec, last_match - streak_start)
        elif last_match is not None and (ts - last_match) > gap_tolerance_sec:
            streak_start = None
            last_match = None
    return round(best_sec / 60.0, 1)


def compute_engine_limits(
    metrics: List[Dict[str, Any]], notes: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Compute personal focus/overload endurance streaks, fatigue onset, and tag effects."""
    if not metrics:
        return {
            "max_focus_streak_min": 0.0,
            "max_overload_streak_min": 0.0,
            "first_fatigue_onset_min": None,
            "tag_effects": [],
            "skipped_short_tags": [],
        }

    timestamps: List[float] = []
    fallback_t = 0.0
    for m in metrics:
        parsed = _parse_ts(m.get("ts"))
        if parsed is None:
            timestamps.append(fallback_t)
            fallback_t += 0.25
        else:
            timestamps.append(parsed)
            fallback_t = parsed + 0.25

    t0 = timestamps[0]
    t_end = timestamps[-1]
    states = [str(m.get("state_kind") or "neutral") for m in metrics]

    max_focus_min = _longest_streak_min(timestamps, states, "focus", gap_tolerance_sec=15.0)
    max_overload_min = _longest_streak_min(timestamps, states, "overload", gap_tolerance_sec=15.0)

    # First sustained fatigue onset after first 10 minutes
    first_fatigue_min: Optional[float] = None
    early_pure = [
        _band_nd(m, "theta")
        for ts, m in zip(timestamps, metrics)
        if (ts - t0) <= 600.0
        and m.get("contact_ok")
        and m.get("stillness_ok")
        and not m.get("speech_or_blink_likely")
    ]
    if len(early_pure) >= 20:
        base_theta = float(np.mean(early_pure))
        pure_pts = [
            (ts, float(m.get("engagement_index", 1.0)), _band_nd(m, "theta"))
            for ts, m in zip(timestamps, metrics)
            if m.get("contact_ok")
            and m.get("stillness_ok")
            and not m.get("speech_or_blink_likely")
            and m.get("engagement_index") is not None
        ]
        left = 0
        for right, (ts_r, _, _) in enumerate(pure_pts):
            while left < right and (ts_r - pure_pts[left][0]) > 180.0:
                left += 1
            if (ts_r - t0) < 600.0 or (right - left + 1) < 20:
                continue
            if (ts_r - pure_pts[left][0]) < 120.0:
                continue
            win = pure_pts[left : right + 1]
            eng_avg = sum(p[1] for p in win) / len(win)
            th_avg = sum(p[2] for p in win) / len(win)
            if eng_avg < 0.85 and (th_avg - base_theta) >= 0.04:
                first_fatigue_min = round((pure_pts[left][0] - t0) / 60.0, 1)
                break

    # Before -> After tag comparison on clean no-speech windows
    pure_indexed = [
        (ts, m)
        for ts, m in zip(timestamps, metrics)
        if m.get("contact_ok")
        and m.get("stillness_ok")
        and not m.get("speech_or_blink_likely")
        and m.get("engagement_index") is not None
    ]
    tag_effects: List[Dict[str, Any]] = []
    skipped_short_tags: List[Dict[str, Any]] = []
    seen_keys = set()
    for note in notes:
        tag = str(note.get("tag") or "").strip()
        if not tag or tag == "stimulus_end":
            continue
        ts_note = _parse_ts(note.get("ts"))
        if ts_note is None:
            continue
        dedup_key = f"{tag}:{round(ts_note, -1)}"
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        before_avail_sec = min(720.0, max(0.0, ts_note - t0))
        after_avail_sec = max(0.0, t_end - ts_note)
        before_label = _fmt_min_bound(before_avail_sec / 60.0)
        after_avail_min = round(after_avail_sec / 60.0, 1)

        if after_avail_sec < MIN_TAG_AFTER_SPAN_SEC:
            skipped_short_tags.append(
                {
                    "tag": tag,
                    "note": str(note.get("note") or ""),
                    "ts": str(note.get("ts") or ""),
                    "after_minutes": after_avail_min,
                }
            )
            continue

        before = [m for ts, m in pure_indexed if (ts_note - 720.0) <= ts < ts_note]
        if tag == "coffee":
            after_delayed = [
                m for ts, m in pure_indexed if (ts_note + 900.0) <= ts <= (ts_note + 2400.0)
            ]
            if len(after_delayed) >= 10:
                after = after_delayed
                after_hi = _fmt_min_bound(min(40.0, after_avail_sec / 60.0))
                win_label = f"-{before_label}..0м → +15..+{after_hi}м"
            else:
                after = [m for ts, m in pure_indexed if ts_note <= ts <= (ts_note + 900.0)]
                after_hi = _fmt_min_bound(min(15.0, after_avail_sec / 60.0))
                win_label = f"-{before_label}..0м → 0..+{after_hi}м"
        else:
            after = [m for ts, m in pure_indexed if ts_note <= ts <= (ts_note + 900.0)]
            after_hi = _fmt_min_bound(min(15.0, after_avail_sec / 60.0))
            win_label = f"-{before_label}..0м → 0..+{after_hi}м"

        if len(before) < 10 or len(after) < 10:
            continue

        b_eng = float(np.mean([m["engagement_index"] for m in before]))
        a_eng = float(np.mean([m["engagement_index"] for m in after]))
        b_beta = float(np.mean([_band_nd(m, "beta") for m in before])) * 100.0
        a_beta = float(np.mean([_band_nd(m, "beta") for m in after])) * 100.0
        b_alpha = float(np.mean([_band_nd(m, "alpha") for m in before])) * 100.0
        a_alpha = float(np.mean([_band_nd(m, "alpha") for m in after])) * 100.0

        tag_effects.append(
            {
                "tag": tag,
                "note": str(note.get("note") or ""),
                "ts": str(note.get("ts") or ""),
                "window_label": win_label,
                "after_minutes": after_avail_min,
                "before_windows": len(before),
                "after_windows": len(after),
                "before_eng": round(b_eng, 2),
                "after_eng": round(a_eng, 2),
                "delta_eng": round(a_eng - b_eng, 2),
                "before_beta_pct": round(b_beta, 1),
                "after_beta_pct": round(a_beta, 1),
                "before_alpha_pct": round(b_alpha, 1),
                "after_alpha_pct": round(a_alpha, 1),
            }
        )

    return {
        "max_focus_streak_min": max_focus_min,
        "max_overload_streak_min": max_overload_min,
        "first_fatigue_onset_min": first_fatigue_min,
        "tag_effects": tag_effects,
        "skipped_short_tags": skipped_short_tags,
    }


def generate_session_report(session_dir: Path) -> Path:
    """Summarize metrics, signal quality, events, and notes into report.md."""
    session_dir = Path(session_dir)
    manifest_path = session_dir / "session.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.is_file()
        else {"session_id": session_dir.name}
    )

    baseline_path = session_dir / "baseline.json"
    baseline = (
        json.loads(baseline_path.read_text(encoding="utf-8"))
        if baseline_path.is_file()
        else None
    )

    metrics: List[Dict[str, Any]] = []
    segments_dir = session_dir / "segments"
    if segments_dir.is_dir():
        for seg in sorted(segments_dir.iterdir()):
            if seg.is_dir():
                metrics.extend(_read_jsonl(seg / "metrics.jsonl"))

    events = _read_jsonl(session_dir / "events.jsonl")
    notes = _read_jsonl(session_dir / "notes.jsonl")

    clean_rows = [m for m in metrics if m.get("contact_ok") and m.get("stillness_ok")]
    total_m = len(metrics)
    clean_m = len(clean_rows)
    clean_pct = round(100.0 * clean_m / total_m, 1) if total_m > 0 else 0.0

    band_avgs: Dict[str, float] = {}
    for band in ("delta", "theta", "alpha", "beta", "gamma"):
        vals = [m["bands"][band] for m in clean_rows if "bands" in m and band in m["bands"]]
        band_avgs[band] = round(float(np.mean(vals)) * 100.0, 1) if vals else 0.0

    # Clean working windows (without speech/blink Delta surges)
    no_speech_rows = [m for m in clean_rows if not m.get("speech_or_blink_likely")]
    nd_avgs: Dict[str, float] = {}
    for band in ("theta", "alpha", "beta", "gamma"):
        vals = [
            m["bands_no_delta"][band]
            for m in no_speech_rows
            if "bands_no_delta" in m and band in m["bands_no_delta"]
        ]
        if not vals:
            # Fallback for older logs without bands_no_delta
            vals = [
                m["bands"][band] / max(1e-6, 1.0 - m["bands"].get("delta", 0.0))
                for m in no_speech_rows
                if "bands" in m and band in m["bands"]
            ]
        nd_avgs[band] = round(float(np.mean(vals)) * 100.0, 1) if vals else 0.0

    eng_vals = [
        m["engagement_index"]
        for m in no_speech_rows
        if m.get("engagement_index") is not None
    ]
    eng_mean = round(float(np.mean(eng_vals)), 2) if eng_vals else None

    state_labels = {
        "focus": "Собранный фокус",
        "neutral": "Ровный рабочий фон",
        "dmn_rest": "Спокойный покой (DMN)",
        "fatigue": "Копится туман / усталость",
        "overload": "Высокое напряжение",
        "speech_blink": "Возможна речь / моргание",
        "artifact": "Движение / слабый контакт",
    }
    state_counts: Dict[str, int] = {}
    for m in metrics:
        k = m.get("state_kind")
        if k:
            state_counts[k] = state_counts.get(k, 0) + 1

    fnirs_vals = [m["fnirs_load"] for m in clean_rows if m.get("fnirs_load") is not None]
    fnirs_mean = round(float(np.mean(fnirs_vals)), 3) if fnirs_vals else None

    duration_min = round(float(manifest.get("duration_sec", 0.0)) / 60.0, 1)
    lines: List[str] = [
        f"# Отчёт сессии `{manifest.get('session_id', session_dir.name)}`",
        "",
        "## Сводка",
        f"- **Шаблон:** `{manifest.get('template_id', '—')}`",
        f"- **Устройство:** `{manifest.get('connector_id', '—')}`",
        f"- **Длительность:** {duration_min} мин ({manifest.get('duration_sec', 0)} с), сегментов: {len(manifest.get('segments', []))}",
        f"- **Сырые сэмплы:** EEG {manifest.get('total_eeg_samples', 0)} · Optics {manifest.get('total_opt_samples', 0)} · Motion {manifest.get('total_mot_samples', 0)}",
        f"- **Доля чистого сигнала (контакт + неподвижность):** **{clean_pct}%** ({clean_m} / {total_m} окон)",
        f"- **Переподключений BLE:** {manifest.get('reconnect_count', 0)}",
    ]

    if manifest.get("subjective_before") is not None or manifest.get("subjective_after") is not None:
        lines.append(
            f"- **Субъективная ясность (1–5):** до = {manifest.get('subjective_before', '—')} → после = {manifest.get('subjective_after', '—')}"
        )

    if manifest.get("prompt_text"):
        lines.append(f"- **Вопрос на инкубацию:** «{manifest['prompt_text']}»")

    lines.extend(["", "## Калибровка и физика сигнала"])
    if baseline:
        berger_text = (
            "подтверждён (Alpha при закрытых глазах выше)"
            if baseline.get("berger_effect_detected")
            else "не выражен (проверить посадку/сухость электродов или длительность калибровки)"
        )
        lines.extend(
            [
                f"- **Эффект Бергера:** {berger_text}",
                f"- **Alpha (открытые / закрытые глаза):** {round(baseline.get('alpha_open_mean', 0) * 100, 1)}% / {round(baseline.get('alpha_closed_mean', 0) * 100, 1)}%",
            ]
        )
    else:
        lines.append("- Персональная калибровка в этой сессии не сохранялась.")

    lines.extend(
        [
            "",
            "## Средний профиль чистых окон (все 5 ритмов)",
            f"- **Delta:** {band_avgs['delta']}% | **Theta:** {band_avgs['theta']}% | **Alpha:** {band_avgs['alpha']}% | **Beta:** {band_avgs['beta']}% | **Gamma:** {band_avgs['gamma']}%",
            "",
            "## Чистый профиль без помех речи (4–45 Гц)",
            f"- **Theta:** {nd_avgs['theta']}% | **Alpha:** {nd_avgs['alpha']}% | **Beta:** {nd_avgs['beta']}% | **Gamma:** {nd_avgs['gamma']}%",
        ]
    )
    if eng_mean is not None:
        lines.append(f"- **Средний индекс вовлечённости `Beta / (Alpha + Theta)`:** {eng_mean:.2f}")
    if fnirs_mean is not None:
        lines.append(f"- **Средний сдвиг fNIRS относительно базы:** {fnirs_mean:+.3f}")

    if state_counts and total_m > 0:
        lines.extend(["", "## Распределение по человеческим состояниям"])
        for kind, cnt in sorted(state_counts.items(), key=lambda item: item[1], reverse=True):
            pct = round(100.0 * cnt / total_m, 1)
            lines.append(f"- **{state_labels.get(kind, kind)}:** {pct}% ({cnt} окон)")

    limits = compute_engine_limits(metrics, notes)
    lines.extend(
        [
            "",
            "## Лимиты двигателя и отклик на метки",
            f"- **Макс. непрерывная серия собранного фокуса:** {limits['max_focus_streak_min']:.1f} мин",
            f"- **Макс. серия турбо / высокого напряжения:** {limits['max_overload_streak_min']:.1f} мин",
            f"- **Первое устойчивое появление усталости:** {str(limits['first_fatigue_onset_min']) + ' мин' if limits['first_fatigue_onset_min'] is not None else 'не зафиксировано'}",
        ]
    )
    for eff in limits.get("tag_effects", []):
        sign = "+" if eff["delta_eng"] >= 0 else ""
        note_sfx = f" ({eff['note']})" if eff.get("note") else ""
        lines.append(
            f"- **Отклик на `#{eff['tag']}`{note_sfx} [{eff['window_label']}]:** "
            f"ENG {eff['before_eng']:.2f} → {eff['after_eng']:.2f} ({sign}{eff['delta_eng']:.2f}), "
            f"Beta {eff['before_beta_pct']:.1f}% → {eff['after_beta_pct']:.1f}%, "
            f"Alpha {eff['before_alpha_pct']:.1f}% → {eff['after_alpha_pct']:.1f}%"
        )
    for sk in limits.get("skipped_short_tags", []):
        note_sfx = f" ({sk['note']})" if sk.get("note") else ""
        lines.append(
            f"- **Метка `#{sk['tag']}`{note_sfx}:** отклик не считался — до конца записи оставалось {sk['after_minutes']:.1f} мин (нужно ≥ 2.0 мин)."
        )

    aperiodic = compute_aperiodic_slope_summary(session_dir, has_calibration=bool(baseline))
    if aperiodic is not None:
        dsign = "+" if aperiodic["delta_chi"] >= 0 else ""
        drsign = "+" if aperiodic["drift_per_10m"] >= 0 else ""
        lines.extend(
            [
                "",
                "## Апериодический наклон `1/f` (пилот `C2`, лобные AF7/AF8 · 2–40 Гц без Alpha)",
                f"- **Экспонента `χ` (больше = круче спад / выше торможение):** {aperiodic['mean_chi']:.3f} ± {aperiodic['std_chi']:.3f} (`R² = {aperiodic['mean_r2']:.2f}`, {aperiodic['windows']} чистых 2-с окон)",
                f"- **Динамика (1-я → 2-я половина рабочего блока):** {aperiodic['early_chi']:.3f} → {aperiodic['late_chi']:.3f} ({dsign}{aperiodic['delta_chi']:.3f}), дрейф {drsign}{aperiodic['drift_per_10m']:.3f} / 10 мин",
            ]
        )

    lines.extend(["", "## События правил и связи"])
    if events:
        for ev in events:
            lines.append(
                f"- `{ev.get('ts', '')}` — **{ev.get('action') or ev.get('kind')}** ({ev.get('reason', '')})"
            )
    else:
        lines.append("- Событий срабатывания правил или обрывов не зафиксировано.")

    lines.extend(["", "## Метки контекста и заметки"])
    if notes:
        for n in notes:
            extra = f": {n['note']}" if n.get("note") else ""
            lines.append(f"- `{n.get('ts', '')}` — `#{n.get('tag', 'note')}`{extra}")
    if manifest.get("reflection_note"):
        lines.append(f"- **Итоговая рефлексия после сессии:** {manifest['reflection_note']}")
    if not notes and not manifest.get("reflection_note"):
        lines.append("- Заметки не добавлялись.")

    lines.extend(
        [
            "",
            "## Честные ограничения данных",
            "- Потребительский 4-канальный ЭЭГ не ставит медицинских диагнозов и чувствителен к речи/жеванию.",
            "- Выводы строятся только по чистым окнам с подтверждённым контактом электродов и неподвижностью.",
        ]
    )

    out_path = session_dir / "report.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


_SESSION_LIMITS_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}


def _load_session_limits_cached(sdir: Path, duration_sec: float) -> Dict[str, Any]:
    key = str(sdir.resolve())
    cached = _SESSION_LIMITS_CACHE.get(key)
    if cached is not None and cached[0] == duration_sec:
        return cached[1]
    metrics: List[Dict[str, Any]] = []
    segments_dir = sdir / "segments"
    if segments_dir.is_dir():
        for seg in sorted(segments_dir.iterdir()):
            if seg.is_dir():
                metrics.extend(_read_jsonl(seg / "metrics.jsonl"))
    notes = _read_jsonl(sdir / "notes.jsonl")
    limits = compute_engine_limits(metrics, notes)
    _SESSION_LIMITS_CACHE[key] = (duration_sec, limits)
    return limits


def build_personal_insights(sessions_root: Path) -> Dict[str, Any]:
    """Summarize cross-session observations with strict N=evidence honesty."""
    root = Path(sessions_root)
    if not root.is_dir():
        return {
            "session_count": 0,
            "total_minutes": 0.0,
            "evidence": "C0",
            "positives": [],
            "negatives": [],
            "watch_next": [],
            "engine_limits": {
                "best_focus_streak_min": 0.0,
                "max_overload_streak_min": 0.0,
                "recent_tag_effects": [],
            },
        }

    manifests: List[Dict[str, Any]] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        mp = d / "session.json"
        if not mp.is_file():
            continue
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if m.get("status") == "completed" and float(m.get("duration_sec", 0)) >= 60:
            m["_dir"] = d
            manifests.append(m)

    n_sessions = len(manifests)
    if n_sessions == 0:
        return {
            "session_count": 0,
            "total_minutes": 0.0,
            "avg_clean_pct": 0.0,
            "evidence": "C0 · нет завершённых сессий",
            "positives": [],
            "negatives": [],
            "watch_next": ["Запиши хотя бы 1–2 рабочих блока по 45–60 минут с 2-минутной калибровкой."],
            "engine_limits": {
                "best_focus_streak_min": 0.0,
                "max_overload_streak_min": 0.0,
                "recent_tag_effects": [],
            },
        }

    total_min = round(sum(float(m.get("duration_sec", 0)) for m in manifests) / 60.0, 1)
    avg_clean = round(float(np.mean([float(m.get("clean_pct", 0)) for m in manifests])), 1)
    total_reconnects = sum(int(m.get("reconnect_count", 0)) for m in manifests)

    has_multi_seg = any(len(m.get("segments", [])) >= 2 for m in manifests)
    long_sessions = [m for m in manifests if float(m.get("duration_sec", 0)) >= 4500]

    best_focus_min = 0.0
    max_overload_min = 0.0
    recent_tag_effects: List[Dict[str, Any]] = []
    for m in manifests[-6:]:
        lim = _load_session_limits_cached(m["_dir"], float(m.get("duration_sec", 0)))
        best_focus_min = max(best_focus_min, float(lim.get("max_focus_streak_min", 0.0)))
        max_overload_min = max(max_overload_min, float(lim.get("max_overload_streak_min", 0.0)))
        for eff in lim.get("tag_effects", []):
            recent_tag_effects.append({**eff, "session_id": m.get("session_id", m["_dir"].name)})
    recent_tag_effects = recent_tag_effects[-4:]

    positives = [
        f"Стабильность канала: {n_sessions} сессий ({total_min} мин суммарно), {total_reconnects} обрывов BLE, в среднем {avg_clean}% чистого сигнала."
    ]
    if best_focus_min > 0:
        positives.append(
            f"Зафиксированный лимит фокуса: макс. непрерывная серия {best_focus_min:.1f} мин (турбо/перегрев до {max_overload_min:.1f} мин)."
        )
    if has_multi_seg:
        positives.append("Непрерывные блоки > 60 мин пишутся ровно и автоматически переходят на новый часовой сегмент без потерь.")

    negatives: List[str] = []
    if long_sessions:
        negatives.append("Ношение ободка > 75 мин подряд снижает качество контакта под конец блока (посадка/подсыхание электродов).")
    missing_cal = sum(1 for m in manifests if not (m["_dir"] / "baseline.json").is_file())
    if missing_cal:
        negatives.append(f"В {missing_cal} из {n_sessions} сессий не сохранялась 2-мин калибровка — без неё индивидуальный порог усталости грубее.")

    watch_next = [
        "Сравнить короткий подъём на 2 мин против полноценной 10–12-мин паузы без чатов и экрана.",
        "Проверить 1–2 вечерних DMN-сеанса с локальным нейро-голосом (кнопка «Взять базу за сегодня» экономит повторную калибровку).",
        "Делать 2-мин калибровку один раз утром — далее переиспользовать её в следующих блоках дня.",
    ]

    return {
        "session_count": n_sessions,
        "total_minutes": total_min,
        "avg_clean_pct": avg_clean,
        "evidence": f"C1–C2 · ранние наблюдения по {n_sessions} сессиям ({total_min} мин)",
        "positives": positives,
        "negatives": negatives,
        "watch_next": watch_next,
        "engine_limits": {
            "best_focus_streak_min": round(best_focus_min, 1),
            "max_overload_streak_min": round(max_overload_min, 1),
            "recent_tag_effects": recent_tag_effects,
        },
    }
