"""Tests for local speaker profile enrollment and matching."""

from __future__ import annotations

import math
import struct
import tempfile
import unittest
from pathlib import Path

from core.speaker_id import SAMPLE_RATE, SpeakerVerifier


def _sine_pcm(frequency: float, seconds: float = 1.5) -> bytes:
    frame_count = int(SAMPLE_RATE * seconds)
    samples = [
        int(9000 * math.sin(2 * math.pi * frequency * frame / SAMPLE_RATE))
        for frame in range(frame_count)
    ]
    return struct.pack(f"<{frame_count}h", *samples)


class TestSpeakerVerifier(unittest.TestCase):
    def test_enrollment_saves_only_features_and_matches_enrolled_voice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "voiceprint.json"
            verifier = SpeakerVerifier(profile_path)
            samples = [_sine_pcm(freq) for freq in (160, 165, 170)]
            verifier.enroll(samples)

            self.assertTrue(verifier.is_enrolled)
            self.assertTrue(verifier.matches(samples[0], threshold=0.72))
            self.assertLess(profile_path.stat().st_size, len(samples[0]))

            reloaded = SpeakerVerifier(profile_path)
            self.assertTrue(reloaded.matches(samples[1], threshold=0.72))
            self.assertFalse(reloaded.matches(_sine_pcm(340), threshold=0.72))
            self.assertTrue(reloaded.clear())
            self.assertFalse(reloaded.is_enrolled)

    def test_enrollment_requires_three_valid_samples_and_rejects_empty_audio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            verifier = SpeakerVerifier(Path(tmp) / "voiceprint.json")
            with self.assertRaisesRegex(ValueError, "exactly three"):
                verifier.enroll([_sine_pcm(160)])
            with self.assertRaisesRegex(ValueError, "one second"):
                verifier.enroll([b"\0" * 100] * 3)
            with self.assertRaisesRegex(ValueError, "No clear speech"):
                verifier.enroll([b"\0" * (SAMPLE_RATE * 2)] * 3)

    def test_unreadable_profile_is_reported_and_can_be_cleared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "voiceprint.json"
            profile_path.write_text("invalid", encoding="utf-8")
            verifier = SpeakerVerifier(profile_path)
            self.assertFalse(verifier.is_enrolled)
            self.assertIn("unreadable", verifier.profile_error or "")
            self.assertTrue(verifier.clear())


if __name__ == "__main__":
    unittest.main()
