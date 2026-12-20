"""Chunked CSV + JSONL session writer with automatic hourly segment rollover."""

from __future__ import annotations

import csv
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from ..config import CHUNK_FLUSH_SEC, SESSIONS_DIR, SEGMENT_ROLL_SEC
from ..connectors.base import StreamBatch, utc_now_iso
from .dsp import DSPFrame


def _slugify(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in text.lower())
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.strip("-") or "session"


class SessionRecorder:
    """Writes raw EEG/optics/motion in 15s chunks and rolls hourly segments cleanly."""

    def __init__(
        self,
        *,
        sessions_root: Path = SESSIONS_DIR,
        template_id: str = "office_focus",
        hypothesis_id: Optional[str] = None,
        connector_id: str = "muse_athena",
        subjective_before: Optional[int] = None,
        prompt_text: Optional[str] = None,
        chunk_flush_sec: float = CHUNK_FLUSH_SEC,
        segment_roll_sec: float = SEGMENT_ROLL_SEC,
    ) -> None:
        self._lock = threading.RLock()
        self.sessions_root = Path(sessions_root)
        self.sessions_root.mkdir(parents=True, exist_ok=True)

        now_utc = datetime.now(timezone.utc)
        stamp = now_utc.strftime("%Y%m%d_%H%M%S")
        self.session_id = f"{stamp}_{_slugify(template_id)}"
        self.session_dir = self.sessions_root / self.session_id
        self.session_dir.mkdir(parents=True, exist_ok=True)

        self.template_id = template_id
        self.hypothesis_id = hypothesis_id
        self.connector_id = connector_id
        self.subjective_before = subjective_before
        self.subjective_after: Optional[int] = None
        self.reflection_note: Optional[str] = None
        self.prompt_text = prompt_text

        self.chunk_flush_sec = chunk_flush_sec
        self.segment_roll_sec = segment_roll_sec

        self.started_at_utc = utc_now_iso()
        self.ended_at_utc: Optional[str] = None
        self._started_mono = time.monotonic()
        self._last_flush_mono = self._started_mono
        self._segment_started_mono = self._started_mono

        self.segment_index = 1
        self.segment_dir = self._open_segment_dir(1)
        self.segments_history: List[Dict[str, Any]] = [
            {"index": 1, "dir": "segments/seg_001", "started_at_utc": self.started_at_utc}
        ]

        self._eeg_buf: List[np.ndarray] = []
        self._opt_buf: List[np.ndarray] = []
        self._mot_buf: List[np.ndarray] = []
        self._metrics_buf: List[str] = []

        self.total_eeg_samples = 0
        self.total_opt_samples = 0
        self.total_mot_samples = 0
        self.total_frames = 0
        self.clean_frames = 0
        self.reconnect_count = 0

        self._events_path = self.session_dir / "events.jsonl"
        self._notes_path = self.session_dir / "notes.jsonl"
        self._manifest_path = self.session_dir / "session.json"
        self._write_manifest(status="recording")

    def _open_segment_dir(self, idx: int) -> Path:
        seg = self.session_dir / "segments" / f"seg_{idx:03d}"
        seg.mkdir(parents=True, exist_ok=True)
        return seg

    def _append_csv_rows(self, path: Path, matrix: np.ndarray, header_prefix: str) -> None:
        if matrix.size == 0 or matrix.shape[1] == 0:
            return
        file_exists = path.exists() and path.stat().st_size > 0
        with path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            if not file_exists:
                writer.writerow([f"{header_prefix}_{i}" for i in range(matrix.shape[0])])
            # matrix is (channels, samples) -> transpose to rows per sample
            writer.writerows(np.round(matrix.T, 5).tolist())

    def append_batch(self, batch: StreamBatch, frame: Optional[DSPFrame] = None) -> None:
        with self._lock:
            now_mono = time.monotonic()
            if batch.eeg.size > 0 and batch.eeg.shape[1] > 0:
                self._eeg_buf.append(batch.eeg)
                self.total_eeg_samples += int(batch.eeg.shape[1])
            if batch.optics.size > 0 and batch.optics.shape[1] > 0:
                self._opt_buf.append(batch.optics)
                self.total_opt_samples += int(batch.optics.shape[1])
            if batch.motion.size > 0 and batch.motion.shape[1] > 0:
                self._mot_buf.append(batch.motion)
                self.total_mot_samples += int(batch.motion.shape[1])

            if frame is not None and frame.ready:
                self.total_frames += 1
                if frame.contact_ok and frame.stillness_ok:
                    self.clean_frames += 1
                summary_row = {
                    "ts": frame.timestamp_utc,
                    "contact_ok": frame.contact_ok,
                    "stillness_ok": frame.stillness_ok,
                    "speech_or_blink_likely": frame.speech_or_blink_likely,
                    "state_kind": frame.state_kind,
                    "bands": {k: round(v, 4) for k, v in frame.bands.items()},
                    "bands_no_delta": {k: round(v, 4) for k, v in frame.bands_no_delta.items()},
                    "z_scores": {
                        k: (round(v, 3) if v is not None else None)
                        for k, v in frame.z_scores.items()
                    },
                    "fnirs_load": (
                        round(frame.fnirs_load, 4) if frame.fnirs_load is not None else None
                    ),
                    "engagement_index": round(frame.engagement_index, 3),
                    "relax_index": round(frame.relax_index, 4),
                    "fatigue_index": round(frame.fatigue_index, 4),
                }
                self._metrics_buf.append(json.dumps(summary_row, ensure_ascii=False))

            if (now_mono - self._last_flush_mono) >= self.chunk_flush_sec:
                self.flush()

            if (now_mono - self._segment_started_mono) >= self.segment_roll_sec:
                self._roll_segment(now_mono)

    def _roll_segment(self, now_mono: float) -> None:
        self.flush()
        self.segments_history[-1]["ended_at_utc"] = utc_now_iso()
        self.segment_index += 1
        self.segment_dir = self._open_segment_dir(self.segment_index)
        self._segment_started_mono = now_mono
        self.segments_history.append(
            {
                "index": self.segment_index,
                "dir": f"segments/seg_{self.segment_index:03d}",
                "started_at_utc": utc_now_iso(),
            }
        )
        self._write_manifest(status="recording")

    def flush(self) -> None:
        with self._lock:
            if self._eeg_buf:
                merged = np.concatenate(self._eeg_buf, axis=1)
                self._append_csv_rows(self.segment_dir / "eeg.csv", merged, "eeg")
                self._eeg_buf.clear()
            if self._opt_buf:
                merged = np.concatenate(self._opt_buf, axis=1)
                self._append_csv_rows(self.segment_dir / "optics.csv", merged, "opt")
                self._opt_buf.clear()
            if self._mot_buf:
                merged = np.concatenate(self._mot_buf, axis=1)
                self._append_csv_rows(self.segment_dir / "motion.csv", merged, "mot")
                self._mot_buf.clear()
            if self._metrics_buf:
                with (self.segment_dir / "metrics.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(self._metrics_buf) + "\n")
                self._metrics_buf.clear()
            self._last_flush_mono = time.monotonic()
            self._write_manifest(status="stopped" if self.ended_at_utc else "recording")

    def log_event(self, event: Dict[str, Any]) -> None:
        with self._lock:
            payload = {"ts": utc_now_iso(), **event}
            with self._events_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def log_note(self, tag: str, note: str = "") -> Dict[str, Any]:
        with self._lock:
            entry = {"ts": utc_now_iso(), "tag": tag, "note": note}
            with self._notes_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    def record_reconnect(self) -> None:
        with self._lock:
            self.reconnect_count += 1
            self.log_event({"kind": "ble_reconnect", "count": self.reconnect_count})

    def stop(
        self,
        *,
        subjective_after: Optional[int] = None,
        reflection_note: Optional[str] = None,
    ) -> Path:
        with self._lock:
            self.subjective_after = subjective_after
            self.reflection_note = reflection_note
            self.ended_at_utc = utc_now_iso()
            self.segments_history[-1]["ended_at_utc"] = self.ended_at_utc
            self.flush()
            self._write_manifest(status="completed")
            return self.session_dir

    def _write_manifest(self, *, status: str) -> None:
        clean_pct = (
            round(100.0 * self.clean_frames / self.total_frames, 1)
            if self.total_frames > 0
            else 0.0
        )
        manifest = {
            "session_id": self.session_id,
            "status": status,
            "template_id": self.template_id, "prompt_text": self.prompt_text,
            "hypothesis_id": self.hypothesis_id,
            "connector_id": self.connector_id,
            "started_at_utc": self.started_at_utc,
            "ended_at_utc": self.ended_at_utc,
            "duration_sec": round(time.monotonic() - self._started_mono, 1),
            "subjective_before": self.subjective_before,
            "subjective_after": self.subjective_after,
            "reflection_note": self.reflection_note,
            "prompt_text": self.prompt_text,
            "total_eeg_samples": self.total_eeg_samples,
            "total_opt_samples": self.total_opt_samples,
            "total_mot_samples": self.total_mot_samples,
            "total_frames": self.total_frames,
            "clean_frames": self.clean_frames,
            "clean_pct": clean_pct,
            "reconnect_count": self.reconnect_count,
            "segments": self.segments_history,
        }
        self._manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def info_dict(self) -> Dict[str, Any]:
        with self._lock:
            clean_pct = (
                round(100.0 * self.clean_frames / self.total_frames, 1)
                if self.total_frames > 0
                else 0.0
            )
            return {
                "session_id": self.session_id,
                "template_id": self.template_id, "prompt_text": self.prompt_text,
                "elapsed_sec": round(time.monotonic() - self._started_mono, 1),
                "segment_index": self.segment_index,
                "clean_pct": clean_pct,
                "total_eeg_samples": self.total_eeg_samples,
                "reconnect_count": self.reconnect_count,
            }
