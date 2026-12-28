"""Opt-in local speaker matching from short PCM clips.

Only aggregate acoustic features are persisted; enrollment audio is never saved.
This is a convenience filter, not a security-grade identity check.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

SAMPLE_RATE = 16000
PROFILE_VERSION = 1
SENSITIVITY_THRESHOLDS = {
    "relaxed": 0.72,
    "balanced": 0.78,
    "strict": 0.85,
}


@dataclass(frozen=True)
class SpeakerMatch:
    """Similarity result for a locally captured speech clip."""

    accepted: bool
    score: float


def _speaker_features(pcm_bytes: bytes, sample_rate: int) -> list[float]:
    """Extract mean MFCCs, MFCC variation, and pitch without retaining audio."""
    import numpy as np

    if sample_rate != SAMPLE_RATE:
        raise ValueError(f"Speaker matching requires {SAMPLE_RATE} Hz audio.")
    usable_bytes = len(pcm_bytes) - len(pcm_bytes) % 2
    if usable_bytes < sample_rate:
        raise ValueError("Record at least one second of clear speech for voice matching.")
    samples = np.frombuffer(pcm_bytes[:usable_bytes], dtype="<i2").astype(np.float64)
    samples /= 32768.0
    samples -= np.mean(samples)
    if float(np.sqrt(np.mean(samples * samples))) < 0.003:
        raise ValueError("No clear speech was detected in the recording.")

    frame_length = int(sample_rate * 0.025)
    frame_step = int(sample_rate * 0.010)
    frame_count = 1 + (len(samples) - frame_length) // frame_step
    offsets = np.arange(frame_length)[None, :] + np.arange(frame_count)[:, None] * frame_step
    frames = samples[offsets]
    windowed = frames * np.hamming(frame_length)[None, :]

    fft_size = 512
    power = np.abs(np.fft.rfft(windowed, n=fft_size, axis=1)) ** 2 / fft_size
    frequencies = np.linspace(0.0, sample_rate / 2, fft_size // 2 + 1)

    def _hz_to_mel(hz):
        return 2595.0 * np.log10(1.0 + hz / 700.0)

    def _mel_to_hz(mel):
        return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

    mel_edges = _mel_to_hz(np.linspace(_hz_to_mel(80.0), _hz_to_mel(7600.0), 28))
    filters = np.zeros((26, len(frequencies)), dtype=np.float64)
    for band in range(26):
        left, center, right = mel_edges[band : band + 3]
        filters[band] = np.maximum(
            0.0,
            np.minimum(
                (frequencies - left) / max(center - left, 1e-9),
                (right - frequencies) / max(right - center, 1e-9),
            ),
        )
    log_energies = np.log(np.maximum(power @ filters.T, 1e-10))
    dct = np.cos(
        (math.pi / 26.0)
        * (np.arange(26)[:, None] + 0.5)
        * np.arange(1, 14)[None, :]
    )
    mfcc = log_energies @ dct

    voiced = np.mean(frames * frames, axis=1) > 1e-5
    voice_frames = frames[voiced]
    pitch_hz: list[float] = []
    if len(voice_frames):
        correlations = np.fft.irfft(
            np.abs(np.fft.rfft(voice_frames, n=1024, axis=1)) ** 2,
            n=1024,
            axis=1,
        )[:, :frame_length]
        low_lag = int(sample_rate / 350)
        high_lag = min(int(sample_rate / 70), frame_length - 1)
        peak_lags = np.argmax(correlations[:, low_lag:high_lag], axis=1) + low_lag
        peak_values = correlations[np.arange(len(peak_lags)), peak_lags]
        zero_lags = correlations[:, 0]
        reliable = peak_values > zero_lags * 0.2
        if np.any(reliable):
            pitch_hz = (sample_rate / peak_lags[reliable]).tolist()

    pitch_feature = float(np.median(pitch_hz) / 1000.0) if pitch_hz else 0.0
    features = np.concatenate(
        [
            np.mean(mfcc, axis=0),
            np.std(mfcc, axis=0),
            np.asarray([pitch_feature]),
        ]
    )
    if not np.all(np.isfinite(features)):
        raise ValueError("The audio could not be analyzed for voice matching.")
    return [float(value) for value in features]


class SpeakerVerifier:
    """Store a local voice profile and score new clips against it."""

    def __init__(self, profile_path: Path | str) -> None:
        self.profile_path = Path(profile_path)
        self._center: list[float] | None = None
        self._scale: list[float] | None = None
        self.profile_error: str | None = None
        self._load_profile()

    @property
    def is_enrolled(self) -> bool:
        return self._center is not None and self._scale is not None

    def _load_profile(self) -> None:
        if not self.profile_path.is_file():
            return
        try:
            payload = json.loads(self.profile_path.read_text(encoding="utf-8"))
            center = payload["center"]
            scale = payload["scale"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            self.profile_error = "The local voice profile is unreadable; clear it and enroll again."
            return
        if (
            payload.get("version") != PROFILE_VERSION
            or not isinstance(center, list)
            or not isinstance(scale, list)
            or len(center) != 27
            or len(scale) != 27
            or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in center + scale)
            or not all(value > 0 for value in scale)
        ):
            self.profile_error = "The local voice profile is invalid; clear it and enroll again."
            return
        self._center = [float(value) for value in center]
        self._scale = [float(value) for value in scale]

    def enroll(self, samples: Sequence[bytes]) -> None:
        """Create a profile from exactly three recordings; raw PCM is discarded."""
        import numpy as np

        if len(samples) != 3:
            raise ValueError("Voice enrollment needs exactly three separate recordings.")
        vectors = np.asarray(
            [_speaker_features(sample, SAMPLE_RATE) for sample in samples],
            dtype=np.float64,
        )
        center = np.mean(vectors, axis=0)
        scale = np.maximum(np.std(vectors, axis=0), np.maximum(np.abs(center) * 0.05, 0.05))
        payload = {
            "version": PROFILE_VERSION,
            "center": [float(value) for value in center],
            "scale": [float(value) for value in scale],
        }
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.profile_path.with_suffix(self.profile_path.suffix + ".tmp")
        try:
            temporary_path.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(temporary_path, self.profile_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
        self._center = payload["center"]
        self._scale = payload["scale"]
        self.profile_error = None

    def compare(
        self,
        pcm_bytes: bytes,
        sample_rate: int = SAMPLE_RATE,
        *,
        threshold: float = SENSITIVITY_THRESHOLDS["balanced"],
    ) -> SpeakerMatch:
        """Return a bounded similarity score against the local profile."""
        import numpy as np

        if not self.is_enrolled or self._center is None or self._scale is None:
            raise ValueError("Enroll a voice profile before enabling speaker matching.")
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("Voice-match threshold must be between 0 and 1.")
        vector = np.asarray(_speaker_features(pcm_bytes, sample_rate), dtype=np.float64)
        deviations = np.abs((vector - self._center) / self._scale)
        mean_deviation = float(np.mean(np.minimum(deviations, 10.0)))
        score = 1.0 / (1.0 + 0.25 * mean_deviation)
        bounded_score = max(0.0, min(1.0, score))
        return SpeakerMatch(accepted=bounded_score >= threshold, score=bounded_score)

    def matches(
        self,
        pcm_bytes: bytes,
        sample_rate: int = SAMPLE_RATE,
        *,
        threshold: float = SENSITIVITY_THRESHOLDS["balanced"],
    ) -> bool:
        return self.compare(pcm_bytes, sample_rate, threshold=threshold).accepted

    def clear(self) -> bool:
        """Delete the locally stored profile and disable matching."""
        existed = self.profile_path.exists()
        if existed:
            self.profile_path.unlink()
        self._center = None
        self._scale = None
        self.profile_error = None
        return existed
