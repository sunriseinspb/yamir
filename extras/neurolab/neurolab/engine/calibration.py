"""2-minute personal calibration manager (eyes_open + eyes_closed + Berger + fNIRS zero)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from .dsp import BAND_RANGES, WORKING_BANDS, DSPFrame


@dataclass
class CalibrationBaseline:
    created_at_utc: str
    open_samples: int
    closed_samples: int
    berger_effect_detected: bool
    alpha_open_mean: float
    alpha_closed_mean: float
    bands: Dict[str, Dict[str, float]]
    bands_no_delta: Dict[str, Dict[str, float]] = field(default_factory=dict)
    fnirs_baseline_mean: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "created_at_utc": self.created_at_utc,
            "open_samples": self.open_samples,
            "closed_samples": self.closed_samples,
            "berger_effect_detected": self.berger_effect_detected,
            "alpha_open_mean": round(self.alpha_open_mean, 4),
            "alpha_closed_mean": round(self.alpha_closed_mean, 4),
            "bands": self.bands,
            "bands_no_delta": self.bands_no_delta,
            "fnirs_baseline_mean": (
                round(self.fnirs_baseline_mean, 3)
                if self.fnirs_baseline_mean is not None
                else None
            ),
        }


class CalibrationManager:
    """Tracks eyes_open -> eyes_closed calibration state machine."""

    def __init__(
        self,
        *,
        open_duration_sec: float = 60.0,
        closed_duration_sec: float = 60.0,
    ) -> None:
        self.open_duration_sec = open_duration_sec
        self.closed_duration_sec = closed_duration_sec
        self.phase = "idle"  # idle | eyes_open | eyes_closed | done
        self._phase_started_mono = 0.0
        self._open_frames: List[Dict[str, float]] = []
        self._open_nd_frames: List[Dict[str, float]] = []
        self._open_fallback_frames: List[Dict[str, float]] = []
        self._open_nd_fallback_frames: List[Dict[str, float]] = []
        self._closed_frames: List[Dict[str, float]] = []
        self._optics_samples: List[float] = []
        self._pending_transition: Optional[str] = None
        self.baseline: Optional[CalibrationBaseline] = None

    def pop_transition(self) -> Optional[str]:
        """Return and clear the latest calibration phase transition event."""
        tr = self._pending_transition
        self._pending_transition = None
        return tr

    def start(
        self,
        *,
        open_duration_sec: Optional[float] = None,
        closed_duration_sec: Optional[float] = None,
        now_mono: Optional[float] = None,
    ) -> None:
        if open_duration_sec is not None:
            self.open_duration_sec = max(2.0, open_duration_sec)
        if closed_duration_sec is not None:
            self.closed_duration_sec = max(2.0, closed_duration_sec)
        self._open_frames = []
        self._open_nd_frames = []
        self._open_fallback_frames = []
        self._open_nd_fallback_frames = []
        self._closed_frames = []
        self._optics_samples = []
        self.baseline = None
        self.phase = "eyes_open"
        self._pending_transition = "started_open"
        self._phase_started_mono = now_mono if now_mono is not None else time.monotonic()

    def load_baseline(self, baseline_dict: Dict[str, Any]) -> None:
        self.baseline = CalibrationBaseline(
            created_at_utc=baseline_dict.get("created_at_utc", ""),
            open_samples=int(baseline_dict.get("open_samples", 0)),
            closed_samples=int(baseline_dict.get("closed_samples", 0)),
            berger_effect_detected=bool(baseline_dict.get("berger_effect_detected", False)),
            alpha_open_mean=float(baseline_dict.get("alpha_open_mean", 0.0)),
            alpha_closed_mean=float(baseline_dict.get("alpha_closed_mean", 0.0)),
            bands=dict(baseline_dict.get("bands", {})),
            bands_no_delta=dict(baseline_dict.get("bands_no_delta", {})),
            fnirs_baseline_mean=baseline_dict.get("fnirs_baseline_mean"),
        )
        self.phase = "done"

    def skip(self) -> None:
        if self.phase in ("eyes_open", "eyes_closed"):
            if self._open_frames or self._open_fallback_frames or self._closed_frames:
                self._finalize()
            else:
                self.phase = "idle"

    def update(self, frame: DSPFrame, *, now_mono: Optional[float] = None) -> Optional[CalibrationBaseline]:
        if self.phase not in ("eyes_open", "eyes_closed"):
            return None

        t = now_mono if now_mono is not None else time.monotonic()
        elapsed = t - self._phase_started_mono

        if frame.ready and frame.contact_ok and frame.stillness_ok:
            if frame.optics_raw_mean is not None:
                self._optics_samples.append(float(frame.optics_raw_mean))
            if self.phase == "eyes_open":
                self._open_fallback_frames.append(dict(frame.bands))
                self._open_nd_fallback_frames.append(dict(frame.bands_no_delta))
                if not frame.speech_or_blink_likely:
                    self._open_frames.append(dict(frame.bands))
                    self._open_nd_frames.append(dict(frame.bands_no_delta))
            elif self.phase == "eyes_closed":
                self._closed_frames.append(dict(frame.bands))

        if self.phase == "eyes_open" and elapsed >= self.open_duration_sec:
            self.phase = "eyes_closed"
            self._phase_started_mono = t
            self._pending_transition = "switch_to_closed"
            return None

        if self.phase == "eyes_closed" and elapsed >= self.closed_duration_sec:
            return self._finalize(frame.timestamp_utc)

        return None

    def _finalize(self, timestamp_utc: str = "") -> CalibrationBaseline:
        open_pool = (
            self._open_frames
            if len(self._open_frames) >= 3
            else (self._open_fallback_frames or self._closed_frames)
        )
        if not open_pool:
            open_pool = [{b: 0.2 for b in BAND_RANGES}]

        nd_pool = (
            self._open_nd_frames
            if len(self._open_nd_frames) >= 3
            else self._open_nd_fallback_frames
        )
        if not nd_pool:
            nd_pool = []
            for f in open_pool:
                tot = sum(f.get(b, 0.2) for b in WORKING_BANDS) or 1.0
                nd_pool.append({b: f.get(b, 0.2) / tot for b in WORKING_BANDS})

        bands_summary: Dict[str, Dict[str, float]] = {}
        for b in BAND_RANGES:
            vals = [f[b] for f in open_pool]
            bands_summary[b] = {
                "mean": round(float(np.mean(vals)), 4),
                "std": round(max(0.02, float(np.std(vals))), 4),
            }

        bands_nd_summary: Dict[str, Dict[str, float]] = {}
        for b in WORKING_BANDS:
            vals = [f[b] for f in nd_pool]
            bands_nd_summary[b] = {
                "mean": round(float(np.mean(vals)), 4),
                "std": round(max(0.02, float(np.std(vals))), 4),
            }
        bands_nd_summary["delta"] = bands_summary["delta"]

        alpha_open = (
            float(np.mean([f["alpha"] for f in open_pool]))
            if (self._open_frames or self._open_fallback_frames)
            else 0.0
        )
        alpha_closed = (
            float(np.mean([f["alpha"] for f in self._closed_frames]))
            if self._closed_frames
            else 0.0
        )
        berger = bool(
            (self._open_frames or self._open_fallback_frames)
            and self._closed_frames
            and alpha_closed > (alpha_open * 1.05)
        )

        fnirs_mean = (
            float(np.median(self._optics_samples))
            if self._optics_samples
            else None
        )

        self.baseline = CalibrationBaseline(
            created_at_utc=timestamp_utc,
            open_samples=len(self._open_frames) or len(self._open_fallback_frames),
            closed_samples=len(self._closed_frames),
            berger_effect_detected=berger,
            alpha_open_mean=alpha_open,
            alpha_closed_mean=alpha_closed,
            bands=bands_summary,
            bands_no_delta=bands_nd_summary,
            fnirs_baseline_mean=fnirs_mean,
        )
        self.phase = "done"
        self._pending_transition = "completed"
        return self.baseline

    def save(self, path: Path) -> None:
        if self.baseline is not None:
            path.write_text(
                json.dumps(self.baseline.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    def status_dict(self, *, now_mono: Optional[float] = None) -> Dict[str, Any]:
        t = now_mono if now_mono is not None else time.monotonic()
        remaining = 0.0
        if self.phase == "eyes_open":
            remaining = max(0.0, self.open_duration_sec - (t - self._phase_started_mono))
        elif self.phase == "eyes_closed":
            remaining = max(0.0, self.closed_duration_sec - (t - self._phase_started_mono))

        return {
            "phase": self.phase,
            "remaining_sec": round(remaining, 1),
            "open_samples": len(self._open_frames) or len(self._open_fallback_frames),
            "closed_samples": len(self._closed_frames),
            "baseline": self.baseline.to_dict() if self.baseline else None,
        }
