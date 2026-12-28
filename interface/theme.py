"""Graphite-black and metallic-silver visual theme for BLACK DRANZER."""

from __future__ import annotations

# Core palette
BG_OBSIDIAN = "#08090C"
BG_GRAPHITE = "#0D0F14"
BG_SURFACE = "#13161D"
BG_ELEVATED = "#1A1E28"
BG_INPUT = "#0F1218"

BORDER_SUBTLE = "#262B36"
BORDER_ACCENT = "#454D5E"
BORDER_SILVER = "#7A8494"

TEXT_PRIMARY = "#E6E9EE"
TEXT_SILVER = "#C3C9D4"
TEXT_MUTED = "#7F8899"
TEXT_DIM = "#575F70"

ACCENT_SILVER = "#D4DAE4"
ACCENT_STEEL = "#9BA5B8"
ACCENT_ALERT = "#D15353"
ACCENT_OK = "#8FB3A1"
ACCENT_WARN = "#C7A86D"

FONT_FAMILY = '"Segoe UI", "Inter", sans-serif'
MONO_FONT = '"Cascadia Mono", "Consolas", monospace'

BLACK_DRANZER_QSS = f"""
QMainWindow, QDialog {{
    background-color: {BG_OBSIDIAN};
    color: {TEXT_PRIMARY};
    font-family: {FONT_FAMILY};
    font-size: 13px;
}}

QWidget {{
    color: {TEXT_PRIMARY};
    font-family: {FONT_FAMILY};
    selection-background-color: #3A4252;
    selection-color: {TEXT_PRIMARY};
}}

QFrame#panel, QFrame#sidebar {{
    background-color: {BG_GRAPHITE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 12px;
}}

QFrame#headerBar {{
    background-color: {BG_GRAPHITE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 12px;
}}

QFrame#card {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 10px;
}}

QFrame#chatUser {{
    background-color: #1F2430;
    border: 1px solid {BORDER_ACCENT};
    border-radius: 12px;
}}

QFrame#chatAssistant {{
    background-color: {BG_SURFACE};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 12px;
}}

QLabel#brandTitle {{
    color: {TEXT_PRIMARY};
    font-size: 19px;
    font-weight: 700;
    letter-spacing: 5px;
}}

QLabel#sectionTitle {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 2px;
}}

QLabel#statusBadgeOk {{
    background-color: #17211C;
    color: {ACCENT_OK};
    border: 1px solid #2C4036;
    border-radius: 9px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}

QLabel#statusBadgeWarn {{
    background-color: #261C1C;
    color: {ACCENT_ALERT};
    border: 1px solid #4A2B2B;
    border-radius: 9px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}

QLabel#metricValue {{
    color: {TEXT_PRIMARY};
    font-family: {MONO_FONT};
    font-size: 18px;
    font-weight: 600;
}}

QLabel#mutedText {{
    color: {TEXT_MUTED};
    font-size: 11px;
}}

QPushButton {{
    background-color: {BG_ELEVATED};
    color: {TEXT_SILVER};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: #242A38;
    border-color: {BORDER_ACCENT};
    color: {TEXT_PRIMARY};
}}

QPushButton:pressed {{
    background-color: #12161E;
}}

QPushButton:disabled {{
    color: {TEXT_DIM};
    background-color: {BG_SURFACE};
    border-color: #1E222B;
}}

QPushButton#primaryBtn {{
    background-color: {ACCENT_SILVER};
    color: {BG_OBSIDIAN};
    border: 1px solid {ACCENT_SILVER};
    font-weight: 700;
}}

QPushButton#primaryBtn:hover {{
    background-color: #FFFFFF;
}}

QPushButton#activeBtn {{
    background-color: #283040;
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_SILVER};
    font-weight: 600;
}}

QPushButton#dangerBtn {{
    background-color: #241719;
    color: {ACCENT_ALERT};
    border: 1px solid #4C2A2E;
}}

QPushButton#dangerBtn:hover {{
    background-color: #351E22;
    border-color: {ACCENT_ALERT};
}}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background-color: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
    padding: 7px 10px;
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
    border-color: {BORDER_SILVER};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QListWidget {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QListWidget::item {{
    background-color: transparent;
    color: {TEXT_SILVER};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 9px;
    margin-bottom: 3px;
}}

QListWidget::item:hover {{
    background-color: {BG_SURFACE};
    border-color: {BORDER_SUBTLE};
}}

QListWidget::item:selected {{
    background-color: {BG_ELEVATED};
    border-color: {BORDER_ACCENT};
    color: {TEXT_PRIMARY};
}}

QProgressBar {{
    background-color: #1B2029;
    border: none;
    border-radius: 3px;
    height: 6px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {ACCENT_SILVER};
    border-radius: 3px;
}}

QScrollArea {{
    background-color: transparent;
    border: none;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {BORDER_ACCENT};
    border-radius: 3px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {BORDER_SILVER};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QCheckBox {{
    color: {TEXT_SILVER};
    spacing: 8px;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_ACCENT};
    background-color: {BG_INPUT};
}}

QCheckBox::indicator:checked {{
    background-color: {ACCENT_SILVER};
    border-color: {ACCENT_SILVER};
}}

QMenu {{
    background-color: {BG_ELEVATED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_ACCENT};
    border-radius: 8px;
    padding: 5px;
}}

QMenu::item {{
    padding: 6px 18px;
    border-radius: 5px;
}}

QMenu::item:selected {{
    background-color: #2B3342;
}}

QToolTip {{
    background-color: {BG_ELEVATED};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_ACCENT};
    padding: 4px 8px;
    border-radius: 6px;
}}
"""
