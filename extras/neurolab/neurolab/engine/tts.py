"""Voice synthesis with read-only Local Qwen 0.6B soft voice + macOS Milena fallback."""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import logging
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from ..config import (
    CACHE_DIR,
    LOCAL_QWEN_MODEL,
    LOCAL_QWEN_PYTHON,
    LOCAL_QWEN_REF,
    LOCAL_QWEN_WORKER,
)

log = logging.getLogger(__name__)


@dataclass
class RenderResult:
    wav_path: Path
    provider_used: str
    cached: bool
    duration_sec: float
    fallback_reason: Optional[str] = None


def qwen_available() -> bool:
    return (
        LOCAL_QWEN_PYTHON.is_file()
        and LOCAL_QWEN_WORKER.is_file()
        and (LOCAL_QWEN_MODEL / "model.safetensors").is_file()
        and LOCAL_QWEN_REF.is_file()
    )


def available_providers() -> List[Dict[str, Any]]:
    return [
        {
            "id": "local_qwen_soft",
            "label": "Нейро-голос · мягкий (Qwen 0.6B)",
            "available": qwen_available(),
            "note": (
                "Локальная модель Qwen 0.6B, пре-рендер за 3–8 с во время калибровки"
                if qwen_available()
                else "Модель Qwen не найдена, будет использована Милена"
            ),
        },
        {
            "id": "macos_milena",
            "label": "Милена · системный голос macOS",
            "available": True,
            "note": "Мгновенный локальный синтез без загрузки модели",
        },
    ]


