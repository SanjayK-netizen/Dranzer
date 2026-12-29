"""Full-screen futuristic graphite-and-silver Dashboard for BLACK DRANZER."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.memory import Conversation, Message
from interface import theme
from interface.hud import BlackDranzerHUDWidget, HudState
from interface.widgets import ChatBubbleWidget, MetricCard
from system.diagnostics import SystemSnapshot


class DashboardWindow(QMainWindow):
    """Primary full-screen-capable futuristic dashboard for BLACK DRANZER."""

    prompt_submitted = Signal(str, str)  # (text, image_path)
    mic_requested = Signal()
    mute_toggled = Signal()
    stop_requested = Signal()
    clip_requested = Signal()
    wake_word_toggled = Signal()
    notes_requested = Signal()
    settings_requested = Signal()
    social_requested = Signal()
    floating_requested = Signal()
    new_conversation_requested = Signal()
    conversation_selected = Signal(int)
    conversation_delete_requested = Signal(int)
    app_launch_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("BLACK DRANZER — Personal AI Assistant")
        self.resize(1340, 820)
        self.setMinimumSize(1020, 660)

        self._attached_image_path: str = ""
        self._allow_quit = False
        self._streaming_bubble: ChatBubbleWidget | None = None
        self._streaming_text = ""

        # F11 toggles true full-screen mode
        self._fullscreen_shortcut = QShortcut(QKeySequence("F11"), self)
        self._fullscreen_shortcut.activated.connect(self.toggle_fullscreen)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._build_left_sidebar(), 0)
        body.addWidget(self._build_center_stage(), 1)
        body.addWidget(self._build_right_telemetry(), 0)
        root.addLayout(body, 1)

    def allow_close_exit(self) -> None:
        """Allow the window to truly close during application shutdown."""
        self._allow_quit = True

    def closeEvent(self, event) -> None:
        if not self._allow_quit:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    # ------------------------------------------------------------------
    # Header
    # ------------------------------------------------------------------

    def _build_header(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("headerBar")
        bar.setFixedHeight(58)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 0, 14, 0)
        lay.setSpacing(12)

        brand = QLabel("BLACK DRANZER")
        brand.setObjectName("brandTitle")
        lay.addWidget(brand)

        self._provider_badge = QLabel("INITIALIZING")
        self._provider_badge.setObjectName("statusBadgeWarn")
        lay.addWidget(self._provider_badge)

        lay.addStretch(1)

        self._clock_label = QLabel("--:--:--")
        self._clock_label.setStyleSheet(
            f"color: {theme.TEXT_SILVER}; font-family: {theme.MONO_FONT}; font-size: 13px; font-weight: 600;"
        )
        self._date_label = QLabel("")
        self._date_label.setObjectName("mutedText")
        lay.addWidget(self._date_label)
        lay.addWidget(self._clock_label)

        float_btn = QPushButton("Floating Bot")
        float_btn.clicked.connect(self.floating_requested.emit)
        notes_btn = QPushButton("Notes & Timers")
        notes_btn.clicked.connect(self.notes_requested.emit)
        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self.settings_requested.emit)
        social_btn = QPushButton("Social Studio")
        social_btn.clicked.connect(self.social_requested.emit)
        fs_btn = QPushButton("F11")
        fs_btn.setToolTip("Toggle full-screen (F11)")
        fs_btn.clicked.connect(self.toggle_fullscreen)

        lay.addWidget(float_btn)
        lay.addWidget(notes_btn)
        lay.addWidget(settings_btn)
        lay.addWidget(social_btn)
        lay.addWidget(fs_btn)
        return bar

    # ------------------------------------------------------------------
    # Left sidebar: Conversations + Quick App Launcher
    # ------------------------------------------------------------------

    def _build_left_sidebar(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("sidebar")
        panel.setFixedWidth(250)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 14, 12, 12)
        lay.setSpacing(10)

        new_btn = QPushButton("+  New Conversation")
        new_btn.setObjectName("primaryBtn")
        new_btn.setFixedHeight(34)
        new_btn.clicked.connect(self.new_conversation_requested.emit)
        lay.addWidget(new_btn)

        hist_hdr = QLabel("CONVERSATIONS")
        hist_hdr.setObjectName("sectionTitle")
        lay.addWidget(hist_hdr)

        self._conv_list = QListWidget()
        self._conv_list.currentItemChanged.connect(self._on_conv_item_selected)
        lay.addWidget(self._conv_list, 1)

        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("dangerBtn")
        del_btn.setFixedHeight(28)
        del_btn.clicked.connect(self._on_delete_conv)
        lay.addWidget(del_btn)

        launch_hdr = QLabel("QUICK LAUNCH (APPROVED)")
        launch_hdr.setObjectName("sectionTitle")
        lay.addWidget(launch_hdr)

        grid = QGridLayout()
        grid.setSpacing(6)
        quick_apps = [
            ("Notepad", "notepad"),
            ("Calc", "calculator"),
            ("Files", "explorer"),
            ("Downloads", "downloads"),
            ("Settings", "settings"),
            ("Task Mgr", "task_manager"),
        ]
        for idx, (label, app_id) in enumerate(quick_apps):
            btn = QPushButton(label)
            btn.setFixedHeight(28)
            btn.setStyleSheet("font-size: 11px; padding: 2px 6px;")
            btn.clicked.connect(lambda _checked=False, aid=app_id: self.app_launch_requested.emit(aid))
            grid.addWidget(btn, idx // 2, idx % 2)
        lay.addLayout(grid)

        return panel

    # ------------------------------------------------------------------
    # Center stage: Animated HUD + Chat + Composer
    # ------------------------------------------------------------------

    def _build_center_stage(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 10, 14, 14)
        lay.setSpacing(8)

        # Compact animated HUD centerpiece
        self._hud = BlackDranzerHUDWidget(compact=False)
        self._hud.setFixedHeight(210)
        lay.addWidget(self._hud)

        # Recognized speech / live status banner
        self._speech_banner = QLabel("Ready, Sir. Push Mic or enter a command below.")
        self._speech_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._speech_banner.setStyleSheet(
            f"background-color: {theme.BG_SURFACE}; color: {theme.TEXT_SILVER}; "
            f"border: 1px solid {theme.BORDER_SUBTLE}; border-radius: 8px; "
            "padding: 5px 10px; font-size: 11px;"
        )
        lay.addWidget(self._speech_banner)

        # Scrollable chat transcript
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._chat_container = QWidget()
        self._chat_layout = QVBoxLayout(self._chat_container)
        self._chat_layout.setContentsMargins(4, 4, 8, 4)
        self._chat_layout.setSpacing(8)
        self._chat_layout.addStretch(1)
        self._scroll.setWidget(self._chat_container)
        lay.addWidget(self._scroll, 1)

        # Attachment pill (shown only when user attaches an image for Vision VL model)
        self._attach_row = QHBoxLayout()
        self._attach_label = QLabel("")
        self._attach_label.setObjectName("mutedText")
        self._clear_attach_btn = QPushButton("Remove Image")
        self._clear_attach_btn.setFixedHeight(22)
        self._clear_attach_btn.setStyleSheet("font-size: 10px; padding: 1px 8px;")
        self._clear_attach_btn.clicked.connect(self.clear_attachment)
        self._attach_label.setVisible(False)
        self._clear_attach_btn.setVisible(False)
        self._attach_row.addWidget(self._attach_label)
        self._attach_row.addWidget(self._clear_attach_btn)
        self._attach_row.addStretch(1)
        lay.addLayout(self._attach_row)

        # Voice & utility control strip
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self._mic_btn = QPushButton("Mic")
        self._mic_btn.setToolTip("Push-to-talk voice input (never records continuously)")
        self._mic_btn.clicked.connect(self.mic_requested.emit)
        self._mute_btn = QPushButton("Mute")
        self._mute_btn.clicked.connect(self.mute_toggled.emit)
        self._stop_btn = QPushButton("Stop")
        self._stop_btn.clicked.connect(self.stop_requested.emit)
        self._clip_btn = QPushButton("Clip")
        self._clip_btn.setToolTip("Read clipboard text on demand and summarize it")
        self._clip_btn.clicked.connect(self.clip_requested.emit)
        self._attach_btn = QPushButton("Image")
        self._attach_btn.setToolTip("Attach an image for NVIDIA Nemotron VL vision analysis")
        self._attach_btn.clicked.connect(self._pick_image)
        self._wake_word_btn = QPushButton("WAKE: OFF")
        self._wake_word_btn.setToolTip("Toggle local offline wake phrase: 'Dranzer veliya vaaaa' (alias: 'Dranzer')")
        self._wake_word_btn.clicked.connect(self.wake_word_toggled.emit)

        for btn in (
            self._mic_btn,
            self._mute_btn,
            self._stop_btn,
            self._clip_btn,
            self._attach_btn,
            self._wake_word_btn,
        ):
            btn.setFixedHeight(30)
            ctrl_row.addWidget(btn)
        ctrl_row.addStretch(1)
        lay.addLayout(ctrl_row)

        # Prompt input composer
        composer = QHBoxLayout()
        composer.setSpacing(8)
        self._input = QLineEdit()
        self._input.setFixedHeight(38)
        self._input.setPlaceholderText("Ask BLACK DRANZER anything or type a Windows command (e.g., 'battery status', 'open notepad')...")
        self._input.returnPressed.connect(self._emit_prompt)
        self._send_btn = QPushButton("Send")
        self._send_btn.setObjectName("primaryBtn")
        self._send_btn.setFixedSize(88, 38)
        self._send_btn.clicked.connect(self._emit_prompt)
        composer.addWidget(self._input, 1)
        composer.addWidget(self._send_btn)
        lay.addLayout(composer)

        return panel

    # ------------------------------------------------------------------
    # Right sidebar: System Monitor + Audio & Power Controls
    # ------------------------------------------------------------------

    def _build_right_telemetry(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("sidebar")
        panel.setFixedWidth(260)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 14, 12, 12)
        lay.setSpacing(8)

        hdr = QLabel("SYSTEM TELEMETRY")
        hdr.setObjectName("sectionTitle")
        lay.addWidget(hdr)

        self._cpu_card = MetricCard("CPU")
        self._ram_card = MetricCard("Memory (RAM)")
        self._disk_card = MetricCard("Storage")
        self._bat_card = MetricCard("Battery")
        self._net_card = MetricCard("Network & Uptime", show_bar=False)
        for card in (self._cpu_card, self._ram_card, self._disk_card, self._bat_card, self._net_card):
            lay.addWidget(card)

        proc_hdr = QLabel("TOP MEMORY PROCESSES")
        proc_hdr.setObjectName("sectionTitle")
        lay.addWidget(proc_hdr)
        self._proc_list = QListWidget()
        self._proc_list.setMaximumHeight(130)
        self._proc_list.setStyleSheet(f"font-family: {theme.MONO_FONT}; font-size: 11px;")
        lay.addWidget(self._proc_list, 1)

        audio_hdr = QLabel("AUDIO & POWER (SAFE)")
        audio_hdr.setObjectName("sectionTitle")
        lay.addWidget(audio_hdr)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(5)
        for label, aid in (("Vol -", "volume_down"), ("Mute", "volume_mute"), ("Vol +", "volume_up")):
            b = QPushButton(label)
            b.setFixedHeight(26)
            b.setStyleSheet("font-size: 11px; padding: 2px 4px;")
            b.clicked.connect(lambda _c=False, a=aid: self.app_launch_requested.emit(a))
            vol_row.addWidget(b)
        lay.addLayout(vol_row)

        pwr_grid = QGridLayout()
        pwr_grid.setSpacing(5)
        for idx, (label, aid) in enumerate(
            [
                ("Lock", "lock"),
                ("Sleep", "sleep"),
                ("Restart", "restart"),
                ("Shutdown", "shutdown"),
            ]
        ):
            b = QPushButton(label)
            b.setObjectName("dangerBtn")
            b.setFixedHeight(26)
            b.setStyleSheet("font-size: 11px; padding: 2px 4px;")
            b.clicked.connect(lambda _c=False, a=aid: self.app_launch_requested.emit(a))
            pwr_grid.addWidget(b, idx // 2, idx % 2)
        lay.addLayout(pwr_grid)

        return panel

    # ------------------------------------------------------------------
    # Public update slots
    # ------------------------------------------------------------------

    def set_provider_badge(self, provider: str, model: str, configured: bool) -> None:
        if configured:
            short_model = model.split("/")[-1]
            self._provider_badge.setText(f"{provider.upper()} • {short_model}")
            self._provider_badge.setObjectName("statusBadgeOk")
        else:
            self._provider_badge.setText(f"KEY MISSING ({provider.upper()})")
            self._provider_badge.setObjectName("statusBadgeWarn")
        self._provider_badge.style().unpolish(self._provider_badge)
        self._provider_badge.style().polish(self._provider_badge)

    def set_hud_state(self, state: HudState, subtitle: str | None = None) -> None:
        self._hud.set_state(state, subtitle)
        self._mic_btn.setText("Listening..." if state == HudState.LISTENING else "Mic")

    def set_audio_level(self, level: float) -> None:
        self._hud.set_audio_level(level)

    def set_banner_text(self, text: str) -> None:
        self._speech_banner.setText(text)

    def set_busy(self, busy: bool) -> None:
        self._send_btn.setDisabled(busy)
        self._mic_btn.setText("Listening..." if self._hud.state == HudState.LISTENING else "Mic")

    def set_muted(self, muted: bool) -> None:
        self._mute_btn.setText("Unmute" if muted else "Mute")
        self._mute_btn.setObjectName("activeBtn" if muted else "")
        self._mute_btn.style().unpolish(self._mute_btn)
        self._mute_btn.style().polish(self._mute_btn)

    def set_wake_word_enabled(self, enabled: bool) -> None:
        self._wake_word_btn.setText("WAKE: ON" if enabled else "WAKE: OFF")
        self._wake_word_btn.setObjectName("activeBtn" if enabled else "")
        self._wake_word_btn.style().unpolish(self._wake_word_btn)
        self._wake_word_btn.style().polish(self._wake_word_btn)

    def clear_chat(self) -> None:
        self._streaming_bubble = None
        self._streaming_text = ""
        while self._chat_layout.count() > 1:
            item = self._chat_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def append_message(self, role: str, text: str, meta: str = "") -> None:
        bubble = ChatBubbleWidget(role, text, meta)
        self._chat_layout.insertWidget(self._chat_layout.count() - 1, bubble)
        QTimer.singleShot(25, self._scroll_to_bottom)

    def append_streaming_delta(self, chunk: str, meta: str = "streaming") -> None:
        if not chunk:
            return
        if self._streaming_bubble is None:
            self._streaming_text = chunk
            bubble = ChatBubbleWidget("assistant", self._streaming_text, meta)
            self._streaming_bubble = bubble
            self._chat_layout.insertWidget(self._chat_layout.count() - 1, bubble)
        else:
            self._streaming_text += chunk
            self._streaming_bubble.set_text(self._streaming_text)
        QTimer.singleShot(25, self._scroll_to_bottom)

    def finalize_streaming_message(self, text: str, meta: str = "") -> None:
        if self._streaming_bubble is not None:
            self._streaming_bubble.set_text(text)
            self._streaming_bubble.set_meta(meta)
            self._streaming_bubble = None
            self._streaming_text = ""
            QTimer.singleShot(25, self._scroll_to_bottom)
        else:
            self.append_message("assistant", text, meta)

    def discard_streaming_message(self) -> None:
        if self._streaming_bubble is not None:
            bubble = self._streaming_bubble
            self._streaming_bubble = None
            self._streaming_text = ""
            self._chat_layout.removeWidget(bubble)
            bubble.deleteLater()

    def load_messages(self, messages: list[Message]) -> None:
        self.clear_chat()
        for msg in messages:
            meta = msg.model.split("/")[-1] if msg.model else ""
            self.append_message(msg.role, msg.content, meta)

    def _scroll_to_bottom(self) -> None:
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def set_conversations(self, conversations: list[Conversation], active_id: int | None) -> None:
        self._conv_list.blockSignals(True)
        self._conv_list.clear()
        selected_row = -1
        for idx, conv in enumerate(conversations):
            item = QListWidgetItem(f"{conv.title}\n({conv.message_count} msgs)")
            item.setData(Qt.ItemDataRole.UserRole, conv.id)
            self._conv_list.addItem(item)
            if active_id is not None and conv.id == active_id:
                selected_row = idx
        if selected_row >= 0:
            self._conv_list.setCurrentRow(selected_row)
        self._conv_list.blockSignals(False)

    def update_telemetry(self, snap: SystemSnapshot) -> None:
        self._clock_label.setText(snap.time_text)
        self._date_label.setText(snap.date_text)
        self._cpu_card.update_metric(
            f"{snap.cpu_percent:.0f}%",
            f"{snap.cpu_cores_logical} threads",
            snap.cpu_percent,
        )
        self._ram_card.update_metric(
            f"{snap.ram_percent:.0f}%",
            f"{snap.ram_used_gb:.1f}/{snap.ram_total_gb:.1f} GB",
            snap.ram_percent,
        )
        self._disk_card.update_metric(
            f"{snap.disk_percent:.0f}%",
            f"{snap.disk_used_gb:.0f}/{snap.disk_total_gb:.0f} GB",
            snap.disk_percent,
        )
        if snap.battery is not None:
            self._bat_card.update_metric(
                f"{snap.battery.percent:.0f}%",
                snap.battery.status_label,
                snap.battery.percent,
            )
        else:
            self._bat_card.update_metric("AC", "Desktop power", 100.0)

        self._net_card.update_metric(
            "Online" if snap.network_connected else "Offline",
            f"{snap.network_name} • {snap.uptime_text}",
        )

        rows = [f"{proc.name[:16]:<16} {proc.memory_mb:>6.0f} MB" for proc in snap.top_processes]
        for idx, text in enumerate(rows):
            existing = self._proc_list.item(idx)
            if existing is None:
                self._proc_list.addItem(text)
            elif existing.text() != text:
                existing.setText(text)
        while self._proc_list.count() > len(rows):
            self._proc_list.takeItem(self._proc_list.count() - 1)

    def clear_attachment(self) -> None:
        self._attached_image_path = ""
        self._attach_label.setVisible(False)
        self._clear_attach_btn.setVisible(False)

    # ------------------------------------------------------------------
    # Internal UI handlers
    # ------------------------------------------------------------------

    def _pick_image(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Image for Vision Analysis",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not file_path:
            return
        self._attached_image_path = file_path
        self._attach_label.setText(f"Attached: {Path(file_path).name}")
        self._attach_label.setVisible(True)
        self._clear_attach_btn.setVisible(True)

    def _emit_prompt(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        image_path = self._attached_image_path
        self._input.clear()
        self.clear_attachment()
        self.prompt_submitted.emit(text, image_path)

    def _on_conv_item_selected(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if current is None:
            return
        conv_id = current.data(Qt.ItemDataRole.UserRole)
        if conv_id is not None:
            self.conversation_selected.emit(int(conv_id))

    def _on_delete_conv(self) -> None:
        item = self._conv_list.currentItem()
        if item is None:
            return
        conv_id = item.data(Qt.ItemDataRole.UserRole)
        if conv_id is not None:
            self.conversation_delete_requested.emit(int(conv_id))
