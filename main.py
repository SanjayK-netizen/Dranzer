"""BLACK DRANZER — Personal Windows 11 AI Assistant entry point.

Wires together configuration, SQLite memory, dual-provider AI brain (NVIDIA NIM
& Google Gemini), voice engine, offline wake word, Windows system integration,
system tray, global hotkey (Ctrl+Alt+A), full-screen Dashboard, and Floating PC Bot.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QSystemTrayIcon

from core.brain import BlackDranzerBrain, BrainResponse
from core.commands import parse_local_command
from core.config import PROJECT_ROOT, AppConfig, load_config
from core.memory import MemoryManager
from core.speaker_id import SENSITIVITY_THRESHOLDS, SpeakerVerifier
from core.social import (
    SocialPublishResult,
    SocialPublisher,
    build_post_prompt,
    social_platform_label,
)
from core.voice import ListenResult, SpeakResult, VoiceEngine
from core.wakeword import WakeWordListener
from interface import theme
from interface.animations import fade_in_widget
from interface.dashboard import DashboardWindow
from interface.floating import FloatingAssistantWindow
from interface.hud import HudState
from interface.social_dialog import SocialStudioDialog
from interface.widgets import (
    ConfirmActionDialog,
    NotesTimersDialog,
    SettingsDialog,
    set_autostart_enabled,
)
from system.clipboard import read_clipboard_text
from system.diagnostics import SystemDiagnostics, SystemSnapshot
from system.hotkey import GlobalHotkeyListener
from system.notifications import NotificationService
from system.web import WebLauncher
from system.windows import WindowsAppLauncher, get_active_window_title, get_approved_app

SINGLE_INSTANCE_KEY = "BLACK_DRANZER_SINGLE_INSTANCE_SOCKET"
ICON_PATH = PROJECT_ROOT / "assets" / "black_dranzer.ico"


def build_black_dranzer_icon(size: int = 256) -> QIcon:
    """Create a crisp graphite-and-silver BLACK DRANZER emblem icon."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pad = size * 0.08
    radius = size * 0.42
    cx = cy = size * 0.5

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#252B36"))
    grad.setColorAt(1.0, QColor("#0B0D12"))
    painter.setBrush(grad)
    painter.setPen(QPen(QColor("#C6CDD9"), max(2.0, size * 0.035)))
    painter.drawEllipse(int(pad), int(pad), int(size - 2 * pad), int(size - 2 * pad))

    # Inner HUD ring
    r_in = radius * 0.62
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor("#8E99AD"), max(1.5, size * 0.022)))
    painter.drawArc(
        int(cx - r_in),
        int(cy - r_in),
        int(r_in * 2),
        int(r_in * 2),
        30 * 16,
        300 * 16,
    )

    # Stylized silver core dot
    core_r = size * 0.10
    painter.setBrush(QColor("#E6EBF3"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(int(cx - core_r), int(cy - core_r), int(core_r * 2), int(core_r * 2))
    painter.end()

    if not ICON_PATH.exists():
        try:
            ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
            pixmap.save(str(ICON_PATH), "ICO")
        except Exception:
            pass
    return QIcon(pixmap)


def _format_duration(delay_seconds: float) -> str:
    """Format a reminder duration consistently with MemoryManager's 1-second minimum."""
    total_seconds = max(1, round(max(1.0, float(delay_seconds))))
    if total_seconds >= 3600:
        hours, rem = divmod(total_seconds, 3600)
        mins = rem // 60
        if mins == 0:
            return f"{hours} {'hour' if hours == 1 else 'hours'}"
        return f"{hours}h {mins}m"
    if total_seconds >= 60:
        mins = max(1, round(total_seconds / 60))
        return f"{mins} {'minute' if mins == 1 else 'minutes'}"
    return f"{total_seconds} {'second' if total_seconds == 1 else 'seconds'}"


class _Bridge(QObject):
    """Thread-safe Qt signal bridge from background workers to the GUI thread."""

    ai_delta = Signal(str)
    ai_done = Signal(object, bool)  # (BrainResponse, speak_reply)
    listen_done = Signal(object)  # ListenResult
    speak_done = Signal(object)  # SpeakResult
    audio_level = Signal(float)
    telemetry_ready = Signal(object)  # SystemSnapshot
    hotkey_pressed = Signal()
    wake_detected = Signal()
    social_generated = Signal(object)
    social_published = Signal(int, object)


class BlackDranzerApp:
    """Main desktop controller owning windows, tray, workers, and services."""

    def __init__(self, qt_app: QApplication, config: AppConfig) -> None:
        self._app = qt_app
        self.config = config
        self._log = logging.getLogger("black_dranzer")

        self.memory = MemoryManager(config.db_path)
        self.speaker_verifier = SpeakerVerifier(PROJECT_ROOT / "database" / "voiceprint.json")
        if self.speaker_verifier.profile_error:
            self._log.error("%s", self.speaker_verifier.profile_error)
        self._voice_lock_enabled = (
            self.memory.get_preference("speaker_verification_enabled", "false") == "true"
        )
        if self._voice_lock_enabled and not self.speaker_verifier.is_enrolled:
            self._log.warning("Speaker matching was enabled but no local voice profile is enrolled.")
            self._voice_lock_enabled = False
        self._voice_match_sensitivity = self.memory.get_preference(
            "speaker_match_sensitivity",
            "balanced",
        ) or "balanced"
        if self._voice_match_sensitivity not in SENSITIVITY_THRESHOLDS:
            self._log.warning("Unknown speaker-match sensitivity; using balanced matching.")
            self._voice_match_sensitivity = "balanced"
        self.brain = BlackDranzerBrain(
            config,
            memory=self.memory,
            tool_executor=self.execute_safe_tool,
        )
        self.social_publisher = SocialPublisher(timeout_seconds=config.timeout_seconds)
        self._social_dialog: SocialStudioDialog | None = None
        self.diagnostics = SystemDiagnostics()
        self.launcher = WindowsAppLauncher()
        self.web = WebLauncher()
        self.notifications = NotificationService(app_name=config.assistant_name)
        self.bridge = _Bridge()

        # Restore persisted non-secret preferences
        saved_provider = self.memory.get_preference("ai_provider")
        if saved_provider in ("nvidia", "gemini"):
            try:
                self.brain.set_provider(saved_provider)
            except ValueError:
                pass
        saved_model = self.memory.get_preference(f"{self.brain.provider}_model")
        if saved_model:
            self.brain.set_model(saved_model)

        saved_voice = self.memory.get_preference("voice_style") or (
            "sapi5" if config.tts_engine == "sapi5" else config.tts_voice
        )
        self._wake_target = self.memory.get_preference("wake_target", "floating") or "floating"

        self.voice = VoiceEngine(
            tts_engine="sapi5" if saved_voice == "sapi5" else "edge",
            tts_voice=config.tts_voice if saved_voice == "sapi5" else saved_voice,
            speech_rate=config.tts_rate,
            volume=config.tts_volume,
            muted=not config.enable_voice,
            on_level=lambda lvl: self.bridge.audio_level.emit(lvl),
            audio_verifier=self._verify_audio,
        )
        self.wakeword = WakeWordListener(
            wake_word="dranzer veliya vaaaa",
            aliases=("dranzer",),
            on_detected=lambda: self.bridge.wake_detected.emit(),
            audio_verifier=self._verify_audio,
            is_paused_fn=lambda: self.voice.is_listening or self.voice.is_speaking,
        )
        self.hotkey = GlobalHotkeyListener(
            on_triggered=lambda: self.bridge.hotkey_pressed.emit()
        )

        self._active_conv_id: int | None = None
        self._busy = False
        self._low_battery_alerted = False
        self._shutting_down = False
        self._fade_anim = None

        # Windows & tray
        self._icon = build_black_dranzer_icon()
        self._app.setWindowIcon(self._icon)
        self.dashboard = DashboardWindow()
        self.floating = FloatingAssistantWindow()
        self.tray = self._build_tray()

        self._wire_signals()
        self._refresh_provider_badge()
        self._refresh_conversations()
        self.dashboard.set_muted(self.voice.muted)
        self.floating.set_muted(self.voice.muted)

        # Background polling timers (work runs off-thread!)
        self._telemetry_timer = QTimer()
        self._telemetry_timer.setInterval(3000)
        self._telemetry_timer.timeout.connect(self._poll_telemetry_async)
        self._telemetry_timer.start()
        self._poll_telemetry_async()

        self._reminder_timer = QTimer()
        self._reminder_timer.setInterval(5000)
        self._reminder_timer.timeout.connect(self._check_due_reminders)
        self._reminder_timer.start()

        # Global hotkey Ctrl+Alt+A
        hk_ok, hk_msg = self.hotkey.start()
        if not hk_ok:
            self._log.warning(hk_msg)

        # Initial greeting
        self.dashboard.append_message(
            "assistant",
            f"Good day, {config.user_name}. BLACK DRANZER is online and standing by.",
            self.brain.model.split("/")[-1],
        )

        # Launch preferred start mode
        if config.start_mode == "floating":
            self.floating.show()
        else:
            self.show_dashboard()

    # ------------------------------------------------------------------
    # Tray & Signal Wiring
    # ------------------------------------------------------------------

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(self._icon, self._app)
        tray.setToolTip("BLACK DRANZER — Personal AI Assistant")

        menu = QMenu()
        act_dash = QAction("Open Dashboard", menu)
        act_dash.triggered.connect(self.show_dashboard)
        act_float = QAction("Toggle Floating PC Bot", menu)
        act_float.triggered.connect(self.toggle_floating)
        act_mic = QAction("Push-to-Talk Mic", menu)
        act_mic.triggered.connect(self.trigger_listen)
        act_quit = QAction("Quit BLACK DRANZER", menu)
        act_quit.triggered.connect(self.quit_app)

        menu.addAction(act_dash)
        menu.addAction(act_float)
        menu.addAction(act_mic)
        menu.addSeparator()
        menu.addAction(act_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()

        self.notifications.set_handler(
            lambda title, msg: tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Information, 4500)
        )
        return tray

    def _wire_signals(self) -> None:
        # Bridge callbacks (worker -> GUI thread)
        self.bridge.ai_delta.connect(self._on_ai_delta)
        self.bridge.ai_done.connect(self._on_ai_done)
        self.bridge.listen_done.connect(self._on_listen_done)
        self.bridge.speak_done.connect(self._on_speak_done)
        self.bridge.audio_level.connect(self._on_audio_level)
        self.bridge.telemetry_ready.connect(self._on_telemetry_ready)
        self.bridge.hotkey_pressed.connect(self.toggle_floating)
        self.bridge.wake_detected.connect(self._on_wake_word)
        self.bridge.social_generated.connect(self._on_social_generated)
        self.bridge.social_published.connect(self._on_social_published)

        # Dashboard signals
        self.dashboard.prompt_submitted.connect(self.handle_prompt)
        self.dashboard.mic_requested.connect(self.trigger_listen)
        self.dashboard.mute_toggled.connect(self.toggle_mute)
        self.dashboard.stop_requested.connect(self.stop_voice)
        self.dashboard.clip_requested.connect(self.summarize_clipboard)
        self.dashboard.wake_word_toggled.connect(self.toggle_wake_word)
        self.dashboard.notes_requested.connect(self.open_notes_dialog)
        self.dashboard.settings_requested.connect(self.open_settings_dialog)
        self.dashboard.social_requested.connect(self.open_social_studio)
        self.dashboard.floating_requested.connect(self.show_floating)
        self.dashboard.new_conversation_requested.connect(self.new_conversation)
        self.dashboard.conversation_selected.connect(self.select_conversation)
        self.dashboard.conversation_delete_requested.connect(self.delete_conversation)
        self.dashboard.app_launch_requested.connect(self.launch_approved_app)

        # Floating PC Bot signals
        self.floating.prompt_submitted.connect(lambda txt: self.handle_prompt(txt, ""))
        self.floating.mic_requested.connect(self.trigger_listen)
        self.floating.mute_toggled.connect(self.toggle_mute)
        self.floating.stop_requested.connect(self.stop_voice)
        self.floating.dashboard_requested.connect(self.show_dashboard)
        self.floating.hide_requested.connect(self.floating.hide)
        self.floating.quit_requested.connect(self.quit_app)
        self.floating.focus_timer_finished.connect(self._on_focus_timer_finished)

    # ------------------------------------------------------------------
    # Window Navigation
    # ------------------------------------------------------------------

    def show_dashboard(self) -> None:
        self.dashboard.show()
        self.dashboard.raise_()
        self.dashboard.activateWindow()
        self._fade_anim = fade_in_widget(self.dashboard.centralWidget(), 180)

    def show_floating(self) -> None:
        self.floating.show()
        self.floating.raise_()
        self.floating.activateWindow()

    def toggle_floating(self) -> None:
        if self.floating.isVisible():
            self.floating.hide()
        else:
            self.show_floating()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_dashboard()

    # ------------------------------------------------------------------
    # State Helpers
    # ------------------------------------------------------------------

    def _set_state(self, state: HudState, banner: str | None = None) -> None:
        self.dashboard.set_hud_state(state, state.value)
        self.floating.set_state(state)
        if banner:
            self.dashboard.set_banner_text(banner)
            self.floating.set_status_text(banner)

    def _refresh_provider_badge(self) -> None:
        self.dashboard.set_provider_badge(
            self.brain.provider,
            self.brain.model,
            self.brain.is_configured,
        )

    def _refresh_conversations(self) -> None:
        convs = self.memory.list_conversations()
        self.dashboard.set_conversations(convs, self._active_conv_id)

    def _on_audio_level(self, level: float) -> None:
        self.dashboard.set_audio_level(level)
        self.floating.set_audio_level(level)

    def _verify_audio(self, pcm_bytes: bytes, sample_rate: int) -> bool:
        if not self._voice_lock_enabled:
            return True
        threshold = SENSITIVITY_THRESHOLDS.get(self._voice_match_sensitivity)
        if threshold is None:
            self._log.error("Speaker matching is blocked because its sensitivity is invalid.")
            return False
        try:
            match = self.speaker_verifier.compare(
                pcm_bytes,
                sample_rate,
                threshold=threshold,
            )
        except ValueError as exc:
            self._log.warning("Local speaker matching could not analyze audio: %s", exc)
            return False
        if not match.accepted:
            self._log.info(
                "Voice input rejected by local speaker matching (score %.2f; threshold %.2f).",
                match.score,
                threshold,
            )
        return match.accepted

    # ------------------------------------------------------------------
    # Conversation Management
    # ------------------------------------------------------------------

    def new_conversation(self) -> None:
        self._active_conv_id = None
        self.dashboard.clear_chat()
        self._refresh_conversations()
        self._set_state(HudState.IDLE, "New conversation started.")

    def select_conversation(self, conv_id: int) -> None:
        self._active_conv_id = conv_id
        msgs = self.memory.get_messages(conv_id)
        self.dashboard.load_messages(msgs)

    def delete_conversation(self, conv_id: int) -> None:
        dialog = ConfirmActionDialog(
            "Delete Conversation",
            "Permanently remove this saved conversation from SQLite memory?",
            self.dashboard,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.memory.delete_conversation(conv_id)
        if self._active_conv_id == conv_id:
            self._active_conv_id = None
            self.dashboard.clear_chat()
        self._refresh_conversations()

    # ------------------------------------------------------------------
    # Prompt & Local Command Handling
    # ------------------------------------------------------------------

    def _post_assistant_reply(self, text: str, *, meta: str = "", speak: bool = True) -> None:
        self.dashboard.append_message("assistant", text, meta)
        self.floating.set_status_text(text)
        if speak and not self.voice.muted:
            self._speak_async(text)
        else:
            self._set_state(HudState.IDLE, "Ready, Sir.")

    def handle_prompt(
        self,
        text: str,
        image_path: str = "",
        *,
        local_commands: bool = True,
    ) -> None:
        clean = (text or "").strip()
        if not clean:
            return

        display_user = f"[Image: {Path(image_path).name}] {clean}" if image_path else clean
        self.dashboard.append_message("user", display_user)

        # Check safe local commands first (skip when disabled or when attaching an image for Vision analysis)
        if local_commands and not image_path:
            match = parse_local_command(clean)
            if match.kind == "app_launch":
                self.launch_approved_app(match.payload)
                return
            if match.kind == "web_open":
                res = self.web.open_site(match.payload)
                self._post_assistant_reply(res.message if res.ok else (res.error or res.message), meta="web")
                return
            if match.kind == "web_google":
                res = self.web.search_google(match.payload)
                self._post_assistant_reply(res.message if res.ok else (res.error or res.message), meta="web")
                return
            if match.kind == "web_youtube":
                res = self.web.search_youtube(match.payload)
                self._post_assistant_reply(res.message if res.ok else (res.error or res.message), meta="web")
                return
            if match.kind == "clipboard_summarize":
                self.summarize_clipboard()
                return
            if match.kind == "social_studio":
                self.open_social_studio(
                    platform=match.title,
                    topic=match.payload,
                    tone=match.reply_text,
                )
                return
            if match.kind == "focus_timer":
                self.show_floating()
                if match.payload == "start_focus":
                    self.floating.start_focus_timer()
                    self._post_assistant_reply("Focus timer started for 25 minutes.", meta="focus")
                elif match.payload == "start_deep_work":
                    self.floating.start_focus_timer(deep_work=True)
                    self._post_assistant_reply("Deep-work timer started for 50 minutes.", meta="focus")
                elif match.payload == "start_break":
                    self.floating.start_break_timer()
                    self._post_assistant_reply("Break timer started for 5 minutes.", meta="focus")
                else:
                    self.floating.stop_focus_timer()
                    self._post_assistant_reply("Focus timer stopped.", meta="focus")
                return
            if match.kind == "note_saved":
                note = self.memory.add_note(match.title, match.payload)
                self._post_assistant_reply(f"Saved note '{note.title}': {note.content}", meta="memory")
                return
            if match.kind == "reminder_saved":
                rem = self.memory.add_reminder(match.payload, match.delay_seconds)
                duration_label = _format_duration(match.delay_seconds)
                self._post_assistant_reply(
                    f"Timer set for {duration_label}: {rem.message}.",
                    meta="reminder",
                )
                return
            if match.kind == "reply":
                reply = self._execute_info_query(match.payload)
                self._post_assistant_reply(reply, meta="system")
                return

        if self._busy:
            self.dashboard.set_banner_text("Still processing the previous request, Sir.")
            return

        self._busy = True
        self.dashboard.set_busy(True)
        self._set_state(HudState.THINKING, "Thinking...")
        conv_id = self._active_conv_id

        def _worker() -> None:
            res = self.brain.chat(
                clean,
                conversation_id=conv_id,
                image_path=image_path or None,
                on_delta=lambda chunk: self.bridge.ai_delta.emit(chunk),
            )
            self.bridge.ai_done.emit(res, True)

        threading.Thread(target=_worker, name="dranzer-ai", daemon=True).start()

    def _execute_info_query(self, payload: str) -> str:
        snap = self.diagnostics.get_snapshot(cpu_interval=None, include_processes=True)
        if payload == "system_status":
            return snap.format_summary()
        if payload == "battery":
            if snap.battery is None:
                return "No battery detected. Running on desktop power."
            return f"Battery is at {snap.battery.percent:.0f}% ({snap.battery.status_label})."
        if payload == "cpu":
            return f"CPU usage is currently {snap.cpu_percent:.1f}% across {snap.cpu_cores_logical} threads."
        if payload == "ram":
            return f"RAM usage is {snap.ram_used_gb:.1f} GB of {snap.ram_total_gb:.1f} GB ({snap.ram_percent:.1f}%)."
        if payload == "network":
            status = "connected" if snap.network_connected else "disconnected"
            return f"Network is {status} ({snap.network_name})."
        if payload == "time":
            return f"It is {snap.time_text} on {snap.date_text}."
        if payload == "top_processes":
            if not snap.top_processes:
                return "Unable to inspect running processes right now."
            lines = ["Top memory-consuming processes:"]
            for p in snap.top_processes[:5]:
                lines.append(f"- {p.name}: {p.memory_mb:.0f} MB")
            return "\n".join(lines)
        if payload == "active_window":
            return f"Your active window is: {get_active_window_title()}"
        if payload == "list_notes":
            notes = self.memory.list_notes(limit=10)
            if not notes:
                return "You have no saved notes yet."
            return "\n".join(f"- {n.title}: {n.content}" for n in notes)
        if payload == "scheduled_posts":
            posts = self.memory.list_social_posts(status="scheduled")
            if not posts:
                return "There are no scheduled social posts."
            return "\n".join(
                f"- {social_platform_label(post.platform)} at {post.scheduled_at}: "
                f"{' '.join(post.content.split())[:100]}"
                for post in posts
            )
        return "Query complete."

    def _on_ai_delta(self, chunk: str) -> None:
        self.dashboard.append_streaming_delta(chunk, self.brain.model.split("/")[-1])

    def _on_ai_done(self, response: BrainResponse, speak_reply: bool) -> None:
        self._busy = False
        self.dashboard.set_busy(False)
        if response.conversation_id is not None:
            self._active_conv_id = response.conversation_id
        self._refresh_conversations()

        if response.ok:
            short_model = response.model.split("/")[-1]
            self.dashboard.finalize_streaming_message(response.text, short_model)
            self.floating.set_status_text(response.text)
            if speak_reply and not self.voice.muted:
                self._speak_async(response.text)
            else:
                self._set_state(HudState.IDLE, "Ready, Sir.")
        else:
            self.dashboard.discard_streaming_message()
            err = response.error or "Unknown AI error."
            self.dashboard.append_message("assistant", err, "error")
            self._set_state(HudState.ALERT, err)

    # ------------------------------------------------------------------
    # Safe Approved Application & Power Launcher
    # ------------------------------------------------------------------

    def launch_approved_app(self, app_id: str) -> None:
        app = get_approved_app(app_id)
        if app is None:
            self._post_assistant_reply(f"Blocked: '{app_id}' is not in the approved allowlist.", meta="security", speak=False)
            return

        confirmed = False
        if app.requires_confirmation:
            parent = self.dashboard if self.dashboard.isVisible() else self.floating
            dlg = ConfirmActionDialog(
                f"Confirm: {app.display_name}",
                f"Do you want BLACK DRANZER to execute '{app.display_name}' ({app.description})?",
                parent,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                self._set_state(HudState.IDLE, f"Cancelled {app.display_name}.")
                return
            confirmed = True

        res = self.launcher.launch(app_id, confirmed=confirmed)
        text = res.message if res.ok else (res.error or res.message)
        self._post_assistant_reply(text, meta="system", speak=res.ok)

    # ------------------------------------------------------------------
    # Clipboard Summary (On Demand Only)
    # ------------------------------------------------------------------

    def execute_safe_tool(self, tool_name: str, args: dict[str, object]) -> dict[str, object]:
        """Execute an allowlisted safe tool call requested by Gemini."""
        name = (tool_name or "").strip()
        if name == "get_system_info":
            return {"ok": True, "message": self._execute_info_query(str(args.get("query") or "system_status"))}
        if name == "open_website":
            res = self.web.open_site(str(args.get("site") or ""))
            return {"ok": res.ok, "message": res.message if res.ok else (res.error or res.message)}
        if name == "search_web":
            res = self.web.search_google(str(args.get("query") or ""))
            return {"ok": res.ok, "message": res.message if res.ok else (res.error or res.message)}
        if name == "search_youtube":
            res = self.web.search_youtube(str(args.get("query") or ""))
            return {"ok": res.ok, "message": res.message if res.ok else (res.error or res.message)}
        if name == "save_note":
            title = str(args.get("title") or "Note").strip()
            body = str(args.get("content") or "").strip()
            if not body:
                return {"ok": False, "error": "Note content cannot be empty."}
            note = self.memory.add_note(title, body)
            return {"ok": True, "message": f"Saved note '{note.title}': {note.content}"}
        if name == "list_notes":
            return {"ok": True, "message": self._execute_info_query("list_notes")}
        if name == "set_reminder":
            body = str(args.get("message") or "").strip()
            try:
                delay = float(args.get("delay_seconds", 60))
            except (TypeError, ValueError):
                return {"ok": False, "error": "Invalid reminder delay."}
            rem = self.memory.add_reminder(body, delay)
            return {"ok": True, "message": f"Reminder set: {rem.message}"}
        if name == "list_reminders":
            items = self.memory.list_reminders(include_fired=False)
            if not items:
                return {"ok": True, "message": "You have no active reminders."}
            return {"ok": True, "message": "\n".join(f"- {r.message}" for r in items)}
        if name == "read_clipboard":
            ok, content = read_clipboard_text()
            return {"ok": ok, "message": content if ok else "", "error": "" if ok else content}
        if name == "get_active_window":
            return {"ok": True, "message": self._execute_info_query("active_window")}
        if name == "list_social_posts":
            return {"ok": True, "message": self._execute_info_query("scheduled_posts")}
        if name == "draft_social_post":
            platform = str(args.get("platform") or "linkedin").strip().lower()
            content = str(args.get("content") or "").strip()
            if not content:
                return {"ok": False, "error": "Draft content cannot be empty."}
            post = self.memory.add_social_post(platform=platform, content=content, status="draft")
            return {"ok": True, "message": f"Saved {social_platform_label(post.platform)} draft."}
        if name == "launch_app":
            app_id = str(args.get("app_id") or "").strip().lower()
            app = get_approved_app(app_id)
            if app is None:
                return {"ok": False, "error": f"Blocked: '{app_id}' is not in the approved allowlist."}
            if app.requires_confirmation:
                return {"ok": False, "error": f"Confirmation required to launch '{app.display_name}'. Please run it directly."}
            res = self.launcher.launch(app_id, confirmed=False)
            return {"ok": res.ok, "message": res.message if res.ok else (res.error or res.message)}
        return {"ok": False, "error": f"Unknown or disallowed tool '{name}'."}

    def summarize_clipboard(self) -> None:
        ok, content = read_clipboard_text()
        if not ok:
            self._post_assistant_reply(content, meta="clipboard", speak=False)
            return
        self.handle_prompt(
            f"Briefly summarize or explain what I just copied:\n\n{content}",
            local_commands=False,
        )

    # ------------------------------------------------------------------
    # Voice Controls & Offline Wake Word
    # ------------------------------------------------------------------

    def trigger_listen(self) -> None:
        if self.voice.is_listening:
            self.voice.stop_listening()
            return
        if self.voice.is_speaking:
            self.voice.stop_speaking()

        self._set_state(HudState.LISTENING, "Listening... speak now (click Mic again to stop).")
        self.dashboard.set_busy(self._busy)

        def _worker() -> None:
            res = self.voice.listen_once()
            self.bridge.listen_done.emit(res)

        threading.Thread(target=_worker, name="dranzer-listen", daemon=True).start()

    def _on_listen_done(self, result: ListenResult) -> None:
        self.dashboard.set_busy(self._busy)
        if result.ok and result.text:
            self.dashboard.set_banner_text(f'Heard: "{result.text}"')
            self.floating.set_status_text(f'Heard: "{result.text}"')
            self.handle_prompt(result.text)
        elif result.cancelled:
            self._set_state(HudState.IDLE, "Voice capture cancelled.")
        else:
            msg = result.error or "No speech detected."
            self._set_state(HudState.ALERT, msg)

    def _speak_async(self, text: str) -> None:
        if self.voice.muted:
            self._set_state(HudState.IDLE, "Muted — ready, Sir.")
            return
        self._set_state(HudState.SPEAKING, "Speaking...")

        def _worker() -> None:
            res = self.voice.speak(text)
            self.bridge.speak_done.emit(res)

        threading.Thread(target=_worker, name="dranzer-speak", daemon=True).start()

    def _on_speak_done(self, result: SpeakResult) -> None:
        if not result.ok and result.error:
            self._set_state(HudState.ALERT, result.error)
        elif self._busy:
            self._set_state(HudState.THINKING, "Thinking...")
        else:
            self._set_state(HudState.IDLE, "Ready, Sir.")

    def toggle_mute(self) -> None:
        muted = self.voice.toggle_mute()
        self.dashboard.set_muted(muted)
        self.floating.set_muted(muted)
        self.dashboard.set_banner_text("Voice output muted." if muted else "Voice output unmuted.")

    def stop_voice(self) -> None:
        self.voice.stop_listening()
        self.voice.stop_speaking()
        self._set_state(HudState.IDLE, "Stopped active audio.")

    def toggle_wake_word(self) -> None:
        if self.wakeword.is_running:
            self.wakeword.stop()
            self.dashboard.set_wake_word_enabled(False)
            self.dashboard.set_banner_text("Offline 'Dranzer veliya vaaaa' wake phrase disabled.")
            return
        ok, msg = self.wakeword.start()
        self.dashboard.set_wake_word_enabled(ok)
        self._set_state(HudState.IDLE if ok else HudState.ALERT, msg)

    def _on_wake_word(self) -> None:
        if self._wake_target == "dashboard":
            self.show_dashboard()
        else:
            self.show_floating()
        self.notifications.notify("BLACK DRANZER", "Offline wake word detected.")
        self.trigger_listen()

    # ------------------------------------------------------------------
    # Dialogs: Notes/Timers & Settings
    # ------------------------------------------------------------------

    def open_notes_dialog(self) -> None:
        dlg = NotesTimersDialog(self.memory, self.dashboard)
        dlg.exec()

    def open_social_studio(
        self,
        platform: str = "linkedin",
        topic: str = "",
        tone: str = "professional",
    ) -> None:
        if self._social_dialog is not None:
            self._social_dialog.raise_()
            self._social_dialog.activateWindow()
            return
        dialog = SocialStudioDialog(self.memory, self.social_publisher, self.dashboard)
        self._social_dialog = dialog
        dialog.generate_requested.connect(self._generate_social_post)
        dialog.publish_requested.connect(self._publish_social_post)
        dialog.prefill(platform, topic, tone)
        dialog.exec()
        self._social_dialog = None

    def _generate_social_post(self, platform: str, topic: str, tone: str) -> None:
        dialog = self._social_dialog
        if dialog is None:
            return
        try:
            prompt = build_post_prompt(platform, topic, tone)
        except ValueError as exc:
            dialog.set_generation_result("", str(exc))
            return

        def _worker() -> None:
            response = self.brain.generate_reply(prompt)
            self.bridge.social_generated.emit(response)

        threading.Thread(target=_worker, name="dranzer-social-generation", daemon=True).start()

    def _on_social_generated(self, response: BrainResponse) -> None:
        if self._social_dialog is None:
            return
        self._social_dialog.set_generation_result(
            response.text if response.ok else "",
            "" if response.ok else (response.error or "Unknown AI error."),
        )

    def _publish_social_post(
        self,
        post_id: int,
        platform: str,
        content: str,
        image_url: str,
    ) -> None:
        def _worker() -> None:
            result = self.social_publisher.publish(platform, content, image_url=image_url)
            self.bridge.social_published.emit(post_id, result)

        threading.Thread(target=_worker, name="dranzer-social-publish", daemon=True).start()

    def _on_social_published(self, post_id: int, result: SocialPublishResult) -> None:
        message = result.message
        if result.ok:
            try:
                if not self.memory.mark_social_post_published(post_id, result.post_url):
                    message = "The platform reported success, but the local calendar entry could not be updated."
            except sqlite3.Error as exc:
                self._log.exception("Published social post could not be recorded locally.")
                message = f"The platform reported success, but saving its status failed: {exc}"
        if self._social_dialog is not None:
            self._social_dialog.set_publish_result(post_id, result.ok, message)
        if result.ok:
            self.notifications.notify("BLACK DRANZER — Social Post", message)

    def open_settings_dialog(self) -> None:
        current_voice = "sapi5" if self.voice.tts_engine == "sapi5" else self.voice.tts_voice
        dlg = SettingsDialog(
            config=self.config,
            memory=self.memory,
            active_provider=self.brain.provider,
            active_model=self.brain.model,
            active_voice_id=current_voice,
            wake_target=self._wake_target,
            parent=self.dashboard,
            speaker_verifier=self.speaker_verifier,
        )
        result = dlg.exec()
        if not self.speaker_verifier.is_enrolled and self._voice_lock_enabled:
            self._voice_lock_enabled = False
            self._log.warning("Local voice profile was cleared; speaker matching has been disabled.")
            try:
                self.memory.set_preference("speaker_verification_enabled", "false")
            except sqlite3.Error as exc:
                self._log.error("Could not persist disabled speaker matching: %s", exc)
        if result != QDialog.DialogCode.Accepted:
            return

        vals = dlg.values()
        provider = str(vals["provider"])
        model = str(vals["model"])
        voice_id = str(vals["voice_id"])
        wake_target = str(vals["wake_target"])
        voice_lock_enabled = bool(vals["voice_lock_enabled"])
        voice_match_sensitivity = str(vals["voice_match_sensitivity"])
        autostart = bool(vals["autostart"])

        self.brain.set_provider(provider)
        if model:
            self.brain.set_model(model)
            self.memory.set_preference(f"{provider}_model", model)
        self.memory.set_preference("ai_provider", provider)
        self.memory.set_preference("voice_style", voice_id)
        self.memory.set_preference("wake_target", wake_target)
        self.memory.set_preference("speaker_verification_enabled", str(voice_lock_enabled).lower())
        self.memory.set_preference("speaker_match_sensitivity", voice_match_sensitivity)

        self.voice.set_voice_style(voice_id)
        self._wake_target = wake_target
        self._voice_lock_enabled = voice_lock_enabled
        self._voice_match_sensitivity = voice_match_sensitivity
        self._refresh_provider_badge()

        # Windows auto-start registry entry
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        exe = str(pythonw if pythonw.exists() else Path(sys.executable))
        cmd = f'"{exe}" "{PROJECT_ROOT / "main.py"}"'
        ok, msg = set_autostart_enabled(autostart, cmd)
        self.dashboard.set_banner_text(
            f"Settings saved ({provider.upper()} • {self.brain.model})." if ok else msg
        )

    # ------------------------------------------------------------------
    # Off-thread Telemetry & Reminders
    # ------------------------------------------------------------------

    def _poll_telemetry_async(self) -> None:
        if self._shutting_down:
            return

        def _worker() -> None:
            snap = self.diagnostics.get_snapshot(cpu_interval=None, include_processes=True)
            self.bridge.telemetry_ready.emit(snap)

        threading.Thread(target=_worker, name="dranzer-telemetry", daemon=True).start()

    def _on_telemetry_ready(self, snap: SystemSnapshot) -> None:
        self.dashboard.update_telemetry(snap)
        self.floating.set_telemetry(
            snap.cpu_percent,
            snap.ram_percent,
            snap.battery.percent if snap.battery is not None else None,
            snap.battery.power_plugged if snap.battery is not None else None,
        )
        if snap.battery is not None:
            is_low = snap.battery.percent <= 20 and snap.battery.power_plugged is False
            if is_low and not self._low_battery_alerted:
                self._low_battery_alerted = True
                alert_msg = f"Battery is low ({snap.battery.percent:.0f}%). Consider plugging in your charger."
                self.notifications.notify("BLACK DRANZER — Low Battery", alert_msg)
                self._set_state(HudState.ALERT, alert_msg)
            elif not is_low and snap.battery.percent > 25:
                self._low_battery_alerted = False

    def _on_focus_timer_finished(self, mode: str) -> None:
        message = f"{mode} timer complete. Take a moment to reset."
        self.notifications.notify("BLACK DRANZER — Focus Timer", message)
        self._post_assistant_reply(message, meta="focus", speak=True)

    def _check_due_reminders(self) -> None:
        for rem in self.memory.get_due_reminders():
            self.memory.mark_reminder_fired(rem.id)
            msg = f"Reminder: {rem.message}"
            self.notifications.notify("BLACK DRANZER — Reminder", rem.message)
            self._post_assistant_reply(msg, meta="reminder", speak=True)
        for post in self.memory.get_due_social_posts():
            if not self.memory.mark_social_post_due_notified(post.id):
                continue
            platform = social_platform_label(post.platform)
            msg = f"Your scheduled {platform} post is due. Review and publish it in Social Studio."
            self.notifications.notify(f"BLACK DRANZER — {platform} Post Due", msg)
            self._post_assistant_reply(msg, meta="social calendar", speak=True)

    # ------------------------------------------------------------------
    # Graceful Shutdown
    # ------------------------------------------------------------------

    def quit_app(self) -> None:
        self._shutting_down = True
        self._telemetry_timer.stop()
        self._reminder_timer.stop()
        self.wakeword.stop()
        self.hotkey.stop()
        self.voice.shutdown()
        self.dashboard.allow_close_exit()
        self.dashboard.close()
        self.floating.close()
        self.tray.hide()
        self._app.quit()


def _notify_existing_instance() -> bool:
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_KEY)
    if socket.waitForConnected(250):
        socket.write(b"WAKE")
        socket.flush()
        socket.waitForBytesWritten(250)
        socket.disconnectFromServer()
        return True
    return False


def main() -> int:
    config = load_config()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(config.assistant_name)
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setStyleSheet(theme.BLACK_DRANZER_QSS)

    # Single-instance guard
    if _notify_existing_instance():
        return 0

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    if not server.listen(SINGLE_INSTANCE_KEY):
        logging.getLogger("black_dranzer").warning(
            "Single-instance server failed to listen on '%s': %s",
            SINGLE_INSTANCE_KEY,
            server.errorString(),
        )

    controller = BlackDranzerApp(qt_app, config)

    def _on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.close()
        controller.show_dashboard()

    server.newConnection.connect(_on_new_connection)
    exit_code = qt_app.exec()
    server.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
