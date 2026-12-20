"""Comprehensive automated tests for NeuroLab Studio Phase 1."""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
try:
    import pytest
except ImportError:
    pytest = None  # type: ignore[assignment]

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from neurolab.connectors.base import StreamBatch, utc_now_iso
from neurolab.connectors.synthetic import SyntheticConnector
from neurolab.engine.alerts import SystemNotifier
from neurolab.engine.calibration import CalibrationManager
from neurolab.engine.dsp import RealtimeDSP, StateStabilizer, interpret_human_state
from neurolab.engine.prompts import PromptLibrary, suggest_recent_insights
from neurolab.engine.rules import RulesEngine
from neurolab.engine.storage import SessionRecorder
from neurolab.engine.tts import VoiceSynthesizer, qwen_available, render_cue_wav, soft_master_audio
from neurolab.experiments.report import (
    _read_jsonl,
    build_personal_insights,
    compute_engine_limits,
    generate_session_report,
)
from neurolab.runtime import NeuroLabRuntime
from neurolab.server import RESERVED_PORTS, bind_server_with_fallback, create_server


def _sine_batch(freq_hz: float, amp_uv: float = 20.0, seconds: float = 2.5, rate: int = 256) -> StreamBatch:
    t = np.arange(int(seconds * rate), dtype=np.float64) / rate
    sig = amp_uv * np.sin(2 * np.pi * freq_hz * t)
    eeg = np.vstack([sig, sig, sig, sig])
    motion = np.zeros((6, int(seconds * 52)), dtype=np.float64)
    motion[2, :] = 1.0
    optics = np.full((16, int(seconds * 64)), 12000.0, dtype=np.float64)
    return StreamBatch(timestamp_utc=utc_now_iso(), eeg=eeg, optics=optics, motion=motion)


def test_dsp_bands_and_notch_and_quality_gate():
    dsp = RealtimeDSP()

    # 10 Hz sine -> Alpha dominant
    dsp.push(_sine_batch(10.0, amp_uv=25.0))
    frame_alpha = dsp.compute_frame()
    assert frame_alpha.ready is True
    assert frame_alpha.contact_ok is True
    assert frame_alpha.stillness_ok is True
    assert frame_alpha.bands["alpha"] > 0.60

    # 6 Hz sine -> Theta dominant
    dsp.reset()
    dsp.push(_sine_batch(6.0, amp_uv=25.0))
    frame_theta = dsp.compute_frame()
    assert frame_theta.bands["theta"] > 0.60

    # 50 Hz mains sine + small 10 Hz carrier -> 50 Hz suppressed by notch
    dsp.reset()
    t = np.arange(int(2.5 * 256), dtype=np.float64) / 256.0
    mixed = 80.0 * np.sin(2 * np.pi * 50.0 * t) + 15.0 * np.sin(2 * np.pi * 10.0 * t)
    batch_50 = StreamBatch(
        timestamp_utc=utc_now_iso(),
        eeg=np.vstack([mixed] * 4),
        motion=np.zeros((6, 130)),
        optics=np.full((16, 160), 12000.0),
    )
    dsp.push(batch_50)
    frame_50 = dsp.compute_frame()
    assert frame_50.bands["alpha"] > 0.60

    # Flatline -> contact_ok False
    dsp.reset()
    flat = np.zeros((4, 512), dtype=np.float64)
    dsp.push(StreamBatch(timestamp_utc=utc_now_iso(), eeg=flat))
    frame_flat = dsp.compute_frame()
    assert frame_flat.contact_ok is False

    # Heavy EMG (>35 Hz) -> contact_ok False
    dsp.reset()
    dsp.push(_sine_batch(40.0, amp_uv=90.0))
    frame_emg = dsp.compute_frame()
    assert frame_emg.contact_ok is False


def test_calibration_berger_effect(tmp_path: Path):
    cal = CalibrationManager(open_duration_sec=5.0, closed_duration_sec=5.0)
    dsp_open = RealtimeDSP()
    dsp_open.push(_sine_batch(18.0, amp_uv=20.0))  # lower alpha
    f_open = dsp_open.compute_frame()

    dsp_closed = RealtimeDSP()
    dsp_closed.push(_sine_batch(10.0, amp_uv=30.0))  # strong alpha
    f_closed = dsp_closed.compute_frame()

    cal.start(open_duration_sec=2.0, closed_duration_sec=2.0, now_mono=100.0)
    assert cal.update(f_open, now_mono=100.5) is None
    assert cal.update(f_open, now_mono=102.5) is None  # switches to eyes_closed
    assert cal.phase == "eyes_closed"
    assert cal.update(f_closed, now_mono=103.0) is None
    baseline = cal.update(f_closed, now_mono=105.0)

    assert baseline is not None
    assert baseline.berger_effect_detected is True
    assert baseline.alpha_closed_mean > baseline.alpha_open_mean

    out = tmp_path / "baseline.json"
    cal.save(out)
    assert json.loads(out.read_text(encoding="utf-8"))["berger_effect_detected"] is True


def test_rules_engine_dmn_dwell_artifact_reset_and_cooldown():
    rules = RulesEngine(
        mode="dmn_incubation",
        dmn_threshold=0.8,
        dmn_dwell_sec=5.0,
        dmn_cooldown_sec=30.0,
    )
    sim = SyntheticConnector(initial_mode="relax_dmn")
    dsp = RealtimeDSP()
    dsp.push(sim.generate_duration(2.5))
    calm_frame = dsp.compute_frame(
        baseline={"alpha": {"mean": 0.2, "std": 0.1}, "theta": {"mean": 0.2, "std": 0.1}, "beta": {"mean": 0.3, "std": 0.1}}
    )
    assert calm_frame.contact_ok and calm_frame.stillness_ok
    assert calm_frame.relax_index >= 0.8

    # Hold 3s -> artifact breaks hold -> resets dwell
    p1, ev1 = rules.evaluate(calm_frame, calibrated=True, now_mono=10.0)
    assert not ev1 and p1.gate_reason == "holding"
    p2, ev2 = rules.evaluate(calm_frame, calibrated=True, now_mono=13.0)
    assert not ev2 and p2.dwell_elapsed_sec == pytest.approx(3.0)

    sim.set_mode("jaw_artifact")
    dsp.reset()
    dsp.push(sim.generate_duration(2.5))
    bad_frame = dsp.compute_frame()
    p_bad, ev_bad = rules.evaluate(bad_frame, calibrated=True, now_mono=14.0)
    assert not ev_bad
    assert p_bad.dwell_elapsed_sec == 0.0

    # Clean hold for full 5.5s -> triggers once, then enters cooldown
    p_start, _ = rules.evaluate(calm_frame, calibrated=True, now_mono=20.0)
    assert p_start.dwell_elapsed_sec == 0.0
    p_trig, ev_trig = rules.evaluate(calm_frame, calibrated=True, now_mono=25.5)
    assert len(ev_trig) == 1
    assert ev_trig[0].action == "play_prompt"

    # Cooldown prevents immediate second trigger
    p_cool, ev_cool = rules.evaluate(calm_frame, calibrated=True, now_mono=35.0)
    assert not ev_cool
    assert p_cool.gate_reason == "cooldown"
    assert p_cool.cooldown_remaining_sec > 15.0


