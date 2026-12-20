"""Streaming BrainFlow connector for Muse S Athena with BLE watchdog."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Optional

import numpy as np

from ..config import (
    BLE_STALL_TIMEOUT_SEC,
    EEG_CHANNEL_NAMES,
    EEG_SAMPLE_RATE,
    MAX_RECONNECT_ATTEMPTS,
    MOTION_SAMPLE_RATE,
    OPTICS_SAMPLE_RATE,
    RECONNECT_BACKOFF_SEC,
)
from .base import ConnectorStatus, DeviceConnector, StreamBatch, empty_array, utc_now_iso

log = logging.getLogger(__name__)

DEFAULT_PRESET = "p1041"


class MuseAthenaUnavailable(RuntimeError):
    """Raised when BrainFlow or Muse S Athena BLE support is unavailable."""


def _import_brainflow():
    try:
        from brainflow.board_shim import (
            BoardIds,
            BoardShim,
            BrainFlowInputParams,
            BrainFlowPresets,
        )
    except ImportError as exc:
        raise MuseAthenaUnavailable(
            "Требуется BrainFlow >= 5.22.0: pip install 'brainflow>=5.22.0'"
        ) from exc
    if not hasattr(BoardIds, "MUSE_S_ATHENA_BOARD"):
        raise MuseAthenaUnavailable(
            "Установленная версия BrainFlow не поддерживает MUSE_S_ATHENA_BOARD"
        )
    return BoardIds, BoardShim, BrainFlowInputParams, BrainFlowPresets


class MuseAthenaConnector(DeviceConnector):
    """Continuous ring-buffer-draining BrainFlow BLE adapter for Muse S Athena."""

    connector_id = "muse_athena"
    device_name = "Muse S Athena"

    def __init__(
        self,
        *,
        mac_address: Optional[str] = None,
        serial_number: Optional[str] = None,
        preset: str = DEFAULT_PRESET,
        low_latency: bool = False,
        stall_timeout_sec: float = BLE_STALL_TIMEOUT_SEC,
        max_reconnect_attempts: int = MAX_RECONNECT_ATTEMPTS,
    ) -> None:
        self._mac_address = mac_address
        self._serial_number = serial_number
        self._preset = preset
        self._low_latency = low_latency
        self._stall_timeout_sec = stall_timeout_sec
        self._max_reconnect_attempts = max_reconnect_attempts

        self._lock = threading.RLock()
        self._board = None
        self._presets = None
        self._board_id: Optional[int] = None

        self._eeg_rows: List[int] = [1, 2, 3, 4]
        self._optics_rows: List[int] = list(range(1, 17))
        self._battery_row: Optional[int] = 17
        self._motion_rows: List[int] = [1, 2, 3, 4, 5, 6]

        self._state = "idle"
        self._connected = False
        self._error: Optional[str] = None
        self._last_sample_mono: Optional[float] = None
        self._last_battery_pct: Optional[float] = None
        self._reconnect_attempts = 0
        self._next_reconnect_mono = 0.0
        self._user_disconnected = False

    def _resolve_channel_maps(self, BoardShim: Any, board_id: int, presets: Any) -> None:
        try:
            d_eeg = BoardShim.get_board_descr(board_id, presets.DEFAULT_PRESET)
            self._eeg_rows = list(d_eeg.get("eeg_channels", [1, 2, 3, 4]))
        except Exception:
            self._eeg_rows = [1, 2, 3, 4]

        try:
            d_anc = BoardShim.get_board_descr(board_id, presets.ANCILLARY_PRESET)
            self._optics_rows = list(d_anc.get("optical_channels", list(range(1, 17))))
            bat = d_anc.get("battery_channel")
            self._battery_row = int(bat) if bat is not None else None
        except Exception:
            self._optics_rows = list(range(1, 17))
            self._battery_row = 17

        try:
            d_aux = BoardShim.get_board_descr(board_id, presets.AUXILIARY_PRESET)
            accel = list(d_aux.get("accel_channels", [1, 2, 3]))
            gyro = list(d_aux.get("gyro_channels", [4, 5, 6]))
            self._motion_rows = accel + gyro
        except Exception:
            self._motion_rows = [1, 2, 3, 4, 5, 6]

    def _open_board(self) -> None:
        BoardIds, BoardShim, BrainFlowInputParams, BrainFlowPresets = _import_brainflow()
        board_id = BoardIds.MUSE_S_ATHENA_BOARD.value
        self._board_id = board_id
        self._presets = BrainFlowPresets
        self._resolve_channel_maps(BoardShim, board_id, BrainFlowPresets)

        params = BrainFlowInputParams()
        if self._mac_address:
            params.mac_address = self._mac_address
        if self._serial_number:
            params.serial_number = self._serial_number
        params.other_info = f"preset={self._preset};low_latency={str(bool(self._low_latency)).lower()}"

        board = BoardShim(board_id, params)
        board.prepare_session()
        # Buffer ~29 min at 256 Hz as safety cushion while we continuously drain every 0.25-0.5s
        board.start_stream(450000)
        self._board = board
        self._connected = True
        self._state = "connected"
        self._error = None
        self._reconnect_attempts = 0
        self._last_sample_mono = time.monotonic()

    def _close_board(self) -> None:
        board = self._board
        self._board = None
        if board is not None:
            try:
                if board.is_prepared():
                    try:
                        board.stop_stream()
                    except Exception:
                        pass
                    board.release_session()
            except Exception as exc:
                log.debug("Error releasing Muse Athena session: %s", exc)

    def connect(self) -> None:
        with self._lock:
            self._user_disconnected = False
            self._state = "connecting"
            self._error = None
            try:
                self._close_board()
                self._open_board()
            except Exception as exc:
                self._close_board()
                self._connected = False
                self._state = "error"
                self._error = str(exc)
                raise

    def disconnect(self) -> None:
        with self._lock:
            self._user_disconnected = True
            self._close_board()
            self._connected = False
            self._state = "idle"
            self._error = None

    def _attempt_watchdog_reconnect(self, now_mono: float) -> None:
        if self._user_disconnected or now_mono < self._next_reconnect_mono:
            return
        if self._reconnect_attempts >= self._max_reconnect_attempts:
            self._connected = False
            self._state = "disconnected"
            self._error = (
                f"Поток Muse не отвечает более {self._stall_timeout_sec:.0f} с "
                f"(исчерпано {self._max_reconnect_attempts} попыток переподключения)"
            )
            return

        attempt = self._reconnect_attempts + 1
        self._reconnect_attempts = attempt
        self._state = "reconnecting"
        self._connected = False
        backoff = RECONNECT_BACKOFF_SEC[
            min(attempt - 1, len(RECONNECT_BACKOFF_SEC) - 1)
        ]
        log.warning("Muse BLE stalled; attempting reconnect %d/%d", attempt, self._max_reconnect_attempts)
        try:
            self._close_board()
            self._open_board()
        except Exception as exc:
            self._close_board()
            self._error = f"Попытка {attempt}/{self._max_reconnect_attempts}: {exc}"
            self._next_reconnect_mono = time.monotonic() + backoff
            if attempt >= self._max_reconnect_attempts:
                self._state = "disconnected"

    def poll(self) -> StreamBatch:
        with self._lock:
            now_mono = time.monotonic()
            if self._board is None or self._presets is None:
                if self._state == "reconnecting":
                    self._attempt_watchdog_reconnect(now_mono)
                return StreamBatch(timestamp_utc=utc_now_iso())

            try:
                raw_eeg = self._board.get_board_data(preset=self._presets.DEFAULT_PRESET)
            except Exception as exc:
                self._error = str(exc)
                self._state = "reconnecting"
                self._connected = False
                self._next_reconnect_mono = now_mono
                self._attempt_watchdog_reconnect(now_mono)
                return StreamBatch(timestamp_utc=utc_now_iso())

            try:
                raw_optics = self._board.get_board_data(preset=self._presets.ANCILLARY_PRESET)
            except Exception:
                raw_optics = empty_array(0)

            try:
                raw_motion = self._board.get_board_data(preset=self._presets.AUXILIARY_PRESET)
            except Exception:
                raw_motion = empty_array(0)

            if raw_eeg.size > 0 and raw_eeg.shape[1] > 0:
                self._last_sample_mono = now_mono
                self._state = "connected"
                self._connected = True
                self._reconnect_attempts = 0
                self._error = None
            elif (
                self._last_sample_mono is not None
                and (now_mono - self._last_sample_mono) > self._stall_timeout_sec
            ):
                self._next_reconnect_mono = now_mono
                self._attempt_watchdog_reconnect(now_mono)

            eeg = (
                raw_eeg[self._eeg_rows, :].astype(np.float64)
                if raw_eeg.size > 0 and raw_eeg.shape[1] > 0
                else empty_array(len(self._eeg_rows))
            )

            if raw_optics.size > 0 and raw_optics.shape[1] > 0:
                valid_opt = [r for r in self._optics_rows if r < raw_optics.shape[0]]
                optics = (
                    raw_optics[valid_opt, :].astype(np.float64)
                    if valid_opt
                    else empty_array(0)
                )
                if (
                    self._battery_row is not None
                    and self._battery_row < raw_optics.shape[0]
                ):
                    bat_val = float(raw_optics[self._battery_row, -1])
                    if 0.0 <= bat_val <= 100.0:
                        self._last_battery_pct = bat_val
            else:
                optics = empty_array(0)

            if raw_motion.size > 0 and raw_motion.shape[1] > 0:
                valid_mot = [r for r in self._motion_rows if r < raw_motion.shape[0]]
                motion = (
                    raw_motion[valid_mot, :].astype(np.float64)
                    if valid_mot
                    else empty_array(0)
                )
            else:
                motion = empty_array(0)

            return StreamBatch(
                timestamp_utc=utc_now_iso(),
                eeg=eeg,
                optics=optics,
                motion=motion,
                eeg_raw_table=raw_eeg if raw_eeg.size > 0 else None,
                optics_raw_table=raw_optics if raw_optics.size > 0 else None,
                motion_raw_table=raw_motion if raw_motion.size > 0 else None,
                battery_pct=self._last_battery_pct,
                sample_rates=(EEG_SAMPLE_RATE, OPTICS_SAMPLE_RATE, MOTION_SAMPLE_RATE),
            )

    def status(self) -> ConnectorStatus:
        # Lock-free snapshot of atomic scalar fields so /api/state NEVER blocks during BLE prepare_session()
        last_mono = self._last_sample_mono
        age = max(0.0, time.monotonic() - last_mono) if last_mono is not None else None
        return ConnectorStatus(
            state=self._state,
            connected=self._connected,
            device_name=self.device_name,
            connector_id=self.connector_id,
            reconnect_attempts=self._reconnect_attempts,
            last_sample_age_sec=age,
            battery_pct=self._last_battery_pct,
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
            "supports_modes": False,
        }
