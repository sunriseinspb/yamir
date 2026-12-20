"""Clean standalone Muse S Athena raw BLE tracker with chunked disk flush (Milestone Y4).

Design goals:
- Direct native BLE capture via BrainFlow >= 5.22.0 (`BoardIds.MUSE_S_ATHENA_BOARD`, preset `p1041`):
  zero Xcode, zero iOS app, zero Bonjour, zero cloud upload.
- Fixes legacy finding F16 (ring-buffer overflow / full data loss on disconnect): drains BrainFlow
  every `flush_interval_sec` (default 30s), appends raw numeric rows to `0600` CSV files with
  explicit headers, calls `flush()` + `os.fsync()`, and atomically updates `session.json`.
- Records strictly raw sensor streams (EEG 256 Hz, motion 52 Hz, optics 64 Hz) + honest technical
  coverage/quality metrics (zero diagnoses, zero invented "focus" or "stress" scores).
- Indexes only a compact freshness/coverage summary row into `health_live.db` (`muse_sessions`)
  so Yamir (`yamir_probe.py`) knows recording freshness without touching raw waveforms.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import sqlite3
import tempfile
import threading
import time
from typing import Any, Callable, Mapping, Sequence

from .types import ValidationError, utc_now_iso
from .yamir_probe import validate_safe_health_db_path
from .yamir_runtime_config import get_yamir_host_profile

SOURCE_TYPE = "muse-athena"
DEFAULT_PRESET = "p1041"
DEFAULT_FLUSH_INTERVAL_SEC = 30.0
DEFAULT_RING_BUFFER_SIZE = 450_000  # ~29 min at 256 Hz; drained every 30s so never overflows

_SLUG_RE = re.compile(r"[^a-z0-9]+")

DEFAULT_MUSE_RAW_ROOT: Path = get_yamir_host_profile().default_muse_raw_root
_INITIAL_DEFAULT_MUSE_RAW_ROOT: Path = DEFAULT_MUSE_RAW_ROOT


def _resolve_default_muse_raw_root() -> Path:
    if DEFAULT_MUSE_RAW_ROOT is _INITIAL_DEFAULT_MUSE_RAW_ROOT:
        return get_yamir_host_profile().default_muse_raw_root
    return Path(DEFAULT_MUSE_RAW_ROOT)


class MuseTrackerError(RuntimeError):
    """Raised when BrainFlow or BLE capture cannot initialize or run."""


class MuseBrainFlowNotInstalled(MuseTrackerError):
    """Raised when BrainFlow >= 5.22.0 with MUSE_S_ATHENA_BOARD is unavailable."""


def _slugify(raw: str | None) -> str:
    text = (raw or "session").strip().lower().replace("ё", "е")
    cleaned = _SLUG_RE.sub("-", text).strip("-")
    return (cleaned or "session")[:48]


def _ensure_private_dir(path: Path) -> None:
    missing: list[Path] = []
    probe = path
    while not probe.exists() and probe != probe.parent:
        missing.append(probe)
        probe = probe.parent
    path.mkdir(parents=True, exist_ok=True)
    for created in reversed(missing):
        try:
            os.chmod(created, 0o700)
        except OSError:
            pass


def _atomic_write_json_0600(path: Path, payload: Mapping[str, Any]) -> None:
    _ensure_private_dir(path.parent)
    data = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def require_brainflow() -> tuple[Any, Any, Any, Any, str]:
    """Import BrainFlow >= 5.22.0 and verify `BoardIds.MUSE_S_ATHENA_BOARD` exists."""
    try:
        import brainflow
        from brainflow.board_shim import BoardIds, BoardShim, BrainFlowInputParams, BrainFlowPresets
    except ImportError as exc:
        raise MuseBrainFlowNotInstalled(
            "BrainFlow >= 5.22.0 is required for Muse S Athena BLE capture. "
            "Install into Core venv: uv pip install --python .runtime/muse-venv/bin/python 'brainflow>=5.22.0'"
        ) from exc

    if not hasattr(BoardIds, "MUSE_S_ATHENA_BOARD"):
        raise MuseBrainFlowNotInstalled(
            "Installed BrainFlow lacks MUSE_S_ATHENA_BOARD. Upgrade to brainflow>=5.22.0."
        )
    version = str(getattr(brainflow, "__version__", "") or "")
    if not version:
        try:
            from importlib.metadata import version as _pkg_version

            version = _pkg_version("brainflow")
        except Exception:
            version = "unknown"
    return BoardIds, BoardShim, BrainFlowInputParams, BrainFlowPresets, version


def default_stream_specs(presets: Any, *, synthetic_only: bool = False) -> list[tuple[str, Any, int]]:
    """Return `(stream_kind, brainflow_preset, nominal_hz)` specs."""
    if synthetic_only:
        return [("eeg", presets.DEFAULT_PRESET, 250)]
    return [
        ("eeg", presets.DEFAULT_PRESET, 256),
        ("motion", presets.AUXILIARY_PRESET, 52),
        ("optics", presets.ANCILLARY_PRESET, 64),
    ]


def _extract_column_names(descr: Mapping[str, Any] | None, num_rows: int, kind: str) -> list[str]:
    """Build deterministic CSV header names from BrainFlow board descriptor."""
    names = [f"{kind}_ch{idx}" for idx in range(num_rows)]
    if not isinstance(descr, Mapping):
        return names

    def _assign_single(key: str, label: str) -> None:
        val = descr.get(key)
        if isinstance(val, int) and 0 <= val < num_rows:
            names[val] = label

    def _assign_list(key: str, prefix: str, explicit_names: Sequence[str] | None = None) -> None:
        vals = descr.get(key)
        if not isinstance(vals, (list, tuple)):
            return
        for idx, ch in enumerate(vals):
            if isinstance(ch, int) and 0 <= ch < num_rows:
                if explicit_names and idx < len(explicit_names):
                    names[ch] = explicit_names[idx]
                else:
                    names[ch] = f"{prefix}_{idx}"

    _assign_single("package_num_channel", "package_num")
    _assign_single("timestamp_channel", "timestamp_utc")
    _assign_single("marker_channel", "marker")
    _assign_single("battery_channel", "battery_pct")
    _assign_single("temperature_channel", "temperature_c")

    eeg_names_raw = descr.get("eeg_names")
    eeg_labels: list[str] | None = None
    if isinstance(eeg_names_raw, str) and eeg_names_raw.strip():
        eeg_labels = [part.strip() for part in eeg_names_raw.split(",") if part.strip()]

    _assign_list("eeg_channels", "eeg", eeg_labels)
    _assign_list("accel_channels", "accel", ("accel_x", "accel_y", "accel_z"))
    _assign_list("gyro_channels", "gyro", ("gyro_x", "gyro_y", "gyro_z"))
    _assign_list("ppg_channels", "optics")
    _assign_list("other_channels", "other")
    return names


class _ChunkedStreamWriter:
    """Append-only `0600` CSV writer with streaming SHA-256 and honest signal quality counters."""

    def __init__(
        self,
        *,
        kind: str,
        csv_path: Path,
        sampling_rate_hz: int,
        board_descr: Mapping[str, Any] | None = None,
    ) -> None:
        self.kind = kind
        self.csv_path = csv_path
        self.sampling_rate_hz = int(sampling_rate_hz)
        self.board_descr = board_descr
        self.rows: int = 0
        self.samples: int = 0
        self.chunks_written: int = 0
        self.column_names: list[str] = []
        self._hasher = hashlib.sha256()
        self._header_written = False
        self._total_values = 0
        self._finite_values = 0
        self._non_zero_values = 0
        self._first_ts: float | None = None
        self._last_ts: float | None = None
        self._ts_row_idx: int | None = (
            board_descr.get("timestamp_channel")
            if isinstance(board_descr, Mapping) and isinstance(board_descr.get("timestamp_channel"), int)
            else None
        )

    def _open_append_0600(self) -> int:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(str(self.csv_path), flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        return fd

    def append_matrix(self, matrix: Any) -> int:
        """Append a 2D `(channels, samples)` array/list-of-lists to CSV, flushing & fsyncing to disk."""
        if matrix is None:
            return 0
        if hasattr(matrix, "shape"):
            shape = tuple(int(x) for x in matrix.shape)
            if len(shape) != 2 or shape[0] == 0 or shape[1] == 0:
                return 0
            n_rows, n_cols = shape
            columns_source = matrix.tolist()
        else:
            if not isinstance(matrix, Sequence) or len(matrix) == 0:
                return 0
            n_rows = len(matrix)
            first_row = matrix[0]
            if not isinstance(first_row, Sequence) or len(first_row) == 0:
                return 0
            n_cols = len(first_row)
            columns_source = matrix

        if self.rows == 0:
            self.rows = n_rows
            self.column_names = _extract_column_names(self.board_descr, n_rows, self.kind)

        lines: list[str] = []
        if not self._header_written:
            lines.append(",".join(self.column_names) + "\n")
            self._header_written = True

        ts_idx = self._ts_row_idx if (self._ts_row_idx is not None and 0 <= self._ts_row_idx < n_rows) else None
        for col_idx in range(n_cols):
            formatted: list[str] = []
            for row_idx in range(n_rows):
                raw_val = columns_source[row_idx][col_idx]
                try:
                    val = float(raw_val)
                except (TypeError, ValueError):
                    val = float("nan")
                self._total_values += 1
                if math.isfinite(val):
                    self._finite_values += 1
                    if val != 0.0:
                        self._non_zero_values += 1
                    if ts_idx is not None and row_idx == ts_idx and val > 1_000_000_000.0:
                        if self._first_ts is None:
                            self._first_ts = val
                        self._last_ts = val
                    formatted.append(f"{val:.6f}" if row_idx == ts_idx else f"{val:.8g}")
                else:
                    formatted.append("")
            lines.append(",".join(formatted) + "\n")

        chunk_bytes = "".join(lines).encode("utf-8")
        fd = self._open_append_0600()
        try:
            view = memoryview(chunk_bytes)
            written = 0
            while written < len(chunk_bytes):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError("Short write appending Muse CSV chunk")
                written += n
            os.fsync(fd)
        finally:
            os.close(fd)

        self._hasher.update(chunk_bytes)
        self.samples += n_cols
        self.chunks_written += 1
        return n_cols

    def summary(self, *, elapsed_seconds: float) -> dict[str, Any]:
        duration_covered = (
            round(self.samples / float(self.sampling_rate_hz), 2)
            if self.sampling_rate_hz > 0 and self.samples > 0
            else 0.0
        )
        if elapsed_seconds > 0.0 and self.sampling_rate_hz > 0:
            raw_cov = 100.0 * (self.samples / (elapsed_seconds * float(self.sampling_rate_hz)))
            coverage_pct = round(min(100.0, max(0.0, raw_cov)), 1)
        else:
            coverage_pct = 0.0
        finite_pct = (
            round(100.0 * self._finite_values / self._total_values, 2)
            if self._total_values > 0
            else 0.0
        )
        non_zero_pct = (
            round(100.0 * self._non_zero_values / self._total_values, 2)
            if self._total_values > 0
            else 0.0
        )
        return {
            "kind": self.kind,
            "file": self.csv_path.name,
            "sampling_rate_hz": self.sampling_rate_hz,
            "rows": self.rows,
            "samples": self.samples,
            "chunks_written": self.chunks_written,
            "duration_covered_sec": duration_covered,
            "coverage_pct": coverage_pct,
            "finite_pct": finite_pct,
            "non_zero_pct": non_zero_pct,
            "first_device_ts": self._first_ts,
            "last_device_ts": self._last_ts,
            "sha256": self._hasher.hexdigest() if self._header_written else None,
            "columns": list(self.column_names),
        }


def compute_quality_flags(
    stream_summaries: Sequence[Mapping[str, Any]],
    *,
    recording_status: str,
) -> list[str]:
    """Compute strictly technical recording quality flags (never diagnoses or focus scores)."""
    flags: list[str] = []
    if recording_status == "disconnected":
        flags.append("ble_disconnected_early")
    elif recording_status == "stopped":
        flags.append("stopped_early_by_user")

    by_kind = {str(item.get("kind")): item for item in stream_summaries}
    eeg = by_kind.get("eeg")
    if not eeg or int(eeg.get("samples", 0)) == 0:
        flags.append("no_eeg_samples")
    else:
        if float(eeg.get("coverage_pct", 0.0)) < 80.0:
            flags.append("low_eeg_coverage")
        if float(eeg.get("finite_pct", 100.0)) < 99.0:
            flags.append("non_finite_eeg_values")
        if float(eeg.get("non_zero_pct", 0.0)) < 5.0:
            flags.append("flatline_or_zero_eeg")

    for kind in ("motion", "optics"):
        item = by_kind.get(kind)
        if item is not None and int(item.get("samples", 0)) == 0:
            flags.append(f"no_{kind}_samples")
    return flags


def record_muse_session_to_live_db(
    live_db_path: Path | str,
    manifest: Mapping[str, Any],
    *,
    tz_offset_minutes: int = 180,
) -> dict[str, Any]:
    """Upsert a compact freshness/coverage summary row into `health_live.db` (`muse_sessions`).

    Never stores raw EEG/optics/motion arrays in SQLite.
    """
    resolved = validate_safe_health_db_path(live_db_path)
    _ensure_private_dir(resolved.parent)

    started_raw = str(manifest.get("started_at") or utc_now_iso())
    try:
        dt_utc = datetime.fromisoformat(started_raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        dt_utc = datetime.now(timezone.utc)
    local_date = (dt_utc + timedelta(minutes=tz_offset_minutes)).strftime("%Y-%m-%d")

    streams = manifest.get("streams") or []
    by_kind = {str(s.get("kind")): s for s in streams if isinstance(s, Mapping)}
    eeg = by_kind.get("eeg", {})
    motion = by_kind.get("motion", {})
    optics = by_kind.get("optics", {})

    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    session_id = str(manifest.get("session_id") or "")
    if not session_id:
        raise ValidationError("manifest.session_id is required")

    conn = sqlite3.connect(str(resolved), timeout=10.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS muse_sessions (
                session_id TEXT PRIMARY KEY,
                date TEXT NOT NULL,
                device TEXT NOT NULL,
                preset TEXT NOT NULL,
                label TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL,
                recording_status TEXT NOT NULL,
                chunks_flushed INTEGER NOT NULL,
                eeg_samples INTEGER NOT NULL,
                motion_samples INTEGER NOT NULL,
                optics_samples INTEGER NOT NULL,
                eeg_coverage_pct REAL NOT NULL,
                motion_coverage_pct REAL NOT NULL,
                optics_coverage_pct REAL NOT NULL,
                quality_flags_json TEXT NOT NULL,
                manifest_sha256 TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_muse_sessions_date ON muse_sessions(date)")
        conn.execute(
            """
            INSERT OR REPLACE INTO muse_sessions (
                session_id, date, device, preset, label, started_at, ended_at,
                duration_seconds, recording_status, chunks_flushed,
                eeg_samples, motion_samples, optics_samples,
                eeg_coverage_pct, motion_coverage_pct, optics_coverage_pct,
                quality_flags_json, manifest_sha256, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                local_date,
                str(manifest.get("device") or "Muse S Athena"),
                str(manifest.get("preset") or DEFAULT_PRESET),
                str(manifest.get("label") or ""),
                started_raw,
                str(manifest.get("ended_at") or utc_now_iso()),
                float(manifest.get("duration_seconds_actual") or 0.0),
                str(manifest.get("recording_status") or "completed"),
                int(manifest.get("chunks_flushed") or 0),
                int(eeg.get("samples") or 0),
                int(motion.get("samples") or 0),
                int(optics.get("samples") or 0),
                float(eeg.get("coverage_pct") or 0.0),
                float(motion.get("coverage_pct") or 0.0),
                float(optics.get("coverage_pct") or 0.0),
                json.dumps(list(manifest.get("quality_flags") or []), ensure_ascii=False),
                manifest_sha,
                utc_now_iso(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    try:
        os.chmod(resolved, 0o600)
    except OSError:
        pass
    return {
        "indexed": True,
        "live_db": str(resolved),
        "session_id": session_id,
        "date": local_date,
        "manifest_sha256": manifest_sha,
    }


def run_muse_preflight(
    *,
    out_root: Path | str | None = None,
    live_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Verify BrainFlow >= 5.22.0, MUSE_S_ATHENA_BOARD descriptor, and output directory safety."""
    validated_out = validate_safe_health_db_path(_resolve_default_muse_raw_root() if out_root is None else out_root)
    validated_db = validate_safe_health_db_path(live_db_path) if live_db_path is not None else None
    report: dict[str, Any] = {
        "ok": False,
        "out_root": str(validated_out),
        "live_db": str(validated_db) if validated_db else None,
        "brainflow_installed": False,
        "brainflow_version": None,
        "athena_board_id": None,
        "streams": [],
        "error": None,
    }
    try:
        BoardIds, BoardShim, _, BrainFlowPresets, version = require_brainflow()
    except MuseBrainFlowNotInstalled as exc:
        report["error"] = str(exc)
        return report

    board_id = int(BoardIds.MUSE_S_ATHENA_BOARD.value)
    report["brainflow_installed"] = True
    report["brainflow_version"] = version
    report["athena_board_id"] = board_id

    stream_info: list[dict[str, Any]] = []
    for kind, preset_enum, nominal_hz in default_stream_specs(BrainFlowPresets):
        try:
            descr = BoardShim.get_board_descr(board_id, preset_enum)
        except Exception as exc:
            descr = {"error": str(exc)}
        stream_info.append(
            {
                "kind": kind,
                "nominal_hz": nominal_hz,
                "sampling_rate": descr.get("sampling_rate") if isinstance(descr, Mapping) else None,
                "num_rows": descr.get("num_rows") if isinstance(descr, Mapping) else None,
                "eeg_names": descr.get("eeg_names") if isinstance(descr, Mapping) else None,
            }
        )
    report["streams"] = stream_info
    report["ok"] = True
    return report


def record_muse_raw_session(
    *,
    out_root: Path | str | None = None,
    live_db_path: Path | str | None = None,
    duration_seconds: float | None = 300.0,
    until_stopped: bool = False,
    flush_interval_sec: float = DEFAULT_FLUSH_INTERVAL_SEC,
    label: str | None = None,
    preset: str = DEFAULT_PRESET,
    mac_address: str | None = None,
    serial_number: str | None = None,
    low_latency: bool = False,
    synthetic_smoke: bool = False,
    tz_offset_minutes: int = 180,
    stop_event: threading.Event | None = None,
    status_callback: Callable[[dict[str, Any]], None] | None = None,
    board_factory: Callable[[], tuple[Any, list[tuple[str, Any, int, Mapping[str, Any] | None]]]] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Record raw Muse S Athena streams with periodic chunked disk flushes (zero buffer loss)."""
    if not until_stopped:
        if duration_seconds is None or not math.isfinite(duration_seconds) or duration_seconds <= 0:
            raise ValidationError("duration_seconds must be > 0 unless until_stopped=True")
    if not math.isfinite(flush_interval_sec) or flush_interval_sec < 0.05 or flush_interval_sec > 120.0:
        raise ValidationError("flush_interval_sec must be between 0.05 and 120.0 seconds")

    validated_out_root = validate_safe_health_db_path(_resolve_default_muse_raw_root() if out_root is None else out_root)
    validated_live_db = validate_safe_health_db_path(live_db_path) if live_db_path is not None else None

    def notify(phase: str, **values: Any) -> None:
        if status_callback is not None:
            status_callback({"phase": phase, **values})

    started_dt = datetime.now(timezone.utc)
    started_at = started_dt.isoformat().replace("+00:00", "Z")
    session_slug = f"{started_dt.strftime('%Y%m%dT%H%M%SZ')}-{_slugify(label)}"
    session_dir = validated_out_root / session_slug
    _ensure_private_dir(session_dir)
    manifest_path = session_dir / "session.json"

    if board_factory is not None:
        board, stream_entries = board_factory()
        device_name = "Muse S Athena (injected)" if not synthetic_smoke else "BrainFlow Synthetic Smoke"
        effective_preset = preset
    else:
        BoardIds, BoardShim, BrainFlowInputParams, BrainFlowPresets, _ = require_brainflow()
        params = BrainFlowInputParams()
        if synthetic_smoke:
            board_id = int(BoardIds.SYNTHETIC_BOARD.value)
            device_name = "BrainFlow Synthetic Smoke"
            effective_preset = "synthetic"
            specs = default_stream_specs(BrainFlowPresets, synthetic_only=True)
        else:
            board_id = int(BoardIds.MUSE_S_ATHENA_BOARD.value)
            device_name = "Muse S Athena"
            effective_preset = preset
            if mac_address:
                params.mac_address = mac_address.strip()
            if serial_number:
                params.serial_number = serial_number.strip()
            params.other_info = f"preset={preset};low_latency={str(bool(low_latency)).lower()}"
            specs = default_stream_specs(BrainFlowPresets, synthetic_only=False)

        board = BoardShim(board_id, params)
        stream_entries = []
        for kind, preset_enum, nominal_hz in specs:
            try:
                descr = BoardShim.get_board_descr(board_id, preset_enum)
            except Exception:
                descr = None
            rate = int(descr.get("sampling_rate", nominal_hz)) if isinstance(descr, Mapping) else nominal_hz
            stream_entries.append((kind, preset_enum, rate, descr))

    writers: dict[str, tuple[Any, _ChunkedStreamWriter]] = {}
    for kind, preset_enum, rate, descr in stream_entries:
        writers[kind] = (
            preset_enum,
            _ChunkedStreamWriter(
                kind=kind,
                csv_path=session_dir / f"{kind}.csv",
                sampling_rate_hz=rate,
                board_descr=descr,
            ),
        )

    effective_stop = stop_event or threading.Event()
    chunks_flushed = 0
    recording_status = "completed"
    disconnect_error: str | None = None
    start_mono = monotonic_fn()

    def drain_and_flush_all() -> int:
        nonlocal chunks_flushed
        total_new = 0
        for kind, (preset_enum, writer) in writers.items():
            data = board.get_board_data(preset=preset_enum)
            total_new += writer.append_matrix(data)
        if total_new > 0:
            chunks_flushed += 1
        elapsed_now = max(0.0, monotonic_fn() - start_mono)
        checkpoint_streams = [w.summary(elapsed_seconds=elapsed_now) for _, w in writers.values()]
        _atomic_write_json_0600(
            manifest_path,
            {
                "schema_version": 1,
                "connector": SOURCE_TYPE,
                "session_id": session_slug,
                "device": device_name,
                "label": label or session_slug,
                "preset": effective_preset,
                "low_latency": bool(low_latency),
                "started_at": started_at,
                "ended_at": None,
                "duration_seconds_requested": None if until_stopped else float(duration_seconds or 0.0),
                "duration_seconds_actual": round(elapsed_now, 2),
                "flush_interval_sec": float(flush_interval_sec),
                "chunks_flushed": chunks_flushed,
                "recording_status": "recording",
                "streams": checkpoint_streams,
            },
        )
        return total_new

    try:
        notify("discovering", message="Ищу Muse S Athena по Bluetooth…")
        board.prepare_session()
        notify("connected", message="Muse подключён. Запускаю потоки с чанковым сбросом…")
        board.start_stream(DEFAULT_RING_BUFFER_SIZE)
        start_mono = monotonic_fn()
        next_flush = start_mono + flush_interval_sec
        deadline = None if until_stopped else (start_mono + float(duration_seconds or 0.0))

        while True:
            now_mono = monotonic_fn()
            if deadline is not None and now_mono >= deadline:
                break
            if effective_stop.is_set():
                recording_status = "stopped"
                break

            if now_mono >= next_flush:
                try:
                    new_samples = drain_and_flush_all()
                except Exception as exc:
                    recording_status = "disconnected"
                    disconnect_error = f"{type(exc).__name__}: {exc}"
                    break
                elapsed = max(0.0, monotonic_fn() - start_mono)
                notify(
                    "flushed",
                    elapsed_seconds=round(elapsed, 1),
                    chunks_flushed=chunks_flushed,
                    new_samples=new_samples,
                )
                next_flush = monotonic_fn() + flush_interval_sec
                continue

            step = min(0.25, max(0.01, next_flush - now_mono))
            if deadline is not None:
                step = min(step, max(0.01, deadline - now_mono))
            if sleep_fn is time.sleep:
                if effective_stop.wait(step):
                    recording_status = "stopped"
                    break
            else:
                sleep_fn(step)
                if effective_stop.is_set():
                    recording_status = "stopped"
                    break

        # Final drain before closing stream
        try:
            board.stop_stream()
        except Exception as exc:
            if recording_status == "completed":
                recording_status = "disconnected"
                disconnect_error = f"{type(exc).__name__}: {exc}"
        try:
            drain_and_flush_all()
        except Exception as exc:
            if recording_status == "completed":
                recording_status = "disconnected"
                disconnect_error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if board.is_prepared():
                try:
                    board.stop_stream()
                except Exception:
                    pass
                board.release_session()
        except Exception:
            pass

    elapsed_actual = round(max(0.0, monotonic_fn() - start_mono), 2)
    ended_at = utc_now_iso()
    final_streams = [w.summary(elapsed_seconds=elapsed_actual) for _, w in writers.values()]
    quality_flags = compute_quality_flags(final_streams, recording_status=recording_status)

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "connector": SOURCE_TYPE,
        "session_id": session_slug,
        "device": device_name,
        "label": label or session_slug,
        "preset": effective_preset,
        "low_latency": bool(low_latency),
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds_requested": None if until_stopped else float(duration_seconds or 0.0),
        "duration_seconds_actual": elapsed_actual,
        "flush_interval_sec": float(flush_interval_sec),
        "chunks_flushed": chunks_flushed,
        "recording_status": recording_status,
        "disconnect_error": disconnect_error,
        "quality_flags": quality_flags,
        "streams": final_streams,
    }
    _atomic_write_json_0600(manifest_path, manifest)

    live_index_result: dict[str, Any] | None = None
    if validated_live_db is not None and not synthetic_smoke:
        live_index_result = record_muse_session_to_live_db(
            validated_live_db,
            manifest,
            tz_offset_minutes=tz_offset_minutes,
        )

    result = {
        "ok": True,
        "session_id": session_slug,
        "session_dir": str(session_dir),
        "manifest_path": str(manifest_path),
        "recording_status": recording_status,
        "disconnect_error": disconnect_error,
        "duration_seconds_actual": elapsed_actual,
        "chunks_flushed": chunks_flushed,
        "quality_flags": quality_flags,
        "streams": final_streams,
        "live_db_index": live_index_result,
    }
    notify("completed", result=result)
    return result


def install_signal_stop_handlers(stop_event: threading.Event) -> None:
    """Install graceful SIGINT/SIGTERM handlers that flush the current chunk before exiting."""

    def _handler(_signum: int, _frame: Any) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            pass
