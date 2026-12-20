"""Local HTTP + SSE server for NeuroLab Studio (bound strictly to 127.0.0.1)."""

from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import mimetypes
import queue
import signal
import subprocess
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, unquote, urlparse

from .hub_bridge import _resolve_ingest_token
from .config import CACHE_DIR, DEFAULT_HOST, DEFAULT_PORT, PACKAGE_DIR, SESSIONS_DIR, WEB_DIR
from .experiments import generate_session_report, resolve_yamir_audio_file
from .runtime import NeuroLabRuntime

def _is_cgnat_ipv4(ip: object) -> bool:
    return isinstance(ip, ipaddress.IPv4Address) and (int(ip) >> 22) == ((100 << 2) | 1)

_TPL_EN = {
    "office_focus": ("Office Focus & Context Switching", "Silent continuous hourly-segmented recording during solo work and chat switching. Alerts fire only on BLE drop or contact loss."),
    "dmn_incubation": ("DMN · Thought Incubation", "Pick 1 question before starting. After a 2-minute calibration, lean back with eyes closed: upon sustained entry into alpha-theta rest, the local neural voice softly delivers your prompt."),
    "ab_intervention": ("A/B Intervention Check", "Baseline check (3-5 min) -> intervention tag (coffee, airing, breathwork, break, light) -> post-check (3-5 min) to compare deltas."),
}
_HYP_EN = {
    "hyp_frontal_theta_fatigue": ("Frontal theta as an early marker of cognitive fatigue before subjective drop", None, "Tested on 60-90 min solo work blocks with before/after clarity scores and non-destructive speech gating."),
    "hyp_dmn_alpha_theta_incubation": ("Spoken prompt delivery at alpha-theta rest onset enhances associative insights", None, "Rules engine waits for 20s of clean motionless contact during rising alpha/theta z-score and softly speaks the chosen prompt via local neural voice."),
    "hyp_context_switching_fnirs": ("Frequent chat switching elevates prefrontal fNIRS load and accelerates engagement decay", "Exploratory N-of-1 hypothesis + optical fNIRS in Muse S Athena", "Tracks frontal Theta rise (excluding Delta) across context switches and recovery speed after a short break."),
    "hyp_cyclic_sighing_reset": ("5 minutes of cyclic sighing after calls/chats relieves strain and restores clarity faster", None, "A/B protocol: 3 min baseline -> 5 min double inhale + long exhale -> 3 min post-check."),
    "hyp_microbreak_duration": ("A 2-minute stand-up gives a brief reset (~3-5 min), while >10 min screen-free rest sustains focus longer", None, "Compares a brief stand-up pause against a full 12-minute screen-free break during work blocks."),
    "hyp_co2_office_clarity": ("Rising CO2 and heat in a closed room shift EEG power and accelerate cognitive fog", None, "Tested via before/after room airing; pairs with ppm CO2 when a room air sensor is linked to YAMIR Hub."),
}
_STIM_EN = {
    "cyclic_sigh_5m": ("Cyclic Sighing (5 min)", "C4 · Balban 2023", "Double nasal inhale + long gentle exhale — rapid Beta strain reduction and Alpha recovery."),
    "alpha_reset_10m": ("Alpha Reset (10 min)", "NSDR / Alpha-Theta", "Eyes closed with soft pink ambient Web Audio for daytime tension relief."),
    "custom_media": ("Custom Audio / Video Stimulus", "N-of-1 trial", "Play any music, clip, or practice — NeuroLab logs start/end markers and compares before/after state."),
}
_RADAR_EN = {
    "rad_01_cyclic_sighing": ("Recovery Lever", "C4 · 1-mo RCT (Stanford)", "5 minutes of cyclic sighing reduces physiological arousal more effectively than mindfulness meditation", "Randomized controlled trial (NCT05304000) comparing three 5-min breathwork practices with mindfulness over 1 month; double-inhale cyclic sighing yielded greater positive affect gain (p < 0.05) and lower resting respiratory rate.", "In A/B mode: 3 min baseline -> 5 min cyclic sighing -> 3 min post-check comparing Beta/Theta and HR.", "Remote home practice without direct EEG measurement in the original study.", "", ("Remote 1-month Stanford RCT (NCT05304000) across 4 daily 5-min arms.", "Statistically greater positive mood increase (p < 0.05) and largest resting breathing-rate drop vs meditation.", "Fast 5-min autonomic down-regulation lever after dense calls without meditation training.", ["1. Open A/B Intervention Check and record 3 min baseline.", "2. Log #breath_sighing and run 5 min nasal double-inhale + slow mouth exhale.", "3. Record 3 min post-practice and compare Beta/Theta and engagement."], "Measured respiration, HR/HRV, and mood scales rather than EEG.")),
    "rad_02_microbreaks": ("Work Breaks", "C4 · Meta-analysis (N=2335)", "Micro-breaks under 10 minutes reliably restore vigor, whereas complex load requires >10 min", "Systematic review across 22 samples (N=2,335): short breaks boost vigor (d=0.36) and lower fatigue (d=0.35), while demanding cognitive tasks require pauses longer than 10 minutes.", "Compare a 2-min stand-up against a 12-min screen-free break on work blocks: how long does Beta focus hold afterward?", "Overall task performance gain is modest (d=0.16) and depends on break activity.", "", ("Random-effects meta-analysis of 19 studies / 22 samples (N=2,335) on short between-task pauses.", "Vigor d=0.36 (p<0.001), fatigue reduction d=-0.35 (p<0.001), performance d=0.16.", "Explains why a 2-minute stand-up gives only a brief focus rebound under heavy cognitive work.", ["1. In one 60-90 min block take only a 2-min stand-up (#break).", "2. In a matched block step away from screens and chats for 10-12 min.", "3. Compare sustained focus minutes before frontal Theta rises again."], "Scrolling chats during the break cancels recovery.")),
    "rad_03_muse_fatigue": ("Real-Time EEG", "C3 · mEEG Validation", "Mobile EEG detects cognitive fatigue objectively when subjective self-assessment lags", "Krigolson Lab tested mobile EEG across simulated night medical shifts: neural fatigue response declined by shift end while subjective fatigue ratings diverged from objective drop.", "Run 60-90 min work blocks with 1-5 clarity ratings and compare subjective feel against frontal Theta onset.", "Pre/post medical simulation; continuous office recording requires strict speech and motion gating.", "", ("Portable Muse-family mEEG assessment on medical trainees before and after simulated night shifts.", "Significant neural fatigue marker shift at shift end with weak correlation to self-report scales.", "Under high engagement or chat switching, subjective alertness often masks objective concentration decay.", ["1. Score subjective clarity (1-5) before and after an Office Focus block.", "2. Work 45-60 min logging context switches (#chat_switch).", "3. Check how many minutes Theta rose ahead of subjective fatigue."], "Requires non-destructive speech/blink gating during live work.")),
    "rad_04_dormio_incubation": ("DMN & Incubation", "C2 · MIT Pilot (N1)", "Targeted prompt delivery at sleep-onset border enhances creative associations", "MIT Media Lab (Dormio) delivered brief audio theme cues at the wake-to-N1 transition, increasing creative flexibility and semantic distance vs waking rest controls.", "Run 3 evening DMN sessions: set one strategic question, wait for the soft local neural voice in alpha-theta rest, and log associations immediately.", "Original protocol targeted N1 microsleep; waking alpha-theta relaxation is gentler and requires N-of-1 verification.", "What non-obvious link across my current projects is sitting in a blind spot right now?", ("MIT Targeted Dream Incubation study delivering audio theme cues at physiological N1 entry.", "Higher creative performance and broader semantic distance vs waking and unprompted controls.", "Controlled observation of the wake -> N1 transition via alpha/theta z-score without esotericism.", ["1. Select DMN · Thought Incubation and one open question.", "2. Choose local neural voice, preview volume/chime, and run 2-min calibration.", "3. Rest eyes closed; after prompt playback spend 2-3 min in free association and log notes."], "Waking alpha-theta relaxation produces a milder shift than full N1 sleep onset.")),
    "rad_05_co2_eeg": ("Indoor Air & EEG", "C2 · EEG Chamber (2026)", "Elevated CO2 and warmth shift EEG spectral power and slow cognitive tasks even under steady airflow", "24 participants performed Stroop and DMTS tasks in a climate chamber (500 vs 5000 ppm CO2; 22 vs 28 C) with continuous EEG; elevated CO2 and heat shifted EEG power before air felt stuffy.", "Pair NeuroLab Beta/Theta trends with room CO2 ppm in YAMIR Hub, or run before/after 10-min room airing A/B checks.", "Chamber contrast used 500 vs 5000 ppm; everyday 600-1400 ppm room swings require personal verification.", "", ("Within-subject chamber EEG study (N=24) crossing CO2 (500 vs 5000 ppm) and temperature (22 vs 28 C).", "Significant CO2 x temperature effect on EEG spectral power and cognitive comfort.", "Part of afternoon cognitive fog can stem from closed-window CO2 buildup rather than task difficulty.", ["1. Run 1-2 A/B checks before and after 10 min of room airing.", "2. Link room CO2 ppm and temperature via YAMIR Hub for longitudinal correlation."], "Everyday indoor CO2 swings (700-1500 ppm) are subtler than 5000 ppm chamber exposure.")),
    "rad_06_aperiodic_fatigue": ("Novel Biomarkers", "C2 · New Metric (2026)", "Frontal EEG 1/f aperiodic slope tracks cognitive fatigue via excitation/inhibition balance", "Across 119 participants, cognitive fatigue tracked with the frontal EEG aperiodic 1/f exponent (excitation/inhibition balance) beyond classic band ratios.", "Raw 256 Hz CSVs already allow offline frontal 1/f exponent tracking across accumulated sessions.", "Cross-sectional clinical cohorts (MS and Long COVID); everyday office generalizability remains exploratory.", "", ("Cross-sectional resting-EEG study (N=119) evaluating frontal 1/f aperiodic slope as an objective fatigue marker.", "Frontal E/I aperiodic exponent captured objective fatigue missed by standard questionnaires.", "Computed directly from saved 256 Hz AF7/AF8 raw EEG without extra hardware.", ["1. Accumulate regular 256 Hz sessions in NeuroLab.", "2. Compare frontal 1/f chi drift against classic Theta fatigue index across 5-10 sessions."], "Exploratory C2 transfer from clinical resting-state cohorts to healthy work blocks.")),
}
_PROMPT_EN = {
    "starter_bottleneck": ("Starter Focus", "Which single decision today gives the highest leverage without scattering across ten minor tasks?"),
    "starter_blindspot": ("Starter Focus", "What am I currently overlooking or postponing simply because the problem statement lacks clarity?"),
    "starter_simplify": ("Starter Focus", "What would the simplest version of the current system look like if everything non-essential were removed?"),
}
_STATE_EN = {
    "buffering": ("Buffering signal...", "Waiting 1-2 seconds for a steady headband buffer."),
    "artifact": ("Motion or weak contact", "Adjust the headband or hold still; raw recording continues without loss."),
    "speech_blink": ("Speech or blink detected", "Delta surge > 42% (speech/facial artifact); raw stream recorded, daytime index paused."),
    "dmn_rest": ("Calm rest (DMN)", "Alpha and Theta rose together with calm Beta — resting and free-association state."),
    "fatigue": ("Cognitive fog / fatigue rising", "Theta climbs while Beta drops — working concentration is softening."),
    "overload": ("High strain", "Elevated Beta and Gamma with suppressed Alpha (intense load or facial tension)."),
    "neutral": ("Steady working baseline", "Balanced rhythm profile without sharp drop or strain."),
}

