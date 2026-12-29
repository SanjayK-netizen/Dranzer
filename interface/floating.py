"""Brushed-titanium Floating PC Bot companion with smoked-glass OLED visor."""

from __future__ import annotations

import math
import time
from datetime import datetime

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from interface import theme
from interface.hud import HudState


class _TitaniumBotWidget(QWidget):
    """Custom-painted brushed-titanium bot head with animated smoked-glass OLED visor."""

    single_clicked = Signal()
    double_clicked = Signal()
    context_requested = Signal(QPoint)
    drag_moved = Signal(QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(92, 82)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._state = HudState.IDLE
        self._phase = 0.0
        self._level = 0.0
        self._target_level = 0.0
        self._blink_timer = 0.0
        self._dragging = False
        self._press_pos = QPoint()
        self._moved = False
        self._cpu_percent: float | None = None
        self._ram_percent: float | None = None
        self._focus_progress: float | None = None

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(210)
        self._click_timer.timeout.connect(self.single_clicked.emit)

    def set_state(self, state: HudState) -> None:
        self._state = state
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._target_level = max(0.0, min(1.0, float(level)))

    def set_telemetry(self, cpu_percent: float, ram_percent: float, idle_quote: str = "") -> None:
        self._cpu_percent = max(0.0, min(100.0, float(cpu_percent)))
        self._ram_percent = max(0.0, min(100.0, float(ram_percent)))
        self.setToolTip(
            f"CPU {self._cpu_percent:.0f}%  |  RAM {self._ram_percent:.0f}%"
            + (f"\n{idle_quote}" if idle_quote else "")
        )
        self.update()

    def set_focus_progress(self, progress: float | None) -> None:
        self._focus_progress = (
            None if progress is None else max(0.0, min(1.0, float(progress)))
        )
        self.update()

    def tick(self) -> None:
        self._phase += 0.11
        self._blink_timer = (self._blink_timer + 0.033) % 4.6
        self._level += (self._target_level - self._level) * 0.28
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._moved = False
            self._press_pos = event.globalPosition().toPoint()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.context_requested.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            current = event.globalPosition().toPoint()
            delta = current - self._press_pos
            if delta.manhattanLength() > 4:
                self._moved = True
                self._press_pos = current
                self.drag_moved.emit(delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if not self._moved:
                self._click_timer.start()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        body = QRectF(8, 10, w - 16, h - 18)

        # Ambient halo shadow
        halo_color = QColor(theme.ACCENT_ALERT) if self._state == HudState.ALERT else QColor("#B7C1D1")
        halo_color.setAlpha(48 if self._state != HudState.IDLE else 26)
        halo = QRadialGradient(QPointF(w * 0.5, h * 0.52), w * 0.52)
        halo.setColorAt(0.0, halo_color)
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(halo)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(w * 0.5, h * 0.52), w * 0.5, h * 0.48)

        # CPU and RAM load arcs share the bot's halo without obscuring the visor.
        meter_rect = QRectF(4, 9, w - 8, h - 18)
        for value, start_angle in (
            (self._cpu_percent, 110),
            (self._ram_percent, 70),
        ):
            if value is None:
                continue
            if value >= 90:
                meter_color = QColor(theme.ACCENT_ALERT)
            elif value >= 75:
                meter_color = QColor("#D69A42")
            else:
                meter_color = QColor("#B7C1D1")
            meter_color.setAlpha(190)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(meter_color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            span = int(140 * 16 * value / 100)
            if start_angle == 70:
                span = -span
            painter.drawArc(meter_rect, start_angle * 16, span)

        if self._focus_progress is not None:
            focus_rect = QRectF(25, 0, w - 50, 18)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(113, 124, 145, 100), 2.0))
            painter.drawArc(focus_rect, 180 * 16, -180 * 16)
            painter.setPen(QPen(QColor("#E4E9F2"), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(focus_rect, 180 * 16, -int(180 * 16 * self._focus_progress))

        # Tiny antenna crest
        painter.setPen(QPen(QColor("#8C96A8"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(w * 0.5, 10), QPointF(w * 0.5, 4))
        tip_col = QColor(theme.ACCENT_ALERT) if self._state == HudState.ALERT else QColor("#DDE3EE")
        painter.setBrush(tip_col)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(w * 0.5, 4), 2.8, 2.8)

        # Side ear pods
        painter.setBrush(QColor("#202530"))
        painter.setPen(QPen(QColor("#5C6678"), 1.0))
        painter.drawRoundedRect(QRectF(2, 29, 8, 24), 4, 4)
        painter.drawRoundedRect(QRectF(w - 10, 29, 8, 24), 4, 4)

        # Brushed-titanium chassis
        chassis_grad = QLinearGradient(body.topLeft(), body.bottomRight())
        chassis_grad.setColorAt(0.0, QColor("#3B4250"))
        chassis_grad.setColorAt(0.42, QColor("#1E232D"))
        chassis_grad.setColorAt(1.0, QColor("#101318"))
        rim_col = QColor(theme.ACCENT_ALERT) if self._state == HudState.ALERT else QColor("#9AA5B8")
        painter.setBrush(chassis_grad)
        painter.setPen(QPen(rim_col, 1.5))
        painter.drawRoundedRect(body, 22, 22)

        # Smoked-glass OLED visor
        visor = QRectF(17, 22, w - 34, h - 42)
        visor_grad = QLinearGradient(visor.topLeft(), visor.bottomLeft())
        visor_grad.setColorAt(0.0, QColor("#0E1117"))
        visor_grad.setColorAt(1.0, QColor("#040507"))
        painter.setBrush(visor_grad)
        painter.setPen(QPen(QColor("#434C5E"), 1.0))
        painter.drawRoundedRect(visor, 12, 12)

        # State-specific OLED animations
        vcx, vcy = visor.center().x(), visor.center().y()
        silver = QColor("#E4E9F2")

        if self._state == HudState.LISTENING:
            # Aperture pulse ring
            pulse = 0.5 + 0.5 * math.sin(self._phase * 2.4)
            r = 8.0 + 5.0 * max(pulse, self._level)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(silver, 2.0))
            painter.drawEllipse(QPointF(vcx, vcy), r, r)
            painter.setBrush(silver)
            painter.drawEllipse(QPointF(vcx, vcy), 3.2, 3.2)

        elif self._state == HudState.THINKING:
            # Dual neural scan beam
            sweep = math.sin(self._phase * 1.9) * (visor.width() * 0.34)
            painter.setPen(QPen(QColor(218, 226, 240, 220), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(vcx + sweep - 7, vcy - 5), QPointF(vcx + sweep + 7, vcy - 5))
            painter.setPen(QPen(QColor(155, 168, 190, 190), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(vcx - sweep - 6, vcy + 5), QPointF(vcx - sweep + 6, vcy + 5))

        elif self._state == HudState.SPEAKING:
            # 5-bar silver equalizer
            amp = max(0.28, self._level)
            for i in range(5):
                x = vcx + (i - 2) * 8.0
                wave = 0.5 + 0.5 * math.sin(self._phase * 3.0 + i * 0.9)
                bh = 5.0 + 18.0 * amp * wave
                painter.setPen(QPen(silver, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(x, vcy - bh * 0.5), QPointF(x, vcy + bh * 0.5))

        elif self._state == HudState.ALERT:
            alert_col = QColor(theme.ACCENT_ALERT)
            painter.setBrush(alert_col)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(vcx - 2.2, vcy - 10, 4.4, 12), 2, 2)
            painter.drawEllipse(QPointF(vcx, vcy + 7), 2.5, 2.5)

        else:
            # IDLE: cursor-tracking capsule eyes with natural blink
            global_cursor = QCursor.pos()
            local_center = self.mapToGlobal(QPoint(int(vcx), int(vcy)))
            dx = global_cursor.x() - local_center.x()
            dy = global_cursor.y() - local_center.y()
            ox = max(-4.2, min(4.2, dx / 95.0))
            oy = max(-2.5, min(2.5, dy / 95.0))

            blinking = self._blink_timer > 4.42
            eye_h = 2.0 if blinking else 12.0
            painter.setBrush(silver)
            painter.setPen(Qt.PenStyle.NoPen)
            for side in (-12.5, 12.5):
                ex = vcx + side + ox
                ey = vcy + oy
                painter.drawRoundedRect(QRectF(ex - 4.0, ey - eye_h * 0.5, 8.0, eye_h), 3.6, 3.6)


class FloatingAssistantWindow(QWidget):
    """Compact always-on-top Floating PC Bot with expandable Quick-Command Dock."""

    prompt_submitted = Signal(str)
    mic_requested = Signal()
    mute_toggled = Signal()
    stop_requested = Signal()
    dashboard_requested = Signal()
    hide_requested = Signal()
    quit_requested = Signal()
    focus_timer_finished = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("BLACK DRANZER Floating Assistant")

        self._roaming = False
        self._roam_dir = 1
        self._dock_open = False
        self._focus_deadline: float | None = None
        self._focus_remaining_paused: float | None = None
        self._focus_duration = 0
        self._focus_mode = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        # Expandable Quick-Command Dock (hidden until single-click)
        self._dock = QFrame()
        self._dock.setObjectName("panel")
        self._dock.setFixedWidth(300)
        dock_lay = QVBoxLayout(self._dock)
        dock_lay.setContentsMargins(12, 10, 12, 10)
        dock_lay.setSpacing(8)

        dock_hdr = QHBoxLayout()
        title = QLabel("BLACK DRANZER")
        title.setStyleSheet(
            f"color: {theme.TEXT_PRIMARY}; font-size: 11px; font-weight: 700; letter-spacing: 3px;"
        )
        dock_hdr.addWidget(title)
        self._focus_badge = QLabel("")
        self._focus_badge.setStyleSheet(
            f"color: {theme.TEXT_SILVER}; background: {theme.BG_SURFACE}; "
            "border-radius: 7px; padding: 2px 6px; font-size: 9px;"
        )
        self._focus_badge.hide()
        dock_hdr.addWidget(self._focus_badge)
        dock_hdr.addStretch(1)
        dash_btn = QPushButton("Dashboard")
        dash_btn.setFixedHeight(24)
        dash_btn.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        dash_btn.clicked.connect(self.dashboard_requested.emit)
        dock_hdr.addWidget(dash_btn)
        dock_lay.addLayout(dock_hdr)

        self._reply_label = QLabel("Ready, Sir. Click Mic or type a command.")
        self._reply_label.setWordWrap(True)
        self._reply_label.setMaximumHeight(96)
        self._reply_label.setStyleSheet(f"color: {theme.TEXT_SILVER}; font-size: 11px;")
        dock_lay.addWidget(self._reply_label)

        self._quote_label = QLabel("Systems steady. At your service, Sir.")
        self._quote_label.setWordWrap(True)
        self._quote_label.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 10px;")
        dock_lay.addWidget(self._quote_label)

        input_row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask BLACK DRANZER...")
        self._input.returnPressed.connect(self._submit_prompt)
        send_btn = QPushButton("Send")
        send_btn.setObjectName("primaryBtn")
        send_btn.setFixedHeight(30)
        send_btn.clicked.connect(self._submit_prompt)
        input_row.addWidget(self._input, 1)
        input_row.addWidget(send_btn)
        dock_lay.addLayout(input_row)

        ctrl_row = QHBoxLayout()
        self._mic_btn = QPushButton("Mic")
        self._mic_btn.setFixedHeight(26)
        self._mic_btn.clicked.connect(self.mic_requested.emit)
        self._mute_btn = QPushButton("Mute")
        self._mute_btn.setFixedHeight(26)
        self._mute_btn.clicked.connect(self.mute_toggled.emit)
        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setFixedHeight(26)
        self._stop_btn.clicked.connect(self.stop_requested.emit)
        ctrl_row.addWidget(self._mic_btn)
        ctrl_row.addWidget(self._mute_btn)
        ctrl_row.addWidget(self._stop_btn)
        dock_lay.addLayout(ctrl_row)

        self._dock.setVisible(False)
        root.addWidget(self._dock, 0, Qt.AlignmentFlag.AlignRight)

        # Bot head
        self._bot = _TitaniumBotWidget()
        self._bot.single_clicked.connect(self.toggle_dock)
        self._bot.double_clicked.connect(self.dashboard_requested.emit)
        self._bot.context_requested.connect(self._show_pet_menu)
        self._bot.drag_moved.connect(self._handle_drag)
        root.addWidget(self._bot, 0, Qt.AlignmentFlag.AlignRight)

        self._focus_label = QLabel("")
        self._focus_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._focus_label.setStyleSheet(
            f"color: {theme.TEXT_SILVER}; font-family: {theme.MONO_FONT}; font-size: 10px;"
        )
        self._focus_label.hide()
        root.addWidget(self._focus_label)

        self._focus_tick = QTimer(self)
        self._focus_tick.setInterval(1000)
        self._focus_tick.timeout.connect(self._update_focus_timer)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._on_tick)

        self.position_default()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    def hideEvent(self, event) -> None:
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        super().hideEvent(event)

    def position_default(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - 120, geo.bottom() - 110)

    def _handle_drag(self, delta: QPoint) -> None:
        self._roaming = False
        self.move(self.pos() + delta)

    def toggle_dock(self) -> None:
        self._dock_open = not self._dock_open
        old_bottom_right = self.geometry().bottomRight()
        self._dock.setVisible(self._dock_open)
        self.adjustSize()
        new_x = old_bottom_right.x() - self.width() + 1
        new_y = old_bottom_right.y() - self.height() + 1
        self.move(max(0, new_x), max(0, new_y))
        if self._dock_open:
            self.show()
            self._input.setFocus()

    def set_state(self, state: HudState) -> None:
        self._bot.set_state(state)

    def set_audio_level(self, level: float) -> None:
        self._bot.set_audio_level(level)

    def set_telemetry(
        self,
        cpu_percent: float,
        ram_percent: float,
        battery_percent: float | None = None,
        battery_plugged: bool | None = None,
    ) -> None:
        if battery_percent is not None and battery_percent <= 22 and battery_plugged is False:
            quote = "Battery is running low, Sir. A charger may be prudent."
        elif ram_percent >= 85:
            quote = "Memory is under pressure. Shall I identify the largest processes?"
        elif cpu_percent >= 80:
            quote = "The processor is working hard. I can check what is keeping it occupied."
        elif datetime.now().hour >= 23 or datetime.now().hour < 5:
            quote = "It is rather late, Sir. Even processors benefit from a rest."
        else:
            quote = "Systems steady. At your service, Sir."
        self._quote_label.setText(quote)
        self._bot.set_telemetry(cpu_percent, ram_percent, quote)

    @property
    def focus_timer_active(self) -> bool:
        return self._focus_deadline is not None or self._focus_remaining_paused is not None

    @property
    def focus_timer_paused(self) -> bool:
        return self._focus_remaining_paused is not None

    def start_focus_timer(self, *, deep_work: bool = False) -> None:
        minutes = 50 if deep_work else 25
        label = "Deep work" if deep_work else "Focus"
        self._start_focus_timer(label, minutes * 60)

    def start_break_timer(self) -> None:
        self._start_focus_timer("Break", 5 * 60)

    def toggle_pause_focus_timer(self) -> bool:
        """Pause an active focus timer or resume a paused one. Returns True when paused."""
        if self._focus_deadline is not None:
            remaining = max(0.0, self._focus_deadline - time.monotonic())
            self._focus_tick.stop()
            self._focus_deadline = None
            self._focus_remaining_paused = remaining
            minutes, seconds = divmod(math.ceil(remaining), 60)
            self._focus_label.setText(f"{self._focus_mode}  {minutes:02d}:{seconds:02d} (paused)")
            self._focus_badge.setText("PAUSED")
            return True
        if self._focus_remaining_paused is not None:
            remaining = max(0.0, self._focus_remaining_paused)
            self._focus_remaining_paused = None
            self._focus_deadline = time.monotonic() + remaining
            self._update_focus_timer()
            if self._focus_deadline is not None:
                self._focus_tick.start()
            return False
        return False

    def _start_focus_timer(self, mode: str, duration_seconds: int) -> None:
        self._focus_tick.stop()
        self._focus_remaining_paused = None
        self._focus_mode = mode
        self._focus_duration = duration_seconds
        self._focus_deadline = time.monotonic() + duration_seconds
        self._focus_label.show()
        self._focus_badge.show()
        self._update_focus_timer()
        self._focus_tick.start()

    def _update_focus_timer(self) -> None:
        if self._focus_deadline is None:
            return
        remaining = max(0, math.ceil(self._focus_deadline - time.monotonic()))
        minutes, seconds = divmod(remaining, 60)
        self._focus_label.setText(f"{self._focus_mode}  {minutes:02d}:{seconds:02d}")
        self._focus_badge.setText(f"{minutes:02d}:{seconds:02d}")
        elapsed = self._focus_duration - remaining
        self._bot.set_focus_progress(elapsed / self._focus_duration)
        if remaining == 0:
            completed_mode = self._focus_mode
            self._focus_tick.stop()
            self._focus_deadline = None
            self._focus_remaining_paused = None
            self._focus_mode = ""
            self._bot.set_focus_progress(None)
            self._focus_label.setText(f"{completed_mode} complete")
            self._focus_badge.setText("DONE")
            self.focus_timer_finished.emit(completed_mode)

    def stop_focus_timer(self) -> None:
        self._focus_tick.stop()
        self._focus_deadline = None
        self._focus_remaining_paused = None
        self._focus_mode = ""
        self._focus_duration = 0
        self._focus_label.clear()
        self._focus_label.hide()
        self._focus_badge.clear()
        self._focus_badge.hide()
        self._bot.set_focus_progress(None)

    def set_status_text(self, text: str) -> None:
        short = (text or "").strip()
        if len(short) > 210:
            short = short[:207].rstrip() + "..."
        self._reply_label.setText(short)

    def set_muted(self, muted: bool) -> None:
        self._mute_btn.setText("Unmute" if muted else "Mute")
        self._mute_btn.setObjectName("activeBtn" if muted else "")
        self._mute_btn.style().unpolish(self._mute_btn)
        self._mute_btn.style().polish(self._mute_btn)

    def toggle_roaming(self) -> None:
        self._roaming = not self._roaming

    def _on_tick(self) -> None:
        self._bot.tick()
        if self._roaming and not self._dock_open:
            screen = QApplication.primaryScreen()
            if screen is None:
                return
            geo = screen.availableGeometry()
            target_y = geo.bottom() - self.height() - 6
            next_x = self.x() + self._roam_dir * 2
            if next_x <= geo.left() + 12:
                self._roam_dir = 1
            elif next_x + self.width() >= geo.right() - 12:
                self._roam_dir = -1
            self.move(next_x, target_y)

    def _submit_prompt(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self.prompt_submitted.emit(text)

    def _show_pet_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_dock = QAction("Collapse Command Dock" if self._dock_open else "Open Command Dock", self)
        act_dock.triggered.connect(self.toggle_dock)
        act_mic = QAction("Push-to-Talk Mic", self)
        act_mic.triggered.connect(self.mic_requested.emit)
        act_dash = QAction("Open Full Dashboard", self)
        act_dash.triggered.connect(self.dashboard_requested.emit)
        act_roam = QAction("Roam Taskbar Edge", self)
        act_roam.setCheckable(True)
        act_roam.setChecked(self._roaming)
        act_roam.triggered.connect(self.toggle_roaming)
        act_focus = QAction("Start Focus (25 min)", self)
        act_focus.triggered.connect(lambda: self.start_focus_timer())
        act_deep_work = QAction("Start Deep Work (50 min)", self)
        act_deep_work.triggered.connect(lambda: self.start_focus_timer(deep_work=True))
        act_break = QAction("Start Break (5 min)", self)
        act_break.triggered.connect(self.start_break_timer)
        act_pause_focus = QAction(
            "Resume Focus Timer" if self.focus_timer_paused else "Pause Focus Timer",
            self,
        )
        act_pause_focus.setEnabled(self.focus_timer_active)
        act_pause_focus.triggered.connect(self.toggle_pause_focus_timer)
        act_stop_focus = QAction("Stop Focus Timer", self)
        act_stop_focus.triggered.connect(self.stop_focus_timer)
        act_hide = QAction("Hide to Tray", self)
        act_hide.triggered.connect(self.hide_requested.emit)
        act_quit = QAction("Quit BLACK DRANZER", self)
        act_quit.triggered.connect(self.quit_requested.emit)

        menu.addAction(act_dock)
        menu.addAction(act_mic)
        menu.addAction(act_dash)
        menu.addSeparator()
        menu.addAction(act_roam)
        menu.addAction(act_focus)
        menu.addAction(act_deep_work)
        menu.addAction(act_break)
        menu.addAction(act_pause_focus)
        menu.addAction(act_stop_focus)
        menu.addSeparator()
        menu.addAction(act_hide)
        menu.addSeparator()
        menu.addAction(act_quit)
        menu.exec(global_pos)
