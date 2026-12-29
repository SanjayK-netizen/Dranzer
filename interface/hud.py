"""Animated futuristic concentric-ring HUD and audio waveform widget."""

from __future__ import annotations

import math
from enum import Enum

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from interface import theme


class HudState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    ALERT = "ALERT"


class BlackDranzerHUDWidget(QWidget):
    """Custom `QPainter` HUD featuring rotating silver rings and audio waveform."""

    def __init__(self, parent: QWidget | None = None, *, compact: bool = False) -> None:
        super().__init__(parent)
        self._compact = compact
        self._state = HudState.IDLE
        self._phase = 0.0
        self._angle_outer = 0.0
        self._angle_mid = 0.0
        self._angle_inner = 0.0
        self._target_level = 0.0
        self._level = 0.0
        self._subtitle = "STANDBY"
        self.setMinimumSize(140, 140) if compact else self.setMinimumSize(260, 210)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS smooth & light on CPU
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        if self._timer.isActive():
            self._timer.stop()
        super().hideEvent(event)

    @property
    def state(self) -> HudState:
        return self._state

    def set_state(self, state: HudState, subtitle: str | None = None) -> None:
        self._state = state
        if subtitle is not None:
            self._subtitle = subtitle.upper()
        else:
            default_map = {
                HudState.IDLE: "STANDBY",
                HudState.LISTENING: "LISTENING",
                HudState.THINKING: "PROCESSING",
                HudState.SPEAKING: "RESPONDING",
                HudState.ALERT: "ALERT",
            }
            self._subtitle = default_map.get(state, "STANDBY")
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._target_level = max(0.0, min(1.0, float(level)))

    def _tick(self) -> None:
        speed = {
            HudState.IDLE: 0.45,
            HudState.LISTENING: 1.5,
            HudState.THINKING: 2.8,
            HudState.SPEAKING: 1.35,
            HudState.ALERT: 2.0,
        }[self._state]

        self._angle_outer = (self._angle_outer + speed * 0.65) % 360.0
        self._angle_mid = (self._angle_mid - speed * 1.1) % 360.0
        self._angle_inner = (self._angle_inner + speed * 1.8) % 360.0
        self._phase += 0.085 * max(0.7, speed * 0.7)

        # Smooth interpolation toward target audio amplitude.
        self._level += (self._target_level - self._level) * 0.25
        self.update()

    def _accent_color(self, alpha: int = 255) -> QColor:
        if self._state == HudState.ALERT:
            col = QColor(theme.ACCENT_ALERT)
        elif self._state == HudState.LISTENING:
            col = QColor("#EBF0F7")
        elif self._state == HudState.THINKING:
            col = QColor("#CBD4E3")
        elif self._state == HudState.SPEAKING:
            col = QColor("#E2E7F0")
        else:
            col = QColor("#B4BDCC")
        col.setAlpha(max(0, min(255, alpha)))
        return col

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        if self._compact:
            cx, cy = w * 0.5, h * 0.5
            radius = min(w, h) * 0.44
        else:
            cx, cy = w * 0.5, h * 0.46
            radius = min(w * 0.40, h * 0.39)

        if radius <= 10:
            return

        # Subtle ambient core glow
        pulse = 0.5 + 0.5 * math.sin(self._phase * 1.6)
        glow_radius = radius * (0.95 + 0.14 * self._level + 0.04 * pulse)
        glow = QRadialGradient(QPointF(cx, cy), glow_radius)
        glow.setColorAt(0.0, self._accent_color(44 + int(40 * self._level)))
        glow.setColorAt(0.45, self._accent_color(18))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(glow)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), glow_radius, glow_radius)

        # Ring 1: Outer segmented rotating arc
        r1 = radius
        rect1 = QRectF(cx - r1, cy - r1, r1 * 2, r1 * 2)
        pen1 = QPen(self._accent_color(155), 1.6)
        pen1.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen1)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for offset in (0, 120, 240):
            painter.drawArc(rect1, int((self._angle_outer + offset) * 16), 72 * 16)

        # Fine outer base hairline
        painter.setPen(QPen(self._accent_color(38), 1.0))
        painter.drawEllipse(rect1)

        # Ring 2: Precision radial ticks
        r2 = radius * 0.85
        tick_count = 36
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._angle_mid * 0.25)
        for i in range(tick_count):
            major = (i % 6 == 0)
            tick_len = radius * (0.07 if major else 0.035)
            painter.setPen(QPen(self._accent_color(140 if major else 55), 1.4 if major else 0.9))
            painter.drawLine(QPointF(r2 - tick_len, 0), QPointF(r2, 0))
            painter.rotate(360.0 / tick_count)
        painter.restore()

        # Ring 3: Counter-rotating orbital arc
        r3 = radius * 0.69
        rect3 = QRectF(cx - r3, cy - r3, r3 * 2, r3 * 2)
        pen3 = QPen(self._accent_color(195), 2.2)
        pen3.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen3)
        for offset in (25, 205):
            painter.drawArc(rect3, int((self._angle_mid + offset) * 16), 110 * 16)

        # Ring 4: Inner fast ring
        r4 = radius * (0.50 + 0.04 * self._level + 0.015 * pulse)
        rect4 = QRectF(cx - r4, cy - r4, r4 * 2, r4 * 2)
        pen4 = QPen(self._accent_color(115), 1.2)
        pen4.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen4)
        painter.drawArc(rect4, int(self._angle_inner * 16), 360 * 16)

        # Center reactor disk
        r_core = radius * 0.34
        core_grad = QRadialGradient(QPointF(cx, cy), r_core)
        core_grad.setColorAt(0.0, self._accent_color(90 + int(95 * self._level)))
        core_grad.setColorAt(0.65, QColor(20, 24, 32, 220))
        core_grad.setColorAt(1.0, QColor(11, 13, 18, 245))
        painter.setBrush(core_grad)
        painter.setPen(QPen(self._accent_color(170), 1.2))
        painter.drawEllipse(QPointF(cx, cy), r_core, r_core)

        # Inner text: state label inside core
        painter.setPen(self._accent_color(235))
        core_font = QFont("Segoe UI", 8 if self._compact else 6, QFont.Weight.Bold)
        core_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
        painter.setFont(core_font)
        label_text = "BD" if self._compact else "BLACK DRANZER"
        painter.drawText(
            QRectF(cx - r_core, cy - 12, r_core * 2, 24),
            Qt.AlignmentFlag.AlignCenter,
            label_text,
        )

        # Audio waveform bar strip below HUD (full mode)
        if not self._compact:
            bar_count = 32
            wave_width = min(w * 0.72, 340.0)
            start_x = cx - wave_width * 0.5
            wave_y = cy + radius + 24.0
            if wave_y + 18.0 < h:
                step = wave_width / max(1, bar_count - 1)
                active_amp = max(
                    self._level,
                    0.42 if self._state == HudState.THINKING else 0.08,
                )
                for i in range(bar_count):
                    x = start_x + i * step
                    center_weight = 1.0 - abs((i / (bar_count - 1)) * 2.0 - 1.0)
                    osc = 0.5 + 0.5 * math.sin(self._phase * 2.3 + i * 0.52)
                    bar_h = 3.0 + center_weight * active_amp * (18.0 * osc + 5.0)
                    painter.setPen(QPen(self._accent_color(75 + int(155 * center_weight * active_amp)), 2.2))
                    painter.drawLine(QPointF(x, wave_y - bar_h * 0.5), QPointF(x, wave_y + bar_h * 0.5))

                sub_font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
                sub_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.4)
                painter.setFont(sub_font)
                painter.setPen(QColor(theme.TEXT_MUTED))
                painter.drawText(
                    QRectF(cx - 120, wave_y + 14, 240, 18),
                    Qt.AlignmentFlag.AlignCenter,
                    self._subtitle,
                )
