"""Declarative state-trigger rules engine with dwell, QC gates, and cooldown."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .dsp import DSPFrame


@dataclass
class RuleEvent:
    rule_id: str
    action: str  # play_prompt | fatigue_window | near_miss
    timestamp_utc: str
    reason: str
    metrics: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "action": self.action,
            "timestamp_utc": self.timestamp_utc,
            "reason": self.reason,
            "metrics": self.metrics,
        }


@dataclass
class RuleProgress:
    active_rule: str
    condition_met: bool
    gate_reason: str
    dwell_elapsed_sec: float
    dwell_required_sec: float
    cooldown_remaining_sec: float
    triggers_count: int
    metric_value: float
    threshold: float

    def to_dict(self) -> Dict[str, Any]:
        pct = (
            min(100.0, (self.dwell_elapsed_sec / max(0.1, self.dwell_required_sec)) * 100.0)
            if self.dwell_required_sec > 0
            else 0.0
        )
        return {
            "active_rule": self.active_rule,
            "condition_met": self.condition_met,
            "gate_reason": self.gate_reason,
            "dwell_elapsed_sec": round(self.dwell_elapsed_sec, 1),
            "dwell_required_sec": round(self.dwell_required_sec, 1),
            "progress_pct": round(pct, 1),
            "cooldown_remaining_sec": round(self.cooldown_remaining_sec, 1),
            "triggers_count": self.triggers_count,
            "metric_value": round(self.metric_value, 3),
            "threshold": round(self.threshold, 3),
        }


class RulesEngine:
    """Evaluates real-time DSP frames for DMN incubation triggers or silent fatigue watch."""

    def __init__(
        self,
        *,
        mode: str = "office_focus",
        dmn_threshold: float = 0.8,
        dmn_dwell_sec: float = 20.0,
        dmn_cooldown_sec: float = 180.0,
        fatigue_threshold: float = 1.25,
        fatigue_window_sec: float = 60.0,
        fatigue_cooldown_sec: float = 600.0,
    ) -> None:
        self.mode = mode
        self.dmn_threshold = dmn_threshold
        self.dmn_dwell_sec = dmn_dwell_sec
        self.dmn_cooldown_sec = dmn_cooldown_sec
        self.fatigue_threshold = fatigue_threshold
        self.fatigue_window_sec = fatigue_window_sec
        self.fatigue_cooldown_sec = fatigue_cooldown_sec

        self._last_tick_mono: Optional[float] = None
        self._dwell_start_mono: Optional[float] = None
        self._last_trigger_mono: Optional[float] = None
        self._grace_bad_since_mono: Optional[float] = None
        self._triggers_count = 0

        self._fatigue_samples: List[tuple[float, float]] = []
        self._last_fatigue_mark_mono: Optional[float] = None

    def reset(self, *, mode: Optional[str] = None) -> None:
        if mode is not None:
            self.mode = mode
        self._last_tick_mono = None
        self._dwell_start_mono = None
        self._last_trigger_mono = None
        self._grace_bad_since_mono = None
        self._triggers_count = 0
        self._fatigue_samples = []
        self._last_fatigue_mark_mono = None

    def evaluate(
        self,
        frame: DSPFrame,
        *,
        calibrated: bool,
        calibrating: bool = False,
        now_mono: Optional[float] = None,
    ) -> tuple[RuleProgress, List[RuleEvent]]:
        t = now_mono if now_mono is not None else time.monotonic()
        events: List[RuleEvent] = []

        if calibrating:
            # Never emit fatigue or DMN triggers while eyes_open / eyes_closed calibration runs
            self._dwell_start_mono = None
            self._grace_bad_since_mono = None
            self._fatigue_samples = []
            active_rule = "dmn_incubation" if self.mode == "dmn_incubation" else "office_fatigue_watch"
            threshold = (
                (self.dmn_threshold if calibrated else 1.4)
                if active_rule == "dmn_incubation"
                else (self.fatigue_threshold if calibrated else 1.55)
            )
            metric_val = frame.relax_index if active_rule == "dmn_incubation" else frame.fatigue_index
            return (
                RuleProgress(
                    active_rule=active_rule,
                    condition_met=False,
                    gate_reason="calibrating",
                    dwell_elapsed_sec=0.0,
                    dwell_required_sec=self.dmn_dwell_sec if active_rule == "dmn_incubation" else 0.0,
                    cooldown_remaining_sec=0.0,
                    triggers_count=self._triggers_count,
                    metric_value=metric_val,
                    threshold=threshold,
                ),
                events,
            )

        if self.mode == "dmn_incubation":
            progress, ev = self._eval_dmn(frame, calibrated=calibrated, now_mono=t)
            if ev is not None:
                events.append(ev)
            return progress, events

        # Default silent monitoring for office_focus / ab_intervention
        progress, ev = self._eval_fatigue_watch(frame, calibrated=calibrated, now_mono=t)
        if ev is not None:
            events.append(ev)
        return progress, events

    def _eval_dmn(
        self, frame: DSPFrame, *, calibrated: bool, now_mono: float
    ) -> tuple[RuleProgress, Optional[RuleEvent]]:
        threshold = self.dmn_threshold if calibrated else 1.4
        cooldown_rem = (
            max(0.0, self.dmn_cooldown_sec - (now_mono - self._last_trigger_mono))
            if self._last_trigger_mono is not None
            else 0.0
        )

        # Strict safety gate: movement or jaw EMG resets dwell immediately
        if not frame.ready:
            self._dwell_start_mono = None
            return (
                RuleProgress(
                    active_rule="dmn_incubation",
                    condition_met=False,
                    gate_reason="buffering",
                    dwell_elapsed_sec=0.0,
                    dwell_required_sec=self.dmn_dwell_sec,
                    cooldown_remaining_sec=cooldown_rem,
                    triggers_count=self._triggers_count,
                    metric_value=frame.relax_index,
                    threshold=threshold,
                ),
                None,
            )

        if not frame.contact_ok or not frame.stillness_ok or frame.speech_or_blink_likely:
            reason = (
                "bad_contact"
                if not frame.contact_ok
                else ("speech_or_blink_artifact" if frame.speech_or_blink_likely else "motion_or_jaw_artifact")
            )
            if self._dwell_start_mono is not None:
                held = now_mono - self._dwell_start_mono
                if held >= 5.0:
                    pass  # Could optionally emit near_miss outside hot loop
            self._dwell_start_mono = None
            self._grace_bad_since_mono = None
            return (
                RuleProgress(
                    active_rule="dmn_incubation",
                    condition_met=False,
                    gate_reason=reason,
                    dwell_elapsed_sec=0.0,
                    dwell_required_sec=self.dmn_dwell_sec,
                    cooldown_remaining_sec=cooldown_rem,
                    triggers_count=self._triggers_count,
                    metric_value=frame.relax_index,
                    threshold=threshold,
                ),
                None,
            )

        if cooldown_rem > 0:
            self._dwell_start_mono = None
            return (
                RuleProgress(
                    active_rule="dmn_incubation",
                    condition_met=False,
                    gate_reason="cooldown",
                    dwell_elapsed_sec=0.0,
                    dwell_required_sec=self.dmn_dwell_sec,
                    cooldown_remaining_sec=cooldown_rem,
                    triggers_count=self._triggers_count,
                    metric_value=frame.relax_index,
                    threshold=threshold,
                ),
                None,
            )

        condition_met = frame.relax_index >= threshold
        if condition_met:
            self._grace_bad_since_mono = None
            if self._dwell_start_mono is None:
                self._dwell_start_mono = now_mono
            held = now_mono - self._dwell_start_mono
            if held >= self.dmn_dwell_sec:
                self._last_trigger_mono = now_mono
                self._dwell_start_mono = None
                self._triggers_count += 1
                ev = RuleEvent(
                    rule_id="dmn_incubation",
                    action="play_prompt",
                    timestamp_utc=frame.timestamp_utc,
                    reason="sustained_alpha_theta_relaxation",
                    metrics={
                        "relax_index": round(frame.relax_index, 3),
                        "threshold": threshold,
                        "dwell_sec": round(held, 1),
                        "alpha": round(frame.bands["alpha"], 4),
                        "theta": round(frame.bands["theta"], 4),
                        "fnirs_load": (
                            round(frame.fnirs_load, 4)
                            if frame.fnirs_load is not None
                            else None
                        ),
                    },
                )
                return (
                    RuleProgress(
                        active_rule="dmn_incubation",
                        condition_met=True,
                        gate_reason="triggered",
                        dwell_elapsed_sec=self.dmn_dwell_sec,
                        dwell_required_sec=self.dmn_dwell_sec,
                        cooldown_remaining_sec=self.dmn_cooldown_sec,
                        triggers_count=self._triggers_count,
                        metric_value=frame.relax_index,
                        threshold=threshold,
                    ),
                    ev,
                )
            return (
                RuleProgress(
                    active_rule="dmn_incubation",
                    condition_met=True,
                    gate_reason="holding",
                    dwell_elapsed_sec=held,
                    dwell_required_sec=self.dmn_dwell_sec,
                    cooldown_remaining_sec=0.0,
                    triggers_count=self._triggers_count,
                    metric_value=frame.relax_index,
                    threshold=threshold,
                ),
                None,
            )

        # Allow brief 1.0s dip without immediately dropping accumulated relaxation dwell
        if self._dwell_start_mono is not None:
            if self._grace_bad_since_mono is None:
                self._grace_bad_since_mono = now_mono
            if (now_mono - self._grace_bad_since_mono) > 1.0:
                self._dwell_start_mono = None
                self._grace_bad_since_mono = None

        held = (
            max(0.0, now_mono - self._dwell_start_mono)
            if self._dwell_start_mono is not None
            else 0.0
        )
        return (
            RuleProgress(
                active_rule="dmn_incubation",
                condition_met=False,
                gate_reason="waiting_for_relax_state",
                dwell_elapsed_sec=held,
                dwell_required_sec=self.dmn_dwell_sec,
                cooldown_remaining_sec=0.0,
                triggers_count=self._triggers_count,
                metric_value=frame.relax_index,
                threshold=threshold,
            ),
            None,
        )

    def _eval_fatigue_watch(
        self, frame: DSPFrame, *, calibrated: bool = False, now_mono: float
    ) -> tuple[RuleProgress, Optional[RuleEvent]]:
        threshold = self.fatigue_threshold if calibrated else 1.55
        # Silent monitoring: record clean fatigue windows without interrupting work
        self._fatigue_samples = [
            (ts, val)
            for ts, val in self._fatigue_samples
            if (now_mono - ts) <= self.fatigue_window_sec
        ]

        if frame.ready and frame.contact_ok and frame.stillness_ok and not frame.speech_or_blink_likely:
            self._fatigue_samples.append((now_mono, frame.fatigue_index))

        avg_fatigue = (
            sum(v for _, v in self._fatigue_samples) / len(self._fatigue_samples)
            if self._fatigue_samples
            else 0.0
        )
        cooldown_rem = (
            max(0.0, self.fatigue_cooldown_sec - (now_mono - self._last_fatigue_mark_mono))
            if self._last_fatigue_mark_mono is not None
            else 0.0
        )

        event: Optional[RuleEvent] = None
        low_engagement_ok = (not calibrated) or (frame.engagement_index < 0.90)
        if (
            len(self._fatigue_samples) >= 20
            and (self._fatigue_samples[-1][0] - self._fatigue_samples[0][0])
            >= (self.fatigue_window_sec * 0.7)
            and avg_fatigue >= threshold
            and low_engagement_ok
            and cooldown_rem == 0.0
        ):
            self._last_fatigue_mark_mono = now_mono
            self._triggers_count += 1
            event = RuleEvent(
                rule_id="office_fatigue_watch",
                action="fatigue_window",
                timestamp_utc=frame.timestamp_utc,
                reason="silent_fatigue_marker",
                metrics={
                    "avg_fatigue_index": round(avg_fatigue, 3),
                    "threshold": threshold,
                    "calibrated": calibrated,
                    "theta": round(frame.bands["theta"], 4),
                    "beta": round(frame.bands["beta"], 4),
                },
            )

        return (
            RuleProgress(
                active_rule="office_fatigue_watch",
                condition_met=avg_fatigue >= threshold,
                gate_reason="silent_recording",
                dwell_elapsed_sec=0.0,
                dwell_required_sec=0.0,
                cooldown_remaining_sec=cooldown_rem,
                triggers_count=self._triggers_count,
                metric_value=avg_fatigue,
                threshold=threshold,
            ),
            event,
        )
