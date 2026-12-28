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
PROFILE_VERSION = 2
SENSITIVITY_THRESHOLDS = {
    "relaxed": 0.72,
    "balanced": 0.78,
    "strict": 0.85,
}
TIMBRE_WEIGHT = 0.78
PITCH_WEIGHT = 0.22


@dataclass(frozen=True)
class SpeakerMatch:
    """Similarity result for a locally captured speech clip."""

    accepted: bool
    score: float


def _speaker_features(pcm_bytes: bytes, sample_rate: int) -> tuple[list[float], float]:
    """Extract volume-invariant MFCC embedding (skipping c0) and median pitch with VAD."""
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
    raw_frames = samples[offsets]

    # Energy-based VAD to ignore silence frames
    frame_rms = np.sqrt(np.mean(raw_frames * raw_frames, axis=1))
    peak_rms = float(np.max(frame_rms)) if len(frame_rms) else 0.0
    if peak_rms < 0.012:
        raise ValueError("No clear speech was detected in the recording.")
    vad_thresh = max(0.010, peak_rms * 0.22)
    active_mask = frame_rms >= vad_thresh
    if int(np.sum(active_mask)) < 12:
        raise ValueError("No clear speech was detected in the recording.")
    active_frames = raw_frames[active_mask]

    # Pre-emphasis (0.97) on active speech frames before Hamming windowing
    pre_emph = np.empty_like(active_frames)
    pre_emph[:, 0] = active_frames[:, 0]
    pre_emph[:, 1:] = active_frames[:, 1:] - 0.97 * active_frames[:, :-1]
    windowed = pre_emph * np.hamming(frame_length)[None, :]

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
    # Compute c1..c13 (skipping c0 for volume invariance)
    dct = np.cos(
        (math.pi / 26.0)
        * (np.arange(26)[:, None] + 0.5)
        * np.arange(1, 14)[None, :]
    )
    mfcc = log_energies @ dct

    mfcc_mean = np.mean(mfcc, axis=0)
    mfcc_std = np.std(mfcc, axis=0)
    mean_norm = float(np.linalg.norm(mfcc_mean)) or 1.0
    std_norm = float(np.linalg.norm(mfcc_std)) or 1.0
    embedding = np.concatenate([(mfcc_mean / mean_norm) * 1.35, (mfcc_std / std_norm) * 0.55])
    emb_norm = float(np.linalg.norm(embedding))
    if emb_norm <= 1e-12 or not np.all(np.isfinite(embedding)):
        raise ValueError("The audio could not be analyzed for voice matching.")
    embedding /= emb_norm

    # Median F0 pitch via normalized autocorrelation (70-360 Hz)
    pitch_hz: list[float] = []
    correlations = np.fft.irfft(
        np.abs(np.fft.rfft(active_frames, n=1024, axis=1)) ** 2,
        n=1024,
        axis=1,
    )[:, :frame_length]
    low_lag = int(sample_rate / 360)
    high_lag = min(int(sample_rate / 70), frame_length - 1)
    peak_lags = np.argmax(correlations[:, low_lag:high_lag], axis=1) + low_lag
    peak_values = correlations[np.arange(len(peak_lags)), peak_lags]
    zero_lags = correlations[:, 0]
    reliable = peak_values > zero_lags * 0.2
    if np.any(reliable):
        pitch_hz = (sample_rate / peak_lags[reliable]).tolist()
    median_pitch = float(np.median(pitch_hz)) if pitch_hz else 0.0

    return [float(value) for value in embedding], median_pitch


class SpeakerVerifier:
    """Store a local voice profile and score new clips against it."""

    def __init__(self, profile_path: Path | str) -> None:
        self.profile_path = Path(profile_path)
        self._centroid: list[float] | None = None
        self._median_pitch: float = 0.0
        self.profile_error: str | None = None
        self._load_profile()

    @property
    def is_enrolled(self) -> bool:
        return self._centroid is not None

    def _load_profile(self) -> None:
        if not self.profile_path.is_file():
            return
        try:
            payload = json.loads(self.profile_path.read_text(encoding="utf-8"))
            centroid = payload["centroid"]
            median_pitch = payload.get("median_pitch", 0.0)
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            self.profile_error = "The local voice profile is unreadable; clear it and enroll again."
            return
        if (
            payload.get("version") != PROFILE_VERSION
            or not isinstance(centroid, list)
            or len(centroid) != 26
            or not isinstance(median_pitch, (int, float))
            or not math.isfinite(median_pitch)
            or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in centroid)
        ):
            self.profile_error = "The local voice profile is invalid or outdated; clear it and enroll again."
            return
        self._centroid = [float(value) for value in centroid]
        self._median_pitch = float(median_pitch)

    def enroll(self, samples: Sequence[bytes]) -> None:
        """Create a profile from exactly three recordings; raw PCM is discarded."""
        import numpy as np

        if len(samples) != 3:
            raise ValueError("Voice enrollment needs exactly three separate recordings.")
        embeddings: list[list[float]] = []
        pitches: list[float] = []
        for sample in samples:
            emb, pitch = _speaker_features(sample, SAMPLE_RATE)
            embeddings.append(emb)
            if pitch > 0:
                pitches.append(pitch)
        centroid_arr = np.mean(np.asarray(embeddings, dtype=np.float64), axis=0)
        norm = float(np.linalg.norm(centroid_arr))
        if norm <= 1e-12 or not np.all(np.isfinite(centroid_arr)):
            raise ValueError("Could not build a stable voice profile; please try again.")
        centroid = [float(value) for value in (centroid_arr / norm)]
        median_pitch = float(np.median(pitches)) if pitches else 0.0
        payload = {
            "version": PROFILE_VERSION,
            "centroid": centroid,
            "median_pitch": median_pitch,
        }
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.profile_path.with_suffix(self.profile_path.suffix + ".tmp")
        try:
            temporary_path.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(temporary_path, self.profile_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
        self._centroid = centroid
        self._median_pitch = median_pitch
        self.profile_error = None

    def compare(
        self,
        pcm_bytes: bytes,
        sample_rate: int = SAMPLE_RATE,
        *,
        threshold: float = SENSITIVITY_THRESHOLDS["balanced"],
    ) -> SpeakerMatch:
        """Return a weighted cosine-timbre + pitch similarity score."""
        import numpy as np

        if not self.is_enrolled or self._centroid is None:
            raise ValueError("Enroll a voice profile before enabling speaker matching.")
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("Voice-match threshold must be between 0 and 1.")
        emb, pitch = _speaker_features(pcm_bytes, sample_rate)
        timbre_sim = max(
            0.0,
            min(
                1.0,
                float(np.dot(np.asarray(emb, dtype=np.float64), np.asarray(self._centroid, dtype=np.float64))),
            ),
        )
        if self._median_pitch > 0 and pitch > 0:
            rel_diff = abs(pitch - self._median_pitch) / self._median_pitch
            pitch_sim = max(0.0, min(1.0, 1.0 - rel_diff / 0.5))
            combined = TIMBRE_WEIGHT * timbre_sim + PITCH_WEIGHT * pitch_sim
        else:
            combined = timbre_sim
        bounded_score = max(0.0, min(1.0, combined))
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
        self._centroid = None
        self._median_pitch = 0.0
        self.profile_error = None
        return existed
