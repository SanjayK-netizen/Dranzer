"""User-controlled voice engine for BLACK DRANZER (push-to-talk STT and TTS).

Supports:
- Push-to-talk microphone capture via `sounddevice` (never records continuously).
- Speech-to-text via `SpeechRecognition`.
- Neural British JARVIS voice (`en-GB-RyanNeural`) via `edge-tts` with automatic
  fallback to offline Windows SAPI5 (`pyttsx3`).
- Instant mute & stop controls plus live normalized waveform levels (`0.0`–`1.0`).
"""

from __future__ import annotations

import asyncio
import ctypes
import math
import os
import re
import tempfile
import threading
import time
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16000
SAMPLE_WIDTH_BYTES = 2
CHANNELS = 1
CHUNK_FRAMES = 1024

DEFAULT_EDGE_VOICE = "en-GB-RyanNeural"

LevelCallback = Callable[[float], None]
AudioVerifier = Callable[[bytes, int], bool]

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
_MD_SYMBOL_RE = re.compile(r"[`*_~#>]+")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_text_for_speech(text: str) -> str:
    """Strip markdown formatting so responses sound natural when spoken aloud."""
    if not text:
        return ""
    cleaned = _MD_CODE_BLOCK_RE.sub(" (code omitted) ", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _MD_SYMBOL_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def compute_pcm_rms_level(pcm_bytes: bytes) -> float:
    """Compute a normalized amplitude level in `[0.0, 1.0]` from 16-bit PCM bytes."""
    if len(pcm_bytes) < 2:
        return 0.0
    samples = array("h")
    usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
    samples.frombytes(pcm_bytes[:usable])
    if not samples:
        return 0.0
    mean_sq = sum(s * s for s in samples) / len(samples)
    rms = math.sqrt(mean_sq) / 32768.0
    return max(0.0, min(1.0, rms * 4.0))


@dataclass(frozen=True)
class ListenResult:
    ok: bool
    text: str
    error: str | None = None
    cancelled: bool = False


@dataclass(frozen=True)
class SpeakResult:
    ok: bool
    text: str
    muted: bool = False
    stopped: bool = False
    error: str | None = None
    backend: str = "sapi5"


class VoiceEngine:
    """Push-to-talk speech-to-text and interruptible text-to-speech engine."""

    def __init__(
        self,
        *,
        language: str = "en-US",
        tts_engine: str = "edge",
        tts_voice: str = DEFAULT_EDGE_VOICE,
        speech_rate: int = 185,
        volume: float = 0.9,
        muted: bool = False,
        silence_threshold: float = 0.06,
        silence_timeout_seconds: float = 1.8,
        max_listen_seconds: float = 12.0,
        on_level: LevelCallback | None = None,
        recorder_fn: Callable[..., bytes] | None = None,
        transcriber_fn: Callable[[bytes, int], str] | None = None,
        audio_verifier: AudioVerifier | None = None,
        tts_factory: Callable[[], Any] | None = None,
        edge_speaker_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.language = language
        self.tts_engine = (tts_engine or "edge").strip().lower()
        self.tts_voice = (tts_voice or DEFAULT_EDGE_VOICE).strip()
        self.speech_rate = max(100, min(300, int(speech_rate)))
        self.volume = max(0.0, min(1.0, float(volume)))
        self.silence_threshold = max(0.01, min(0.5, float(silence_threshold)))
        self.silence_timeout_seconds = max(0.6, float(silence_timeout_seconds))
        self.max_listen_seconds = max(2.0, min(60.0, float(max_listen_seconds)))

        self._muted = bool(muted)
        self._on_level = on_level
        self._recorder_fn = recorder_fn
        self._transcriber_fn = transcriber_fn
        self._audio_verifier = audio_verifier
        self._tts_factory = tts_factory
        self._edge_speaker_fn = edge_speaker_fn

        self._state_lock = threading.RLock()
        self._speak_lock = threading.Lock()
        self._stop_listen_event = threading.Event()
        self._stop_speak_event = threading.Event()
        self._is_listening = False
        self._is_speaking = False

    # ------------------------------------------------------------------
    # State & controls
    # ------------------------------------------------------------------

    @property
    def muted(self) -> bool:
        with self._state_lock:
            return self._muted

    def set_muted(self, muted: bool) -> bool:
        with self._state_lock:
            self._muted = bool(muted)
        if muted:
            self.stop_speaking()
        return self._muted

    def toggle_mute(self) -> bool:
        return self.set_muted(not self.muted)

    def set_voice_style(self, voice_id: str) -> None:
        """Switch between Edge Neural voice IDs and offline `'sapi5'`."""
        cleaned = (voice_id or "").strip()
        if cleaned.lower() == "sapi5":
            self.tts_engine = "sapi5"
        elif cleaned:
            self.tts_engine = "edge"
            self.tts_voice = cleaned

    @property
    def is_listening(self) -> bool:
        with self._state_lock:
            return self._is_listening

    @property
    def is_speaking(self) -> bool:
        with self._state_lock:
            return self._is_speaking

    def set_level_callback(self, callback: LevelCallback | None) -> None:
        self._on_level = callback

    def stop_listening(self) -> None:
        self._stop_listen_event.set()

    def stop_speaking(self) -> None:
        self._stop_speak_event.set()

    def shutdown(self) -> None:
        self.stop_listening()
        self.stop_speaking()
        self._emit_level(0.0)

    def _emit_level(self, level: float) -> None:
        if self._on_level is not None:
            try:
                self._on_level(max(0.0, min(1.0, float(level))))
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Microphone capture & Speech-to-Text
    # ------------------------------------------------------------------

    def _record_pcm_sounddevice(self) -> bytes:
        import sounddevice as sd

        frames: list[bytes] = []
        started_at = time.monotonic()
        speech_detected = False
        last_voice_at = started_at

        with sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=CHUNK_FRAMES,
        ) as stream:
            while not self._stop_listen_event.is_set():
                if (time.monotonic() - started_at) >= self.max_listen_seconds:
                    break
                data, _overflowed = stream.read(CHUNK_FRAMES)
                chunk = bytes(data)
                if not chunk:
                    continue
                frames.append(chunk)
                level = compute_pcm_rms_level(chunk)
                self._emit_level(level)

                now = time.monotonic()
                if level >= self.silence_threshold:
                    speech_detected = True
                    last_voice_at = now
                elif speech_detected and (now - last_voice_at) >= self.silence_timeout_seconds:
                    break

        return b"".join(frames)

    def _transcribe_google(self, pcm_bytes: bytes, sample_rate: int) -> str:
        import speech_recognition as sr

        recognizer = sr.Recognizer()
        audio_data = sr.AudioData(pcm_bytes, sample_rate, SAMPLE_WIDTH_BYTES)
        return recognizer.recognize_google(audio_data, language=self.language)

    def listen_once(self) -> ListenResult:
        with self._state_lock:
            if self._is_listening:
                return ListenResult(ok=False, text="", error="Already listening for voice input.")
            self._is_listening = True
            self._stop_listen_event.clear()

        try:
            recorder = self._recorder_fn or self._record_pcm_sounddevice
            pcm_bytes = recorder()
            cancelled = self._stop_listen_event.is_set()
            self._emit_level(0.0)

            if not pcm_bytes:
                return ListenResult(
                    ok=False,
                    text="",
                    cancelled=cancelled,
                    error="No audio was captured from the microphone." if not cancelled else None,
                )

            if self._audio_verifier is not None and not self._audio_verifier(pcm_bytes, SAMPLE_RATE):
                return ListenResult(
                    ok=False,
                    text="",
                    error="Voice verification did not match the enrolled profile; audio was not sent for transcription.",
                )

            transcriber = self._transcriber_fn or self._transcribe_google
            transcript = (transcriber(pcm_bytes, SAMPLE_RATE) or "").strip()
            if not transcript:
                return ListenResult(
                    ok=False,
                    text="",
                    cancelled=cancelled,
                    error="No clear speech was detected. Please try again.",
                )
            return ListenResult(ok=True, text=transcript, cancelled=cancelled)
        except Exception as exc:
            exc_name = type(exc).__name__
            if exc_name == "UnknownValueError":
                return ListenResult(
                    ok=False,
                    text="",
                    error="Could not understand the audio. Please speak clearly and try again.",
                )
            if exc_name == "RequestError":
                return ListenResult(
                    ok=False,
                    text="",
                    error="Speech recognition service is unavailable. Check your internet connection.",
                )
            if exc_name == "PortAudioError":
                return ListenResult(
                    ok=False,
                    text="",
                    error="Microphone error. Verify a working microphone is connected and permitted.",
                )
            return ListenResult(ok=False, text="", error=f"Voice capture failed: {exc}")
        finally:
            self._emit_level(0.0)
            with self._state_lock:
                self._is_listening = False

    # ------------------------------------------------------------------
    # Neural Edge-TTS playback (with instant stop on Windows MCI)
    # ------------------------------------------------------------------

    def _speak_edge_tts(self, spoken_text: str) -> tuple[bool, bool]:
        """Synthesize via Edge Neural TTS and play on Windows MCI.

        Returns `(succeeded, stopped_by_user)`. Raises or returns `(False, False)`
        when offline so the caller falls back smoothly to Windows SAPI5.
        """
        if self._edge_speaker_fn is not None:
            ok = self._edge_speaker_fn(spoken_text)
            return ok, self._stop_speak_event.is_set()

        if os.name != "nt":
            return False, False

        import edge_tts

        tmp_path: Path | None = None
        alias = f"dranzer_tts_{threading.get_ident()}"
        winmm = ctypes.windll.winmm

        def _mci(cmd: str) -> int:
            buf = ctypes.create_unicode_buffer(256)
            return int(winmm.mciSendStringW(cmd, buf, 255, 0))

        def _mci_status(cmd: str) -> str:
            buf = ctypes.create_unicode_buffer(256)
            winmm.mciSendStringW(cmd, buf, 255, 0)
            return buf.value.strip().lower()

        try:
            fd, raw_name = tempfile.mkstemp(prefix="dranzer_tts_", suffix=".mp3")
            os.close(fd)
            tmp_path = Path(raw_name)

            async def _synthesize() -> None:
                comm = edge_tts.Communicate(spoken_text, self.tts_voice)
                await comm.save(str(tmp_path))

            asyncio.run(_synthesize())
            if self._stop_speak_event.is_set() or self.muted:
                return True, True

            if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                return False, False

            if _mci(f'open "{tmp_path}" type mpegvideo alias {alias}') != 0:
                return False, False

            vol_1000 = int(self.volume * 1000)
            _mci(f"setaudio {alias} volume to {vol_1000}")
            if _mci(f"play {alias}") != 0:
                _mci(f"close {alias}")
                return False, False

            stopped = False
            tick = 0
            while True:
                if self._stop_speak_event.is_set() or self.muted:
                    _mci(f"stop {alias}")
                    stopped = True
                    break
                mode = _mci_status(f"status {alias} mode")
                if mode != "playing":
                    break
                pulse = 0.28 + 0.36 * abs(math.sin(tick * 0.44))
                self._emit_level(pulse)
                tick += 1
                time.sleep(0.03)

            _mci(f"close {alias}")
            return True, stopped
        except Exception:
            try:
                _mci(f"close {alias}")
            except Exception:
                pass
            return False, False
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Offline Windows SAPI5 (pyttsx3)
    # ------------------------------------------------------------------

    def _create_tts_engine(self) -> Any:
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", self.speech_rate)
        engine.setProperty("volume", self.volume)
        return engine

    def speak(self, text: str) -> SpeakResult:
        """Speak text aloud using Edge Neural TTS with automatic SAPI5 fallback."""
        spoken_text = clean_text_for_speech(text)
        if not spoken_text:
            return SpeakResult(ok=False, text="", error="Nothing to speak.")

        if self.muted:
            return SpeakResult(ok=True, text=spoken_text, muted=True)

        with self._speak_lock:
            self._stop_speak_event.clear()
            with self._state_lock:
                self._is_speaking = True

            engine = None
            com_initialized = False
            stopped = False
            try:
                # 1. Try neural Edge-TTS when selected (and no injected SAPI5 factory overrides it).
                use_edge = self.tts_engine == "edge" and (
                    self._edge_speaker_fn is not None or self._tts_factory is None
                )
                if use_edge:
                    edge_ok, edge_stopped = self._speak_edge_tts(spoken_text)
                    if edge_ok:
                        return SpeakResult(
                            ok=True,
                            text=spoken_text,
                            stopped=edge_stopped,
                            backend="edge",
                        )
                    if self._stop_speak_event.is_set() or self.muted:
                        return SpeakResult(
                            ok=True,
                            text=spoken_text,
                            stopped=True,
                            backend="edge",
                        )

                # 2. Offline fallback: Windows SAPI5 via pyttsx3.
                try:
                    import pythoncom

                    pythoncom.CoInitialize()
                    com_initialized = True
                except Exception:
                    com_initialized = False

                factory = self._tts_factory or self._create_tts_engine
                engine = factory()
                engine.say(spoken_text)
                if hasattr(engine, "startLoop") and hasattr(engine, "iterate"):
                    engine.startLoop(False)
                    tick = 0
                    while engine.isBusy():
                        if self._stop_speak_event.is_set() or self.muted:
                            engine.stop()
                            stopped = True
                            break
                        engine.iterate()
                        pulse = 0.28 + 0.32 * abs(math.sin(tick * 0.42))
                        self._emit_level(pulse)
                        tick += 1
                        time.sleep(0.03)
                    engine.endLoop()
                else:
                    if self._stop_speak_event.is_set() or self.muted:
                        stopped = True
                    else:
                        engine.runAndWait()

                return SpeakResult(ok=True, text=spoken_text, stopped=stopped, backend="sapi5")
            except Exception as exc:
                return SpeakResult(
                    ok=False,
                    text=spoken_text,
                    error=f"Text-to-speech failed: {exc}",
                    backend="sapi5",
                )
            finally:
                self._emit_level(0.0)
                with self._state_lock:
                    self._is_speaking = False
                if engine is not None:
                    try:
                        engine.stop()
                    except Exception:
                        pass
                if com_initialized:
                    try:
                        import pythoncom

                        pythoncom.CoUninitialize()
                    except Exception:
                        pass
