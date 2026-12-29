"""Reusable futuristic widgets and modal dialogs for BLACK DRANZER."""

from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import (
    AVAILABLE_TTS_VOICES,
    GEMINI_FALLBACK_MODELS,
    NVIDIA_MODELS,
    AppConfig,
    PROJECT_ROOT,
)
from core.memory import MemoryManager
from core.speaker_id import SpeakerVerifier
from interface import theme
from interface.voice_enrollment_dialog import VoiceEnrollmentDialog


class ChatBubbleWidget(QFrame):
    """Styled message bubble for user prompts and BLACK DRANZER responses."""

    def __init__(self, role: str, text: str, meta: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        is_user = role == "user"
        self.setObjectName("chatUser" if is_user else "chatAssistant")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(5)

        header = QHBoxLayout()
        header.setSpacing(8)
        sender_lbl = QLabel("YOU" if is_user else "BLACK DRANZER")
        sender_lbl.setStyleSheet(
            f"color: {theme.ACCENT_SILVER if is_user else theme.TEXT_MUTED}; "
            "font-size: 10px; font-weight: 700; letter-spacing: 1.5px;"
        )
        header.addWidget(sender_lbl)
        self._meta_lbl: QLabel | None = None
        if meta:
            meta_lbl = QLabel(meta)
            meta_lbl.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 10px;")
            header.addWidget(meta_lbl)
            self._meta_lbl = meta_lbl
        header.addStretch(1)

        self._header = header
        self._text = text
        if not is_user:
            copy_btn = QPushButton("Copy")
            copy_btn.setFixedHeight(22)
            copy_btn.setStyleSheet("font-size: 10px; padding: 1px 8px;")
            copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self._text))
            header.addWidget(copy_btn)
        layout.addLayout(header)

        self._body = QLabel(text)
        self._body.setWordWrap(True)
        self._body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._body.setStyleSheet(f"color: {theme.TEXT_PRIMARY}; font-size: 13px; line-height: 1.45;")
        layout.addWidget(self._body)

    def set_text(self, text: str) -> None:
        self._text = text
        self._body.setText(text)

    def set_meta(self, meta: str) -> None:
        if self._meta_lbl is not None:
            self._meta_lbl.setText(meta)
            self._meta_lbl.setVisible(bool(meta))
        elif meta:
            meta_lbl = QLabel(meta)
            meta_lbl.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 10px;")
            self._header.insertWidget(1, meta_lbl)
            self._meta_lbl = meta_lbl


