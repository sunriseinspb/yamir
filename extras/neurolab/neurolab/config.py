"""Configuration and filesystem paths for NeuroLab Studio."""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent

SESSIONS_DIR = ROOT_DIR / "sessions"
CACHE_DIR = ROOT_DIR / "cache" / "prompts"
EXPERIMENTS_DIR = PACKAGE_DIR / "experiments"
WEB_DIR = PACKAGE_DIR / "web"
DEFAULT_YAMIR_AUDIO_DIR = ROOT_DIR / "media" / "audio"


def get_yamir_audio_dir() -> Path:
    """Resolve local YAMIR audio protocol library directory (env-overridable)."""
    override = os.environ.get("YAMIR_AUDIO_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return DEFAULT_YAMIR_AUDIO_DIR

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8797

# Streaming, buffering, and watchdog thresholds
POLL_INTERVAL_SEC = 0.25
METRICS_INTERVAL_SEC = 0.25
SSE_PUSH_INTERVAL_SEC = 0.10
CHUNK_FLUSH_SEC = 15.0
SEGMENT_ROLL_SEC = 3600.0
BLE_STALL_TIMEOUT_SEC = 5.0
CONTACT_LOSS_ALERT_SEC = 45.0
RECONNECT_BACKOFF_SEC = (2.0, 5.0, 10.0)
MAX_RECONNECT_ATTEMPTS = 3

# Default signal sampling rates (Muse S Athena preset p1041)
EEG_SAMPLE_RATE = 256
OPTICS_SAMPLE_RATE = 64
MOTION_SAMPLE_RATE = 52
EEG_CHANNEL_NAMES = ("TP9", "AF7", "AF8", "TP10")

_QWEN_DIR = ROOT_DIR / "models" / "qwen-tts"
LOCAL_QWEN_PYTHON = Path(os.environ.get("NEUROLAB_QWEN_PYTHON") or (_QWEN_DIR / "venv" / "bin" / "python")).expanduser()
LOCAL_QWEN_WORKER = Path(os.environ.get("NEUROLAB_QWEN_WORKER") or (_QWEN_DIR / "worker.py")).expanduser()
LOCAL_QWEN_MODEL = Path(os.environ.get("NEUROLAB_QWEN_MODEL") or (_QWEN_DIR / "model-0.6b-8bit")).expanduser()
LOCAL_QWEN_REF = Path(os.environ.get("NEUROLAB_QWEN_REF") or (_QWEN_DIR / "reference.wav")).expanduser()
SAFE_NOTES_ROOTS = tuple(Path(p).expanduser() for p in os.environ.get("NEUROLAB_NOTES_DIR", "").split(os.pathsep) if p.strip())


def ensure_directories() -> None:
    """Create local runtime directories inside ROOT_DIR."""
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
