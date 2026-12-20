"""Runtime coordinator gluing device connectors, DSP, calibration, rules, TTS, and storage."""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import (
    CONTACT_LOSS_ALERT_SEC,
    POLL_INTERVAL_SEC,
    SESSIONS_DIR,
    ensure_directories,
)
from .connectors import MuseAthenaConnector, SyntheticConnector
from .connectors.base import DeviceConnector, StreamBatch, utc_now_iso
from .engine import (
    CalibrationManager,
    PromptLibrary,
    RealtimeDSP,
    RulesEngine,
    SessionRecorder,
    SystemNotifier,
    VoiceSynthesizer,
)
from .engine.tts import RenderResult, available_providers
from .experiments import (
    STIMULUS_PROTOCOLS,
    build_personal_insights,
    generate_session_report,
    get_stimulus_protocol,
    load_hypotheses,
    load_radar_digest,
    load_stimulus_protocols,
    load_templates,
)

log = logging.getLogger(__name__)


class NeuroLabRuntime:
    """Thread-safe coordinator owning one active connector, pipeline, and SSE subscribers."""

    def __init__(
        self,
        *,
        sessions_root: Path = SESSIONS_DIR,
        notifier: Optional[SystemNotifier] = None,
        synthesizer: Optional[VoiceSynthesizer] = None,
        chunk_flush_sec: Optional[float] = None,
        segment_roll_sec: Optional[float] = None,
        audio_dir: Optional[Path] = None,
    ) -> None:
        ensure_directories()
        self.sessions_root = Path(sessions_root)
        self.sessions_root.mkdir(parents=True, exist_ok=True)
        self.audio_dir: Optional[Path] = Path(audio_dir) if audio_dir is not None else None

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

        self.dsp = RealtimeDSP()
        self.calibration = CalibrationManager()
        self.rules = RulesEngine()
        self.prompts = PromptLibrary()
        self.tts = synthesizer or VoiceSynthesizer()
        self.notifier = notifier or SystemNotifier()

        self._chunk_flush_sec = chunk_flush_sec
        self._segment_roll_sec = segment_roll_sec

        self._connector: Optional[DeviceConnector] = None
        self._recorder: Optional[SessionRecorder] = None
        self._running = False

        self._subscribers: List[queue.Queue[Dict[str, Any]]] = []
        self._sub_lock = threading.Lock()

        self._events_feed: List[Dict[str, Any]] = []
        self._alerts_feed: List[Dict[str, Any]] = []
        self._last_report_path: Optional[Path] = None
        self._last_report_summary: Optional[str] = None

        # Pre-rendered DMN prompt state
        self._tts_state: Dict[str, Any] = {
            "status": "idle",  # idle | rendering | ready | error
            "text": "",
            "provider": "local_qwen_soft",
            "provider_used": None,
            "wav_path": None,
            "volume": 0.55,
            "speed": 0.92,
            "chime_enabled": True,
            "duration_sec": 0.0,
            "error": None,
        }

        self._contact_bad_since_mono: Optional[float] = None
        self._prev_reconnect_count = 0
        self._last_payload: Optional[Dict[str, Any]] = None
        self._connecting: bool = False

        # Blindfolded calibration/stimulus audio guide & guided stimulus state
        self._guide_mode: str = "yamir_voice"  # yamir_voice | chimes_only | local_qwen_soft | off
        self._guide_volume: float = 0.55
        self._last_cue: Optional[Dict[str, Any]] = None
        self._active_stimulus: Optional[Dict[str, Any]] = None
        self._last_bridge_result: Optional[Dict[str, Any]] = None
        self._bridge_status_cache: Optional[Dict[str, Any]] = None
        self._catalog_lock = threading.Lock()
        self._catalog_heavy_cache: Optional[Dict[str, Any]] = None
        self._catalog_heavy_ts: float = 0.0
        self._catalog_warming: bool = False
        self._warm_catalog_cache_async()

    def _compute_catalog_heavy(self) -> Dict[str, Any]:
        return {
            "templates": load_templates(),
            "hypotheses": load_hypotheses(),
            "radar_digest": load_radar_digest(),
            "voice_providers": available_providers(),
            "suggested_prompts": self.prompts.suggest_three(),
            "recent_sessions": self.list_recent_sessions(),
            "personal_insights": build_personal_insights(self.sessions_root),
        }

    def _warm_catalog_cache_async(self) -> None:
        with self._catalog_lock:
            if self._catalog_warming:
                return
            self._catalog_warming = True

        def _worker() -> None:
            try:
                data = self._compute_catalog_heavy()
                with self._catalog_lock:
                    self._catalog_heavy_cache = data
                    self._catalog_heavy_ts = time.monotonic()
            except Exception as exc:
                log.warning("Catalog cache warm failed: %s", exc)
            finally:
                with self._catalog_lock:
                    self._catalog_warming = False

        threading.Thread(target=_worker, name="neurolab-catalog-warm", daemon=True).start()

    def _refresh_bridge_status(self) -> Dict[str, Any]:
        from .hub_bridge import get_bridge_status

        st = get_bridge_status(self.sessions_root)
        with self._lock:
            st["last_result"] = dict(self._last_bridge_result) if self._last_bridge_result else None
            self._bridge_status_cache = dict(st)
        return st

    def _record_bridge_result(self, res: Dict[str, Any]) -> None:
        with self._lock:
            self._last_bridge_result = {
                "ok": bool(res.get("ok")),
                "status": str(res.get("status") or ""),
                "sent": int(res.get("sent") or 0),
                "queued": int(res.get("queued") or 0),
                "last_error": res.get("last_error"),
                "ts": utc_now_iso(),
            }
        self._refresh_bridge_status()
        payload = self.build_snapshot()
        self._broadcast(payload)

    def hub_bridge_status(self, *, refresh: bool = True) -> Dict[str, Any]:
        if not refresh:
            with self._lock:
                if self._bridge_status_cache is not None:
                    return dict(self._bridge_status_cache)
        return self._refresh_bridge_status()

    def flush_hub_bridge(self) -> Dict[str, Any]:
        from .hub_bridge import flush_hub_queue

        res = flush_hub_queue(self.sessions_root)
        self._record_bridge_result(res)
        st = self.hub_bridge_status(refresh=False)
        st["flush_result"] = res
        st["ok"] = bool(res.get("ok", True))
        return st

    def _fire_guide_cue_async(self, cue_id: str) -> None:
        with self._lock:
            mode = self._guide_mode
            volume = self._guide_volume
        if mode == "off":
            return

        def _worker() -> None:
            try:
                res = self.tts.play_guide_cue(
                    cue_id, mode=mode, volume=volume, play_on_mac=True
                )
                res["ts"] = utc_now_iso()
                with self._lock:
                    self._last_cue = res
            except Exception as exc:
                log.warning("Guide cue %s failed: %s", cue_id, exc)

        threading.Thread(target=_worker, name=f"neurolab-cue-{cue_id}", daemon=True).start()

    def set_guide_settings(
        self, *, mode: Optional[str] = None, volume: Optional[float] = None
    ) -> Dict[str, Any]:
        valid_modes = {"yamir_voice", "chimes_only", "local_qwen_soft", "off"}
        with self._lock:
            if mode is not None:
                if mode not in valid_modes:
                    raise ValueError(f"Неизвестный режим гида: {mode}")
                self._guide_mode = mode
            if volume is not None:
                self._guide_volume = max(0.1, min(1.0, float(volume)))
            return {
                "ok": True,
                "mode": self._guide_mode,
                "volume": round(self._guide_volume, 2),
                "last_cue": self._last_cue,
            }

    def start_stimulus(
        self,
        protocol_id: str,
        *,
        duration_sec: Optional[float] = None,
        label: Optional[str] = None,
        media_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        proto = get_stimulus_protocol(protocol_id, audio_dir=self.audio_dir)
        if proto is None:
            raise ValueError(f"Неизвестный протокол пробы: {protocol_id}")
        dur = float(duration_sec) if duration_sec is not None else float(proto["duration_sec"])
        dur = max(10.0, min(3600.0, dur))
        clean_label = (label or "").strip() or proto["title"]
        clean_url = (media_url or "").strip() or proto.get("audio_url") or None
        now_mono = time.monotonic()
        now_utc = utc_now_iso()

        with self._lock:
            stim = {
                "active": True,
                "protocol_id": proto["id"],
                "title": clean_label,
                "audio_kind": proto["audio_kind"],
                "breath_pattern": proto.get("breath_pattern"),
                "media_url": clean_url,
                "audio_url": proto.get("audio_url"),
                "track_id": proto.get("track_id"),
                "loop": bool(proto.get("loop", False)),
                "bpm": proto.get("bpm"),
                "category": proto.get("category"),
                "duration_sec": round(dur, 1),
                "elapsed_sec": 0.0,
                "remaining_sec": round(dur, 1),
                "started_at_utc": now_utc,
                "_started_mono": now_mono,
            }
            self._active_stimulus = stim
            note_text = clean_label + (f" | {clean_url}" if clean_url else "")
            if self._recorder is not None:
                self._recorder.log_note(tag="stimulus_start", note=note_text)
            self._events_feed.append(
                {
                    "kind": "stimulus_start",
                    "ts": now_utc,
                    "reason": f"Старт пробы: {clean_label} ({int(round(dur / 60))} мин)",
                }
            )
            self._events_feed = self._events_feed[-30:]
            return self._stimulus_public_dict()

    def stop_stimulus(self, reason: str = "manual") -> Dict[str, Any]:
        with self._lock:
            stim = self._active_stimulus
            if stim is None:
                return {"active": False, "stopped": False}
            title = str(stim.get("title") or stim.get("protocol_id") or "stimulus")
            elapsed = round(max(0.0, time.monotonic() - float(stim["_started_mono"])), 1)
            self._active_stimulus = None
            now_utc = utc_now_iso()
            if self._recorder is not None:
                self._recorder.log_note(
                    tag="stimulus_end", note=f"{title} ({reason}, {elapsed:.0f} с)"
                )
            self._events_feed.append(
                {
                    "kind": "stimulus_end",
                    "ts": now_utc,
                    "reason": f"Финиш пробы: {title} ({elapsed:.0f} с)",
                }
            )
            self._events_feed = self._events_feed[-30:]

        if reason == "completed":
            self._fire_guide_cue_async("stimulus_done")
        return {"active": False, "stopped": True, "title": title, "elapsed_sec": elapsed, "reason": reason}

    def _stimulus_public_dict(self) -> Optional[Dict[str, Any]]:
        stim = self._active_stimulus
        if stim is None:
            return None
        elapsed = max(0.0, time.monotonic() - float(stim["_started_mono"]))
        dur = float(stim["duration_sec"])
        rem = max(0.0, dur - elapsed)
        return {
            "active": True,
            "protocol_id": stim["protocol_id"],
            "title": stim["title"],
            "audio_kind": stim["audio_kind"],
            "breath_pattern": stim.get("breath_pattern"),
            "media_url": stim.get("media_url"),
            "audio_url": stim.get("audio_url"),
            "track_id": stim.get("track_id"),
            "loop": bool(stim.get("loop", False)),
            "bpm": stim.get("bpm"),
            "category": stim.get("category"),
            "duration_sec": dur,
            "elapsed_sec": round(elapsed, 1),
            "remaining_sec": round(rem, 1),
            "started_at_utc": stim["started_at_utc"],
        }

    def subscribe(self) -> queue.Queue[Dict[str, Any]]:
        q: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=32)
        with self._sub_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[Dict[str, Any]]) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, payload: Dict[str, Any]) -> None:
        with self._sub_lock:
            dead: List[queue.Queue[Dict[str, Any]]] = []
            for q in self._subscribers:
                try:
                    if q.full():
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            pass
                    q.put_nowait(payload)
                except Exception:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

    def _push_alert(self, level: str, title: str, message: str, key: str) -> None:
        sent = self.notifier.notify_once(key, title, message)
        if not sent:
            return
        alert = {
            "level": level,
            "title": title,
            "message": message,
            "notified_os": sent,
        }
        with self._lock:
            self._alerts_feed.append(alert)
            self._alerts_feed = self._alerts_feed[-10:]
            if self._recorder is not None:
                self._recorder.log_event({"kind": "alert", **alert})

    def _start_tts_prerender_async(self) -> None:
        with self._lock:
            text = str(self._tts_state.get("text") or "").strip()
            if not text:
                self._tts_state.update({"status": "idle", "wav_path": None, "error": None})
                return
            provider = str(self._tts_state.get("provider") or "local_qwen_soft")
            chime = bool(self._tts_state.get("chime_enabled", True))
            speed = float(self._tts_state.get("speed", 0.92))
            self._tts_state.update({"status": "rendering", "error": None})

        def _worker():
            try:
                res: RenderResult = self.tts.render(
                    text, provider=provider, chime_enabled=chime, speed=speed
                )
                with self._lock:
                    # Ensure prompt didn't change mid-render
                    if str(self._tts_state.get("text") or "").strip() == text:
                        self._tts_state.update(
                            {
                                "status": "ready",
                                "provider_used": res.provider_used,
                                "wav_path": str(res.wav_path),
                                "duration_sec": res.duration_sec,
                                "error": res.fallback_reason,
                            }
                        )
            except Exception as exc:
                with self._lock:
                    self._tts_state.update({"status": "error", "error": str(exc)})

        threading.Thread(target=_worker, name="neurolab-tts-prerender", daemon=True).start()

    def preview_tts(
        self,
        *,
        text: str,
        provider: str = "local_qwen_soft",
        volume: float = 0.55,
        speed: float = 0.92,
        chime_enabled: bool = True,
        play_on_mac: bool = True,
    ) -> Dict[str, Any]:
        clean = text.strip()
        if not clean:
            raise ValueError("Введите текст вопроса перед озвучкой")
        with self._lock:
            self._tts_state.update(
                {
                    "text": clean,
                    "provider": provider,
                    "volume": float(volume),
                    "speed": float(speed),
                    "chime_enabled": bool(chime_enabled),
                    "status": "rendering",
                    "error": None,
                }
            )
        res = self.tts.render(clean, provider=provider, chime_enabled=chime_enabled, speed=speed)
        with self._lock:
            self._tts_state.update(
                {
                    "status": "ready",
                    "provider_used": res.provider_used,
                    "wav_path": str(res.wav_path),
                    "duration_sec": res.duration_sec,
                    "error": res.fallback_reason,
                }
            )
        if play_on_mac:
            self.tts.play_wav(res.wav_path, volume=volume, speed=1.0)
        return {
            "status": "ready",
            "provider_used": res.provider_used,
            "cached": res.cached,
            "duration_sec": res.duration_sec,
            "audio_url": f"/api/audio/{res.wav_path.name}",
            "fallback_reason": res.fallback_reason,
        }

    def start_session(self, params: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            if self._connecting:
                raise RuntimeError("Подключение к Muse уже выполняется — подождите 5–15 секунд")
            if self._running:
                self.stop_session()

            connector_id = params.get("connector_id", "synthetic")
            template_id = params.get("template_id", "office_focus")
            hypothesis_id = params.get("hypothesis_id")
            subjective_before = params.get("subjective_before")
            if subjective_before is not None:
                subjective_before = int(subjective_before)

            prompt_text = (params.get("prompt_text") or "").strip() or None
            voice_provider = params.get("voice_provider", "local_qwen_soft")
            voice_volume = float(params.get("voice_volume", 0.55))
            voice_speed = float(params.get("voice_speed", 0.92))
            chime_enabled = bool(params.get("chime_enabled", True))
            dmn_dwell_sec = float(params.get("rule_dwell_sec", 20.0))
            dmn_threshold = float(params.get("rule_threshold", 0.8))

            self.dsp.reset()
            self.calibration = CalibrationManager(
                open_duration_sec=float(params.get("cal_open_sec", 60.0)),
                closed_duration_sec=float(params.get("cal_closed_sec", 60.0)),
            )

            mode = "dmn_incubation" if template_id == "dmn_incubation" else "office_focus"
            self.rules = RulesEngine(
                mode=mode,
                dmn_threshold=dmn_threshold,
                dmn_dwell_sec=dmn_dwell_sec,
            )

            if connector_id in ("muse_athena", "ble"):
                connector_id = "muse_athena"
                connector: DeviceConnector = MuseAthenaConnector(
                    mac_address=params.get("mac_address") or None,
                )
            else:
                connector = SyntheticConnector(
                    initial_mode=params.get("synthetic_mode", "normal")
                )

            self._connector = connector
            self._last_payload = None
            self._connecting = True

        # Connect OUTSIDE self._lock so GET /api/state stays instant (<5ms) during 5-15s BLE scan!
        try:
            connector.connect()
        except Exception:
            with self._lock:
                self._connecting = False
                if self._connector is connector:
                    self._connector = None
            raise

        with self._lock:
            self._connecting = False
            rec_kwargs: Dict[str, Any] = {
                "sessions_root": self.sessions_root,
                "template_id": template_id,
                "hypothesis_id": hypothesis_id,
                "connector_id": connector_id,
                "subjective_before": subjective_before,
                "prompt_text": prompt_text,
            }
            if self._chunk_flush_sec is not None:
                rec_kwargs["chunk_flush_sec"] = self._chunk_flush_sec
            if self._segment_roll_sec is not None:
                rec_kwargs["segment_roll_sec"] = self._segment_roll_sec
            self._recorder = SessionRecorder(**rec_kwargs)

            self._events_feed = []
            self._alerts_feed = []
            self._contact_bad_since_mono = None
            self._prev_reconnect_count = 0
            self._last_report_path = None
            self._last_report_summary = None
            self._last_payload = None

            self._tts_state.update(
                {
                    "text": prompt_text or "",
                    "provider": voice_provider,
                    "volume": voice_volume,
                    "speed": voice_speed,
                    "chime_enabled": chime_enabled,
                    "status": "idle",
                    "wav_path": None,
                    "error": None,
                }
            )
            if prompt_text:
                self._start_tts_prerender_async()

            if bool(params.get("auto_calibrate", False)):
                self.calibration.start()
                self.calibration.pop_transition()
                self._fire_guide_cue_async("cal_start")

            self._active_stimulus = None
            self._stop_event.clear()
            self._running = True
            initial_snapshot = self.build_snapshot()
            self._last_payload = initial_snapshot
            self._worker_thread = threading.Thread(
                target=self._run_loop, name="neurolab-poll-loop", daemon=True
            )
            self._worker_thread.start()

            return {
                "ok": True,
                "session": self._recorder.info_dict(),
                "connector": self._connector.status().to_dict(),
                "snapshot": initial_snapshot,
            }

    def stop_session(
        self,
        *,
        subjective_after: Optional[int] = None,
        reflection_note: Optional[str] = None,
    ) -> Dict[str, Any]:
        thread_to_join: Optional[threading.Thread] = None
        with self._lock:
            if not self._running and self._recorder is None:
                return {"ok": True, "message": "Нет активной сессии"}
            self._running = False
            self._stop_event.set()
            thread_to_join = self._worker_thread
            self._worker_thread = None

        if thread_to_join is not None and thread_to_join.is_alive():
            thread_to_join.join(timeout=3.0)

        with self._lock:
            self.tts.stop_playback()
            if self._active_stimulus is not None:
                self.stop_stimulus(reason="session_stopped")
            if self._connector is not None:
                try:
                    self._connector.disconnect()
                except Exception:
                    pass
                self._connector = None

            report_path: Optional[Path] = None
            report_text = ""
            session_dir_str = ""
            if self._recorder is not None:
                if self.calibration.baseline is not None:
                    self.calibration.save(self._recorder.session_dir / "baseline.json")
                session_dir = self._recorder.stop(
                    subjective_after=subjective_after,
                    reflection_note=reflection_note,
                )
                session_dir_str = str(session_dir)
                report_path = generate_session_report(session_dir)
                report_text = report_path.read_text(encoding="utf-8")
                self._last_report_path = report_path
                self._last_report_summary = report_text
                self._recorder = None
                try:
                    from .hub_bridge import enqueue_and_flush_async

                    if self.hub_bridge_status(refresh=True).get("token_configured"):
                        enqueue_and_flush_async(session_dir, on_complete=self._record_bridge_result)
                except Exception as exc:
                    log.warning("YAMIR Hub bridge dispatch skipped: %s", type(exc).__name__)

            self._last_payload = None
            with self._catalog_lock:
                self._catalog_heavy_cache = None; self._catalog_heavy_ts = 0.0
            self._warm_catalog_cache_async()
            payload = self.build_snapshot()
            self._broadcast(payload)
            return {
                "ok": True,
                "session_dir": session_dir_str,
                "report_path": str(report_path) if report_path else None,
                "report_markdown": report_text,
            }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                self._step_once()
            except Exception as exc:
                log.exception("Error in NeuroLab polling loop: %s", exc)
            elapsed = time.monotonic() - started
            wait = max(0.02, POLL_INTERVAL_SEC - elapsed)
            self._stop_event.wait(wait)

    def _step_once(self) -> None:
        with self._lock:
            if not self._running or self._connector is None:
                return
            connector = self._connector
            recorder = self._recorder

        batch: StreamBatch = connector.poll()
        status = connector.status()

        with self._lock:
            if not self._running:
                return
            self.dsp.push(batch)
            baseline_bands = (
                (self.calibration.baseline.bands_no_delta or self.calibration.baseline.bands)
                if self.calibration.baseline
                else None
            )
            frame = self.dsp.compute_frame(baseline=baseline_bands)

            done_baseline = self.calibration.update(frame)
            cal_transition = self.calibration.pop_transition()
            if cal_transition == "switch_to_closed":
                self._fire_guide_cue_async("cal_eyes_closed")
                self._events_feed.append(
                    {
                        "kind": "calibration_phase",
                        "reason": "Первая минута прошла · закрой глаза на 1 минуту",
                    }
                )
            elif cal_transition == "completed" or done_baseline is not None:
                self._fire_guide_cue_async("cal_done")

            if done_baseline is not None:
                if done_baseline.fnirs_baseline_mean is not None:
                    self.dsp.set_optics_baseline(done_baseline.fnirs_baseline_mean)
                if recorder is not None:
                    self.calibration.save(recorder.session_dir / "baseline.json")
                    recorder.log_event(
                        {
                            "kind": "calibration_done",
                            "berger_effect_detected": done_baseline.berger_effect_detected,
                            "alpha_open": round(done_baseline.alpha_open_mean, 4),
                            "alpha_closed": round(done_baseline.alpha_closed_mean, 4),
                            "fnirs_baseline_mean": (
                                round(done_baseline.fnirs_baseline_mean, 2)
                                if done_baseline.fnirs_baseline_mean is not None
                                else None
                            ),
                        }
                    )
                    self._events_feed.append(
                        {
                            "kind": "calibration_done",
                            "reason": (
                                "Эффект Бергера подтверждён"
                                if done_baseline.berger_effect_detected
                                else "Калибровка сохранена"
                            ),
                        }
                    )

            if self._active_stimulus is not None:
                elapsed_stim = time.monotonic() - float(self._active_stimulus["_started_mono"])
                if elapsed_stim >= float(self._active_stimulus["duration_sec"]):
                    self.stop_stimulus(reason="completed")

            rule_progress, rule_events = self.rules.evaluate(
                frame,
                calibrated=(self.calibration.baseline is not None),
                calibrating=(self.calibration.phase in ("eyes_open", "eyes_closed")),
            )
            for ev in rule_events:
                ev_dict = ev.to_dict()
                self._events_feed.append(ev_dict)
                self._events_feed = self._events_feed[-30:]
                if recorder is not None:
                    recorder.log_event(ev_dict)
                if ev.action == "play_prompt":
                    self._fire_prompt_playback()

            # Watchdog alerts for silent office mode
            now_mono = time.monotonic()
            if status.reconnect_attempts > self._prev_reconnect_count and recorder is not None:
                self._prev_reconnect_count = status.reconnect_attempts
                recorder.record_reconnect()

            if status.state == "disconnected":
                self._push_alert(
                    "error",
                    "NeuroLab · Связь с Muse потеряна",
                    status.error or "Проверь Bluetooth / питание ободка",
                    key="ble_disconnected",
                )
            elif status.connected:
                self.notifier.reset_key("ble_disconnected")

            if frame.ready and not frame.contact_ok and status.connected:
                if self._contact_bad_since_mono is None:
                    self._contact_bad_since_mono = now_mono
                elif (now_mono - self._contact_bad_since_mono) >= CONTACT_LOSS_ALERT_SEC:
                    self._push_alert(
                        "warn",
                        "NeuroLab · Потерян контакт электродов",
                        "Поправь ободок на лбу / за ушами (более 45 с без чистого сигнала)",
                        key="contact_loss",
                    )
            elif frame.contact_ok:
                self._contact_bad_since_mono = None
                self.notifier.reset_key("contact_loss")

            if recorder is not None:
                recorder.append_batch(batch, frame)

            snapshot = self.build_snapshot(frame=frame, rule_progress=rule_progress.to_dict())
            self._last_payload = snapshot

        self._broadcast(snapshot)

    def _fire_prompt_playback(self) -> None:
        wav_str = self._tts_state.get("wav_path")
        vol = float(self._tts_state.get("volume", 0.55))
        text = str(self._tts_state.get("text") or "").strip()
        if wav_str and Path(wav_str).is_file():
            try:
                self.tts.play_wav(Path(wav_str), volume=vol, speed=1.0)
                return
            except Exception as exc:
                log.warning("afplay failed: %s", exc)
        if text:
            # Emergency synchronous Milena fallback if cache missed
            try:
                res = self.tts.render(
                    text,
                    provider="macos_milena",
                    chime_enabled=bool(self._tts_state.get("chime_enabled", True)),
                    speed=float(self._tts_state.get("speed", 0.92)),
                )
                self._tts_state["wav_path"] = str(res.wav_path)
                self.tts.play_wav(res.wav_path, volume=vol, speed=1.0)
            except Exception as exc:
                log.error("Emergency TTS playback failed: %s", exc)

    def add_tag(self, tag: str, note: str = "") -> Dict[str, Any]:
        with self._lock:
            if self._recorder is None:
                raise RuntimeError("Сначала запусти сессию записи")
            entry = self._recorder.log_note(tag=tag, note=note)
            self._events_feed.append(
                {
                    "kind": "tag",
                    "ts": entry["ts"],
                    "reason": f"#{tag}" + (f": {note}" if note else ""),
                }
            )
            self._events_feed = self._events_feed[-30:]
            return entry

    def start_calibration(
        self, open_sec: Optional[float] = None, closed_sec: Optional[float] = None
    ) -> Dict[str, Any]:
        with self._lock:
            self.calibration.start(open_duration_sec=open_sec, closed_duration_sec=closed_sec)
            self.calibration.pop_transition()
            self._fire_guide_cue_async("cal_start")
            return self.calibration.status_dict()

    def skip_calibration(self) -> Dict[str, Any]:
        with self._lock:
            self.calibration.skip()
            return self.calibration.status_dict()

    def find_latest_today_baseline(self) -> Optional[Dict[str, Any]]:
        if not self.sessions_root.is_dir():
            return None
        today_utc = datetime.now(timezone.utc).strftime("%Y%m%d_")
        today_local = datetime.now().strftime("%Y%m%d_")
        dirs = sorted(
            (
                d
                for d in self.sessions_root.iterdir()
                if d.is_dir() and (d.name.startswith(today_utc) or d.name.startswith(today_local))
            ),
            key=lambda p: p.name,
            reverse=True,
        )
        for d in dirs:
            bpath = d / "baseline.json"
            if bpath.is_file():
                try:
                    data = json.loads(bpath.read_text(encoding="utf-8"))
                    if data.get("bands"):
                        return {"session_id": d.name, "baseline": data}
                except Exception:
                    continue
        return None

    def reuse_today_baseline(self) -> Dict[str, Any]:
        with self._lock:
            found = self.find_latest_today_baseline()
            if not found:
                raise RuntimeError("За сегодня ещё не найдена сохранённая калибровка")
            self.calibration.load_baseline(found["baseline"])
            assert self.calibration.baseline is not None
            if self.calibration.baseline.fnirs_baseline_mean is not None:
                self.dsp.set_optics_baseline(self.calibration.baseline.fnirs_baseline_mean)
            if self._recorder is not None:
                self.calibration.save(self._recorder.session_dir / "baseline.json")
                self._recorder.log_event(
                    {
                        "kind": "calibration_reused",
                        "source_session": found["session_id"],
                    }
                )
            self._events_feed.append(
                {
                    "kind": "calibration_reused",
                    "reason": f"Взята база из {found['session_id']}",
                }
            )
            return self.calibration.status_dict()

    def set_synthetic_mode(self, mode: str) -> Dict[str, Any]:
        with self._lock:
            if isinstance(self._connector, SyntheticConnector):
                self._connector.set_mode(mode)
                return {"ok": True, "mode": mode}
            return {"ok": False, "error": "Активен не симулятор"}

    def manual_reconnect(self) -> Dict[str, Any]:
        with self._lock:
            if self._connector is None:
                return {"ok": False, "error": "Нет активного коннектора"}
            ok = self._connector.reconnect()
            if self._recorder is not None:
                self._recorder.record_reconnect()
            return {"ok": ok, "status": self._connector.status().to_dict()}

    def build_snapshot(
        self,
        *,
        frame: Optional[Any] = None,
        rule_progress: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if frame is None and self._running and self._last_payload:
                return dict(self._last_payload)
            conn_status = (
                self._connector.status().to_dict()
                if self._connector is not None
                else {
                    "state": "idle",
                    "connected": False,
                    "device_name": "Не подключено",
                    "connector_id": "none",
                    "reconnect_attempts": 0,
                    "last_sample_age_sec": None,
                    "battery_pct": None,
                    "error": None,
                }
            )
            return {
                "running": self._running,
                "connecting": self._connecting,
                "connector": conn_status,
                "session": self._recorder.info_dict() if self._recorder else None,
                "dsp": frame.to_dict() if frame is not None else None,
                "calibration": self.calibration.status_dict(),
                "rule_progress": rule_progress,
                "tts": {
                    "status": self._tts_state["status"],
                    "provider_used": self._tts_state["provider_used"],
                    "duration_sec": self._tts_state["duration_sec"],
                    "error": self._tts_state["error"],
                },
                "guide": {
                    "mode": self._guide_mode,
                    "volume": round(self._guide_volume, 2),
                    "last_cue": self._last_cue,
                },
                "stimulus": self._stimulus_public_dict(),
                "hub_bridge": self.hub_bridge_status(refresh=False),
                "events": list(self._events_feed[-12:]),
                "alerts": list(self._alerts_feed[-5:]),
            }

    def list_recent_sessions(self, limit: int = 8) -> List[Dict[str, Any]]:
        if not self.sessions_root.is_dir():
            return []
        dirs = sorted(
            (d for d in self.sessions_root.iterdir() if d.is_dir()),
            key=lambda p: p.name,
            reverse=True,
        )
        out: List[Dict[str, Any]] = []
        for d in dirs[:limit]:
            mpath = d / "session.json"
            if not mpath.is_file():
                continue
            try:
                m = json.loads(mpath.read_text(encoding="utf-8"))
                out.append(
                    {
                        "session_id": m.get("session_id", d.name),
                        "template_id": m.get("template_id"),
                        "status": m.get("status", "unknown"),
                        "started_at_utc": m.get("started_at_utc", ""),
                        "duration_sec": m.get("duration_sec", 0),
                        "clean_pct": m.get("clean_pct", 0),
                        "has_report": (d / "report.md").is_file(),
                        "report_path": str(d / "report.md"), "reflection_note": m.get("reflection_note"), "prompt_text": m.get("prompt_text"),
                    }
                )
            except Exception:
                continue
        return out

    def catalog_state(self) -> Dict[str, Any]:
        today_base = self.find_latest_today_baseline()
        now_mono = time.monotonic()
        with self._catalog_lock:
            heavy = self._catalog_heavy_cache
            stale = heavy is None or (now_mono - self._catalog_heavy_ts) > 600.0
        if stale:
            self._warm_catalog_cache_async()
        if heavy is None:
            heavy = self._compute_catalog_heavy()
            with self._catalog_lock:
                self._catalog_heavy_cache = heavy; self._catalog_heavy_ts = time.monotonic()
        return {
            "templates": heavy["templates"],
            "hypotheses": heavy["hypotheses"],
            "stimulus_protocols": load_stimulus_protocols(self.audio_dir),
            "radar_digest": heavy["radar_digest"],
            "voice_providers": heavy["voice_providers"],
            "guide": {
                "mode": self._guide_mode,
                "volume": round(self._guide_volume, 2),
                "last_cue": self._last_cue,
            },
            "suggested_prompts": heavy["suggested_prompts"],
            "recent_sessions": heavy["recent_sessions"],
            "personal_insights": heavy["personal_insights"],
            "hub_bridge": self.hub_bridge_status(refresh=self._bridge_status_cache is None),
            "today_baseline_available": (
                {
                    "session_id": today_base["session_id"],
                    "berger_effect_detected": bool(
                        today_base["baseline"].get("berger_effect_detected")
                    ),
                    "created_at_utc": today_base["baseline"].get("created_at_utc", ""),
                }
                if today_base
                else None
            ),
            "snapshot": self.build_snapshot(),
            "last_report_path": str(self._last_report_path) if self._last_report_path else None,
            "last_report_markdown": self._last_report_summary,
        }
