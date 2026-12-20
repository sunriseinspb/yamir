"""Local YAMIR audio intervention protocol library (fail-closed, read-only).

Serves validated audio tracks (e.g. Suno soundscapes & morning tuning tracks)
from a local directory containing ``manifest.json`` + audio files:
- Never stores large binaries in git or SQLite.
- Strictly validates ``track_id`` and single-segment filenames against
  ``manifest.json`` and containment inside ``audio_dir.resolve()``.
- Supports HTTP ``Range`` byte slicing for smooth Safari/iOS/Mac playback.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

SAFE_TRACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ALLOWED_AUDIO_MIME: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
}
MAX_AUDIO_FILE_BYTES = 32 * 1024 * 1024  # 32 MiB hard safety cap per track

DEFAULT_AUDIO_DIR_CANDIDATES: tuple[Path, ...] = ()


def resolve_yamir_audio_dir(audio_dir: Path | str | None = None) -> Path | None:
    """Resolve the active local audio library directory without creating files."""
    if audio_dir is not None:
        raw = str(audio_dir).strip()
        if not raw:
            return None
        candidate = Path(raw).expanduser()
        return candidate if candidate.is_dir() else None

    env_dir = os.environ.get("YAMIR_AUDIO_DIR", "").strip()
    if env_dir:
        candidate = Path(env_dir).expanduser()
        return candidate if candidate.is_dir() else None

    for candidate in DEFAULT_AUDIO_DIR_CANDIDATES:
        try:
            if (candidate / "manifest.json").is_file():
                return candidate
        except OSError:
            continue
    return None


def _safe_audio_file(root_resolved: Path, filename: str) -> tuple[Path, str, int] | None:
    clean = str(filename or "").strip()
    if not clean or "/" in clean or "\\" in clean or clean in (".", ".."):
        return None
    if Path(clean).name != clean:
        return None
    mime = ALLOWED_AUDIO_MIME.get(Path(clean).suffix.lower())
    if not mime:
        return None
    raw_path = root_resolved / clean
    if raw_path.is_symlink():
        # Verify symlink target remains strictly inside root_resolved
        resolved = raw_path.resolve()
    else:
        resolved = raw_path.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        return None
    if not resolved.is_file():
        return None
    try:
        size = resolved.stat().st_size
    except OSError:
        return None
    if size <= 0 or size > MAX_AUDIO_FILE_BYTES:
        return None
    return resolved, mime, size


def load_yamir_audio_tracks(audio_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """Read and validate tracks from ``manifest.json`` (fail-closed)."""
    root = resolve_yamir_audio_dir(audio_dir)
    if root is None:
        return []
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        root_resolved = root.resolve()
        manifest_resolved = manifest_path.resolve()
        manifest_resolved.relative_to(root_resolved)
        data = json.loads(manifest_resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return []

    raw_tracks = data.get("tracks") if isinstance(data, dict) else None
    if not isinstance(raw_tracks, list):
        return []

    tracks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_tracks:
        if not isinstance(item, dict):
            continue
        track_id = str(item.get("id") or "").strip().lower()
        if not track_id or track_id in seen_ids or not SAFE_TRACK_ID_RE.fullmatch(track_id):
            continue
        resolved = _safe_audio_file(root_resolved, str(item.get("filename") or ""))
        if resolved is None:
            continue
        fpath, mime, size = resolved
        seen_ids.add(track_id)

        dur_raw = item.get("duration_sec")
        dur_sec = max(10, min(3600, int(dur_raw))) if isinstance(dur_raw, (int, float)) else 300
        bpm_raw = item.get("bpm")
        bpm_val = int(bpm_raw) if isinstance(bpm_raw, (int, float)) and 30 <= bpm_raw <= 240 else None
        breath_raw = item.get("breath_cycle_sec")
        breath_sec = float(breath_raw) if isinstance(breath_raw, (int, float)) and 4.0 <= breath_raw <= 30.0 else None
        templates = [
            str(t).strip()
            for t in (item.get("sensorlab_templates") or [])
            if isinstance(t, str) and str(t).strip()
        ]
        category = str(item.get("category") or "soundscape").strip()[:40]
        kind = str(item.get("kind") or "instrumental").strip()[:32]
        tracks.append(
            {
                "id": track_id,
                "filename": fpath.name,
                "mime": mime,
                "bytes": size,
                "audio_url": f"/api/v1/audio/{track_id}",
                "title": str(item.get("title") or track_id)[:120],
                "title_ru": str(item.get("title_ru") or item.get("title") or track_id)[:140],
                "category": category,
                "kind": kind,
                "badge": str(item.get("badge") or "Локальный трек")[:64],
                "bpm": bpm_val,
                "duration_sec": dur_sec,
                "breath_cycle_sec": breath_sec,
                "loop": bool(item.get("loop", False)),
                "sensorlab_templates": templates,
                "tag_slug": str(item.get("tag_slug") or f"audio_{track_id}")[:64],
                "description_ru": str(item.get("description_ru") or "")[:360],
            }
        )
    return tracks


def get_audio_protocols_payload(audio_dir: Path | str | None = None) -> dict[str, Any]:
    """Return JSON payload for ``GET /api/v1/lab/audio-protocols``."""
    tracks = load_yamir_audio_tracks(audio_dir)
    return {
        "ok": True,
        "available": len(tracks) > 0,
        "count": len(tracks),
        "tracks": tracks,
        "not_a_diagnosis": True,
    }


def resolve_audio_track_file(track_id: str, audio_dir: Path | str | None = None) -> tuple[Path, str, int] | None:
    """Resolve a validated track file strictly by manifest track_id."""
    clean_id = str(track_id or "").strip().lower()
    if not clean_id or not SAFE_TRACK_ID_RE.fullmatch(clean_id):
        return None
    root = resolve_yamir_audio_dir(audio_dir)
    if root is None:
        return None
    root_resolved = root.resolve()
    for track in load_yamir_audio_tracks(root):
        if track["id"] == clean_id:
            return _safe_audio_file(root_resolved, track["filename"])
    return None


def _parse_byte_range(range_header: str, total: int) -> tuple[int, int] | None | str:
    """Parse single HTTP byte range; returns ``(start, end)``, ``None`` (full), or ``"invalid"``."""
    raw = str(range_header or "").strip()
    if not raw:
        return None
    if not raw.lower().startswith("bytes="):
        return "invalid"
    spec = raw[6:].split(",", 1)[0].strip()
    if "-" not in spec or total <= 0:
        return "invalid"
    s_part, e_part = spec.split("-", 1)
    s_part = s_part.strip()
    e_part = e_part.strip()
    try:
        if s_part == "" and e_part != "":
            suffix = int(e_part)
            if suffix <= 0:
                return "invalid"
            start = max(0, total - suffix)
            end = total - 1
            return (start, end)
        start = int(s_part)
        end = int(e_part) if e_part != "" else total - 1
    except ValueError:
        return "invalid"
    if start < 0 or start >= total or end < start:
        return "invalid"
    return (start, min(end, total - 1))


def read_yamir_audio_slice(
    track_id: str,
    *,
    range_header: str = "",
    audio_dir: Path | str | None = None,
) -> tuple[int, str, bytes, dict[str, str]]:
    """Read full track or HTTP byte-range slice for ``YamirHubApp.handle_request``."""
    resolved = resolve_audio_track_file(track_id, audio_dir=audio_dir)
    if resolved is None:
        return (
            404,
            "application/json; charset=utf-8",
            b'{"ok":false,"error":"audio_track_not_found"}',
            {"Cache-Control": "no-store"},
        )
    fpath, mime, total = resolved
    parsed_range = _parse_byte_range(range_header, total)
    if parsed_range == "invalid":
        return (
            416,
            "application/json; charset=utf-8",
            b'{"ok":false,"error":"range_not_satisfiable"}',
            {
                "Cache-Control": "no-store",
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes */{total}",
            },
        )
    if parsed_range is None:
        start, end = 0, total - 1
        status = 200
    else:
        start, end = parsed_range
        status = 206

    length = end - start + 1
    try:
        with fpath.open("rb") as fh:
            fh.seek(start)
            data = fh.read(length)
    except OSError:
        return (
            500,
            "application/json; charset=utf-8",
            b'{"ok":false,"error":"audio_read_failed"}',
            {"Cache-Control": "no-store"},
        )

    headers: dict[str, str] = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=3600",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{start + len(data) - 1}/{total}"
    return (status, mime, data, headers)