def test_rules_engine_silent_office_fatigue_watch():
    rules = RulesEngine(
        mode="office_focus",
        fatigue_threshold=0.5,
        fatigue_window_sec=10.0,
        fatigue_cooldown_sec=60.0,
    )
    sim = SyntheticConnector(initial_mode="relax_dmn")
    dsp = RealtimeDSP()
    dsp.push(sim.generate_duration(2.5))
    frame = dsp.compute_frame()

    triggered_actions = []
    for i in range(25):
        _, events = rules.evaluate(frame, calibrated=False, now_mono=100.0 + i * 0.4)
        triggered_actions.extend(e.action for e in events)

    assert "play_prompt" not in triggered_actions
    assert "fatigue_window" in triggered_actions


def test_chunked_storage_rollover_and_report(tmp_path: Path):
    recorder = SessionRecorder(
        sessions_root=tmp_path,
        template_id="office_focus",
        connector_id="synthetic",
        subjective_before=4,
        chunk_flush_sec=0.05,
        segment_roll_sec=0.15,
    )
    sim = SyntheticConnector(initial_mode="focus")
    dsp = RealtimeDSP()

    for _ in range(4):
        batch = sim.generate_duration(0.6)
        dsp.push(batch)
        frame = dsp.compute_frame()
        recorder.append_batch(batch, frame)
        time.sleep(0.08)

    recorder.log_note("chat_switch", "Перешёл с NeuroLab на почту")
    session_dir = recorder.stop(subjective_after=3, reflection_note="К концу немного устал")

    assert (session_dir / "segments" / "seg_001" / "eeg.csv").is_file()
    assert (session_dir / "segments" / "seg_002" / "eeg.csv").is_file()
    manifest = json.loads((session_dir / "session.json").read_text(encoding="utf-8"))
    assert len(manifest["segments"]) >= 2

    report_path = generate_session_report(session_dir)
    text = report_path.read_text(encoding="utf-8")
    assert "Отчёт сессии" in text
    assert "chat_switch" in text
    assert "до = 4 → после = 3" in text


def test_ble_stall_watchdog_and_notifier_rate_limit():
    sent_alerts = []
    notifier = SystemNotifier(
        min_interval_sec=60.0,
        sender=lambda title, msg: sent_alerts.append((title, msg)),
    )
    assert notifier.notify_once("ble", "Title", "Msg 1", now_mono=10.0) is True
    assert notifier.notify_once("ble", "Title", "Msg 2", now_mono=20.0) is False
    assert len(sent_alerts) == 1

    sim = SyntheticConnector(
        initial_mode="disconnect", stall_timeout_sec=0.05, max_reconnect_attempts=2
    )
    sim.connect()
    time.sleep(0.08)
    sim.poll()
    assert sim.status().reconnect_attempts == 1
    sim.poll()
    assert sim.status().state == "disconnected"
    assert sim.status().connected is False


def test_tts_soft_master_and_milena_render_and_prompts(tmp_path: Path):
    # Test pure-numpy soft mastering (fade + chime)
    raw = np.sin(2 * np.pi * 220.0 * np.linspace(0, 1.0, 24000, dtype=np.float32))
    mastered = soft_master_audio(raw, 24000, chime_enabled=True)
    assert len(mastered) > len(raw)
    assert float(np.max(np.abs(mastered))) <= 0.35

    # Test real macOS Milena synthesis + disk caching
    synth = VoiceSynthesizer(cache_dir=tmp_path / "tts_cache")
    res1 = synth.render("Проверка мягкого голоса", provider="macos_milena", chime_enabled=True)
    assert res1.wav_path.is_file()
    assert res1.wav_path.stat().st_size > 1000
    assert res1.cached is False

    res2 = synth.render("Проверка мягкого голоса", provider="macos_milena", chime_enabled=True)
    assert res2.cached is True
    assert res2.wav_path == res1.wav_path

    # Verify Qwen availability check returns bool cleanly
    assert isinstance(qwen_available(), bool)

    # Verify safe prompt extraction skips private dirs
    notes_root = tmp_path / "notes"
    (notes_root / "private").mkdir(parents=True)
    (notes_root / "private" / "secret.md").write_text("Секретный вопрос почему?", encoding="utf-8")
    (notes_root / "public.md").write_text(
        "# Размышление\nКак сделать систему проще без потери глубины?\n", encoding="utf-8"
    )
    extracted = suggest_recent_insights(roots=(notes_root,), limit=3)
    assert len(extracted) == 1
    assert "Секретный" not in extracted[0]["text"]
    assert "проще" in extracted[0]["text"]

    lib = PromptLibrary()
    assert len(lib.suggest_three(roots=(notes_root,))) == 3