def _read_wav_mono(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        raise ValueError(f"Unsupported sample width: {sampwidth}")
    pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32767.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    return pcm, rate


def _write_wav_mono(path: Path, samples: np.ndarray, sample_rate: int) -> float:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setparams((1, 2, int(sample_rate), 0, "NONE", "not compressed"))
        wf.writeframes(pcm.tobytes())
    return float(len(samples) / max(1, sample_rate))


def soft_master_audio(
    samples: np.ndarray,
    sample_rate: int,
    *,
    chime_enabled: bool = True,
    target_peak_db: float = -12.0,
) -> np.ndarray:
    """Apply calm fade-in/out, soft target loudness (-12 dBFS), and optional warm bell."""
    if len(samples) == 0:
        return samples

    audio = samples.astype(np.float32).copy()
    audio -= float(np.mean(audio))
    peak = float(np.max(np.abs(audio)))
    if peak > 1e-6:
        target_amp = 10.0 ** (target_peak_db / 20.0)
        audio = audio * (target_amp / peak)

    fade_in_n = min(len(audio) // 3, int(0.35 * sample_rate))
    fade_out_n = min(len(audio) // 3, int(0.25 * sample_rate))
    if fade_in_n > 1:
        ramp_in = 0.5 * (1.0 - np.cos(np.pi * np.arange(fade_in_n) / fade_in_n))
        audio[:fade_in_n] *= ramp_in.astype(np.float32)
    if fade_out_n > 1:
        ramp_out = 0.5 * (1.0 + np.cos(np.pi * np.arange(fade_out_n) / fade_out_n))
        audio[-fade_out_n:] *= ramp_out.astype(np.float32)

    if not chime_enabled:
        return audio

    # 0.9s gentle harmonic bell (432 Hz + 864 Hz) + 0.35s quiet breath before voice
    chime_n = int(0.9 * sample_rate)
    gap_n = int(0.35 * sample_rate)
    t = np.arange(chime_n, dtype=np.float32) / float(sample_rate)
    env = np.exp(-4.5 * t) * (1.0 - np.exp(-35.0 * t))
    bell = 0.065 * env * (
        0.75 * np.sin(2 * np.pi * 432.0 * t) + 0.25 * np.sin(2 * np.pi * 648.0 * t)
    )
    silence = np.zeros(gap_n, dtype=np.float32)
    return np.concatenate([bell.astype(np.float32), silence, audio])


GUIDE_PHRASES: Dict[str, str] = {
    "cal_start": "Начинаем калибровку. Смотри спокойно прямо перед собой одну минуту.",
    "cal_eyes_closed": "Первая минута прошла. Мягко закрой глаза и просто расслабься на одну минуту.",
    "cal_done": "Калибровка завершена. Можно спокойно открыть глаза.",
    "stimulus_done": "Проба завершена.",
}


def render_cue_wav(
    cue_id: str,
    cache_dir: Path = CACHE_DIR,
    sample_rate: int = 24000,
) -> Path:
    """Synthesize and cache soft harmonic chime cues (-12 dBFS peak)."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(c for c in cue_id if c.isalnum() or c == "_") or "cal_start"
    out_path = cache_dir / f"cue_{safe_id}_v1.wav"
    if out_path.is_file() and out_path.stat().st_size > 44:
        return out_path

    def _bell(freqs: List[tuple[float, float]], dur: float, decay: float = 4.2) -> np.ndarray:
        n = max(1, int(dur * sample_rate))
        t = np.arange(n, dtype=np.float32) / float(sample_rate)
        env = np.exp(-decay * t) * (1.0 - np.exp(-40.0 * t))
        sig = np.zeros(n, dtype=np.float32)
        for freq, amp in freqs:
            sig += amp * np.sin(2.0 * np.pi * freq * t)
        sig *= env
        fade_out = min(n // 4, int(0.15 * sample_rate))
        if fade_out > 1:
            ramp = 0.5 * (1.0 + np.cos(np.pi * np.arange(fade_out) / fade_out))
            sig[-fade_out:] *= ramp.astype(np.float32)
        return sig

    if safe_id == "cal_eyes_closed":
        n1 = _bell([(432.0, 0.75), (648.0, 0.25)], 0.65, decay=5.0)
        gap = np.zeros(int(0.12 * sample_rate), dtype=np.float32)
        n2 = _bell([(540.0, 0.78), (810.0, 0.22)], 0.78, decay=4.5)
        raw = np.concatenate([n1, gap, n2])
    elif safe_id == "cal_done":
        raw = _bell([(432.0, 0.50), (540.0, 0.30), (648.0, 0.20)], 1.45, decay=3.0)
    elif safe_id == "stimulus_done":
        raw = _bell([(528.0, 0.72), (792.0, 0.28)], 1.0, decay=3.8)
    else:
        raw = _bell([(432.0, 0.75), (648.0, 0.25)], 0.85, decay=4.2)

    peak = float(np.max(np.abs(raw))) if len(raw) else 0.0
    if peak > 1e-6:
        target_amp = 10.0 ** (-12.0 / 20.0)
        raw = raw * (target_amp / peak)
    _write_wav_mono(out_path, raw, sample_rate)
    return out_path


class VoiceSynthesizer:
    """Renders, caches, and softly plays prompt utterances with local disk cache."""

    def __init__(self, *, cache_dir: Path = CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._render_lock = threading.Lock()
        self._play_lock = threading.RLock()
        self._active_player: Optional[subprocess.Popen] = None

    def _cache_key(
        self, text: str, provider: str, chime_enabled: bool, speed: float
    ) -> str:
        payload = json.dumps(
            {
                "text": text.strip(),
                "provider": provider,
                "chime": bool(chime_enabled),
                "speed": round(speed, 2),
                "v": 1,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def _render_via_local_qwen(self, text: str, out_raw_wav: Path, timeout_sec: float = 90.0) -> None:
        req = json.dumps(
            {"id": "neurolab-1", "text": text.strip(), "ref": "clean", "stream": False},
            ensure_ascii=False,
        )
        proc = subprocess.run(
            [
                str(LOCAL_QWEN_PYTHON),
                str(LOCAL_QWEN_WORKER),
                str(LOCAL_QWEN_MODEL),
                str(LOCAL_QWEN_REF),
            ],
            input=req + "\n",
            text=True,
            capture_output=True,
            timeout=timeout_sec,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Local Qwen exited {proc.returncode}: {proc.stderr.strip()[:240]}"
            )
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            if data.get("failed"):
                raise RuntimeError("Local Qwen worker reported synthesis failure")
            if "wave" in data:
                out_raw_wav.write_bytes(base64.b64decode(data["wave"]))
                return
        raise RuntimeError("Local Qwen worker returned no wave payload")

    def _render_via_milena(self, text: str, out_raw_wav: Path, *, speed: float = 0.9) -> None:
        tone = lambda: _write_wav_mono(out_raw_wav, 0.1 * np.sin(2.0 * np.pi * 432.0 * (np.arange(14400, dtype=np.float32) / 24000.0)), 24000)
        if shutil.which("say") is None or shutil.which("afconvert") is None: tone(); return
        wpm = max(110, min(210, int(round(165 * speed))))
        with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as tmp: aiff_path = Path(tmp.name)
        try:
            p1 = subprocess.run(["say", "-v", "Milena", "-r", str(wpm), "-o", str(aiff_path), text.strip()], capture_output=True, text=True, timeout=30, check=False)
            p2 = subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@24000", "-c", "1", str(aiff_path), str(out_raw_wav)], capture_output=True, text=True, timeout=20, check=False) if p1.returncode == 0 else p1
            if p1.returncode != 0 or p2.returncode != 0 or not out_raw_wav.is_file() or out_raw_wav.stat().st_size <= 44 or len(_read_wav_mono(out_raw_wav)[0]) == 0: tone()
        except Exception: tone()
        finally: aiff_path.unlink(missing_ok=True)

    def render(
        self,
        text: str,
        *,
        provider: str = "local_qwen_soft",
        chime_enabled: bool = True,
        speed: float = 0.92,
    ) -> RenderResult:
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("Текст вопроса не может быть пустым")

        chosen = provider if provider in ("local_qwen_soft", "macos_milena") else "macos_milena"
        key = self._cache_key(clean_text, chosen, chime_enabled, speed)
        cached_wav = self.cache_dir / f"{chosen}_{key}.wav"
        if cached_wav.is_file() and cached_wav.stat().st_size > 44:
            pcm, sr = _read_wav_mono(cached_wav)
            return RenderResult(
                wav_path=cached_wav,
                provider_used=chosen,
                cached=True,
                duration_sec=round(len(pcm) / max(1, sr), 2),
            )

        with self._render_lock:
            if cached_wav.is_file() and cached_wav.stat().st_size > 44:
                pcm, sr = _read_wav_mono(cached_wav)
                return RenderResult(
                    wav_path=cached_wav,
                    provider_used=chosen,
                    cached=True,
                    duration_sec=round(len(pcm) / max(1, sr), 2),
                )

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                raw_wav = Path(tmp.name)

            fallback_reason: Optional[str] = None
            actual_provider = chosen
            try:
                if chosen == "local_qwen_soft":
                    if not qwen_available():
                        raise RuntimeError("Локальная модель Qwen недоступна")
                    try:
                        self._render_via_local_qwen(clean_text, raw_wav)
                    except Exception as exc:
                        fallback_reason = str(exc)
                        log.warning("Local Qwen failed, falling back to Milena: %s", exc)
                        actual_provider = "macos_milena"
                        self._render_via_milena(clean_text, raw_wav, speed=speed)
                else:
                    self._render_via_milena(clean_text, raw_wav, speed=speed)

                pcm, sr = _read_wav_mono(raw_wav)
                if len(pcm) == 0:
                    raise RuntimeError("Синтезатор речи вернул пустое аудио")
                mastered = soft_master_audio(pcm, sr, chime_enabled=chime_enabled)
                final_path = (
                    cached_wav
                    if actual_provider == chosen
                    else self.cache_dir
                    / f"{actual_provider}_{self._cache_key(clean_text, actual_provider, chime_enabled, speed)}.wav"
                )
                duration = _write_wav_mono(final_path, mastered, sr)
                return RenderResult(
                    wav_path=final_path,
                    provider_used=actual_provider,
                    cached=False,
                    duration_sec=round(duration, 2),
                    fallback_reason=fallback_reason,
                )
            finally:
                raw_wav.unlink(missing_ok=True)

    def _stop_playback_unlocked(self) -> None:
        if self._active_player is not None and self._active_player.poll() is None:
            try:
                self._active_player.terminate()
            except Exception:
                pass
        self._active_player = None

    def play_wav(self, wav_path: Path, *, volume: float = 0.55, speed: float = 1.0) -> None:
        if not wav_path.is_file():
            raise FileNotFoundError(f"Audio file not found: {wav_path}")
        vol = max(0.05, min(1.0, float(volume)))
        rate = max(0.7, min(1.3, float(speed)))
        with self._play_lock:
            self._stop_playback_unlocked()
            self._active_player = subprocess.Popen(
                ["afplay", "-v", f"{vol:.2f}", "-r", f"{rate:.2f}", str(wav_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    def stop_playback(self) -> None:
        with self._play_lock:
            self._stop_playback_unlocked()

    def play_guide_cue(
        self,
        cue_id: str,
        *,
        mode: str = "yamir_voice",
        volume: float = 0.55,
        play_on_mac: bool = True,
    ) -> Dict[str, Any]:
        """Play a calm chime/voice cue for blindfolded calibration or stimulus completion."""
        if mode == "off":
            return {"played": False, "cue_id": cue_id, "mode": "off"}

        wav_path: Optional[Path] = None
        provider_used = "chime"
        fallback_reason: Optional[str] = None
        phrase = GUIDE_PHRASES.get(cue_id)

        if mode in ("yamir_voice", "local_qwen_soft") and phrase:
            target_provider = "macos_milena" if mode == "yamir_voice" else "local_qwen_soft"
            try:
                res = self.render(
                    phrase,
                    provider=target_provider,
                    chime_enabled=True,
                    speed=0.92,
                )
                wav_path = res.wav_path
                provider_used = res.provider_used
                fallback_reason = res.fallback_reason
            except Exception as exc:
                fallback_reason = str(exc)
                log.warning("Guide voice failed for %s (%s); using chime", cue_id, exc)

        if wav_path is None:
            wav_path = render_cue_wav(cue_id, cache_dir=self.cache_dir)

        played = False
        if play_on_mac:
            try:
                self.play_wav(wav_path, volume=volume, speed=1.0)
                played = True
            except Exception as exc:
                fallback_reason = str(exc)

        return {
            "played": played,
            "cue_id": cue_id,
            "mode": mode,
            "provider_used": provider_used,
            "wav_name": wav_path.name,
            "audio_url": f"/api/audio/{wav_path.name}",
            "fallback_reason": fallback_reason,
        }
