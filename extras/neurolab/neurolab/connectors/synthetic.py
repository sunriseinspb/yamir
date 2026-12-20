"""Deterministic synthetic multi-stream simulator for offline testing and UI demo."""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

import numpy as np

from ..config import (
    BLE_STALL_TIMEOUT_SEC,
    EEG_CHANNEL_NAMES,
    EEG_SAMPLE_RATE,
    MAX_RECONNECT_ATTEMPTS,
    MOTION_SAMPLE_RATE,
    OPTICS_SAMPLE_RATE,
)
from .base import ConnectorStatus, DeviceConnector, StreamBatch, empty_array, utc_now_iso

VALID_MODES = ("normal", "focus", "relax_dmn", "jaw_artifact", "disconnect")


class SyntheticConnector(DeviceConnector):
    """Generates realistic 4-ch EEG + 16-ch fNIRS + 6-ch motion without hardware."""

    connector_id = "synthetic"
    device_name = "Симулятор Muse S Athena"

    def __init__(
        self,
        *,
        initial_mode: str = "normal",
        seed: int = 42,
        stall_timeout_sec: float = BLE_STALL_TIMEOUT_SEC,
        max_reconnect_attempts: int = MAX_RECONNECT_ATTEMPTS,
    ) -> None:
        if initial_mode not in VALID_MODES:
            raise ValueError(f"Unsupported mode: {initial_mode}")
        self._mode = initial_mode
        self._rng = np.random.default_rng(seed)
        self._stall_timeout_sec = stall_timeout_sec
        self._max_reconnect_attempts = max_reconnect_attempts

        self._lock = threading.RLock()
        self._connected = False
        self._state = "idle"
        self._error: Optional[str] = None
        self._last_poll_mono: Optional[float] = None
        self._last_sample_mono: Optional[float] = None
        self._sample_cursor_eeg = 0
        self._sample_cursor_opt = 0
        self._sample_cursor_mot = 0
        self._reconnect_attempts = 0
        self._battery_pct = 86.0

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def set_mode(self, mode: str) -> None:
        if mode not in VALID_MODES:
            raise ValueError(f"Unknown synthetic mode: {mode}")
        with self._lock:
            self._mode = mode
            if mode != "disconnect" and self._state in ("reconnecting", "disconnected"):
                self._state = "connected"
                self._connected = True
                self._reconnect_attempts = 0
                self._error = None
                self._last_sample_mono = time.monotonic()

    def connect(self) -> None:
        with self._lock:
            now = time.monotonic()
            self._connected = True
            self._state = "connected"
            self._error = None
            self._last_poll_mono = now
            self._last_sample_mono = now
            self._reconnect_attempts = 0

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
            self._state = "idle"
            self._error = None

    def reconnect(self) -> bool:
        with self._lock:
            if self._mode == "disconnect":
                self._reconnect_attempts += 1
                if self._reconnect_attempts >= self._max_reconnect_attempts:
                    self._connected = False
                    self._state = "disconnected"
                    self._error = "Симулятор: обрыв BLE-канала"
                else:
                    self._state = "reconnecting"
                return False
            self._connected = True
            self._state = "connected"
            self._reconnect_attempts = 0
            self._error = None
            self._last_sample_mono = time.monotonic()
            self._last_poll_mono = time.monotonic()
            return True

    def generate_duration(self, seconds: float) -> StreamBatch:
        """Deterministically synthesize ``seconds`` of data (handy for unit tests)."""
        with self._lock:
            n_eeg = max(1, int(round(seconds * EEG_SAMPLE_RATE)))
            n_opt = max(1, int(round(seconds * OPTICS_SAMPLE_RATE)))
            n_mot = max(1, int(round(seconds * MOTION_SAMPLE_RATE)))
            return self._synth_counts(n_eeg, n_opt, n_mot)

    def _synth_counts(self, n_eeg: int, n_opt: int, n_mot: int) -> StreamBatch:
        t_eeg = (self._sample_cursor_eeg + np.arange(n_eeg, dtype=np.float64)) / EEG_SAMPLE_RATE
        t_opt = (self._sample_cursor_opt + np.arange(n_opt, dtype=np.float64)) / OPTICS_SAMPLE_RATE
        t_mot = (self._sample_cursor_mot + np.arange(n_mot, dtype=np.float64)) / MOTION_SAMPLE_RATE

        self._sample_cursor_eeg += n_eeg
        self._sample_cursor_opt += n_opt
        self._sample_cursor_mot += n_mot

        mode = self._mode
        eeg = np.zeros((4, n_eeg), dtype=np.float64)
        for ch in range(4):
            phase = ch * 0.45
            noise = self._rng.normal(0.0, 2.5, n_eeg)
            if mode == "focus":
                sig = (
                    8.0 * np.sin(2 * np.pi * 18.0 * t_eeg + phase)
                    + 4.5 * np.sin(2 * np.pi * 24.0 * t_eeg + phase)
                    + 5.0 * np.sin(2 * np.pi * 10.0 * t_eeg + phase)
                    + 4.0 * np.sin(2 * np.pi * 5.5 * t_eeg + phase)
                )
            elif mode == "relax_dmn":
                sig = (
                    24.0 * np.sin(2 * np.pi * 10.0 * t_eeg + phase)
                    + 12.0 * np.sin(2 * np.pi * 6.5 * t_eeg + phase)
                    + 2.0 * np.sin(2 * np.pi * 18.0 * t_eeg + phase)
                    + 3.0 * np.sin(2 * np.pi * 2.0 * t_eeg + phase)
                )
            elif mode == "jaw_artifact":
                sig = (
                    85.0 * np.sin(2 * np.pi * 40.0 * t_eeg + phase)
                    + 65.0 * np.sin(2 * np.pi * 37.5 * t_eeg + phase)
                    + self._rng.normal(0.0, 45.0, n_eeg)
                )
            else:  # normal
                sig = (
                    10.0 * np.sin(2 * np.pi * 10.2 * t_eeg + phase)
                    + 8.0 * np.sin(2 * np.pi * 16.0 * t_eeg + phase)
                    + 7.0 * np.sin(2 * np.pi * 6.0 * t_eeg + phase)
                    + 5.0 * np.sin(2 * np.pi * 2.5 * t_eeg + phase)
                )
            eeg[ch] = sig + noise

        # 16 optical rows: prefrontal fNIRS slowly rises during focus & lowers in calm rest
        optics = np.zeros((16, n_opt), dtype=np.float64)
        base_opt = 12000.0
        if mode == "focus":
            delta_opt = 240.0
        elif mode == "relax_dmn":
            delta_opt = -180.0
        else:
            delta_opt = 0.0
        ppg_wave = 25.0 * np.sin(2 * np.pi * 1.15 * t_opt)
        for ch in range(16):
            optics[ch] = (
                base_opt
                + delta_opt
                + (12.0 * ch)
                + ppg_wave
                + self._rng.normal(0.0, 4.0, n_opt)
            )

        # 6 motion rows (accel X,Y,Z + gyro X,Y,Z)
        motion = np.zeros((6, n_mot), dtype=np.float64)
        mot_scale = 0.45 if mode == "jaw_artifact" else 0.008
        motion[:3] = self._rng.normal(0.0, mot_scale, (3, n_mot))
        motion[2] += 1.0  # gravity axis
        motion[3:] = self._rng.normal(0.0, mot_scale * 30.0, (3, n_mot))

        self._battery_pct = max(5.0, self._battery_pct - 0.0002)
        return StreamBatch(
            timestamp_utc=utc_now_iso(),
            eeg=eeg,
            optics=optics,
            motion=motion,
            battery_pct=self._battery_pct,
            sample_rates=(EEG_SAMPLE_RATE, OPTICS_SAMPLE_RATE, MOTION_SAMPLE_RATE),
        )

    def poll(self) -> StreamBatch:
        with self._lock:
            now = time.monotonic()
            if self._state == "idle":
                return StreamBatch(timestamp_utc=utc_now_iso())

            if self._mode == "disconnect":
                if (
                    self._last_sample_mono is not None
                    and (now - self._last_sample_mono) > self._stall_timeout_sec
                ):
                    self.reconnect()
                return StreamBatch(timestamp_utc=utc_now_iso())

            last = self._last_poll_mono or (now - 0.1)
            dt = max(0.02, min(1.0, now - last))
            self._last_poll_mono = now
            self._last_sample_mono = now
            self._state = "connected"
            self._connected = True

            n_eeg = max(1, int(round(dt * EEG_SAMPLE_RATE)))
            n_opt = max(1, int(round(dt * OPTICS_SAMPLE_RATE)))
            n_mot = max(1, int(round(dt * MOTION_SAMPLE_RATE)))
            return self._synth_counts(n_eeg, n_opt, n_mot)

    def status(self) -> ConnectorStatus:
        with self._lock:
            age = (
                max(0.0, time.monotonic() - self._last_sample_mono)
                if self._last_sample_mono is not None
                else None
            )
            return ConnectorStatus(
                state=self._state,
                connected=self._connected,
                device_name=f"{self.device_name} [{self._mode}]",
                connector_id=self.connector_id,
                reconnect_attempts=self._reconnect_attempts,
                last_sample_age_sec=age,
                battery_pct=self._battery_pct,
                error=self._error,
            )

    def capabilities(self) -> Dict[str, Any]:
        return {
            "connector_id": self.connector_id,
            "device_name": self.device_name,
            "eeg_channels": list(EEG_CHANNEL_NAMES),
            "eeg_hz": EEG_SAMPLE_RATE,
            "optics_hz": OPTICS_SAMPLE_RATE,
            "motion_hz": MOTION_SAMPLE_RATE,
            "supports_modes": True,
            "modes": list(VALID_MODES),
        }
