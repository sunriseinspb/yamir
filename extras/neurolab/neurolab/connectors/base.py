"""Abstract device connector contract and stream batch primitives."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import numpy as np


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def empty_array(rows: int = 0) -> np.ndarray:
    return np.zeros((rows, 0), dtype=np.float64)


@dataclass
class StreamBatch:
    """Single poll payload emitted by a DeviceConnector."""

    timestamp_utc: str = field(default_factory=utc_now_iso)
    eeg: np.ndarray = field(default_factory=lambda: empty_array(4))
    optics: np.ndarray = field(default_factory=lambda: empty_array(0))
    motion: np.ndarray = field(default_factory=lambda: empty_array(0))
    eeg_raw_table: Optional[np.ndarray] = None
    optics_raw_table: Optional[np.ndarray] = None
    motion_raw_table: Optional[np.ndarray] = None
    battery_pct: Optional[float] = None
    sample_rates: Tuple[int, int, int] = (256, 64, 52)


@dataclass
class ConnectorStatus:
    """Live connection state exposed to UI, watchdog, and logs."""

    state: str  # idle | connecting | connected | reconnecting | disconnected | error
    connected: bool
    device_name: str
    connector_id: str
    reconnect_attempts: int = 0
    last_sample_age_sec: Optional[float] = None
    battery_pct: Optional[float] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "connected": self.connected,
            "device_name": self.device_name,
            "connector_id": self.connector_id,
            "reconnect_attempts": self.reconnect_attempts,
            "last_sample_age_sec": (
                round(self.last_sample_age_sec, 2)
                if self.last_sample_age_sec is not None
                else None
            ),
            "battery_pct": (
                round(self.battery_pct, 1) if self.battery_pct is not None else None
            ),
            "error": self.error,
        }


class DeviceConnector(ABC):
    """Modular hardware adapter contract (Muse, Polar, etc.)."""

    connector_id: str = "base"
    device_name: str = "Unknown Device"

    @abstractmethod
    def connect(self) -> None:
        """Open hardware/transport session and start streaming."""

    @abstractmethod
    def poll(self) -> StreamBatch:
        """Drain newly arrived samples since previous poll without blocking long."""

    @abstractmethod
    def disconnect(self) -> None:
        """Stop stream and release hardware resources safely."""

    @abstractmethod
    def status(self) -> ConnectorStatus:
        """Return current connector status snapshot."""

    @abstractmethod
    def capabilities(self) -> Dict[str, Any]:
        """Describe supported streams, channels, and sample rates."""

    def reconnect(self) -> bool:
        """Close and reopen transport; subclasses may override for custom backoff."""
        self.disconnect()
        self.connect()
        return self.status().connected
