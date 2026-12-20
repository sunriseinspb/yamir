"""Real-time DSP, electrode quality gate, stillness gate, and fNIRS summary."""

from .alerts import SystemNotifier
from .calibration import CalibrationBaseline, CalibrationManager
from .dsp import DSPFrame, RealtimeDSP
from .prompts import PromptLibrary
from .rules import RuleEvent, RuleProgress, RulesEngine
from .storage import SessionRecorder
from .tts import VoiceSynthesizer

__all__ = [
    "CalibrationBaseline",
    "CalibrationManager",
    "DSPFrame",
    "PromptLibrary",
    "RealtimeDSP",
    "RuleEvent",
    "RuleProgress",
    "RulesEngine",
    "SessionRecorder",
    "SystemNotifier",
    "VoiceSynthesizer",
]
