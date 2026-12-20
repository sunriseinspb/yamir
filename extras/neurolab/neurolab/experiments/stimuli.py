"""Guided intervention stimuli protocols (breathing, Alpha/Theta reset, local YAMIR audio tracks, custom N-of-1 media)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..config import get_yamir_audio_dir

_SAFE_TRACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_ALLOWED_AUDIO_EXTS = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
}

STIMULUS_PROTOCOLS: List[Dict[str, Any]] = [
    {
        "id": "cyclic_sigh_5m",
        "title": "Циклический вздох (5 мин)",
        "badge": "C4 · Balban 2023",
        "group": "builtin",
        "duration_sec": 300,
        "audio_kind": "breath_pacer",
        "breath_pattern": {
            "inhale1_sec": 2.5,
            "inhale2_sec": 1.5,
            "exhale_sec": 6.0,
        },
        "description": (
            "Двойной вдох носом и длинный мягкий выдох — быстрое снижение перегрева "
            "(Beta) и возврат Альфы."
        ),
    },
    {
        "id": "alpha_reset_10m",
        "title": "Альфа-перезагрузка (10 мин)",
        "badge": "NSDR / Альфа-Тета",
        "group": "builtin",
        "duration_sec": 600,
        "audio_kind": "pink_ambient",
        "breath_pattern": None,
        "description": (
            "Закрытые глаза под мягкий розовый эмбиент-фон (Web Audio) "
            "для дневного сброса напряжения."
        ),
    },
    {
        "id": "custom_media",
        "title": "Своё аудио / видео-воздействие",
        "badge": "N-of-1 проба",
        "group": "builtin",
        "duration_sec": 600,
        "audio_kind": "custom_external",
        "breath_pattern": None,
        "description": (
            "Запусти любую музыку, ролик или практику — NeuroLab поставит метки "
            "старта/финиша и сравнит состояние до и после."
        ),
    },
]


def _resolve_audio_root(audio_dir: Optional[Path] = None) -> Path:
    return Path(audio_dir) if audio_dir is not None else get_yamir_audio_dir()


def _safe_track_path(root_resolved: Path, filename: str) -> Optional[Tuple[Path, str]]:
    clean_name = str(filename or "").strip()
    if not clean_name or "/" in clean_name or "\\" in clean_name or clean_name in (".", ".."):
        return None
    if Path(clean_name).name != clean_name:
        return None
    ext = Path(clean_name).suffix.lower()
    mime = _ALLOWED_AUDIO_EXTS.get(ext)
    if not mime:
        return None
    candidate = (root_resolved / clean_name).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return candidate, mime


def load_yamir_audio_tracks(audio_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load validated local YAMIR audio tracks from manifest.json (fail-closed)."""
    root = _resolve_audio_root(audio_dir)
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        root_resolved = root.resolve()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw_tracks = data.get("tracks") if isinstance(data, dict) else None
    if not isinstance(raw_tracks, list):
        return []

    out: List[Dict[str, Any]] = []
    seen_ids = set()
    for item in raw_tracks:
        if not isinstance(item, dict):
            continue
        track_id = str(item.get("id") or "").strip().lower()
        if not track_id or track_id in seen_ids or not _SAFE_TRACK_ID_RE.match(track_id):
            continue
        resolved = _safe_track_path(root_resolved, str(item.get("filename") or ""))
        if resolved is None:
            continue
        fpath, mime = resolved
        seen_ids.add(track_id)
        dur = max(10, min(3600, int(item.get("duration_sec") or 300)))
        breath_cycle = item.get("breath_cycle_sec")
        breath_cycle_val = float(breath_cycle) if isinstance(breath_cycle, (int, float)) and breath_cycle >= 4.0 else None
        out.append(
            {
                "id": track_id,
                "filename": fpath.name,
                "mime": mime,
                "bytes": fpath.stat().st_size,
                "title": str(item.get("title") or track_id),
                "title_ru": str(item.get("title_ru") or item.get("title") or track_id),
                "category": str(item.get("category") or "soundscape"),
                "kind": str(item.get("kind") or "instrumental"),
                "badge": str(item.get("badge") or "Локальный трек"),
                "bpm": int(item["bpm"]) if isinstance(item.get("bpm"), (int, float)) else None,
                "duration_sec": dur,
                "breath_cycle_sec": breath_cycle_val,
                "loop": bool(item.get("loop", False)),
                "sensorlab_templates": [
                    str(t) for t in (item.get("sensorlab_templates") or []) if isinstance(t, str)
                ],
                "neurolab_protocol_id": str(item.get("neurolab_protocol_id") or f"suno_{track_id}"),
                "tag_slug": str(item.get("tag_slug") or f"audio_{track_id}"),
                "description_ru": str(item.get("description_ru") or ""),
            }
        )
    return out


def resolve_yamir_audio_file(track_id: str, audio_dir: Optional[Path] = None) -> Optional[Tuple[Path, str]]:
    """Resolve a validated track_id strictly via manifest.json (zero path traversal)."""
    clean_id = str(track_id or "").strip().lower()
    if not clean_id or not _SAFE_TRACK_ID_RE.match(clean_id):
        return None
    root = _resolve_audio_root(audio_dir)
    if not root.is_dir():
        return None
    root_resolved = root.resolve()
    for track in load_yamir_audio_tracks(root):
        if track["id"] == clean_id:
            return _safe_track_path(root_resolved, track["filename"])
    return None


def _track_to_stimulus_protocol(track: Dict[str, Any]) -> Dict[str, Any]:
    breath_pattern = None
    cycle = track.get("breath_cycle_sec")
    if isinstance(cycle, (int, float)) and cycle >= 6.0:
        inhale = round(cycle * 0.4, 2)
        exhale = round(cycle - inhale, 2)
        breath_pattern = {
            "inhale1_sec": inhale,
            "inhale2_sec": 0.0,
            "exhale_sec": exhale,
        }
    return {
        "id": track["neurolab_protocol_id"],
        "title": track["title_ru"], "title_en": track["title"],
        "badge": track["badge"],
        "group": "morning_tuning" if track.get("category") == "morning_tuning" else "soundscape",
        "category": track["category"],
        "kind": track["kind"],
        "bpm": track.get("bpm"),
        "duration_sec": int(track["duration_sec"]),
        "audio_kind": "audio_track",
        "track_id": track["id"],
        "audio_url": f"/api/stimulus-audio/{track['id']}",
        "loop": bool(track.get("loop", False)),
        "breath_pattern": breath_pattern,
        "description": track["description_ru"] or f"Локальный аудио-протокол: {track['title']}.",
    }


def load_stimulus_protocols(audio_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Return built-in stimulus protocols plus validated local YAMIR audio tracks."""
    protocols: List[Dict[str, Any]] = [dict(p) for p in STIMULUS_PROTOCOLS]
    for track in load_yamir_audio_tracks(audio_dir):
        protocols.append(_track_to_stimulus_protocol(track))
    return protocols


def get_stimulus_protocol(protocol_id: str, audio_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Return a copy of the stimulus protocol matching protocol_id, if present."""
    for proto in load_stimulus_protocols(audio_dir):
        if proto["id"] == protocol_id:
            return dict(proto)
    return None