def _resolve_req_lang(query: str, accept_lang: str, *, lenient: bool = False) -> str:
    qs = parse_qs(query, keep_blank_values=True)
    if "lang" in qs:
        if len(qs["lang"]) != 1:
            if lenient: return "ru"
            raise ValueError("Duplicate lang query parameter")
        v = qs["lang"][0].strip().lower()
        if v in ("en", "en-us", "en-gb"): return "en"
        if v in ("ru", "ru-ru"): return "ru"
        if lenient: return "ru"
        raise ValueError("Unsupported lang parameter")
    best_lang, best_q = "ru", -1.0
    for seg in (s.strip() for s in (accept_lang or "").split(",") if s.strip()):
        bits = [b.strip() for b in seg.split(";")]
        q = next((float(b[2:]) for b in bits[1:] if b.startswith("q=") and b[2:].replace(".", "", 1).isdigit()), 1.0)
        if q > best_q and bits[0].lower()[:2] in ("en", "ru"): best_lang, best_q = bits[0].lower()[:2], q
    return best_lang

def _localize_snapshot_en(snap: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(snap)
    if isinstance(c := out.get("connector"), dict):
        dn = str(c.get("device_name") or "")
        err = str(c.get("error") or "").replace("Симулятор: обрыв BLE-канала", "Simulator: BLE link dropped").replace("Проверь Bluetooth / питание ободка", "Check Bluetooth / headband power").replace("Требуется BrainFlow", "BrainFlow required").replace("Установленная версия BrainFlow не поддерживает", "Installed BrainFlow version does not support")
        out["connector"] = {**c, "device_name": "Disconnected" if dn == "Не подключено" else dn.replace("Симулятор Muse S Athena", "Muse S Athena Simulator"), "error": err or c.get("error")}
    if isinstance(d := out.get("dsp"), dict):
        sk, eng, fn = str(d.get("state_kind") or "neutral"), float(d.get("engagement_index") or 0.0), d.get("fnirs_load")
        lbl, rsn = ("Engaged focus", f"Active working Beta with calm Theta (engagement index {eng:.2f}){' · rising prefrontal fNIRS' if isinstance(fn, (int, float)) and fn > 0.5 else ''}.") if sk == "focus" else _STATE_EN.get(sk, ("Waiting to start", ""))
        out["dsp"] = {**d, "state_label": lbl, "state_reason": rsn}
    if isinstance(st := out.get("stimulus"), dict) and st.get("protocol_id") in _STIM_EN and st.get("protocol_id") != "custom_media":
        out["stimulus"] = {**st, "title": _STIM_EN[st["protocol_id"]][0]}
    if isinstance(tts := out.get("tts"), dict) and tts.get("error"):
        out["tts"] = {**tts, "error": str(tts["error"]).replace("Локальная модель Qwen недоступна", "Local Qwen model unavailable").replace("Синтезатор речи вернул пустое аудио", "Speech synthesizer returned empty audio")}
    if isinstance(evs := out.get("events"), list):
        out["events"] = [{**e, "reason": str(e.get("reason") or "").replace("Циклический вздох (5 мин)", "Cyclic Sighing (5 min)").replace("Альфа-перезагрузка (10 мин)", "Alpha Reset (10 min)").replace("Своё аудио / видео-воздействие", "Custom Audio / Video Stimulus").replace("Своя проба", "Custom stimulus").replace("Старт пробы:", "Stimulus started:").replace("Финиш пробы:", "Stimulus ended:").replace(" мин)", " min)").replace(" с)", " s)").replace("Первая минута прошла · закрой глаза на 1 минуту", "First minute complete · close your eyes for 1 minute").replace("Эффект Бергера подтверждён", "Berger effect confirmed").replace("Калибровка сохранена", "Calibration saved").replace("Взята база из ", "Reused baseline from ")} if isinstance(e, dict) and e.get("kind") != "tag" else e for e in evs]
    if isinstance(als := out.get("alerts"), list):
        out["alerts"] = [{**a, "title": str(a.get("title") or "").replace("Связь с Muse потеряна", "Muse connection lost").replace("Потерян контакт электродов", "Electrode contact lost"), "message": str(a.get("message") or "").replace("Проверь Bluetooth / питание ободка", "Check Bluetooth / headband power").replace("Поправь ободок на лбу / за ушами (более 45 с без чистого сигнала)", "Adjust headband on forehead / behind ears (>45s without clean signal)")} if isinstance(a, dict) else a for a in als]
    return out

def _localize_prompts_en(prompts: list[Any]) -> list[Any]:
    return [({**p, "source": _PROMPT_EN[p["id"]][0], "text": _PROMPT_EN[p["id"]][1]} if p.get("id") in _PROMPT_EN else ({**p, "source": "Note: " + str(p["source"])[9:]} if str(p.get("source") or "").startswith("Заметка: ") else dict(p))) if isinstance(p, dict) else p for p in (prompts or [])]

def _localize_en(state: Dict[str, Any]) -> Dict[str, Any]:
    out = {**state, "locale": "en"}
    out["templates"] = [{**t, "title": _TPL_EN[t["id"]][0], "description": _TPL_EN[t["id"]][1]} if isinstance(t, dict) and t.get("id") in _TPL_EN else t for t in out.get("templates") or []]
    out["hypotheses"] = [{**h, "title": _HYP_EN[h["id"]][0], "source": _HYP_EN[h["id"]][1] or h.get("source"), "notes": _HYP_EN[h["id"]][2]} if isinstance(h, dict) and h.get("id") in _HYP_EN else h for h in out.get("hypotheses") or []]
    out["stimulus_protocols"] = [({**s, "title": _STIM_EN[s["id"]][0], "badge": _STIM_EN[s["id"]][1], "description": _STIM_EN[s["id"]][2]} if s.get("id") in _STIM_EN else {**s, "title": s.get("title_en") or s.get("track_id") or s.get("title"), "badge": str(s.get("badge") or "").replace("Локальный трек", "Local track").replace("цикл", "cycle").replace(" с", " s"), "description": f"Local audio protocol: {s.get('title_en') or s.get('track_id')}."}) if isinstance(s, dict) else s for s in out.get("stimulus_protocols") or []]
    if isinstance(rd := out.get("radar_digest"), dict):
        out["radar_digest"] = {**rd, "title": "YAMIR Science Radar · Issue #1", "subtitle": "Brain rhythms, cognitive fatigue, resting thought incubation, and physiological focus levers", "items": [{**it, "category": (r := _RADAR_EN[it["id"]])[0], "evidence_badge": r[1], "title_ru": r[2], "summary_ru": r[3], "n_of_1_idea": r[4], "caveat_ru": r[5], "suggested_prompt": r[6], "digest_ru": {"what_they_did": r[7][0], "key_numbers": r[7][1], "why_it_matters": r[7][2], "self_test_steps": list(r[7][3]), "limits": r[7][4]}} if isinstance(it, dict) and it.get("id") in _RADAR_EN else it for it in rd.get("items") or []]}
    out["voice_providers"] = [({**v, "label": "Neural Voice · Soft (Qwen 0.6B)", "note": "Local Qwen 0.6B model, pre-rendered in 3-8s during calibration" if v.get("available") else "Local Qwen model not found; system voice fallback active"} if v.get("id") == "local_qwen_soft" else ({**v, "label": "System Voice · macOS Speech", "note": "Instant local synthesis without loading neural weights"} if v.get("id") == "macos_milena" else v)) if isinstance(v, dict) else v for v in out.get("voice_providers") or []]
    out["suggested_prompts"] = _localize_prompts_en(out.get("suggested_prompts") or [])
    if isinstance(pi := out.get("personal_insights"), dict):
        n_s, t_m, avg_c, lim = int(pi.get("session_count") or 0), pi.get("total_minutes", 0.0), pi.get("avg_clean_pct", 0.0), dict(pi.get("engine_limits") or {})
        lim["recent_tag_effects"] = [{**e, "window_label": str(e.get("window_label") or "").replace("м", "m")} if isinstance(e, dict) else e for e in (lim.get("recent_tag_effects") or [])]
        if n_s == 0:
            out["personal_insights"] = {**pi, "engine_limits": lim, "evidence": "C0" if pi.get("evidence") == "C0" else "C0 · no completed sessions yet", "watch_next": ["Record at least 1-2 work blocks of 45-60 minutes with a 2-minute calibration."] if pi.get("watch_next") else []}
        else:
            pos = [f"Channel stability: {n_s} sessions ({t_m} min total), {avg_c}% clean signal on average."] + ([f"Observed focus endurance: max continuous streak {float(lim['best_focus_streak_min']):.1f} min (high-strain up to {float(lim.get('max_overload_streak_min') or 0):.1f} min)."] if float(lim.get("best_focus_streak_min") or 0) > 0 else [])
            if len(pi.get("positives") or []) > len(pos): pos.append("Continuous blocks > 60 min record smoothly and roll over hourly segments without data loss.")
            out["personal_insights"] = {**pi, "engine_limits": lim, "evidence": f"C1-C2 · early observations across {n_s} sessions ({t_m} min)", "positives": pos, "negatives": ["Wearing the headband > 75 min straight reduces contact quality toward block end." if "75" in s else "2-min calibration was skipped in some sessions — individual fatigue thresholds are coarser without it." for s in (pi.get("negatives") or [])], "watch_next": ["Compare a 2-min stand-up against a 10-12 min screen-free break.", "Try 1-2 evening DMN sessions with the local neural voice ('Reuse today baseline' saves recalibration).", "Run the 2-min calibration once in the morning and reuse it across subsequent blocks."]}
    if isinstance(out.get("snapshot"), dict): out["snapshot"] = _localize_snapshot_en(out["snapshot"])
    return out


def compute_build_stamp() -> int:
    """Return max integer mtime across neurolab Python sources for stale-process detection."""
    latest = 0
    for py_file in PACKAGE_DIR.rglob("*.py"):
        try:
            mt = int(py_file.stat().st_mtime)
            if mt > latest:
                latest = mt
        except OSError:
            continue
    return latest


BUILD_STAMP = compute_build_stamp()


class NeuroLabHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address,
        RequestHandlerClass,
        runtime: NeuroLabRuntime,
        *,
        api_token: Optional[str] = None,
    ):
        self.runtime = runtime
        self.api_token = api_token
        super().__init__(server_address, RequestHandlerClass)


class NeuroLabHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def runtime(self) -> NeuroLabRuntime:
        return self.server.runtime  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console clean unless an error occurs
        return

    def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path, content_type: Optional[str] = None) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        data = path.read_bytes()
        ctype = content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_audio_range(self, path: Path, content_type: str, *, head_only: bool = False) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Audio track not found")
            return
        total = path.stat().st_size
        range_hdr = str(self.headers.get("Range") or "").strip()
        start = 0
        end = total - 1
        partial = False
        if range_hdr.startswith("bytes=") and total > 0:
            spec = range_hdr[len("bytes=") :].split(",")[0].strip()
            if "-" in spec:
                s_part, e_part = spec.split("-", 1)
                try:
                    if s_part == "" and e_part != "":
                        suffix = int(e_part)
                        if suffix <= 0:
                            raise ValueError("empty suffix")
                        start = max(0, total - suffix)
                        end = total - 1
                    else:
                        start = int(s_part)
                        end = int(e_part) if e_part != "" else total - 1
                    if start < 0 or start >= total or end < start:
                        raise ValueError("out of range")
                    end = min(end, total - 1)
                    partial = True
                except ValueError:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
        length = max(0, end - start + 1) if total > 0 else 0
        self.send_response(HTTPStatus.PARTIAL_CONTENT if partial else HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.end_headers()
        if head_only or length <= 0:
            return
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_HEAD(self) -> None:
        if not self._check_client_authorized():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/stimulus-audio/"):
            track_id = unquote(path[len("/api/stimulus-audio/") :]).strip()
            resolved = resolve_yamir_audio_file(track_id, self.runtime.audio_dir)
            if resolved is None:
                self.send_error(HTTPStatus.NOT_FOUND, "Audio track not found")
                return
            self._send_audio_range(resolved[0], resolved[1], head_only=True)
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 1024 * 1024))
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            raise ValueError(f"Invalid JSON body: {exc}") from exc

    def _check_client_authorized(self) -> bool:
        client_ip_str = str(self.client_address[0] if self.client_address else "")
        if client_ip_str in ("127.0.0.1", "::1", "localhost"):
            return True
        try:
            ip = ipaddress.ip_address(client_ip_str)
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden_client_ip"})
            return False
        if not (_is_cgnat_ipv4(ip)):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "non_cgnat_client_rejected"})
            return False
        expected = getattr(self.server, "api_token", None) or _resolve_ingest_token()
        if not expected:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "token_not_configured_on_mac"})
            return False
        auth_hdr = str(self.headers.get("Authorization") or "").strip()
        if not auth_hdr.startswith("Bearer "):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "bearer_token_required"})
            return False
        provided = auth_hdr[len("Bearer ") :].strip()
        if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "invalid_bearer_token"})
            return False
        return True

    def do_GET(self) -> None:
        if not self._check_client_authorized():
            return
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._send_file(WEB_DIR / "index.html", "text/html")
            return
        if path == "/styles.css":
            self._send_file(WEB_DIR / "styles.css", "text/css")
            return
        if path == "/app.js":
            self._send_file(WEB_DIR / "app.js", "application/javascript")
            return
        if path == "/living-sphere.js":
            self._send_file(WEB_DIR / "living-sphere.js", "application/javascript"); return
        if path == "/i18n.js":
            self._send_file(WEB_DIR / "i18n.js", "application/javascript"); return
        if path in ("/api/state", "/api/catalog"):
            try: lang = _resolve_req_lang(parsed.query, str(self.headers.get("Accept-Language") or ""))
            except ValueError as exc: self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)}); return
            st = self.runtime.catalog_state(); st["build_stamp"] = BUILD_STAMP; st["locale"] = lang
            self._send_json(HTTPStatus.OK, _localize_en(st) if lang == "en" else st); return
        if path == "/api/sessions":
            try: lang = _resolve_req_lang(parsed.query, str(self.headers.get("Accept-Language") or ""))
            except ValueError as exc: self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)}); return
            cat = _localize_en(self.runtime.catalog_state()) if lang == "en" else self.runtime.catalog_state()
            self._send_json(HTTPStatus.OK, {"ok": True, "locale": lang, "sessions": cat["recent_sessions"], "recent_sessions": cat["recent_sessions"], "personal_insights": cat["personal_insights"]}); return
        if path == "/api/stream":
            self._handle_sse()
            return
        if path.startswith("/api/stimulus-audio/"):
            track_id = unquote(path[len("/api/stimulus-audio/") :]).strip()
            resolved = resolve_yamir_audio_file(track_id, self.runtime.audio_dir)
            if resolved is None:
                self.send_error(HTTPStatus.NOT_FOUND, "Audio track not found")
                return
            self._send_audio_range(resolved[0], resolved[1])
            return
        if path.startswith("/api/audio/"):
            fname = Path(unquote(path[len("/api/audio/") :])).name
            wav = CACHE_DIR / fname
            self._send_file(wav, "audio/wav")
            return
        if path.startswith("/api/report/"):
            sid = Path(unquote(path[len("/api/report/") :])).name
            report = self.runtime.sessions_root / sid / "report.md"
            self._send_file(report, "text/markdown")
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def _handle_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        sub = self.runtime.subscribe()
        try:
            # Initial immediate snapshot
            sse_en = _resolve_req_lang(urlparse(self.path).query, str(self.headers.get("Accept-Language") or ""), lenient=True) == "en"
            init_payload = json.dumps(_localize_snapshot_en(self.runtime.build_snapshot()) if sse_en else self.runtime.build_snapshot(), ensure_ascii=False)
            self.wfile.write(f"data: {init_payload}\n\n".encode("utf-8"))
            self.wfile.flush()

            while True:
                try:
                    msg = sub.get(timeout=5.0)
                    encoded = json.dumps(_localize_snapshot_en(msg) if sse_en else msg, ensure_ascii=False)
                    self.wfile.write(f"data: {encoded}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.runtime.unsubscribe(sub)

    def do_POST(self) -> None:
        if not self._check_client_authorized():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json_body()
            if path == "/api/session/start":
                res = self.runtime.start_session(body)
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/session/stop":
                subj_after = body.get("subjective_after")
                if subj_after is not None:
                    subj_after = int(subj_after)
                res = self.runtime.stop_session(
                    subjective_after=subj_after,
                    reflection_note=body.get("reflection_note"),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/calibration/start":
                res = self.runtime.start_calibration(
                    open_sec=body.get("open_sec"),
                    closed_sec=body.get("closed_sec"),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/calibration/skip":
                res = self.runtime.skip_calibration()
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/calibration/reuse-today":
                res = self.runtime.reuse_today_baseline()
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/tag":
                tag = str(body.get("tag") or "note").strip()
                note = str(body.get("note") or "").strip()
                res = self.runtime.add_tag(tag, note)
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/tts/preview":
                res = self.runtime.preview_tts(
                    text=str(body.get("text") or ""),
                    provider=str(body.get("provider") or "local_qwen_soft"),
                    volume=float(body.get("volume", 0.55)),
                    speed=float(body.get("speed", 0.92)),
                    chime_enabled=bool(body.get("chime_enabled", True)),
                    play_on_mac=bool(body.get("play_on_mac", True)),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/prompts/suggest":
                self._send_json(
                    HTTPStatus.OK, {"prompts": _localize_prompts_en(self.runtime.prompts.suggest_three()) if _resolve_req_lang(parsed.query, str(self.headers.get("Accept-Language") or ""), lenient=True) == "en" else self.runtime.prompts.suggest_three()}
                )
                return
            if path == "/api/synthetic/mode":
                res = self.runtime.set_synthetic_mode(str(body.get("mode") or "normal"))
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/reconnect":
                res = self.runtime.manual_reconnect()
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/audio/guide":
                res = self.runtime.set_guide_settings(
                    mode=body.get("mode"),
                    volume=body.get("volume"),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/stimulus/start":
                res = self.runtime.start_stimulus(
                    str(body.get("protocol_id") or "cyclic_sigh_5m"),
                    duration_sec=body.get("duration_sec"),
                    label=body.get("label"),
                    media_url=body.get("media_url"),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/stimulus/stop":
                res = self.runtime.stop_stimulus(
                    reason=str(body.get("reason") or "manual")
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/bridge/flush":
                res = self.runtime.flush_hub_bridge()
                self._send_json(HTTPStatus.OK, res)
                return

            if path.startswith("/api/report/") and path.endswith("/build"):
                sid = Path(unquote(path[len("/api/report/") : -len("/build")])).name
                sdir = self.runtime.sessions_root / sid
                if not sdir.is_dir():
                    self.send_error(HTTPStatus.NOT_FOUND, "Session not found")
                    return
                rpath = generate_session_report(sdir)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "report_path": str(rpath),
                        "report_markdown": rpath.read_text(encoding="utf-8"),
                    },
                )
                return

            if path == "/api/shutdown":
                if self.runtime._running:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {"ok": False, "error": "Идёт активная запись — остановка отклонена"},
                    )
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "message": "Shutting down"})
                threading.Timer(0.15, self.server.shutdown).start()
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})


