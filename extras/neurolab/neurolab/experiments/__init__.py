"""Experiment templates, Science Radar hypotheses, guided stimuli, and reporting."""

from .report import (
    build_personal_insights,
    compute_engine_limits,
    generate_session_report,
    load_hypotheses,
    load_radar_digest,
    load_templates,
)
from .stimuli import (
    STIMULUS_PROTOCOLS,
    get_stimulus_protocol,
    load_stimulus_protocols,
    load_yamir_audio_tracks,
    resolve_yamir_audio_file,
)

__all__ = [
    "STIMULUS_PROTOCOLS",
    "build_personal_insights",
    "compute_engine_limits",
    "generate_session_report",
    "get_stimulus_protocol",
    "load_hypotheses",
    "load_radar_digest",
    "load_stimulus_protocols",
    "load_templates",
    "load_yamir_audio_tracks",
    "resolve_yamir_audio_file",
]
