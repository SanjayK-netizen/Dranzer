"""Unit tests for core.voice (mocked audio/STT/TTS backends)."""

from __future__ import annotations

import math
import struct
import threading
import time
import unittest
from unittest.mock import MagicMock

from core.voice import VoiceEngine, clean_text_for_speech, compute_pcm_rms_level


def _make_sine_pcm(amplitude: int = 8000, frames: int = 512) -> bytes:
    """Generate simple 16-bit mono PCM sine wave bytes for RMS testing."""
    samples = [int(amplitude * math.sin(2 * math.pi * i / 32)) for i in range(frames)]
    return struct.pack(f"<{frames}h", *samples)


class TestVoiceHelpers(unittest.TestCase):
    def test_clean_text_for_speech_strips_markdown(self) -> None:
        raw = "Check **status** in `config.py` and see [docs](https://example.com).\n```python\nx=1\n```"
        cleaned = clean_text_for_speech(raw)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("```", cleaned)
        self.assertIn("docs", cleaned)
        self.assertIn("code omitted", cleaned)

    def test_compute_pcm_rms_level_bounds(self) -> None:
        self.assertEqual(compute_pcm_rms_level(b""), 0.0)
        self.assertEqual(compute_pcm_rms_level(b"\x00" * 64), 0.0)
        level = compute_pcm_rms_level(_make_sine_pcm(amplitude=10000))
        self.assertGreater(level, 0.2)
        self.assertLessEqual(level, 1.0)


class TestVoiceEngine(unittest.TestCase):
    def test_listen_once_success(self) -> None:
        pcm = _make_sine_pcm()
        engine = VoiceEngine(
            recorder_fn=lambda: pcm,
            transcriber_fn=lambda data, rate: f"Hello BLACK DRANZER ({rate})",
        )
        res = engine.listen_once()
        self.assertTrue(res.ok)
        self.assertEqual(res.text, "Hello BLACK DRANZER (16000)")
        self.assertFalse(engine.is_listening)

    def test_listen_once_empty_audio_fails_gracefully(self) -> None:
        engine = VoiceEngine(recorder_fn=lambda: b"")
        res = engine.listen_once()
        self.assertFalse(res.ok)
        self.assertIn("no audio", (res.error or "").lower())

    def test_voice_verification_rejects_audio_before_cloud_transcription(self) -> None:
        transcriber = MagicMock(return_value="not allowed")
        verifier = MagicMock(return_value=False)
        engine = VoiceEngine(
            recorder_fn=lambda: _make_sine_pcm(frames=16000),
            transcriber_fn=transcriber,
            audio_verifier=verifier,
        )
        result = engine.listen_once()
        self.assertFalse(result.ok)
        self.assertIn("not sent for transcription", result.error or "")
        transcriber.assert_not_called()
        verifier.assert_called_once()

    def test_listen_once_maps_unknown_value_error(self) -> None:
        class UnknownValueError(Exception):
            pass

        def fail_transcribe(_pcm: bytes, _rate: int) -> str:
            raise UnknownValueError("unintelligible")

        engine = VoiceEngine(
            recorder_fn=lambda: _make_sine_pcm(),
            transcriber_fn=fail_transcribe,
        )
        res = engine.listen_once()
        self.assertFalse(res.ok)
        self.assertIn("understand", (res.error or "").lower())

    def test_speak_respects_mute(self) -> None:
        tts_factory = MagicMock()
        engine = VoiceEngine(muted=True, tts_factory=tts_factory)
        res = engine.speak("Systems online.")
        self.assertTrue(res.ok)
        self.assertTrue(res.muted)
        tts_factory.assert_not_called()

        self.assertFalse(engine.toggle_mute())
        self.assertFalse(engine.muted)

    def test_speak_uses_interruptible_loop_and_emits_levels(self) -> None:
        levels: list[float] = []

        class FakeTTSEngine:
            def __init__(self) -> None:
                self._ticks = 0
                self.stopped = False

            def say(self, _text: str) -> None:
                pass

            def startLoop(self, _use_driver: bool) -> None:
                pass

            def isBusy(self) -> bool:
                return self._ticks < 4 and not self.stopped

            def iterate(self) -> None:
                self._ticks += 1

            def endLoop(self) -> None:
                pass

            def stop(self) -> None:
                self.stopped = True

        engine = VoiceEngine(
            on_level=levels.append,
            tts_factory=FakeTTSEngine,
        )
        res = engine.speak("Good evening, **Sir**.")
        self.assertTrue(res.ok)
        self.assertFalse(res.stopped)
        self.assertEqual(res.text, "Good evening, Sir.")
        self.assertTrue(any(lvl > 0 for lvl in levels))
        self.assertEqual(levels[-1], 0.0)

    def test_stop_speaking_interrupts_active_tts(self) -> None:
        class LongTTSEngine:
            def __init__(self) -> None:
                self.stopped = False

            def say(self, _text: str) -> None:
                pass

            def startLoop(self, _use_driver: bool) -> None:
                pass

            def isBusy(self) -> bool:
                return not self.stopped

            def iterate(self) -> None:
                pass

            def endLoop(self) -> None:
                pass

            def stop(self) -> None:
                self.stopped = True

        engine = VoiceEngine(tts_factory=LongTTSEngine)
        results: list = []
        worker = threading.Thread(target=lambda: results.append(engine.speak("Very long sentence.")))
        worker.start()
        time.sleep(0.08)
        engine.stop_speaking()
        worker.join(timeout=2.0)

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].ok)
        self.assertTrue(results[0].stopped)
        self.assertFalse(engine.is_speaking)


if __name__ == "__main__":
    unittest.main()