RESERVED_PORTS = {8765, 8787}


def create_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    runtime: Optional[NeuroLabRuntime] = None,
    *,
    api_token: Optional[str] = None,
) -> NeuroLabHTTPServer:
    rt = runtime or NeuroLabRuntime(sessions_root=SESSIONS_DIR)
    return NeuroLabHTTPServer((host, port), NeuroLabHandler, rt, api_token=api_token)


def bind_server_with_fallback(
    host: str = DEFAULT_HOST,
    preferred_port: int = DEFAULT_PORT,
    runtime: Optional[NeuroLabRuntime] = None,
    *,
    max_attempts: int = 21,
    api_token: Optional[str] = None,
) -> NeuroLabHTTPServer:
    """Bind to preferred_port, or pick the next free port skipping reserved ones."""
    rt = runtime or NeuroLabRuntime(sessions_root=SESSIONS_DIR)
    last_err: Optional[OSError] = None
    start_port = DEFAULT_PORT if preferred_port in RESERVED_PORTS else preferred_port
    for offset in range(max_attempts):
        candidate = start_port + offset
        if candidate in RESERVED_PORTS:
            continue
        try:
            return create_server(host=host, port=candidate, runtime=rt, api_token=api_token)
        except OSError as exc:
            last_err = exc
            continue
    raise RuntimeError(
        f"Не удалось занять свободный порт в диапазоне {start_port}..{start_port + max_attempts - 1}: {last_err}"
    )