class MetricCard(QFrame):
    """Compact system telemetry card with label, numeric value, detail, and bar."""

    def __init__(self, title: str, parent: QWidget | None = None, *, show_bar: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("card")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self._title = QLabel(title.upper())
        self._title.setObjectName("sectionTitle")
        top.addWidget(self._title)
        top.addStretch(1)
        self._detail = QLabel("")
        self._detail.setObjectName("mutedText")
        top.addWidget(self._detail)
        layout.addLayout(top)

        self._value = QLabel("--")
        self._value.setObjectName("metricValue")
        layout.addWidget(self._value)

        self._bar: QProgressBar | None = None
        if show_bar:
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            layout.addWidget(bar)
            self._bar = bar

    def update_metric(self, value_text: str, detail_text: str = "", percent: float | None = None) -> None:
        self._value.setText(value_text)
        self._detail.setText(detail_text)
        if self._bar is not None and percent is not None:
            clamped = max(0, min(100, int(round(percent))))
            self._bar.setValue(clamped)
            color = theme.ACCENT_ALERT if clamped >= 88 else theme.ACCENT_SILVER
            self._bar.setStyleSheet(
                f"QProgressBar::chunk {{ background-color: {color}; border-radius: 3px; }}"
            )


class ConfirmActionDialog(QDialog):
    """Mandatory confirmation modal for consequential Windows actions."""

    def __init__(self, title: str, message: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Confirmation Required")
        self.setModal(True)
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        heading = QLabel(title)
        heading.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {theme.TEXT_PRIMARY};")
        layout.addWidget(heading)

        body = QLabel(message)
        body.setWordWrap(True)
        body.setStyleSheet(f"color: {theme.TEXT_SILVER}; font-size: 13px;")
        layout.addWidget(body)

        note = QLabel("BLACK DRANZER requires explicit confirmation before executing system or power actions.")
        note.setWordWrap(True)
        note.setObjectName("mutedText")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        confirm_btn = QPushButton("Confirm & Proceed")
        confirm_btn.setObjectName("dangerBtn")
        confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(confirm_btn)
        layout.addLayout(btn_row)


class NotesTimersDialog(QDialog):
    """SQLite-backed manager for personal notes and countdown reminders."""

    def __init__(self, memory: MemoryManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._memory = memory
        self.setWindowTitle("BLACK DRANZER — Notes & Timers")
        self.resize(520, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)

        tabs = QTabWidget()
        tabs.addTab(self._build_notes_tab(), "Notes")
        tabs.addTab(self._build_reminders_tab(), "Timers & Reminders")
        layout.addWidget(tabs)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

        self._refresh_notes()
        self._refresh_reminders()

    def _build_notes_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(8)

        self._note_title = QLineEdit()
        self._note_title.setPlaceholderText("Note title (e.g., Ideas)")
        self._note_body = QLineEdit()
        self._note_body.setPlaceholderText("Write note content...")
        add_btn = QPushButton("Save Note")
        add_btn.setObjectName("primaryBtn")
        add_btn.clicked.connect(self._on_add_note)

        row = QHBoxLayout()
        row.addWidget(self._note_title, 1)
        row.addWidget(self._note_body, 2)
        row.addWidget(add_btn)
        lay.addLayout(row)

        self._notes_list = QListWidget()
        lay.addWidget(self._notes_list, 1)

        del_btn = QPushButton("Delete Selected Note")
        del_btn.setObjectName("dangerBtn")
        del_btn.clicked.connect(self._on_delete_note)
        lay.addWidget(del_btn)
        return tab

    def _build_reminders_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(8)

        row = QHBoxLayout()
        self._rem_msg = QLineEdit()
        self._rem_msg.setPlaceholderText("Reminder message (e.g., Drink water)")
        self._rem_mins = QSpinBox()
        self._rem_mins.setRange(1, 1440)
        self._rem_mins.setValue(5)
        self._rem_mins.setSuffix(" min")
        add_btn = QPushButton("Set Timer")
        add_btn.setObjectName("primaryBtn")
        add_btn.clicked.connect(self._on_add_reminder)
        row.addWidget(self._rem_msg, 2)
        row.addWidget(self._rem_mins)
        row.addWidget(add_btn)
        lay.addLayout(row)

        self._rem_list = QListWidget()
        lay.addWidget(self._rem_list, 1)

        del_btn = QPushButton("Cancel Selected Timer")
        del_btn.setObjectName("dangerBtn")
        del_btn.clicked.connect(self._on_delete_reminder)
        lay.addWidget(del_btn)
        return tab

    def _refresh_notes(self) -> None:
        self._notes_list.clear()
        for note in self._memory.list_notes():
            item = QListWidgetItem(f"{note.title} — {note.content}")
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            self._notes_list.addItem(item)

    def _refresh_reminders(self) -> None:
        self._rem_list.clear()
        for rem in self._memory.list_reminders(include_fired=False):
            try:
                due_text = datetime.fromisoformat(rem.due_at).astimezone().strftime("%Y-%m-%d %H:%M")
            except ValueError:
                due_text = rem.due_at.replace("T", " ")
            item = QListWidgetItem(f"{rem.message}  (due {due_text})")
            item.setData(Qt.ItemDataRole.UserRole, rem.id)
            self._rem_list.addItem(item)

    def _on_add_note(self) -> None:
        content = self._note_body.text().strip()
        if not content:
            return
        title = self._note_title.text().strip() or "Note"
        self._memory.add_note(title, content)
        self._note_title.clear()
        self._note_body.clear()
        self._refresh_notes()

    def _on_delete_note(self) -> None:
        item = self._notes_list.currentItem()
        if item is None:
            return
        self._memory.delete_note(int(item.data(Qt.ItemDataRole.UserRole)))
        self._refresh_notes()

    def _on_add_reminder(self) -> None:
        msg = self._rem_msg.text().strip()
        if not msg:
            return
        self._memory.add_reminder(msg, self._rem_mins.value() * 60)
        self._rem_msg.clear()
        self._refresh_reminders()

    def _on_delete_reminder(self) -> None:
        item = self._rem_list.currentItem()
        if item is None:
            return
        self._memory.delete_reminder(int(item.data(Qt.ItemDataRole.UserRole)))
        self._refresh_reminders()


def is_autostart_enabled() -> bool:
    """Check whether BLACK DRANZER is registered in HKCU Run on Windows."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        ) as key:
            winreg.QueryValueEx(key, "BLACK DRANZER")
            return True
    except OSError:
        return False


def set_autostart_enabled(enabled: bool, command_line: str) -> tuple[bool, str]:
    """Enable or disable Windows sign-in launch for BLACK DRANZER (user scope only)."""
    if os.name != "nt":
        return False, "Auto-start is only available on Windows."
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                winreg.SetValueEx(key, "BLACK DRANZER", 0, winreg.REG_SZ, command_line)
            else:
                try:
                    winreg.DeleteValue(key, "BLACK DRANZER")
                except FileNotFoundError:
                    pass
        return True, "Startup preference updated."
    except OSError as exc:
        return False, f"Could not update Windows startup entry: {exc}"


class SettingsDialog(QDialog):
    """Configuration dialog for AI provider, model, voice style, wake word, and startup."""

    def __init__(
        self,
        config: AppConfig,
        memory: MemoryManager,
        active_provider: str,
        active_model: str,
        active_voice_id: str,
        wake_target: str,
        parent: QWidget | None = None,
        speaker_verifier: SpeakerVerifier | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._memory = memory
        self._speaker_verifier = speaker_verifier or SpeakerVerifier(
            PROJECT_ROOT / "database" / "voiceprint.json"
        )
        self.setWindowTitle("BLACK DRANZER — Settings")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem("NVIDIA NIM (OpenAI SDK)", "nvidia")
        self.provider_combo.addItem("Google Gemini (google-genai)", "gemini")
        idx = self.provider_combo.findData(active_provider)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        form.addRow("AI Provider:", self.provider_combo)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self._populate_models(active_provider, active_model)
        self.provider_combo.currentIndexChanged.connect(
            lambda: self._populate_models(self.provider_combo.currentData(), "")
        )
        form.addRow("AI Model:", self.model_combo)

        self.voice_combo = QComboBox()
        for voice_id, label in AVAILABLE_TTS_VOICES:
            self.voice_combo.addItem(label, voice_id)
        v_idx = self.voice_combo.findData(active_voice_id)
        if v_idx >= 0:
            self.voice_combo.setCurrentIndex(v_idx)
        form.addRow("Voice Style:", self.voice_combo)

        self.wake_target_combo = QComboBox()
        self.wake_target_combo.addItem("Floating PC Bot", "floating")
        self.wake_target_combo.addItem("Full Dashboard", "dashboard")
        wt_idx = self.wake_target_combo.findData(wake_target)
        if wt_idx >= 0:
            self.wake_target_combo.setCurrentIndex(wt_idx)
        form.addRow("Wake Word Target:", self.wake_target_combo)

        self.voice_lock_check = QCheckBox("Filter mic and wake word through local speaker matching")
        saved_voice_lock = memory.get_preference("speaker_verification_enabled", "false") == "true"
        self.voice_lock_check.setChecked(saved_voice_lock and self._speaker_verifier.is_enrolled)
        form.addRow("Only My Voice:", self.voice_lock_check)

        self.voice_sensitivity_combo = QComboBox()
        self.voice_sensitivity_combo.addItem("Relaxed (0.72)", "relaxed")
        self.voice_sensitivity_combo.addItem("Balanced (0.78)", "balanced")
        self.voice_sensitivity_combo.addItem("Strict (0.85)", "strict")
        saved_sensitivity = memory.get_preference("speaker_match_sensitivity", "balanced")
        sensitivity_index = self.voice_sensitivity_combo.findData(saved_sensitivity)
        if sensitivity_index >= 0:
            self.voice_sensitivity_combo.setCurrentIndex(sensitivity_index)
        form.addRow("Match Sensitivity:", self.voice_sensitivity_combo)

        voice_buttons = QHBoxLayout()
        self.enroll_voice_btn = QPushButton("Enroll My Voice...")
        self.enroll_voice_btn.clicked.connect(self._enroll_voice)
        self.clear_voice_btn = QPushButton("Clear Voice Profile")
        self.clear_voice_btn.clicked.connect(self._clear_voice_profile)
        voice_buttons.addWidget(self.enroll_voice_btn)
        voice_buttons.addWidget(self.clear_voice_btn)
        self.voice_profile_status = QLabel()
        self.voice_profile_status.setWordWrap(True)
        self.voice_profile_status.setObjectName("mutedText")
        form.addRow("Voice Profile:", self.voice_profile_status)
        form.addRow("", voice_buttons)
        self._refresh_voice_profile_status()

        self.autostart_check = QCheckBox("Launch automatically on Windows sign-in")
        self.autostart_check.setChecked(is_autostart_enabled())
        form.addRow("Windows Startup:", self.autostart_check)

        layout.addLayout(form)

        key_info = QLabel(
            f"NVIDIA Key: {'Configured' if config.has_valid_nvidia_key else 'Missing'}  |  "
            f"Gemini Key: {'Configured' if config.has_valid_gemini_key else 'Missing'}\n"
            "API keys are loaded securely from .env and never stored in SQLite."
        )
        key_info.setObjectName("mutedText")
        key_info.setWordWrap(True)
        layout.addWidget(key_info)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save Settings")
        save.setObjectName("primaryBtn")
        save.clicked.connect(self._save_settings)
        btns.addWidget(cancel)
        btns.addWidget(save)
        layout.addLayout(btns)

    def _populate_models(self, provider: str, selected: str) -> None:
        self.model_combo.clear()
        choices = NVIDIA_MODELS if provider == "nvidia" else GEMINI_FALLBACK_MODELS
        for m in choices:
            self.model_combo.addItem(m)
        if selected:
            self.model_combo.setCurrentText(selected)
        elif choices:
            self.model_combo.setCurrentIndex(0)

    def _refresh_voice_profile_status(self) -> None:
        enrolled = self._speaker_verifier.is_enrolled
        if self._speaker_verifier.profile_error:
            status = self._speaker_verifier.profile_error
        elif enrolled:
            status = "Local profile enrolled (no raw recordings stored)."
        else:
            status = "Not enrolled. Voice filtering stays off until you enroll."
        self.voice_profile_status.setText(status)
        self.clear_voice_btn.setEnabled(enrolled or self._speaker_verifier.profile_path.exists())

    def _enroll_voice(self) -> None:
        dialog = VoiceEnrollmentDialog(self._speaker_verifier, self)
        dialog.exec()
        self._refresh_voice_profile_status()

    def _clear_voice_profile(self) -> None:
        confirm = ConfirmActionDialog(
            "Clear Local Voice Profile",
            "Delete the saved local speaker profile from this PC?",
            self,
        )
        if confirm.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._speaker_verifier.clear()
        except OSError as exc:
            self.voice_profile_status.setText(f"Could not delete local voice profile: {exc}")
            return
        self.voice_lock_check.setChecked(False)
        self._refresh_voice_profile_status()

    def _save_settings(self) -> None:
        if self.voice_lock_check.isChecked() and not self._speaker_verifier.is_enrolled:
            self.voice_profile_status.setText("Enroll your voice before enabling speaker matching.")
            return
        self.accept()

    def values(self) -> dict[str, object]:
        return {
            "provider": str(self.provider_combo.currentData()),
            "model": self.model_combo.currentText().strip(),
            "voice_id": str(self.voice_combo.currentData()),
            "wake_target": str(self.wake_target_combo.currentData()),
            "voice_lock_enabled": self.voice_lock_check.isChecked(),
            "voice_match_sensitivity": str(self.voice_sensitivity_combo.currentData()),
            "autostart": self.autostart_check.isChecked(),
        }
