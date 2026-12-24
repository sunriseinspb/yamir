"""Local-first Muse S Athena hot-ring store (Parquet Zstd / JSONL.gz) and pure-stdlib EDF+D exporter."""

from __future__ import annotations

import bisect, gzip, io, json, math, os, re, shutil, struct, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence

_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{2,63}$")
_EEG_LABELS = ("TP9", "AF7", "AF8", "TP10")
_IMU_LABELS = ("ACC_X", "ACC_Y", "ACC_Z", "GYRO_X", "GYRO_Y", "GYRO_Z")
_ALLOWED_STREAMS = frozenset({"eeg", "optics", "imu"})
_ALLOWED_ROOTS = (Path("/var/lib/yamir"), Path("/private/var/lib/yamir"))
_TMP_ROOTS = (Path("/tmp"), Path("/private/tmp"))


def _extra_allowed_roots() -> tuple[Path, ...]:
    raw_env = os.environ.get("YAMIR_RING_ALLOWED_ROOT", "").strip()
    if not raw_env or "\x00" in raw_env:
        return ()
    p = Path(raw_env)
    if not p.is_absolute() or ".." in p.parts or p.is_symlink():
        return ()
    res = p.resolve(strict=False)
    if res in (Path("/"), Path.home().resolve(strict=False)):
        return ()
    return (res,)


def _spec(eeg: int, ehz: float, opt: int, ohz: float, imu: int, ihz: float, outer: bool, amb: bool) -> Mapping[str, Any]:
    return MappingProxyType({
        "eeg_channels": eeg, "eeg_hz": ehz, "optics_channels": opt, "optics_hz": ohz,
        "imu_channels": imu, "imu_hz": ihz, "has_outer_optics": outer, "has_ambient": amb,
    })


MUSE_PRESET_SPECS: Mapping[str, Mapping[str, Any]] = MappingProxyType({
    "p1041": _spec(4, 256.0, 16, 64.0, 6, 52.0, True, True),
    "p1031": _spec(4, 256.0, 16, 64.0, 6, 52.0, True, True),
    "p1033": _spec(4, 256.0, 8, 64.0, 6, 52.0, True, False),
    "p1035": _spec(4, 256.0, 4, 64.0, 6, 52.0, False, False),
    "p1021": _spec(4, 256.0, 0, 0.0, 6, 52.0, False, False),
})


