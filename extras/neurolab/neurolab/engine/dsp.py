"""Pure NumPy real-time spectral EEG, QC gate, EMA + 4s state stabilization, and rolling fNIRS."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional

import numpy as np

from ..connectors.base import StreamBatch
from ..config import EEG_CHANNEL_NAMES, EEG_SAMPLE_RATE, MOTION_SAMPLE_RATE, OPTICS_SAMPLE_RATE

BAND_RANGES: Dict[str, tuple[float, float]] = {
    "delta": (1.0, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
    "gamma": (30.0, 45.0),
}
WORKING_BANDS = ("theta", "alpha", "beta", "gamma")
SPECTRUM_STEP_HZ = 0.5
SPECTRUM_NUM_BINS = 80  # 0.5 .. 40.0 Hz at 0.5 Hz resolution
SPECTRUM_DYNAMIC_RANGE_DB = 30.0
_SPECTRUM_TARGET_FREQS = np.arange(1, SPECTRUM_NUM_BINS + 1, dtype=np.float64) * SPECTRUM_STEP_HZ


def _extract_spectrum_bins_40hz(
    freqs: np.ndarray,
    power_clean: np.ndarray,
    *,
    flatline: bool = False,
) -> List[int]:
    """Convert one-sided PSD into 80 compact 0..100 bins covering 0.5..40.0 Hz (30 dB log-PSD)."""
    if flatline or freqs.size < 2 or power_clean.size != freqs.size:
        return [0] * SPECTRUM_NUM_BINS
    vals = np.interp(_SPECTRUM_TARGET_FREQS, freqs, power_clean, left=0.0, right=0.0)
    vals[0] = 0.0  # Exclude 0.5 Hz DC/drift below valid 1.0 Hz band
    valid = vals[1:]
    max_power = float(np.max(valid)) if valid.size > 0 else 0.0
    if not np.isfinite(max_power) or max_power <= 1e-12:
        return [0] * SPECTRUM_NUM_BINS
    max_db = float(10.0 * np.log10(max_power))
    floor_db = max_db - SPECTRUM_DYNAMIC_RANGE_DB
    out: List[int] = [0]
    for v in valid:
        fv = float(v)
        if not np.isfinite(fv) or fv <= 1e-12:
            out.append(0)
        else:
            db = 10.0 * float(np.log10(fv))
            norm = max(0.0, min(1.0, (db - floor_db) / SPECTRUM_DYNAMIC_RANGE_DB))
            out.append(int(round(norm * 100.0)))
    return out


@dataclass
class DSPFrame:
    """Single processed real-time snapshot emitted at ~4-10 Hz."""

    timestamp_utc: str
    ready: bool
    bands: Dict[str, float]
    bands_no_delta: Dict[str, float]
    z_scores: Dict[str, Optional[float]]
    electrode_quality: Dict[str, Dict[str, object]]
    contact_ok: bool
    stillness_ok: bool
    speech_or_blink_likely: bool
    movement_index: float
    fnirs_load: Optional[float]
    optics_raw_mean: Optional[float]
    engagement_index: float
    relax_index: float
    fatigue_index: float
    state_kind: str
    state_label: str
    state_reason: str
    raw_state_kind: str = "buffering"
    waveforms: List[List[float]] = field(default_factory=list)
    spectrum_bins: Dict[str, List[int]] = field(default_factory=dict)
    eeg_seq: int = 0

    def to_dict(self) -> Dict[str, object]:
        return {
            "timestamp_utc": self.timestamp_utc,
            "ready": self.ready,
            "bands": {k: round(v, 4) for k, v in self.bands.items()},
            "bands_no_delta": {k: round(v, 4) for k, v in self.bands_no_delta.items()},
            "z_scores": {
                k: (round(v, 3) if v is not None else None)
                for k, v in self.z_scores.items()
            },
            "electrode_quality": self.electrode_quality,
            "contact_ok": self.contact_ok,
            "stillness_ok": self.stillness_ok,
            "speech_or_blink_likely": self.speech_or_blink_likely,
            "movement_index": round(self.movement_index, 4),
            "fnirs_load": round(self.fnirs_load, 4) if self.fnirs_load is not None else None,
            "engagement_index": round(self.engagement_index, 3),
            "relax_index": round(self.relax_index, 4),
            "fatigue_index": round(self.fatigue_index, 4),
            "state_kind": self.state_kind,
            "raw_state_kind": self.raw_state_kind,
            "state_label": self.state_label,
            "state_reason": self.state_reason,
            "waveforms": self.waveforms,
            "spectrum_bins": self.spectrum_bins,
            "spectrum_step_hz": SPECTRUM_STEP_HZ,
            "eeg_seq": self.eeg_seq,
        }


def interpret_human_state(
    *,
    ready: bool,
    contact_ok: bool,
    stillness_ok: bool,
    speech_or_blink_likely: bool,
    bands_no_delta: Dict[str, float],
    z_scores: Dict[str, Optional[float]],
    engagement_index: float,
    relax_index: float,
    fatigue_index: float,
    fnirs_load: Optional[float],
) -> tuple[str, str, str]:
    """Translate multi-wave combinations + fNIRS into transparent human-readable states."""
    if not ready:
        return ("buffering", "Набираю сигнал…", "Ждём 1–2 секунды устойчивого буфера с ободка.")
    if not contact_ok or not stillness_ok:
        return (
            "artifact",
            "Движение или слабый контакт",
            "Поправь ободок или замри; сырая запись продолжается без потерь.",
        )
    if speech_or_blink_likely:
        return (
            "speech_blink",
            "Возможна речь или моргание",
            "Всплеск Delta > 42% (артефакт диктовки/мимики); запись пишется полностью, дневной индекс на паузе.",
        )

    theta_nd = bands_no_delta.get("theta", 0.0)
    alpha_nd = bands_no_delta.get("alpha", 0.0)
    beta_nd = bands_no_delta.get("beta", 0.0)
    gamma_nd = bands_no_delta.get("gamma", 0.0)
    calibrated = z_scores.get("alpha") is not None and z_scores.get("theta") is not None

    # 1. Relaxed DMN / Alpha-Theta rest
    dmn_hit = (
        (relax_index >= 0.8 and beta_nd <= 0.36)
        if calibrated
        else (alpha_nd >= 0.28 and beta_nd <= 0.30)
    )
    if dmn_hit:
        return (
            "dmn_rest",
            "Спокойный покой (DMN)",
            "Вместе выросли Alpha и Theta при спокойной Beta — режим отдыха и свободных ассоциаций.",
        )

    # 2. Fatigue / cognitive fog: Theta climbs while Beta falls
    fatigue_hit = (
        (fatigue_index >= 0.75 and engagement_index < 0.65)
        if calibrated
        else (theta_nd >= 0.34 and engagement_index < 0.52)
    )
    if fatigue_hit:
        return (
            "fatigue",
            "Копится туман / усталость",
            "Theta растёт на фоне спада Beta — рабочая концентрация ослабевает.",
        )

    # 3. High strain / tension: joint Beta + Gamma with suppressed Alpha
    if beta_nd >= 0.40 and gamma_nd >= 0.24 and alpha_nd <= 0.14:
        return (
            "overload",
            "Высокое напряжение",
            "Одновременно высокие Beta и Gamma при низкой Alpha (интенсивная нагрузка или напряжение лица).",
        )

    # 4. Engaged focus: active Beta relative to Theta + Alpha
    if engagement_index >= 0.62 or (beta_nd >= 0.34 and theta_nd <= 0.30):
        fnirs_note = (
            " · рост префронтального fNIRS"
            if fnirs_load is not None and fnirs_load > 0.5
            else ""
        )
        return (
            "focus",
            "Собранный фокус",
            f"Активная рабочая Beta при спокойной Theta (индекс вовлечённости {engagement_index:.2f}){fnirs_note}.",
        )

    return (
        "neutral",
        "Ровный рабочий фон",
        "Сбалансированное соотношение ритмов без явного спада или перегрева.",
    )


class StateStabilizer:
    """Prevents second-by-second UI state flicker via hysteresis dwell (default 4.0s)."""

    def __init__(self, *, hold_sec: float = 4.0, artifact_hold_sec: float = 2.0) -> None:
        self.hold_sec = hold_sec
        self.artifact_hold_sec = artifact_hold_sec
        self.reset()

    def reset(self) -> None:
        self.current_kind: Optional[str] = None
        self.current_label: str = "Ожидание запуска"
        self.current_reason: str = ""
        self.candidate_kind: Optional[str] = None
        self.candidate_since_mono: Optional[float] = None

    def update(
        self,
        kind: str,
        label: str,
        reason: str,
        *,
        now_mono: Optional[float] = None,
    ) -> tuple[str, str, str]:
        t = now_mono if now_mono is not None else time.monotonic()

        if kind == "buffering":
            if self.current_kind is None:
                return (kind, label, reason)
            return (self.current_kind, self.current_label, self.current_reason)

        # Commit first non-buffering state immediately
        if self.current_kind is None:
            self.current_kind = kind
            self.current_label = label
            self.current_reason = reason
            self.candidate_kind = None
            self.candidate_since_mono = None
            return (kind, label, reason)

        if kind == self.current_kind:
            # Refresh current reason text subtly without switching
            self.current_label = label
            self.current_reason = reason
            self.candidate_kind = None
            self.candidate_since_mono = None
            return (self.current_kind, self.current_label, self.current_reason)

        if self.candidate_kind != kind:
            self.candidate_kind = kind
            self.candidate_since_mono = t
            return (self.current_kind, self.current_label, self.current_reason)

        required = self.artifact_hold_sec if kind == "artifact" else self.hold_sec
        elapsed = t - (self.candidate_since_mono or t)
        if elapsed >= required:
            self.current_kind = kind
            self.current_label = label
            self.current_reason = reason
            self.candidate_kind = None
            self.candidate_since_mono = None
        return (self.current_kind, self.current_label, self.current_reason)


class RealtimeDSP:
    """Rolling-window spectral analyzer with EMA smoothing, QC gates, and 5-min rolling fNIRS."""

    def __init__(
        self,
        *,
        eeg_hz: int = EEG_SAMPLE_RATE,
        optics_hz: int = OPTICS_SAMPLE_RATE,
        motion_hz: int = MOTION_SAMPLE_RATE,
        eeg_window_sec: float = 2.0,
        optics_window_sec: float = 4.0,
        motion_window_sec: float = 2.0,
        notch_hz: float = 50.0,
        ema_alpha: float = 0.25,
        state_hold_sec: float = 4.0,
    ) -> None:
        self.eeg_hz = eeg_hz
        self.optics_hz = optics_hz
        self.motion_hz = motion_hz
        self.notch_hz = notch_hz
        self.ema_alpha = max(0.05, min(1.0, ema_alpha))

        self._eeg_len = int(round(eeg_hz * eeg_window_sec))
        self._opt_len = int(round(optics_hz * optics_window_sec))
        self._mot_len = int(round(motion_hz * motion_window_sec))

        self._eeg_buf: List[Deque[float]] = [
            deque(maxlen=self._eeg_len) for _ in range(4)
        ]
        self._opt_buf: Optional[List[Deque[float]]] = None
        self._mot_buf: Optional[List[Deque[float]]] = None

        self._opt_baseline_mean: Optional[float] = None
        self._opt_baseline_scale: float = 100.0
        self._opt_history: Deque[tuple[float, float]] = deque(maxlen=400)
        self._opt_last_hist_mono: float = 0.0

        self._ema_bands: Optional[Dict[str, float]] = None
        self._ema_bands_nd: Optional[Dict[str, float]] = None
        self._ema_eng: Optional[float] = None
        self._ema_relax: Optional[float] = None
        self._ema_fatigue: Optional[float] = None

        self._stabilizer = StateStabilizer(hold_sec=state_hold_sec)
        self._last_timestamp_utc: str = ""
        self._eeg_seq: int = 0

    def reset(self) -> None:
        for ch in self._eeg_buf:
            ch.clear()
        self._opt_buf = None
        self._mot_buf = None
        self._opt_baseline_mean = None
        self._opt_history.clear()
        self._opt_last_hist_mono = 0.0
        self._ema_bands = None
        self._ema_bands_nd = None
        self._ema_eng = None
        self._ema_relax = None
        self._ema_fatigue = None
        self._eeg_seq = 0
        self._stabilizer.reset()

    def set_optics_baseline(self, mean_val: Optional[float], scale: float = 100.0) -> None:
        self._opt_baseline_mean = mean_val
        self._opt_baseline_scale = max(10.0, scale)
        self._opt_history.clear()
        self._opt_last_hist_mono = 0.0

    def push(self, batch: StreamBatch) -> None:
        self._last_timestamp_utc = batch.timestamp_utc
        if batch.eeg.size > 0 and batch.eeg.shape[1] > 0:
            rows = min(4, batch.eeg.shape[0])
            for ch in range(rows):
                self._eeg_buf[ch].extend(batch.eeg[ch].tolist())
            self._eeg_seq += 1

        if batch.optics.size > 0 and batch.optics.shape[1] > 0:
            if self._opt_buf is None or len(self._opt_buf) != batch.optics.shape[0]:
                self._opt_buf = [
                    deque(maxlen=self._opt_len) for _ in range(batch.optics.shape[0])
                ]
            for ch in range(batch.optics.shape[0]):
                self._opt_buf[ch].extend(batch.optics[ch].tolist())

        if batch.motion.size > 0 and batch.motion.shape[1] > 0:
            if self._mot_buf is None or len(self._mot_buf) != batch.motion.shape[0]:
                self._mot_buf = [
                    deque(maxlen=self._mot_len) for _ in range(batch.motion.shape[0])
                ]
            for ch in range(batch.motion.shape[0]):
                self._mot_buf[ch].extend(batch.motion[ch].tolist())

    def _compute_channel_spectrum(
        self, signal: np.ndarray
    ) -> tuple[Dict[str, float], Dict[str, object]]:
        bands, qc, _ = self._compute_channel_analysis(signal)
        return bands, qc

    def _compute_channel_analysis(
        self, signal: np.ndarray
    ) -> tuple[Dict[str, float], Dict[str, object], List[int]]:
        if signal.size == 0 or not bool(np.all(np.isfinite(signal))):
            zero_bands = {b: 0.0 for b in BAND_RANGES}
            qc = {
                "ok": False,
                "score": 0.0,
                "reason": "non_finite",
                "std_uv": 0.0,
                "emg_ratio": 0.0,
            }
            return zero_bands, qc, [0] * SPECTRUM_NUM_BINS

        centered = signal - np.mean(signal)
        std_val = float(np.std(centered))
        ptp_val = float(np.ptp(centered))
        max_abs = float(np.max(np.abs(centered)))

        window = np.hanning(len(centered))
        spec = np.fft.rfft(centered * window)
        freqs = np.fft.rfftfreq(len(centered), d=1.0 / self.eeg_hz)
        power = (np.abs(spec) ** 2) / (np.sum(window**2) * self.eeg_hz)

        notch_mask = (freqs >= self.notch_hz - 2.0) & (freqs <= self.notch_hz + 2.0)
        power_clean = power.copy()
        power_clean[notch_mask] = 0.0

        valid_mask = (freqs >= 1.0) & (freqs <= 45.0)
        total_power = float(np.sum(power_clean[valid_mask]))

        bands: Dict[str, float] = {}
        if total_power <= 1e-12:
            for b in BAND_RANGES:
                bands[b] = 0.0
        else:
            for b, (lo, hi) in BAND_RANGES.items():
                m = (freqs >= lo) & (freqs < hi)
                bands[b] = float(np.sum(power_clean[m]) / total_power)

        m_low = (freqs >= 1.0) & (freqs < 30.0)
        m_emg = (freqs >= 35.0) & (freqs <= 45.0)
        p_low = float(np.sum(power_clean[m_low]))
        p_emg = float(np.sum(power_clean[m_emg]))
        emg_ratio = p_emg / max(1e-9, p_low)

        flatline = std_val < 0.5
        rail = ptp_val > 1500.0 or max_abs > 900.0
        emg_heavy = emg_ratio > 0.45

        if flatline or rail:
            quality_score = 0.0
            reason = "flatline" if flatline else "rail"
            ok = False
        elif emg_heavy:
            quality_score = max(0.05, round(0.45 - min(0.4, (emg_ratio - 0.45) * 0.5), 2))
            reason = "emg_noise"
            ok = False
        else:
            quality_score = round(max(0.55, min(1.0, 1.0 - emg_ratio)), 2)
            reason = "ok"
            ok = True

        qc = {
            "ok": ok,
            "score": quality_score,
            "reason": reason,
            "std_uv": round(std_val, 2),
            "emg_ratio": round(emg_ratio, 3),
        }
        bins_40hz = _extract_spectrum_bins_40hz(freqs, power_clean, flatline=flatline)
        return bands, qc, bins_40hz

    def compute_frame(
        self,
        baseline: Optional[Dict[str, Dict[str, float]]] = None,
        *,
        now_mono: Optional[float] = None,
    ) -> DSPFrame:
        t_now = now_mono if now_mono is not None else time.monotonic()
        min_needed = min(self._eeg_len, max(128, self.eeg_hz))
        ready = all(len(ch) >= min_needed for ch in self._eeg_buf)

        if not ready:
            waveforms: List[List[float]] = []
            for ch in self._eeg_buf:
                if len(ch) >= 16:
                    arr_part = np.asarray(list(ch)[-256:], dtype=np.float64)
                    finite_mask = np.isfinite(arr_part)
                    if bool(np.any(finite_mask)):
                        clean_part = np.where(finite_mask, arr_part, float(np.mean(arr_part[finite_mask])))
                        centered_part = clean_part - float(np.mean(clean_part))
                        waveforms.append([round(float(x), 2) for x in centered_part[::4]])
                    else:
                        waveforms.append([])
                else:
                    waveforms.append([])
            kind, label, reason = interpret_human_state(
                ready=False,
                contact_ok=False,
                stillness_ok=False,
                speech_or_blink_likely=False,
                bands_no_delta={b: 0.0 for b in WORKING_BANDS},
                z_scores={b: None for b in BAND_RANGES},
                engagement_index=0.0,
                relax_index=0.0,
                fatigue_index=0.0,
                fnirs_load=None,
            )
            return DSPFrame(
                timestamp_utc=self._last_timestamp_utc,
                ready=False,
                bands={b: 0.0 for b in BAND_RANGES},
                bands_no_delta={b: 0.0 for b in WORKING_BANDS},
                z_scores={b: None for b in BAND_RANGES},
                electrode_quality={
                    name: {"ok": False, "score": 0.0, "reason": "buffering"}
                    for name in EEG_CHANNEL_NAMES
                },
                contact_ok=False,
                stillness_ok=False,
                speech_or_blink_likely=False,
                movement_index=0.0,
                fnirs_load=None,
                optics_raw_mean=None,
                engagement_index=0.0,
                relax_index=0.0,
                fatigue_index=0.0,
                state_kind=kind,
                state_label=label,
                state_reason=reason,
                raw_state_kind=kind,
                waveforms=waveforms,
                spectrum_bins={name: [] for name in EEG_CHANNEL_NAMES},
                eeg_seq=self._eeg_seq,
            )

        ch_bands: List[Dict[str, float]] = []
        electrode_quality: Dict[str, Dict[str, object]] = {}
        ok_channels = 0
        waveforms: List[List[float]] = []
        spectrum_bins: Dict[str, List[int]] = {}

        for idx, name in enumerate(EEG_CHANNEL_NAMES):
            arr = np.asarray(self._eeg_buf[idx], dtype=np.float64)
            bands, qc, bins_40hz = self._compute_channel_analysis(arr)
            ch_bands.append(bands)
            electrode_quality[name] = qc
            spectrum_bins[name] = bins_40hz
            if qc["ok"]:
                ok_channels += 1
            tail = arr[-256:]
            if tail.size > 0 and bool(np.all(np.isfinite(tail))):
                centered = tail - float(np.mean(tail))
                waveforms.append([round(float(x), 2) for x in centered[::4]])
            else:
                waveforms.append([0.0] * max(1, (tail.size + 3) // 4))

        good_indices = [
            i for i, name in enumerate(EEG_CHANNEL_NAMES) if electrode_quality[name]["ok"]
        ]
        use_indices = good_indices if good_indices else list(range(len(EEG_CHANNEL_NAMES)))
        raw_avg_bands: Dict[str, float] = {
            b: float(np.mean([ch_bands[i][b] for i in use_indices]))
            for b in BAND_RANGES
        }

        no_delta_total = sum(raw_avg_bands[b] for b in WORKING_BANDS)
        if no_delta_total > 1e-9:
            raw_bands_nd = {b: raw_avg_bands[b] / no_delta_total for b in WORKING_BANDS}
        else:
            raw_bands_nd = {b: 0.25 for b in WORKING_BANDS}

        # Gentle EMA smoothing on displayed metrics (raw CSV streams stay untouched!)
        a = self.ema_alpha
        if self._ema_bands is None:
            self._ema_bands = dict(raw_avg_bands)
            self._ema_bands_nd = dict(raw_bands_nd)
        else:
            for b in BAND_RANGES:
                self._ema_bands[b] = a * raw_avg_bands[b] + (1.0 - a) * self._ema_bands[b]
            assert self._ema_bands_nd is not None
            for b in WORKING_BANDS:
                self._ema_bands_nd[b] = a * raw_bands_nd[b] + (1.0 - a) * self._ema_bands_nd[b]

        avg_bands = dict(self._ema_bands)
        bands_no_delta = dict(self._ema_bands_nd)

        contact_ok = ok_channels >= 3
        speech_or_blink_likely = avg_bands["delta"] > 0.42

        movement_index = 0.0
        stillness_ok = True
        if self._mot_buf is not None and len(self._mot_buf[0]) >= max(16, self.motion_hz // 2):
            mot_stds = [float(np.std(np.asarray(row, dtype=np.float64))) for row in self._mot_buf[:3]]
            accel_jitter = float(np.mean(mot_stds))
            gyro_stds = (
                [float(np.std(np.asarray(row, dtype=np.float64))) for row in self._mot_buf[3:6]]
                if len(self._mot_buf) >= 6
                else [0.0]
            )
            gyro_jitter = float(np.mean(gyro_stds))
            movement_index = accel_jitter + (gyro_jitter / 50.0)
            stillness_ok = movement_index < 0.25

        # Rolling 5-minute prefrontal fNIRS baseline (prevents multi-hour thermal drift)
        optics_raw_mean: Optional[float] = None
        fnirs_load: Optional[float] = None
        if self._opt_buf is not None and len(self._opt_buf[0]) >= max(16, self.optics_hz):
            recent_means = [
                float(np.mean(np.asarray(row, dtype=np.float64)[-self.optics_hz :]))
                for row in self._opt_buf[:4]
            ]
            optics_raw_mean = float(np.mean(recent_means))
            if contact_ok and stillness_ok:
                if self._opt_baseline_mean is None:
                    self._opt_baseline_mean = optics_raw_mean
                if (t_now - self._opt_last_hist_mono) >= 1.0:
                    self._opt_history.append((t_now, optics_raw_mean))
                    self._opt_last_hist_mono = t_now
            # Prune entries older than 300s
            while self._opt_history and (t_now - self._opt_history[0][0]) > 300.0:
                self._opt_history.popleft()

            ref_opt = (
                float(np.median([val for _, val in self._opt_history]))
                if len(self._opt_history) >= 30
                else self._opt_baseline_mean
            )
            if ref_opt is not None:
                fnirs_load = (optics_raw_mean - ref_opt) / self._opt_baseline_scale

        z_scores: Dict[str, Optional[float]] = {b: None for b in BAND_RANGES}
        if baseline:
            for b in WORKING_BANDS:
                stats = baseline.get(b)
                if stats and stats.get("std", 0.0) > 0:
                    z_scores[b] = (bands_no_delta[b] - stats["mean"]) / max(0.02, stats["std"])
            d_stats = baseline.get("delta")
            if d_stats and d_stats.get("std", 0.0) > 0:
                z_scores["delta"] = (avg_bands["delta"] - d_stats["mean"]) / max(0.02, d_stats["std"])

        raw_eng = bands_no_delta["beta"] / max(
            0.05, bands_no_delta["alpha"] + bands_no_delta["theta"]
        )
        alpha_z = z_scores.get("alpha")
        theta_z = z_scores.get("theta")
        beta_z = z_scores.get("beta")
        if alpha_z is not None and theta_z is not None and beta_z is not None:
            raw_relax = alpha_z + 0.5 * theta_z - 0.5 * max(0.0, beta_z)
            raw_fatigue = theta_z + 0.35 * max(0.0, -beta_z) - 0.35 * beta_z
        else:
            raw_relax = bands_no_delta["alpha"] / max(0.05, bands_no_delta["beta"])
            raw_fatigue = (bands_no_delta["theta"] + 0.5 * bands_no_delta["alpha"]) / max(
                0.05, bands_no_delta["beta"]
            )

        if self._ema_eng is None:
            self._ema_eng = raw_eng
            self._ema_relax = raw_relax
            self._ema_fatigue = raw_fatigue
        else:
            self._ema_eng = a * raw_eng + (1.0 - a) * self._ema_eng
            self._ema_relax = a * raw_relax + (1.0 - a) * self._ema_relax
            self._ema_fatigue = a * raw_fatigue + (1.0 - a) * self._ema_fatigue

        engagement_index = float(self._ema_eng)
        relax_index = float(self._ema_relax)
        fatigue_index = float(self._ema_fatigue)

        raw_kind, raw_label, raw_reason = interpret_human_state(
            ready=True,
            contact_ok=contact_ok,
            stillness_ok=stillness_ok,
            speech_or_blink_likely=speech_or_blink_likely,
            bands_no_delta=bands_no_delta,
            z_scores=z_scores,
            engagement_index=engagement_index,
            relax_index=relax_index,
            fatigue_index=fatigue_index,
            fnirs_load=fnirs_load,
        )
        stable_kind, stable_label, stable_reason = self._stabilizer.update(
            raw_kind, raw_label, raw_reason, now_mono=t_now
        )

        return DSPFrame(
            timestamp_utc=self._last_timestamp_utc,
            ready=True,
            bands=avg_bands,
            bands_no_delta=bands_no_delta,
            z_scores=z_scores,
            electrode_quality=electrode_quality,
            contact_ok=contact_ok,
            stillness_ok=stillness_ok,
            speech_or_blink_likely=speech_or_blink_likely,
            movement_index=movement_index,
            fnirs_load=fnirs_load,
            optics_raw_mean=optics_raw_mean,
            engagement_index=engagement_index,
            relax_index=relax_index,
            fatigue_index=fatigue_index,
            state_kind=stable_kind,
            state_label=stable_label,
            state_reason=stable_reason,
            raw_state_kind=raw_kind,
            waveforms=waveforms,
            spectrum_bins=spectrum_bins,
            eeg_seq=self._eeg_seq,
        )
