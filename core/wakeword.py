"""Opt-in offline wake-word detector ("Dranzer veliya vaaaa") using Vosk.

Privacy guarantee:
- Disabled by default. The microphone is opened ONLY after the user explicitly
  enables wake-word detection via `start()`, and closes immediately on `stop()`.
- Uses a local offline Vosk model (`assets/models/vosk-model-small-en-us-0.15/`),
  so zero audio ever leaves the computer while waiting for the wake word.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path

from core.config import PROJECT_ROOT

DEFAULT_VOSK_MODEL_DIR = PROJECT_ROOT / "assets" / "models" / "vosk-model-small-en-us-0.15"
DEFAULT_WAKE_WORD = "dranzer veliya vaaaa"
SAMPLE_RATE = 16000
BLOCK_SIZE = 4000
AudioVerifier = Callable[[bytes, int], bool]


def _normalize_wake_tokens(text: str) -> list[str]:
    """Split text into lowercase tokens, stripping punctuation and collapsing stretched letters."""
    tokens: list[str] = []
    for raw in (text or "").split():
        cleaned = raw.strip(".,!?;:\"'()[]{}").lower()
        if not cleaned:
            continue
        tokens.append(re.sub(r"([a-z])\1+", r"\1", cleaned))
    return tokens


def text_contains_wake_word(text: str, wake_word: str = DEFAULT_WAKE_WORD) -> bool:
    """Return True if the wake word/phrase appears as contiguous standalone tokens."""
    target = _normalize_wake_tokens(wake_word)
    if not target:
        return False
    tokens = _normalize_wake_tokens(text)
    span = len(target)
    if span > len(tokens):
        return False
    return any(tokens[i : i + span] == target for i in range(len(tokens) - span + 1))


def text_is_exact_wake_word(text: str, wake_word: str) -> bool:
    """Return True only when recognition matches the exact wake word/phrase."""
    target = _normalize_wake_tokens(wake_word)
    if not target:
        return False
    return _normalize_wake_tokens(text) == target


class WakeWordListener:
    """Background opt-in offline wake-word listener for BLACK DRANZER."""

    def __init__(
        self,
        *,
        wake_word: str = DEFAULT_WAKE_WORD,
        aliases: Sequence[str] = (),
        model_dir: Path | str | None = None,
        on_detected: Callable[[], None] | None = None,
        audio_verifier: AudioVerifier | None = None,
        is_paused_fn: Callable[[], bool] | None = None,
        cooldown_seconds: float = 2.5,
    ) -> None:
        self.wake_word = wake_word.strip().lower() or DEFAULT_WAKE_WORD
        self.wake_words = tuple(
            dict.fromkeys(
                word.strip().lower()
                for word in (self.wake_word, *aliases)
                if word.strip()
            )
        )
        self.model_dir = Path(model_dir) if model_dir is not None else DEFAULT_VOSK_MODEL_DIR
        self._on_detected = on_detected
        self._audio_verifier = audio_verifier
        self._is_paused_fn = is_paused_fn
        self.cooldown_seconds = max(0.5, float(cooldown_seconds))

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._last_error: str | None = None

    @property
    def is_model_available(self) -> bool:
        """Return True if the local Vosk model directory exists."""
        return self.model_dir.is_dir() and any(self.model_dir.iterdir())

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def start(self) -> tuple[bool, str]:
        """Start listening offline for the wake word. Returns `(ok, message)`."""
        if self.is_running:
            return True, f"Wake word '{self.wake_word.upper()}' is already active."
        if not self.is_model_available:
            msg = (
                f"Offline Vosk model not found at '{self.model_dir}'. "
                "Download vosk-model-small-en-us-0.15 into assets/models/ to enable the wake word."
            )
            self._last_error = msg
            return False, msg

        self._last_error = None
        self._stop_event.clear()
        with self._lock:
            self._thread = threading.Thread(target=self._run_loop, name="dranzer-wakeword", daemon=True)
            self._thread.start()
        return True, f"Offline wake words enabled: {', '.join(word.upper() for word in self.wake_words)}."

    def stop(self) -> None:
        """Stop wake-word listening and release the microphone immediately."""
        self._stop_event.set()
        with self._lock:
            thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            self._thread = None

    def _run_loop(self) -> None:
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(0)  # Temporary diagnostic logging for Task 3 wake-phrase check
            model = Model(str(self.model_dir))
            grammar = json.dumps([*self.wake_words, "[unk]"])
            recognizer = KaldiRecognizer(model, SAMPLE_RATE, grammar)
            audio_buffer: deque[bytes] = deque(maxlen=12)
            last_trigger = 0.0

            with sd.RawInputStream(
                samplerate=SAMPLE_RATE,
                blocksize=BLOCK_SIZE,
                dtype="int16",
                channels=1,
            ) as stream:
                while not self._stop_event.is_set():
                    data, _overflow = stream.read(BLOCK_SIZE)
                    chunk = bytes(data)
                    if not chunk:
                        continue
                    if self._is_paused_fn is not None and self._is_paused_fn():
                        recognizer.Reset()
                        audio_buffer.clear()
                        continue
                    audio_buffer.append(chunk)
                    detected = False
                    if recognizer.AcceptWaveform(chunk):
                        payload = json.loads(recognizer.Result() or "{}")
                        detected = any(
                            text_is_exact_wake_word(payload.get("text", ""), word)
                            for word in self.wake_words
                        )
                    else:
                        partial = json.loads(recognizer.PartialResult() or "{}")
                        detected = any(
                            text_is_exact_wake_word(partial.get("partial", ""), word)
                            for word in self.wake_words
                        )

                    if detected:
                        if self._audio_verifier is not None:
                            try:
                                if not self._audio_verifier(b"".join(audio_buffer), SAMPLE_RATE):
                                    recognizer.Reset()
                                    continue
                            except ValueError as exc:
                                self._last_error = f"Local voice verification failed: {exc}"
                                recognizer.Reset()
                                continue
                        now = time.monotonic()
                        if (now - last_trigger) >= self.cooldown_seconds:
                            last_trigger = now
                            recognizer.Reset()
                            if self._on_detected is not None:
                                try:
                                    self._on_detected()
                                except Exception:
                                    pass
        except Exception as exc:
            self._last_error = f"Wake-word listener stopped: {exc}"