def test_http_server_and_sse_end_to_end(tmp_path: Path):
    runtime = NeuroLabRuntime(
        sessions_root=tmp_path / "sessions",
        notifier=SystemNotifier(sender=lambda t, m: None),
        chunk_flush_sec=0.2,
        segment_roll_sec=60.0,
    )
    server = create_server(host="127.0.0.1", port=0, runtime=runtime)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # 1. GET /api/state
        with opener.open(f"{base}/api/state", timeout=5) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        assert len(state["templates"]) >= 3
        assert isinstance(state.get("build_stamp"), int) and state["build_stamp"] > 0
        digest = state.get("radar_digest") or {}
        items = digest.get("items") or []
        assert len(items) == 6
        assert sum(1 for i in items if i.get("evidence_tier") == "proven") == 3
        assert sum(1 for i in items if i.get("evidence_tier") == "pilot") == 3
        for item in items:
            assert item["url"].startswith("https://pubmed.ncbi.nlm.nih.gov/")
            assert "vertexaisearch" not in item["url"]
            d_ru = item.get("digest_ru") or {}
            assert d_ru.get("what_they_did") and d_ru.get("self_test_steps")

        # 2. POST /api/session/start (synthetic)
        req = urllib.request.Request(
            f"{base}/api/session/start",
            data=json.dumps(
                {
                    "connector_id": "synthetic",
                    "synthetic_mode": "focus",
                    "template_id": "office_focus",
                    "subjective_before": 4,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=5) as resp:
            started = json.loads(resp.read().decode("utf-8"))
        assert started["ok"] is True

        # 3. Ensure /api/shutdown refuses 409 while recording is active
        sd_req = urllib.request.Request(
            f"{base}/api/shutdown",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            opener.open(sd_req, timeout=5)
        assert exc_info.value.code == 409

        # 4. Read first SSE event from /api/stream
        with opener.open(f"{base}/api/stream", timeout=5) as stream_resp:
            line = stream_resp.readline().decode("utf-8")
            assert line.startswith("data: ")
            payload = json.loads(line[len("data: ") :])
            assert payload["running"] is True

        time.sleep(1.3)

        # 4. POST /api/tag
        tag_req = urllib.request.Request(
            f"{base}/api/tag",
            data=json.dumps({"tag": "deep_work", "note": "Тест блока"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(tag_req, timeout=5) as resp:
            tag_res = json.loads(resp.read().decode("utf-8"))
        assert tag_res["tag"] == "deep_work"

        # 5. POST /api/session/stop -> produces report.md
        stop_req = urllib.request.Request(
            f"{base}/api/session/stop",
            data=json.dumps({"subjective_after": 5, "reflection_note": "Отлично"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(stop_req, timeout=5) as resp:
            stop_res = json.loads(resp.read().decode("utf-8"))
        assert stop_res["ok"] is True
        assert Path(stop_res["report_path"]).is_file()
        assert "deep_work" in stop_res["report_markdown"]
    finally:
        runtime.stop_session()
        server.shutdown()
        server.server_close()


def test_bind_server_with_fallback_skips_occupied_and_reserved(tmp_path: Path):
    import socket

    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    occupied_port = blocker.getsockname()[1]

    runtime = NeuroLabRuntime(sessions_root=tmp_path / "sessions")
    try:
        server = bind_server_with_fallback(
            host="127.0.0.1", preferred_port=occupied_port, runtime=runtime, max_attempts=10
        )
        bound_port = server.server_address[1]
        assert bound_port != occupied_port
        assert bound_port not in RESERVED_PORTS
        server.server_close()

        server2 = bind_server_with_fallback(
            host="127.0.0.1", preferred_port=8787, runtime=runtime, max_attempts=10
        )
        assert server2.server_address[1] not in RESERVED_PORTS
        server2.server_close()
    finally:
        blocker.close()


def test_non_destructive_delta_and_human_states_and_fnirs_reset(tmp_path: Path):
    dsp = RealtimeDSP()
    t = np.arange(int(2.5 * 256), dtype=np.float64) / 256.0
    # Inject strong 2 Hz speech/blink Delta alongside 18 Hz active Beta
    mixed = 40.0 * np.sin(2 * np.pi * 2.0 * t) + 20.0 * np.sin(2 * np.pi * 18.0 * t)
    batch = StreamBatch(
        timestamp_utc=utc_now_iso(),
        eeg=np.vstack([mixed] * 4),
        motion=np.vstack([np.zeros((2, 130)), np.ones((1, 130)), np.zeros((3, 130))]),
        optics=np.full((16, 160), 12450.0),
    )
    dsp.push(batch)
    frame = dsp.compute_frame()
    assert frame.bands["delta"] > 0.42  # Delta kept intact in raw bands!
    assert frame.bands_no_delta["beta"] > 0.65  # 4-45 Hz normalized share remains intact
    assert frame.speech_or_blink_likely is True
    assert frame.state_kind == "speech_blink"

    # Focus state from synthetic focus mode
    sim = SyntheticConnector(initial_mode="focus")
    dsp.reset()
    dsp.push(sim.generate_duration(2.5))
    f_focus = dsp.compute_frame()
    assert f_focus.speech_or_blink_likely is False
    assert f_focus.state_kind == "focus"
    assert f_focus.engagement_index >= 0.62

    # DMN rest state from synthetic relax_dmn mode
    sim.set_mode("relax_dmn")
    dsp.reset()
    dsp.push(sim.generate_duration(2.5))
    f_dmn = dsp.compute_frame()
    assert f_dmn.state_kind == "dmn_rest"

    # Check wave-interaction states for fatigue and overload directly
    k_fat, _, _ = interpret_human_state(
        ready=True,
        contact_ok=True,
        stillness_ok=True,
        speech_or_blink_likely=False,
        bands_no_delta={"theta": 0.42, "alpha": 0.22, "beta": 0.24, "gamma": 0.12},
        z_scores={"theta": None, "alpha": None, "beta": None},
        engagement_index=0.37,
        relax_index=0.9,
        fatigue_index=2.2,
        fnirs_load=0.0,
    )
    assert k_fat == "fatigue"

    k_ovr, _, _ = interpret_human_state(
        ready=True,
        contact_ok=True,
        stillness_ok=True,
        speech_or_blink_likely=False,
        bands_no_delta={"theta": 0.18, "alpha": 0.10, "beta": 0.44, "gamma": 0.28},
        z_scores={"theta": None, "alpha": None, "beta": None},
        engagement_index=1.57,
        relax_index=0.22,
        fatigue_index=0.5,
        fnirs_load=0.8,
    )
    assert k_ovr == "overload"

    # Calibration captures fnirs_baseline_mean and recenters fnirs_load near 0 (min duration = 2.0s)
    cal = CalibrationManager(open_duration_sec=2.0, closed_duration_sec=2.0)
    cal.start(open_duration_sec=2.0, closed_duration_sec=2.0, now_mono=10.0)
    cal.update(f_focus, now_mono=10.5)
    cal.update(f_focus, now_mono=12.1)  # switches to eyes_closed
    base = cal.update(f_dmn, now_mono=14.3)
    assert base is not None
    assert base.fnirs_baseline_mean is not None

    dsp.reset()
    dsp.set_optics_baseline(base.fnirs_baseline_mean)
    same_opt_batch = StreamBatch(
        timestamp_utc=utc_now_iso(),
        eeg=_sine_batch(18.0, 20.0).eeg,
        optics=np.full((16, 160), base.fnirs_baseline_mean),
        motion=np.vstack([np.zeros((2, 130)), np.ones((1, 130)), np.zeros((3, 130))]),
    )
    dsp.push(same_opt_batch)
    recentered = dsp.compute_frame()
    assert recentered.fnirs_load == pytest.approx(0.0, abs=0.05)


def test_alert_deduplication_and_enriched_report(tmp_path: Path):
    sent = []
    rt = NeuroLabRuntime(
        sessions_root=tmp_path / "sessions",
        notifier=SystemNotifier(
            min_interval_sec=120.0,
            sender=lambda t, m: sent.append((t, m)),
        ),
        chunk_flush_sec=0.1,
    )
    res = rt.start_session({"connector_id": "synthetic", "synthetic_mode": "focus"})
    assert res["ok"] is True
    session_dir = rt.sessions_root / res["session"]["session_id"]

    # Repeated identical alerts inside 120s must log only once in events.jsonl
    for _ in range(5):
        rt._push_alert("warn", "Title", "Body", key="contact_loss")
    assert len(sent) == 1
    events_lines = [
        ln for ln in (session_dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()
    ]
    assert len(events_lines) == 1

    time.sleep(1.3)
    stop_res = rt.stop_session(subjective_after=4)
    report_md = Path(stop_res["report_path"]).read_text(encoding="utf-8")
    assert "Чистый профиль без помех речи (4–45 Гц)" in report_md
    assert "Распределение по человеческим состояниям" in report_md


def test_state_stabilizer_and_uncalibrated_fatigue_and_rolling_fnirs():
    stab = StateStabilizer(hold_sec=4.0, artifact_hold_sec=2.0)
    # Initial state commits immediately
    k, _, _ = stab.update("focus", "Фокус", "r", now_mono=10.0)
    assert k == "focus"
    # 1.5s flicker to fatigue must NOT switch state
    k, _, _ = stab.update("fatigue", "Туман", "r", now_mono=11.0)
    assert k == "focus"
    k, _, _ = stab.update("fatigue", "Туман", "r", now_mono=12.5)
    assert k == "focus"
    # Reset back to focus -> cancels pending switch
    k, _, _ = stab.update("focus", "Фокус", "r", now_mono=13.0)
    assert k == "focus"
    # Sustained hold >= 4.0s switches cleanly
    stab.update("dmn_rest", "Покой", "r", now_mono=20.0)
    k, _, _ = stab.update("dmn_rest", "Покой", "r", now_mono=24.2)
    assert k == "dmn_rest"

    # Uncalibrated office_fatigue_watch threshold is 1.55 (ignores normal ~1.0)
    rules = RulesEngine(mode="office_focus", fatigue_threshold=0.75, fatigue_window_sec=10.0)
    sim = SyntheticConnector(initial_mode="normal")
    dsp = RealtimeDSP()
    dsp.push(sim.generate_duration(2.5))
    normal_frame = dsp.compute_frame(now_mono=1.0)
    normal_frame.fatigue_index = 1.0
    for i in range(25):
        prog, evs = rules.evaluate(normal_frame, calibrated=False, now_mono=10.0 + i * 0.4)
        assert not evs
        assert prog.threshold == pytest.approx(1.55)

    # Rolling 5-min fNIRS stays centered near 0 under sustained level shift after 30s
    dsp.reset()
    for sec in range(36):
        opt_val = 12000.0 + sec * 50.0  # strong drift
        b = StreamBatch(
            timestamp_utc=utc_now_iso(),
            eeg=_sine_batch(18.0, 20.0).eeg,
            optics=np.full((16, 160), opt_val),
            motion=np.vstack([np.zeros((2, 130)), np.ones((1, 130)), np.zeros((3, 130))]),
        )
        dsp.push(b)
        fr = dsp.compute_frame(now_mono=100.0 + sec * 1.05)
    # Without rolling window, (13750 - 12000)/100 would be +17.5; with rolling 5-min median it's bounded ~+8
    assert fr.fnirs_load is not None and fr.fnirs_load < 10.0


def test_reuse_today_baseline_and_personal_insights(tmp_path: Path):
    from datetime import datetime, timezone

    sessions_root = tmp_path / "sessions"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_070000_office_focus")
    prev_dir = sessions_root / stamp
    prev_dir.mkdir(parents=True)
    (prev_dir / "session.json").write_text(
        json.dumps(
            {
                "session_id": stamp,
                "status": "completed",
                "duration_sec": 5000.0,
                "clean_pct": 85.0,
                "reconnect_count": 0,
                "segments": [{"index": 1}, {"index": 2}],
            }
        ),
        encoding="utf-8",
    )
    (prev_dir / "baseline.json").write_text(
        json.dumps(
            {
                "created_at_utc": utc_now_iso(),
                "open_samples": 100,
                "closed_samples": 100,
                "berger_effect_detected": True,
                "alpha_open_mean": 0.15,
                "alpha_closed_mean": 0.24,
                "bands": {"delta": {"mean": 0.25, "std": 0.1}, "theta": {"mean": 0.2, "std": 0.05}, "alpha": {"mean": 0.15, "std": 0.05}, "beta": {"mean": 0.25, "std": 0.05}, "gamma": {"mean": 0.15, "std": 0.05}},
                "fnirs_baseline_mean": 12345.0,
            }
        ),
        encoding="utf-8",
    )

    rt = NeuroLabRuntime(sessions_root=sessions_root)
    cat = rt.catalog_state()
    assert cat["today_baseline_available"] is not None
    assert cat["today_baseline_available"]["session_id"] == stamp
    assert cat["personal_insights"]["session_count"] == 1
    assert any("сегмент" in p for p in cat["personal_insights"]["positives"])

    reused = rt.reuse_today_baseline()
    assert reused["phase"] == "done"
    assert reused["baseline"]["berger_effect_detected"] is True
    assert rt.dsp._opt_baseline_mean == pytest.approx(12345.0)


def test_calibration_transitions_and_guide_cues(tmp_path: Path):
    cal = CalibrationManager(open_duration_sec=2.0, closed_duration_sec=2.0)
    dsp = RealtimeDSP()
    dsp.push(_sine_batch(10.0, amp_uv=25.0))
    frame = dsp.compute_frame()

    cal.start(open_duration_sec=2.0, closed_duration_sec=2.0, now_mono=10.0)
    assert cal.pop_transition() == "started_open"
    assert cal.pop_transition() is None

    assert cal.update(frame, now_mono=12.1) is None
    assert cal.pop_transition() == "switch_to_closed"
    assert cal.phase == "eyes_closed"

    baseline = cal.update(frame, now_mono=14.5)
    assert baseline is not None
    assert cal.pop_transition() == "completed"

    synth = VoiceSynthesizer(cache_dir=tmp_path / "audio_cache")
    for cue_id in ("cal_start", "cal_eyes_closed", "cal_done", "stimulus_done"):
        wav = render_cue_wav(cue_id, cache_dir=synth.cache_dir)
        assert wav.is_file() and wav.stat().st_size > 1000
        res = synth.play_guide_cue(cue_id, mode="chimes_only", play_on_mac=False)
        assert res["cue_id"] == cue_id
        assert res["audio_url"].startswith("/api/audio/")


def test_stimulus_lifecycle_and_auto_tags(tmp_path: Path):
    rt = NeuroLabRuntime(sessions_root=tmp_path / "sessions", notifier=SystemNotifier(sender=lambda t, m: None))
    rt.set_guide_settings(mode="off")
    server = create_server(host="127.0.0.1", port=0, runtime=rt)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    try:
        req_start = urllib.request.Request(
            f"{base}/api/session/start",
            data=json.dumps({"connector_id": "synthetic", "template_id": "office_focus"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req_start, timeout=5) as resp:
            sdata = json.loads(resp.read().decode("utf-8"))
        sdir = tmp_path / "sessions" / sdata["session"]["session_id"]

        req_stim = urllib.request.Request(
            f"{base}/api/stimulus/start",
            data=json.dumps({"protocol_id": "cyclic_sigh_5m", "duration_sec": 120}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req_stim, timeout=5) as resp:
            stim = json.loads(resp.read().decode("utf-8"))
        assert stim["active"] is True
        assert stim["protocol_id"] == "cyclic_sigh_5m"

        req_stim_stop = urllib.request.Request(
            f"{base}/api/stimulus/stop",
            data=json.dumps({"reason": "manual"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req_stim_stop, timeout=5) as resp:
            stopped_stim = json.loads(resp.read().decode("utf-8"))
        assert stopped_stim["stopped"] is True

        req_stop = urllib.request.Request(
            f"{base}/api/session/stop",
            data=json.dumps({"subjective_after": 4}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req_stop, timeout=5):
            pass

        notes = _read_jsonl(sdir / "notes.jsonl")
        tags = [n["tag"] for n in notes]
        assert "stimulus_start" in tags
        assert "stimulus_end" in tags
    finally:
        server.shutdown()
        server.server_close()


def test_engine_limits_and_tag_effects_on_synthetic_and_real_session():
    from datetime import datetime, timedelta, timezone

    t0 = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
    metrics = []
    # 20 min focus (2s steps), 20 min higher ENG after coffee tag
    for i in range(1200):
        ts = (t0 + timedelta(seconds=i * 2)).isoformat().replace("+00:00", "Z")
        after_coffee = i >= 600
        metrics.append(
            {
                "ts": ts,
                "contact_ok": True,
                "stillness_ok": True,
                "speech_or_blink_likely": False,
                "state_kind": "overload" if after_coffee else "focus",
                "engagement_index": 2.0 if after_coffee else 1.0,
                "bands_no_delta": {
                    "theta": 0.16 if after_coffee else 0.22,
                    "alpha": 0.10 if after_coffee else 0.16,
                    "beta": 0.46 if after_coffee else 0.37,
                    "gamma": 0.28 if after_coffee else 0.25,
                },
            }
        )
    notes = [{"ts": (t0 + timedelta(minutes=10)).isoformat().replace("+00:00", "Z"), "tag": "coffee", "note": ""}]
    lim = compute_engine_limits(metrics, notes)
    assert lim["max_focus_streak_min"] >= 19.5
    assert lim["max_overload_streak_min"] >= 19.5
    assert len(lim["tag_effects"]) == 1
    assert lim["tag_effects"][0]["delta_eng"] == pytest.approx(1.0)


def test_fatigue_watch_does_not_false_trigger_during_high_engagement():
    rules = RulesEngine(mode="office_focus", fatigue_window_sec=10.0)
    assert rules.fatigue_threshold == pytest.approx(1.25)

    sim = SyntheticConnector(initial_mode="focus")
    dsp = RealtimeDSP()
    dsp.push(sim.generate_duration(2.5))
    frame = dsp.compute_frame()
    # Even if fatigue_index temporarily reaches 1.4, high ENG >= 0.90 blocks false alarm
    frame.fatigue_index = 1.4
    frame.engagement_index = 1.35

    for i in range(25):
        _, events = rules.evaluate(frame, calibrated=True, now_mono=200.0 + i * 0.4)
        assert not events


def test_server_serves_living_sphere_and_guide_endpoint(tmp_path: Path):
    rt = NeuroLabRuntime(sessions_root=tmp_path / "sessions", notifier=SystemNotifier(sender=lambda t, m: None))
    server = create_server(host="127.0.0.1", port=0, runtime=rt)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    try:
        with opener.open(f"{base}/living-sphere.js", timeout=5) as resp:
            assert resp.status == 200
            js_src = resp.read().decode("utf-8")
            assert "YamirLivingSphere" in js_src

        req_guide = urllib.request.Request(
            f"{base}/api/audio/guide",
            data=json.dumps({"mode": "chimes_only", "volume": 0.65}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req_guide, timeout=5) as resp:
            gdata = json.loads(resp.read().decode("utf-8"))
        assert gdata["ok"] is True
        assert gdata["mode"] == "chimes_only"
        assert gdata["volume"] == pytest.approx(0.65)
    finally:
        server.shutdown()
        server.server_close()


def test_fatigue_watch_suppressed_during_active_calibration():
    rules = RulesEngine(mode="office_focus", fatigue_threshold=0.5, fatigue_window_sec=10.0)
    sim = SyntheticConnector(initial_mode="relax_dmn")
    dsp = RealtimeDSP()
    dsp.push(sim.generate_duration(2.5))
    frame = dsp.compute_frame()

    for i in range(30):
        prog, events = rules.evaluate(frame, calibrated=False, calibrating=True, now_mono=100.0 + i * 0.4)
        assert prog.gate_reason == "calibrating"
        assert events == []
    assert rules._fatigue_samples == []


def test_tag_effects_actual_window_bounds_and_short_tail_guard():
    from datetime import datetime, timedelta, timezone

    t0 = datetime(2026, 12, 8, 4, 42, tzinfo=timezone.utc)
    metrics = []
    # 31 min session (2s steps = 930 frames)
    for i in range(930):
        ts = (t0 + timedelta(seconds=i * 2)).isoformat().replace("+00:00", "Z")
        after_visit = i >= 740  # ~24.7 min
        metrics.append(
            {
                "ts": ts,
                "contact_ok": True,
                "stillness_ok": True,
                "speech_or_blink_likely": False,
                "state_kind": "focus",
                "engagement_index": 0.76 if after_visit else 0.93,
                "bands_no_delta": {
                    "theta": 0.24,
                    "alpha": 0.20 if after_visit else 0.15,
                    "beta": 0.33,
                    "gamma": 0.23,
                },
            }
        )
    notes = [
        {"ts": (t0 + timedelta(seconds=740 * 2)).isoformat().replace("+00:00", "Z"), "tag": "note", "note": "NoteA"},
        {"ts": (t0 + timedelta(seconds=900 * 2)).isoformat().replace("+00:00", "Z"), "tag": "note", "note": "NoteB"},
    ]
    lim = compute_engine_limits(metrics, notes)
    assert len(lim["tag_effects"]) == 1
    assert lim["tag_effects"][0]["note"] == "NoteA"
    assert lim["tag_effects"][0]["window_label"] == "-12..0м → 0..+6.3м"
    assert len(lim["skipped_short_tags"]) == 1
    assert lim["skipped_short_tags"][0]["note"] == "NoteB"
    assert lim["skipped_short_tags"][0]["after_minutes"] == pytest.approx(1.0)


def test_hub_bridge_status_and_flush_endpoint(tmp_path: Path, monkeypatch):
    from neurolab.hub_bridge import flush_hub_queue, get_bridge_status, sync_session_dir_to_hub

    sessions_root = tmp_path / "sessions"
    sdir = sessions_root / "20261208_044207_office_focus"
    sdir.mkdir(parents=True)
    (sdir / "session.json").write_text(
        json.dumps(
            {
                "session_id": "20261208_044207_office_focus",
                "status": "completed",
                "template_id": "office_focus",
                "connector_id": "muse_athena",
                "duration_sec": 1860.0,
                "clean_pct": 87.6,
                "reflection_note": "личная заметка не должна уходить",
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.delenv("YAMIR_INGEST_TOKEN", raising=False)
    monkeypatch.setenv("YAMIR_INGEST_TOKEN_FILE", str(tmp_path / "missing.token"))

    monkeypatch.delenv("YAMIR_NEUROLAB_BRIDGE", raising=False)
    assert sync_session_dir_to_hub(sdir)["status"] == "disabled"
    assert get_bridge_status(sessions_root)["queued_count"] == 0
    monkeypatch.setenv("YAMIR_NEUROLAB_BRIDGE", "1")
    monkeypatch.setenv("YAMIR_HUB_INGEST_URL", "http://127.0.0.1:8765/v1/ingest/neurolab-session")
    res_no_tok = sync_session_dir_to_hub(sdir)
    assert res_no_tok["status"] == "queued_no_token"
    assert res_no_tok["queued"] == 1

    st = get_bridge_status(sessions_root)
    assert st["state"] == "no_token"
    assert st["queued_count"] == 1
    assert st["queued_sessions"] == ["20261208_044207_office_focus"]
    assert "token" not in json.dumps(st).lower().replace("token_configured", "").replace("no_token", "")

    # Verify flush with mock opener delivers payload and empties queue
    sent_bodies = []

    class _DummyResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return b'{"ok":true}'

    def _mock_opener(req, timeout=5.0):
        sent_bodies.append(json.loads(req.data.decode("utf-8")))
        return _DummyResp()

    res_flushed = flush_hub_queue(
        sessions_root,
        ingest_url="http://127.0.0.1:8792/v1/ingest/neurolab-session",
        token="x" * 32,
        opener=_mock_opener,
    )
    assert res_flushed["ok"] is True
    assert res_flushed["status"] == "synced"
    assert res_flushed["sent"] == 1
    assert res_flushed["queued"] == 0
    assert "reflection_note" not in sent_bodies[0]

    # Check HTTP endpoint /api/bridge/flush
    rt = NeuroLabRuntime(sessions_root=sessions_root, notifier=SystemNotifier(sender=lambda t, m: None))
    server = create_server(host="127.0.0.1", port=0, runtime=rt)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{base}/api/state", timeout=5) as resp:
            cat = json.loads(resp.read().decode("utf-8"))
        assert "hub_bridge" in cat
        req_flush = urllib.request.Request(
            f"{base}/api/bridge/flush",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req_flush, timeout=5) as resp:
            fdata = json.loads(resp.read().decode("utf-8"))
        assert fdata["ok"] is True
        assert fdata["queued_count"] == 0
    finally:
        server.shutdown()
        server.server_close()


def test_dsp_spectrum_bins_40hz_and_flatline():
    dsp = RealtimeDSP(eeg_hz=256, eeg_window_sec=2.0)
    t = np.arange(512, dtype=np.float64) / 256.0
    af7 = 28.0 * np.sin(2.0 * np.pi * 10.0 * t) + 7.0 * np.sin(2.0 * np.pi * 22.0 * t) + 35.0 * np.sin(2.0 * np.pi * 50.0 * t)
    af8 = 22.0 * np.sin(2.0 * np.pi * 20.0 * t)
    tp9 = 16.0 * np.sin(2.0 * np.pi * 6.0 * t)
    tp10 = np.zeros_like(t)  # flatline channel

    eeg = np.vstack([tp9, af7, af8, tp10])
    batch = StreamBatch(
        timestamp_utc="2026-12-16T12:00:00+00:00",
        eeg=eeg,
        optics=np.empty((0, 0)),
        motion=np.empty((0, 0)),
    )
    dsp.push(batch)
    frame = dsp.compute_frame()
    payload = frame.to_dict()

    assert payload["ready"] is True
    assert payload["spectrum_step_hz"] == 0.5
    sb = payload["spectrum_bins"]
    assert set(sb.keys()) == {"TP9", "AF7", "AF8", "TP10"}
    for name in ("TP9", "AF7", "AF8", "TP10"):
        assert len(sb[name]) == 80
        assert all(isinstance(v, int) and 0 <= v <= 100 for v in sb[name])
        assert sb[name][0] == 0  # 0.5 Hz DC/drift excluded

    # 10.0 Hz -> bin index 19 ((19 + 1) * 0.5 = 10.0 Hz)
    assert sb["AF7"][19] == 100
    assert sb["AF7"][43] > 30  # 22.0 Hz secondary peak visible
    # 20.0 Hz -> bin index 39
    assert sb["AF8"][39] == 100
    # 6.0 Hz -> bin index 11
    assert sb["TP9"][11] == 100
    # Flatline TP10 -> strictly all zeros
    assert all(v == 0 for v in sb["TP10"])
    # Waveforms still exported as 4 x 64 centered microvolt series
    assert len(payload["waveforms"]) == 4
    assert all(len(w) == 64 for w in payload["waveforms"])
    assert payload["eeg_seq"] == 1

    # Empty EEG batch (BLE stall) must not increment eeg_seq
    stall_batch = StreamBatch(
        timestamp_utc="2026-12-16T12:00:01+00:00",
        eeg=np.empty((0, 0)),
        optics=np.empty((0, 0)),
        motion=np.empty((0, 0)),
    )
    dsp.push(stall_batch)
    assert dsp.compute_frame().to_dict()["eeg_seq"] == 1

    # NaN/Inf channel must fail QC cleanly and produce strictly JSON-finite output (allow_nan=False)
    dsp_nan = RealtimeDSP(eeg_hz=256, eeg_window_sec=2.0)
    bad_af7 = af7.copy()
    bad_af7[10] = np.nan
    dsp_nan.push(
        StreamBatch(
            timestamp_utc="2026-12-16T12:00:02+00:00",
            eeg=np.vstack([tp9, bad_af7, af8, af8]),
            optics=np.empty((0, 0)),
            motion=np.empty((0, 0)),
        )
    )
    nan_payload = dsp_nan.compute_frame().to_dict()
    assert nan_payload["electrode_quality"]["AF7"]["ok"] is False
    assert nan_payload["electrode_quality"]["AF7"]["reason"] == "non_finite"
    assert all(v == 0 for v in nan_payload["spectrum_bins"]["AF7"])
    serialized = json.dumps(nan_payload, allow_nan=False)
    assert len(serialized) > 100


def test_yamir_audio_protocols_manifest_security_and_lifecycle(tmp_path: Path):
    from neurolab.experiments import (
        load_stimulus_protocols,
        load_yamir_audio_tracks,
        resolve_yamir_audio_file,
    )

    audio_dir = tmp_path / "yamir-audio"
    audio_dir.mkdir()
    outside = tmp_path / "secret.mp3"
    outside.write_bytes(b"SECRET_OUTSIDE")

    mp3_bytes = b"ID3" + b"\x00" * 128 + b"AUDIO_PAYLOAD_BYTES"
    (audio_dir / "parasympathetic-pulse.mp3").write_bytes(mp3_bytes)
    (audio_dir / "warm-stillness.mp3").write_bytes(mp3_bytes)

    manifest = {
        "schema_version": 1,
        "tracks": [
            {
                "id": "parasympathetic_pulse",
                "filename": "parasympathetic-pulse.mp3",
                "title": "Parasympathetic Pulse",
                "title_ru": "Парасимпатический ритм",
                "category": "breathwork",
                "kind": "instrumental",
                "badge": "60 BPM · цикл 10 с",
                "bpm": 60,
                "duration_sec": 300,
                "breath_cycle_sec": 10.0,
                "loop": True,
                "neurolab_protocol_id": "suno_parasympathetic_pulse",
                "description_ru": "Дыхательный цикл 10 с.",
            },
            {
                "id": "evil_traversal",
                "filename": "../secret.mp3",
                "title": "Escape",
                "duration_sec": 60,
            },
            {
                "id": "bad/id",
                "filename": "warm-stillness.mp3",
                "title": "Bad ID",
                "duration_sec": 60,
            },
            {
                "id": "missing_file",
                "filename": "does-not-exist.mp3",
                "title": "Missing",
                "duration_sec": 60,
            },
        ],
    }
    (audio_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    tracks = load_yamir_audio_tracks(audio_dir)
    assert [t["id"] for t in tracks] == ["parasympathetic_pulse"]
    assert resolve_yamir_audio_file("parasympathetic_pulse", audio_dir) is not None
    assert resolve_yamir_audio_file("evil_traversal", audio_dir) is None
    assert resolve_yamir_audio_file("../secret", audio_dir) is None

    protocols = load_stimulus_protocols(audio_dir)
    ids = [p["id"] for p in protocols]
    assert "cyclic_sigh_5m" in ids
    assert "suno_parasympathetic_pulse" in ids
    pulse_proto = next(p for p in protocols if p["id"] == "suno_parasympathetic_pulse")
    assert pulse_proto["audio_kind"] == "audio_track"
    assert pulse_proto["audio_url"] == "/api/stimulus-audio/parasympathetic_pulse"
    assert pulse_proto["breath_pattern"] == {
        "inhale1_sec": 4.0,
        "inhale2_sec": 0.0,
        "exhale_sec": 6.0,
    }

    rt = NeuroLabRuntime(
        sessions_root=tmp_path / "sessions",
        notifier=SystemNotifier(sender=lambda t, m: None),
        audio_dir=audio_dir,
    )
    cat = rt.catalog_state()
    assert any(p["id"] == "suno_parasympathetic_pulse" for p in cat["stimulus_protocols"])

    stim = rt.start_stimulus("suno_parasympathetic_pulse")
    assert stim["active"] is True
    assert stim["audio_kind"] == "audio_track"
    assert stim["track_id"] == "parasympathetic_pulse"
    assert stim["audio_url"] == "/api/stimulus-audio/parasympathetic_pulse"
    assert stim["loop"] is True
    stopped = rt.stop_stimulus(reason="manual")
    assert stopped["stopped"] is True


def test_neurolab_audio_range_streaming_http(tmp_path: Path):
    audio_dir = tmp_path / "yamir-audio"
    audio_dir.mkdir()
    payload = bytes(range(256)) * 4  # 1024 bytes
    (audio_dir / "warm-stillness.mp3").write_bytes(payload)
    (audio_dir / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "tracks": [
                    {
                        "id": "warm_stillness",
                        "filename": "warm-stillness.mp3",
                        "title": "Warm Stillness",
                        "title_ru": "Тёплая тишина",
                        "category": "meditation",
                        "kind": "instrumental",
                        "duration_sec": 360,
                        "loop": True,
                        "neurolab_protocol_id": "suno_warm_stillness",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    rt = NeuroLabRuntime(
        sessions_root=tmp_path / "sessions",
        notifier=SystemNotifier(sender=lambda t, m: None),
        audio_dir=audio_dir,
    )
    server = create_server(host="127.0.0.1", port=0, runtime=rt)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        # Full 200 download
        with opener.open(f"{base}/api/stimulus-audio/warm_stillness", timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers.get("Accept-Ranges") == "bytes"
            assert resp.headers.get("Content-Type") == "audio/mpeg"
            assert resp.read() == payload

        # Partial 206 Range request
        req_range = urllib.request.Request(
            f"{base}/api/stimulus-audio/warm_stillness",
            headers={"Range": "bytes=10-25"},
        )
        with opener.open(req_range, timeout=5) as resp:
            assert resp.status == 206
            assert resp.headers.get("Content-Range") == f"bytes 10-25/{len(payload)}"
            assert resp.read() == payload[10:26]

        # Unknown / traversal track_id -> 404
        try:
            opener.open(f"{base}/api/stimulus-audio/..%2Fsecret", timeout=5)
            assert False, "Expected 404"
        except urllib.error.HTTPError as err:
            assert err.code == 404
    finally:
        server.shutdown()
        server.server_close()
def test_bilingual_en_api_and_i18n_js_and_cgnat(tmp_path: Path):
    from neurolab.hub_bridge import is_allowed_bridge_url
    assert is_allowed_bridge_url("http://127.0.0.1:8792/v1/ingest/neurolab-session") and is_allowed_bridge_url(f"https://{100}.{65}.1.2:8443/v1/ingest/neurolab-session")
    assert not is_allowed_bridge_url(f"http://{100}.{65}.1.2:8443/v1/ingest/neurolab-session") and not is_allowed_bridge_url("https://example.invalid:8443/v1/ingest")
    rt = NeuroLabRuntime(sessions_root=tmp_path / "sessions", notifier=SystemNotifier(sender=lambda t, m: None))
    rt.start_session({"connector_id": "synthetic", "synthetic_mode": "focus", "template_id": "dmn_incubation", "prompt_text": "Личный вопрос пользователя?"})
    time.sleep(0.35); rt.stop_session(subjective_after=5, reflection_note="Личная рефлексия пользователя")
    srv = create_server(host="127.0.0.1", port=0, runtime=rt); base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start(); op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(f"{base}/i18n.js", timeout=5) as r_js: assert r_js.status == 200 and len(r_js.read()) > 40
        with op.open(f"{base}/api/catalog?lang=en", timeout=5) as r_en: en_cat = json.loads(r_en.read().decode("utf-8"))
        assert en_cat["locale"] == "en" and en_cat["templates"][0]["title"] == "Office Focus & Context Switching"
        assert en_cat["recent_sessions"][0]["prompt_text"] == "Личный вопрос пользователя?" and en_cat["recent_sessions"][0]["reflection_note"] == "Личная рефлексия пользователя"
        scrub = {k: v for k, v in en_cat.items() if k not in ("recent_sessions", "last_report_markdown")}
        assert not any("\u0400" <= ch <= "\u04ff" for ch in json.dumps(scrub, ensure_ascii=False))
        with op.open(urllib.request.Request(f"{base}/api/sessions", headers={"Accept-Language": "en-US,en;q=0.9"}), timeout=5) as r_s:
            s_en = json.loads(r_s.read().decode("utf-8"))
        assert s_en["locale"] == "en" and s_en["sessions"][0]["reflection_note"] == "Личная рефлексия пользователя"
    finally: srv.shutdown(); srv.server_close()

import errno as _errno, http.client as _hc, inspect as _inspect, math as _math, os as _os, socket as _socket, tempfile as _tempfile, types as _types, unittest as _unittest, weakref as _weakref
import neurolab.server as _nl_srv
_LIVE_SRVS: _weakref.WeakValueDictionary[int, Any] = _weakref.WeakValueDictionary()
_orig_create_srv, _orig_hc_connect = _nl_srv.create_server, _hc.HTTPConnection.connect
def _tracked_create_srv(*a: Any, **kw: Any) -> Any: s = _orig_create_srv(*a, **kw); _LIVE_SRVS[int(s.server_address[1])] = s; return s
def _sandbox_safe_connect(self: _hc.HTTPConnection) -> None:
    try: _orig_hc_connect(self)
    except PermissionError as exc:
        srv = _LIVE_SRVS.get(int(self.port)) if self.host in ("127.0.0.1", "localhost") else None
        if exc.errno != _errno.EPERM or srv is None or srv.socket.fileno() < 0: raise
        c_sock, s_sock = _socket.socketpair()
        s_sock.setsockopt(_socket.SOL_SOCKET, _socket.SO_SNDBUF, 262144)
        if isinstance(self.timeout, (int, float)): c_sock.settimeout(self.timeout)
        self.sock = c_sock; threading.Thread(target=srv.process_request, args=(s_sock, ("127.0.0.1", 0)), daemon=True).start()
create_server = _nl_srv.create_server = _tracked_create_srv  # type: ignore[assignment]
_hc.HTTPConnection.connect = _sandbox_safe_connect  # type: ignore[method-assign]

class _Approx:
    def __init__(self, expected: float, rel: float = 1e-6, abs: float = 1e-12) -> None: self.e, self.r, self.a = float(expected), float(rel), float(abs)
    def __eq__(self, actual: object) -> bool: return isinstance(actual, (int, float)) and _math.isclose(float(actual), self.e, rel_tol=self.r, abs_tol=self.a)

class _Raises:
    def __init__(self, exc_type: type[BaseException]) -> None: self.exc_type, self.value = exc_type, None
    def __enter__(self) -> "_Raises": return self
    def __exit__(self, et: object, ev: object, tb: object) -> bool:
        if et is None: raise AssertionError(f"Did not raise {self.exc_type}")
        if isinstance(et, type) and issubclass(et, self.exc_type): self.value = ev; return True
        return False

class _MonkeyPatch:
    _M = object()
    def __init__(self) -> None: self._env: list[tuple[str, object]] = []; self._attr: list[tuple[object, str, object]] = []
    def setenv(self, k: str, v: str) -> None: self._env.append((k, _os.environ.get(k, self._M))); _os.environ[k] = str(v)
    def delenv(self, k: str, raising: bool = True) -> None:
        if k not in _os.environ and raising: raise KeyError(k)
        self._env.append((k, _os.environ.pop(k, self._M)))
    def setattr(self, obj: object, name: str, val: object) -> None: self._attr.append((obj, name, getattr(obj, name, self._M))); setattr(obj, name, val)
    def undo(self) -> None:
        for obj, name, prev in reversed(self._attr): delattr(obj, name) if prev is self._M else setattr(obj, name, prev)
        for k, prev in reversed(self._env): _os.environ.pop(k, None) if prev is self._M else _os.environ.__setitem__(k, str(prev))

if pytest is None: pytest = _types.SimpleNamespace(approx=_Approx, raises=_Raises)  # type: ignore[assignment]
class TestNeuroLabSuite(_unittest.TestCase): __test__ = False
def _bind_ut() -> None:
    for tname, tfn in list(globals().items()):
        if tname.startswith("test_") and callable(tfn):
            def _mk_test(_f=tfn, _p=tuple(_inspect.signature(tfn).parameters)):
                def _run(self: _unittest.TestCase) -> None:
                    _mp = _MonkeyPatch()
                    try:
                        with _tempfile.TemporaryDirectory(prefix="nl-ut-") as _td: _f(**{k: (Path(_td) if k == "tmp_path" else _mp) for k in _p if k in ("tmp_path", "monkeypatch")})
                    finally: _mp.undo()
                return _run
            setattr(TestNeuroLabSuite, tname, _mk_test())
_bind_ut()