def _open_browser_when_ready(url: str) -> None:
    def _runner() -> None:
        try:
            subprocess.run(["open", url], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    threading.Timer(0.25, _runner).start()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="NeuroLab Studio local server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open browser automatically only after binding succeeds",
    )
    args = parser.parse_args(argv)
    if args.host != DEFAULT_HOST:
        parser.error("Use 127.0.0.1 for the local NeuroLab studio")

    if args.port in RESERVED_PORTS:
        print(
            f"Порт {args.port} зарезервирован; используем {DEFAULT_PORT}.",
            file=sys.stderr,
        )
        args.port = DEFAULT_PORT

    runtime = NeuroLabRuntime(sessions_root=SESSIONS_DIR)
    bridge_st = runtime.hub_bridge_status(refresh=True)
    if bridge_st.get("queued_count", 0) > 0 and bridge_st.get("token_configured"):
        from .hub_bridge import flush_queue_async

        flush_queue_async(SESSIONS_DIR, on_complete=runtime._record_bridge_result)
    server = bind_server_with_fallback(
        host=args.host, preferred_port=args.port, runtime=runtime
    )

    def _shutdown_handler(signum, frame):
        runtime.stop_session()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown_handler)
    signal.signal(signal.SIGTERM, _shutdown_handler)

    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"
    print(f"NeuroLab Studio запущен: {url}", flush=True)
    if args.open:
        _open_browser_when_ready(url)
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        runtime.stop_session()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
