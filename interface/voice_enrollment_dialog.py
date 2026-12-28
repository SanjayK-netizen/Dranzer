"""Explicit three-sample enrollment for local speaker matching."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.speaker_id import SAMPLE_RATE, SpeakerVerifier
from interface import theme

EnrollmentRecorder = Callable[[float], bytes]

_ENROLLMENT_PHRASES = (
    "My voice is my key.",
    "I use BLACK DRANZER every day.",
    "Please recognize only my voice.",
)


def _record_sample(seconds: float) -> bytes:
    import sounddevice as sd

    try:
        recording = sd.rec(
            int(seconds * SAMPLE_RATE),
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
        )
        sd.wait()
    except sd.PortAudioError as exc:
        raise RuntimeError("Microphone access failed. Check Windows microphone permissions.") from exc
    return recording.tobytes()


class VoiceEnrollmentDialog(QDialog):
    """Record three short phrases and save only their local acoustic profile."""

    progress_changed = Signal(str)
    enrollment_finished = Signal(bool, str)

    def __init__(
        self,
        verifier: SpeakerVerifier,
        parent: QWidget | None = None,
        *,
        recorder: EnrollmentRecorder = _record_sample,
    ) -> None:
        super().__init__(parent)
        self._verifier = verifier
        self._recorder = recorder
        self._recording = False
        self.setWindowTitle("Enroll My Voice")
        self.setMinimumWidth(440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        heading = QLabel("Local speaker matching")
        heading.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {theme.TEXT_PRIMARY};")
        layout.addWidget(heading)

        explanation = QLabel(
            "Record three short phrases in a quiet room. Analysis stays on this PC; "
            "only an aggregate voice profile is saved, never the recordings. "
            "Turn wake-word listening off first if it is listening. This convenience filter is not a "
            "security-grade identity check."
        )
        explanation.setWordWrap(True)
        explanation.setObjectName("mutedText")
        layout.addWidget(explanation)

        self._progress = QLabel("Press Record to begin. Speak each phrase when prompted.")
        self._progress.setWordWrap(True)
        layout.addWidget(self._progress)

        buttons = QHBoxLayout()
        self._record_button = QPushButton("Record 3 Phrases")
        self._record_button.setObjectName("primaryBtn")
        self._record_button.clicked.connect(self._start_enrollment)
        self._close_button = QPushButton("Close")
        self._close_button.clicked.connect(self.reject)
        buttons.addWidget(self._record_button)
        buttons.addStretch(1)
        buttons.addWidget(self._close_button)
        layout.addLayout(buttons)

        self.progress_changed.connect(self._set_progress)
        self.enrollment_finished.connect(self._on_enrollment_finished)

    def _start_enrollment(self) -> None:
        self._recording = True
        self._record_button.setDisabled(True)
        self._close_button.setDisabled(True)
        self._progress.setText("Starting local microphone enrollment...")

        def _worker() -> None:
            samples: list[bytes] = []
            try:
                for index, phrase in enumerate(_ENROLLMENT_PHRASES, start=1):
                    self.progress_changed.emit(f"Recording {index}/3: {phrase}")
                    time.sleep(1.0)
                    samples.append(self._recorder(4.0))
                self._verifier.enroll(samples)
            except (OSError, RuntimeError, ValueError) as exc:
                self.enrollment_finished.emit(False, str(exc))
                return
            self.enrollment_finished.emit(
                True,
                "Voice profile saved locally. Raw recordings were discarded.",
            )

        threading.Thread(target=_worker, name="dranzer-voice-enrollment", daemon=True).start()

    def _set_progress(self, text: str) -> None:
        self._progress.setText(text)

    def _on_enrollment_finished(self, success: bool, message: str) -> None:
        self._recording = False
        self._progress.setText(message)
        self._record_button.setEnabled(not success)
        self._close_button.setEnabled(True)

    def reject(self) -> None:
        if self._recording:
            self._progress.setText("Enrollment is in progress; wait for the current recording to finish.")
            return
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._recording:
            self._progress.setText("Enrollment is in progress; wait for the current recording to finish.")
            event.ignore()
            return
        super().closeEvent(event)