def _is_int(v: Any) -> bool: return isinstance(v, int) and not isinstance(v, bool)
def _is_num(v: Any) -> bool: return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _parse_utc(raw: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("timestamp must be a non-empty ISO 8601 UTC string")
    s = raw.strip()
    dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
    if dt.tzinfo is None:
        raise ValueError("timestamp must include timezone (Z or explicit offset)")
    return dt.astimezone(timezone.utc)


def _check_sid(sid: str) -> str:
    if not isinstance(sid, str) or not _SESSION_ID_RE.fullmatch(sid):
        raise ValueError("session_id must match ^[a-zA-Z0-9][a-zA-Z0-9_-]{2,63}$")
    return sid


def _validate_ring_root(root_dir: str | Path, *, allow_tmp: bool = True, allow_base_dir: bool = False) -> Path:
    raw_str = str(root_dir)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid ring root path")
    raw = Path(raw_str)
    if ".." in raw.parts:
        raise ValueError("Path traversal '..' is forbidden")
    if not raw.is_absolute():
        raw = Path.cwd() / raw
    # Reject any symlink component except macOS OS-level /tmp and /var aliases.
    cur = Path(raw.anchor)
    for part in raw.parts[1:]:
        cur = cur / part
        if (cur.exists() or cur.is_symlink()) and cur.is_symlink():
            if not ((allow_tmp and str(cur) == "/tmp") or (str(cur) == "/var" and raw.parts[1:4] == ("var", "lib", "yamir"))):
                raise ValueError(f"Symlink component rejected: {cur}")
    resolved = raw.resolve(strict=False)
    allowed = _ALLOWED_ROOTS + _extra_allowed_roots() + (_TMP_ROOTS if allow_tmp else ())
    if resolved in (Path("/"), Path.home().resolve(strict=False)) or not any((allow_base_dir or resolved != b) and resolved.is_relative_to(b) for b in allowed):
        raise ValueError(f"Disallowed ring root: {resolved}")
    return resolved


def _ensure_dir_0700(path: Path) -> None:
    if path.is_symlink():
        raise ValueError(f"Refusing symlink dir: {path}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)


def _atomic_write(path: Path, data: bytes) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError(f"Refusing symlink write target: {path}")
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data); fh.flush(); os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        try:
            dfd = os.open(str(path.parent), os.O_RDONLY)
            try: os.fsync(dfd)
            finally: os.close(dfd)
        except OSError:
            pass
    except Exception:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def _try_pyarrow() -> tuple[Any, Any] | None:
    try:
        import pyarrow as pa  # type: ignore[import-not-found]
        import pyarrow.parquet as pq  # type: ignore[import-not-found]
        return pa, pq
    except Exception:
        return None


def _dir_size_or_rmtree(target: Path, *, delete: bool = False) -> int:
    if target.is_symlink():
        return 0
    total = 0
    for dp_s, dns, fns in os.walk(target, topdown=not delete, followlinks=False):
        dp = Path(dp_s)
        for fn in fns:
            fp = dp / fn
            try:
                if fp.is_symlink():
                    if delete: fp.unlink()
                else:
                    total += fp.stat().st_size
                    if delete: fp.unlink()
            except OSError:
                pass
        if delete:
            for dn in dns:
                if (dp / dn).is_symlink():
                    try: (dp / dn).unlink()
                    except OSError: pass
    if delete:
        shutil.rmtree(target, ignore_errors=True)
    return total


class HotRingStore:
    """TTL- and quota-bounded local hot-ring store for Muse S Athena raw segments."""

    def __init__(self, root_dir: str | Path, *, ttl_days: int = 14, max_bytes: int = 2 * 1024**3, prefer_parquet: bool = True, allow_tmp: bool = True) -> None:
        if not _is_int(ttl_days) or ttl_days < 1 or not _is_int(max_bytes) or max_bytes < 1:
            raise ValueError("ttl_days and max_bytes must be strict integers >= 1")
        self.allow_tmp, self.ttl_days, self.max_bytes, self.prefer_parquet = bool(allow_tmp), ttl_days, max_bytes, bool(prefer_parquet)
        self.root_dir = _validate_ring_root(root_dir, allow_tmp=self.allow_tmp)
        _ensure_dir_0700(self.root_dir)

    def _sdir(self, session_id: str) -> Path:
        sdir = self.root_dir / _check_sid(session_id)
        if sdir.is_symlink():
            raise ValueError(f"Session path is a symlink: {sdir}")
        return sdir

    def _load(self, session_id: str) -> tuple[Path, dict[str, Any]]:
        sdir = self._sdir(session_id)
        mp = sdir / "session.json"
        if not mp.exists() or mp.is_symlink():
            raise FileNotFoundError(f"Session manifest missing or symlink: {session_id}")
        return sdir, json.loads(mp.read_text(encoding="utf-8"))

    def _save(self, sdir: Path, m: dict[str, Any]) -> None:
        segs = m.get("segments", [])
        m.update({
            "total_bytes": sum(int(s.get("file_bytes", 0)) for s in segs),
            "total_gap_ms": round(sum(float(s.get("gap_before_ms", 0.0)) for s in segs), 3),
            "gap_count": sum(1 for s in segs if float(s.get("gap_before_ms", 0.0)) > 0.0),
            "storage_formats": sorted({str(s["format"]) for s in segs if s.get("format")}),
            "not_a_diagnosis": True,
        })
        _atomic_write(sdir / "session.json", (json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def create_session(self, session_id: str, *, preset: str, started_at_utc: str, firmware_version: str = "unknown", pinned_by_owner: bool | int = False) -> dict[str, Any]:
        sid = _check_sid(session_id)
        if preset not in MUSE_PRESET_SPECS:
            raise ValueError(f"Unsupported Muse preset: {preset}")
        started_dt = _parse_utc(started_at_utc)
        if not isinstance(pinned_by_owner, (bool, int)) or pinned_by_owner not in (False, True, 0, 1):
            raise ValueError("pinned_by_owner must be bool or 0/1")
        raw_fw = "unknown" if firmware_version is None else str(firmware_version)
        if any(ord(c) < 32 or ord(c) == 127 for c in raw_fw):
            raise ValueError("firmware_version contains control characters")
        fw = raw_fw.strip()[:64] or "unknown"
        sdir = self._sdir(sid)
        if sdir.exists():
            raise FileExistsError(f"Session already exists: {sid}")
        _ensure_dir_0700(sdir)
        m: dict[str, Any] = {
            "session_id": sid, "preset": preset, "started_at_utc": started_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "firmware_version": fw, "pinned_by_owner": 1 if pinned_by_owner else 0,
            "segments": [], "annotations": [], "total_bytes": 0, "total_gap_ms": 0.0,
            "gap_count": 0, "storage_formats": [], "not_a_diagnosis": True,
        }
        self._save(sdir, m)
        return dict(m)

    def append_segment(
        self, session_id: str, *, stream: str, samples: Sequence[Sequence[float | int | None]],
        utc_ns_start: int, hw_packet_seq_start: int, gap_before_ms: float = 0.0,
        hsi_precision: Sequence[float] = (1.0, 1.0, 1.0, 1.0), sample_rate_hz: float | None = None,
    ) -> dict[str, Any]:
        sdir, m = self._load(session_id)
        if stream not in _ALLOWED_STREAMS:
            raise ValueError(f"Invalid stream: {stream}")
        spec = MUSE_PRESET_SPECS[m["preset"]]
        k = int(spec[f"{stream}_channels"])
        if k <= 0:
            raise ValueError(f"Preset {m['preset']} has no '{stream}' stream")
        hz = float(spec[f"{stream}_hz"]) if sample_rate_hz is None else (float(sample_rate_hz) if _is_num(sample_rate_hz) else -1.0)
        if not math.isfinite(hz) or hz <= 0.0:
            raise ValueError("sample_rate_hz must be finite > 0")
        if not (_is_int(utc_ns_start) and utc_ns_start >= 0 and _is_int(hw_packet_seq_start) and hw_packet_seq_start >= 0):
            raise ValueError("utc_ns_start and hw_packet_seq_start must be integers >= 0")
        if not _is_num(gap_before_ms) or float(gap_before_ms) < 0.0:
            raise ValueError("gap_before_ms must be finite >= 0")
        if len(hsi_precision) != 4 or not all(_is_num(x) and 0.0 <= float(x) <= 1.0 for x in hsi_precision):
            raise ValueError("hsi_precision must be 4 finite floats in [0, 1]")
        if not samples or not isinstance(samples, Sequence) or isinstance(samples, (str, bytes)):
            raise ValueError("samples must be a non-empty sequence of rows")
        rows: list[list[float | None]] = []
        for r in samples:
            if not isinstance(r, Sequence) or isinstance(r, (str, bytes)) or len(r) != k:
                raise ValueError(f"Each {stream} row must have {k} channels")
            if not all(v is None or _is_num(v) for v in r):
                raise ValueError("Non-finite or bool sample value")
            rows.append([None if v is None else float(v) for v in r])

        # Never insert zero-filled rows for BLE gaps; record exact gap_before_ms in metadata.
        utc_col = [utc_ns_start + int(round((i * 1_000_000_000) / hz)) for i in range(len(rows))]
        seq_col = [hw_packet_seq_start + i for i in range(len(rows))]
        gap_ms, hsi_list = float(gap_before_ms), [round(float(x), 4) for x in hsi_precision]
        seg_id = f"{stream}_{len(m['segments']):05d}"

        arrow = _try_pyarrow() if self.prefer_parquet else None
        if arrow is not None:
            pa, pq = arrow
            cols = {"utc_ns": pa.array(utc_col, type=pa.int64()), "hw_packet_seq": pa.array(seq_col, type=pa.int64()), **{f"ch_{c}": pa.array([r[c] for r in rows], type=pa.float64()) for c in range(k)}}
            meta = {b"gap_before_ms": str(gap_ms).encode(), b"hsi_precision": json.dumps(hsi_list).encode(), b"sample_rate_hz": str(hz).encode(), b"stream": stream.encode(), b"preset": str(m["preset"]).encode()}
            buf = io.BytesIO()
            pq.write_table(pa.table(cols).replace_schema_metadata(meta), buf, compression="zstd")
            payload, ext, fmt = buf.getvalue(), ".parquet", "parquet_zstd"
        else:
            body = "\n".join(json.dumps({"utc_ns": u, "hw_packet_seq": q, "values": r}, separators=(",", ":")) for u, q, r in zip(utc_col, seq_col, rows)) + "\n"
            payload, ext, fmt = gzip.compress(body.encode("utf-8")), ".jsonl.gz", "jsonl_gz"

        fname = f"{seg_id}{ext}"
        _atomic_write(sdir / fname, payload)
        entry = {
            "segment_id": seg_id, "stream": stream, "file": fname, "format": fmt,
            "sample_count": len(rows), "channel_count": k, "sample_rate_hz": hz,
            "utc_ns_start": utc_col[0], "utc_ns_end": utc_col[-1], "hw_packet_seq_start": hw_packet_seq_start,
            "gap_before_ms": gap_ms, "hsi_precision": hsi_list, "file_bytes": len(payload),
        }
        m["segments"].append(entry)
        self._save(sdir, m)
        return dict(entry)

    def set_pinned(self, session_id: str, pinned: bool) -> dict[str, Any]:
        if not isinstance(pinned, bool) and pinned not in (0, 1):
            raise ValueError("pinned must be bool or 0/1")
        sdir, m = self._load(session_id)
        m["pinned_by_owner"] = 1 if pinned else 0
        self._save(sdir, m)
        return dict(m)

    def add_annotation(self, session_id: str, *, onset_sec: float, label: str) -> dict[str, Any]:
        if not _is_num(onset_sec) or float(onset_sec) < 0.0 or not isinstance(label, str):
            raise ValueError("onset_sec must be finite >= 0 and label must be str")
        clean = label.strip()
        if not clean or len(clean) > 64 or any(ord(c) < 32 or ord(c) == 127 for c in label):
            raise ValueError("label must be 1..64 printable chars without control chars")
        sdir, m = self._load(session_id)
        ann = {"onset_sec": round(float(onset_sec), 6), "label": clean}
        m.setdefault("annotations", []).append(ann)
        self._save(sdir, m)
        return dict(ann)

    def read_session_segments(self, session_id: str, *, stream: str | None = None) -> list[dict[str, Any]]:
        if stream is not None and stream not in _ALLOWED_STREAMS:
            raise ValueError(f"Invalid stream filter: {stream}")
        sdir, m = self._load(session_id)
        out: list[dict[str, Any]] = []
        for seg in m.get("segments", []):
            if stream is not None and seg.get("stream") != stream:
                continue
            fpath = sdir / str(seg["file"])
            if fpath.is_symlink() or fpath.resolve(strict=False).parent != sdir.resolve(strict=False):
                raise ValueError(f"Unsafe segment path: {fpath}")
            fmt, k = str(seg["format"]), int(seg["channel_count"])
            if fmt == "parquet_zstd":
                arrow = _try_pyarrow()
                if arrow is None:
                    raise RuntimeError("pyarrow is required to read parquet_zstd segments")
                tbl = arrow[1].read_table(fpath)
                utc_ns, seqs = tbl.column("utc_ns").to_pylist(), tbl.column("hw_packet_seq").to_pylist()
                chs = [tbl.column(f"ch_{i}").to_pylist() for i in range(k)]
                rows = [[chs[i][r] for i in range(k)] for r in range(len(utc_ns))]
            elif fmt == "jsonl_gz":
                objs = [json.loads(ln) for ln in gzip.open(fpath, "rt", encoding="utf-8") if ln.strip()]
                utc_ns, seqs, rows = [int(o["utc_ns"]) for o in objs], [int(o["hw_packet_seq"]) for o in objs], [list(o["values"]) for o in objs]
            else:
                raise ValueError(f"Unsupported format: {fmt}")
            out.append({**seg, "utc_ns": utc_ns, "hw_packet_seq": seqs, "samples": rows})
        return sorted(out, key=lambda s: (int(s["utc_ns_start"]), str(s["segment_id"])))


def run_hot_ring_gc(root_dir: str | Path, *, now_utc: datetime | str | None = None, ttl_days: int = 14, max_bytes: int = 2 * 1024**3, allow_tmp: bool = True) -> dict[str, Any]:
    if not _is_int(ttl_days) or ttl_days < 1 or not _is_int(max_bytes) or max_bytes < 1:
        raise ValueError("ttl_days and max_bytes must be strict integers >= 1")
    root = _validate_ring_root(root_dir, allow_tmp=allow_tmp)
    now = datetime.now(timezone.utc) if now_utc is None else (_parse_utc(now_utc) if isinstance(now_utc, str) else now_utc.astimezone(timezone.utc) if isinstance(now_utc, datetime) and now_utc.tzinfo else (_ for _ in ()).throw(ValueError("now_utc must be tz-aware")))
    sessions: list[dict[str, Any]] = []
    if root.is_dir():
        for ch in sorted(root.iterdir()):
            mp = ch / "session.json"
            if ch.is_symlink() or not ch.is_dir() or not mp.is_file() or mp.is_symlink():
                continue
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
                sessions.append({"id": str(m.get("session_id") or ch.name), "path": ch, "dt": _parse_utc(str(m["started_at_utc"])), "pin": int(m.get("pinned_by_owner", 0)) == 1, "sz": _dir_size_or_rmtree(ch)})
            except Exception:
                continue
    sessions.sort(key=lambda s: (s["dt"], s["id"]))
    deleted, rem, freed, cutoff = [], [], 0, timedelta(days=ttl_days)
    for s in sessions:
        if not s["pin"] and (now - s["dt"]) > cutoff:
            freed += _dir_size_or_rmtree(s["path"], delete=True); deleted.append(s["id"])
        else:
            rem.append(s)
    total, kept = sum(s["sz"] for s in rem), []
    for s in rem:
        if total > max_bytes and not s["pin"]:
            freed += _dir_size_or_rmtree(s["path"], delete=True); deleted.append(s["id"]); total -= s["sz"]
        else:
            kept.append(s)
    pinned_kept = [s["id"] for s in kept if s["pin"]]
    return {"deleted_sessions": deleted, "kept_sessions": [s["id"] for s in kept], "pinned_kept": pinned_kept, "bytes_freed": freed, "total_bytes_after": total, "pinned_over_quota_warning": bool(total > max_bytes and pinned_kept), "not_a_diagnosis": True}


def _fmt_num(v: float) -> str:
    return next((s for fmt in ("{:.4f}", "{:.2f}", "{:.1f}", "{:.0f}", "{:.2e}", "{:.1e}") if len(s := fmt.format(v)) <= 8), f"{v:.0e}"[:8])
def _safe_pbounds(lo: float, hi: float) -> tuple[float, float]:
    if abs(hi - lo) < 1e-9:
        pad = max(1.0, abs(lo) * 0.05)
        lo, hi = lo - pad, hi + pad
    lo_f, hi_f = float(_fmt_num(lo)), float(_fmt_num(hi))
    step = max(1.0, abs(lo) * 0.05, abs(hi) * 0.05)
    for _ in range(12):
        if math.isfinite(lo_f) and math.isfinite(hi_f) and hi_f > lo_f:
            return lo_f, hi_f
        lo_c, hi_c = lo - step, hi + step
        if math.isfinite(lo_c) and math.isfinite(hi_c):
            lo_f, hi_f = float(_fmt_num(lo_c)), float(_fmt_num(hi_c))
        step *= 2.0
    return (-1.0, 1.0)
def _fmt_onset(sec: float) -> str:
    return str(int(round(sec))) if abs(sec - round(sec)) < 1e-6 else f"{sec:.3f}".rstrip("0").rstrip(".")
def _pad(text: str, width: int) -> bytes:
    return text.encode("ascii", errors="replace")[:width].ljust(width, b" ")


def export_session_edfd(store_or_root: HotRingStore | str | Path, session_id: str, out_path: str | Path, *, allow_tmp: bool = True) -> dict[str, Any]:
    store = store_or_root if isinstance(store_or_root, HotRingStore) else HotRingStore(store_or_root, allow_tmp=allow_tmp)
    out_str = str(out_path)
    if not out_str or "\x00" in out_str:
        raise ValueError("Invalid output path")
    out = Path(out_str)
    if out_str in (".", "..") or out_str.rstrip("/").endswith(("/.", "/..")) or out.name in ("", ".", "..") or out.is_symlink():
        raise ValueError(f"Refusing invalid or symlink output: {out}")
    parent = _validate_ring_root(out.parent, allow_tmp=allow_tmp, allow_base_dir=True)
    if not parent.exists():
        _ensure_dir_0700(parent)
    out_resolved = parent / out.name
    _, m = store._load(session_id)
    spec, start_dt = MUSE_PRESET_SPECS[str(m["preset"])], _parse_utc(str(m["started_at_utc"]))
    segments, anns = store.read_session_segments(session_id), list(m.get("annotations", []))
    stream_max_hz: dict[str, float] = {}
    for seg in segments:
        st_name = str(seg["stream"])
        seg_hz = seg.get("sample_rate_hz")
        if _is_num(seg_hz) and float(seg_hz) > 0.0:
            hz_val = float(seg_hz)
            if hz_val > stream_max_hz.get(st_name, 0.0):
                stream_max_hz[st_name] = hz_val

    def _eff_spr(stream_name: str) -> int:
        if stream_name in stream_max_hz:
            return max(1, int(round(stream_max_hz[stream_name])))
        return int(spec[f"{stream_name}_hz"])

    channels = (
        [(l, "uV", _eff_spr("eeg"), "eeg", i) for i, l in enumerate(_EEG_LABELS)]
        + [(f"OPTICS{i + 1}", "uA", _eff_spr("optics"), "optics", i) for i in range(int(spec["optics_channels"]))]
        + [(l, "g" if l.startswith("ACC") else "dps", _eff_spr("imu"), "imu", i) for i, l in enumerate(_IMU_LABELS)]
    )
    t0_ns = min((int(s["utc_ns_start"]) for s in segments), default=0)
    buckets: dict[int, dict[str, list[list[float | None]]]] = {}
    for seg in segments:
        for ts_ns, row in zip(seg["utc_ns"], seg["samples"]):
            buckets.setdefault(max(0, (int(ts_ns) - t0_ns) // 1_000_000_000), {}).setdefault(str(seg["stream"]), []).append(row)
    obs_secs = sorted(buckets)
    chan_lo = [math.inf] * len(channels)
    chan_hi = [-math.inf] * len(channels)
    for sec in obs_secs:
        sec_bucket = buckets[sec]
        for ci_idx, (_, _, _, st, ci) in enumerate(channels):
            rows_for_st = sec_bucket.get(st)
            if not rows_for_st:
                continue
            lo = chan_lo[ci_idx]
            hi = chan_hi[ci_idx]
            for r in rows_for_st:
                if ci < len(r) and r[ci] is not None:
                    v = float(r[ci])
                    if v < lo:
                        lo = v
                    if v > hi:
                        hi = v
            chan_lo[ci_idx] = lo
            chan_hi[ci_idx] = hi
    pbounds: list[tuple[float, float]] = [
        _safe_pbounds(-1.0, 1.0) if chan_lo[i] > chan_hi[i] else _safe_pbounds(chan_lo[i], chan_hi[i])
        for i in range(len(channels))
    ]

    rec_anns: dict[int, list[dict[str, Any]]] = {sec: [] for sec in obs_secs}
    for ann in (anns if obs_secs else []):
        idx = bisect.bisect_right(obs_secs, float(ann["onset_sec"]) + 1e-6)
        rec_anns[obs_secs[max(0, idx - 1)]].append(ann)
    def _signed_onset(sec: float) -> str:
        txt = _fmt_onset(sec)
        return txt if txt.startswith("-") else f"+{txt}"

    tal_recs = [b"\x00".join([f"+{_fmt_onset(float(sec))}\x14\x14".encode("ascii")] + [f"{_signed_onset(float(a['onset_sec']))}\x14{a['label']}\x14".encode("utf-8") for a in rec_anns[sec]]) for sec in obs_secs]
    ann_len = max(64, max((len(t) + 1 for t in tal_recs), default=64))
    ann_len += ann_len % 2
    labels, dims = [c[0] for c in channels] + ["EDF Annotations"], [c[1] for c in channels] + [""]
    sprs = [c[2] for c in channels] + [ann_len // 2]
    pmins, pmaxs = [_fmt_num(b[0]) for b in pbounds] + ["-1"], [_fmt_num(b[1]) for b in pbounds] + ["1"]
    ns, hdr_bytes = len(labels), 256 + 256 * len(labels)
    hdr = b"".join([
        _pad("0", 8), _pad("X X X X", 80), _pad(f"Startdate {start_dt.strftime('%d-%b-%Y').upper()} X X X", 80),
        _pad(start_dt.strftime("%d.%m.%y"), 8), _pad(start_dt.strftime("%H.%M.%S"), 8), _pad(str(hdr_bytes), 8),
        _pad("EDF+D", 44), _pad(str(len(obs_secs)), 8), _pad("1", 8), _pad(str(ns), 4),
        *(_pad(x, 16) for x in labels), *(_pad("", 80) for _ in range(ns)), *(_pad(x, 8) for x in dims),
        *(_pad(x, 8) for x in pmins), *(_pad(x, 8) for x in pmaxs),
        *(_pad("-32768", 8) for _ in range(ns)), *(_pad("32767", 8) for _ in range(ns)),
        *(_pad("", 80) for _ in range(ns)), *(_pad(str(x), 8) for x in sprs), *(_pad("", 32) for _ in range(ns)),
    ])
    chunks = [hdr]
    for ri, sec in enumerate(obs_secs):
        for ci_idx, (_, _, spr, st, ci) in enumerate(channels):
            lo_f, hi_f = pbounds[ci_idx]
            gain = (hi_f - lo_f) / 65535.0
            if not math.isfinite(gain) or gain <= 0.0: gain = 1.0
            last_v, vals = (lo_f + hi_f) * 0.5, []
            for r in buckets[sec].get(st, [])[:spr]:
                if ci < len(r) and r[ci] is not None: last_v = float(r[ci])
                vals.append(last_v)
            vals.extend([last_v] * (spr - len(vals)))
            chunks.append(struct.pack(f"<{spr}h", *(max(-32768, min(32767, int(round((v - lo_f) / gain)) - 32768)) for v in vals)))
        chunks.append(tal_recs[ri].ljust(ann_len, b"\x00"))
    blob = b"".join(chunks)
    _atomic_write(out_resolved, blob)
    jumps = [round(float(obs_secs[i] - obs_secs[i - 1] - 1), 6) for i in range(1, len(obs_secs)) if obs_secs[i] - obs_secs[i - 1] > 1]
    return {"path": str(out_resolved), "num_records": len(obs_secs), "num_signals": ns, "signal_labels": labels, "bytes_written": len(blob), "gap_jumps_sec": jumps, "not_a_diagnosis": True}


def parse_edfd_header_and_tal(edf_path: str | Path) -> dict[str, Any]:
    path = Path(edf_path)
    if path.is_symlink():
        raise ValueError(f"Refusing symlink EDF file: {path}")
    data = path.read_bytes()
    if len(data) < 256:
        raise ValueError("EDF file shorter than 256 bytes")
    hdr_bytes = int(data[184:192].decode("ascii").strip())
    reserved = data[192:236].decode("ascii").strip()
    num_records, dur, ns = int(data[236:244].decode("ascii").strip()), float(data[244:252].decode("ascii").strip()), int(data[252:256].decode("ascii").strip())
    if hdr_bytes != 256 + 256 * ns or len(data) < hdr_bytes:
        raise ValueError("Invalid EDF header byte count")
    off = 256
    labels = [data[off + i * 16 : off + (i + 1) * 16].decode("ascii").strip() for i in range(ns)]; off += 104 * ns
    pmins = [float(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 8 * ns
    pmaxs = [float(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 8 * ns
    dmins = [int(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 8 * ns
    dmaxs = [int(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]; off += 88 * ns
    sprs = [int(data[off + i * 8 : off + (i + 1) * 8].decode("ascii").strip()) for i in range(ns)]
    if len(data) != hdr_bytes + num_records * sum(s * 2 for s in sprs):
        raise ValueError("EDF byte length mismatch")
    onsets, annotations, rec0, pos = [], [], {}, hdr_bytes
    for r_idx in range(num_records):
        for s_idx in range(ns):
            nb = sprs[s_idx] * 2
            chunk, pos = data[pos : pos + nb], pos + nb
            if labels[s_idx] == "EDF Annotations":
                first_on: float | None = None
                for tal in chunk.split(b"\x00"):
                    parts = tal.split(b"\x14") if tal else []
                    on_s = parts[0].split(b"\x15", 1)[0].decode("ascii", errors="ignore") if parts else ""
                    if not on_s or on_s[0] not in "+-": continue
                    ov = float(on_s)
                    first_on = ov if first_on is None else first_on
                    annotations.extend({"onset_sec": ov, "label": lb.decode("utf-8", errors="replace")} for lb in parts[1:] if lb)
                if first_on is not None: onsets.append(first_on)
            elif r_idx == 0:
                digs, denom = struct.unpack(f"<{sprs[s_idx]}h", chunk), float(dmaxs[s_idx] - dmins[s_idx])
                rec0[labels[s_idx]] = [pmins[s_idx] + (d - dmins[s_idx]) * (pmaxs[s_idx] - pmins[s_idx]) / denom for d in digs]
    jumps = [round(onsets[i] - onsets[i - 1] - dur, 6) for i in range(1, len(onsets)) if onsets[i] - onsets[i - 1] > dur + 1e-6]
    return {"reserved": reserved, "num_records": num_records, "record_duration_sec": dur, "num_signals": ns, "signal_labels": labels, "samples_per_record": sprs, "record_onsets_sec": onsets, "annotations": annotations, "gap_jumps_sec": jumps, "record0_physical": rec0, "header_bytes": hdr_bytes, "total_bytes": len(data)}
