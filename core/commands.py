"""Safe natural-language local command router for BLACK DRANZER.

Intercepts explicit, allowlisted desktop commands (diagnostics, approved apps,
settings panes, volume controls, web shortcuts, notes, reminders, clipboard
summaries, active window, and power controls) before falling back to the AI
model. Never runs arbitrary shell commands.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ActionKind = Literal[
    "none",
    "reply",
    "app_launch",
    "web_open",
    "web_google",
    "web_youtube",
    "clipboard_summarize",
    "note_saved",
    "reminder_saved",
    "social_studio",
    "focus_timer",
]


@dataclass(frozen=True)
class CommandMatch:
    kind: ActionKind = "none"
    payload: str = ""
    reply_text: str = ""
    title: str = ""
    delay_seconds: float = 0.0
    needs_confirmation: bool = False


_APP_ALIASES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("cancel shutdown", "abort shutdown", "stop shutdown"), "cancel_shutdown"),
    (("task manager", "taskmgr"), "task_manager"),
    (("control panel",), "control_panel"),
    (("windows terminal", "open terminal", "terminal"), "terminal"),
    (("powershell",), "powershell"),
    (("wifi settings", "wi-fi settings", "network settings"), "wifi_settings"),
    (("bluetooth settings", "bluetooth"), "bluetooth_settings"),
    (("display settings", "screen settings", "brightness settings"), "display_settings"),
    (("sound settings", "audio settings"), "sound_settings"),
    (("windows settings", "open settings", "settings"), "settings"),
    (("snipping tool", "screenshot", "screen clip", "take screenshot"), "screenshot"),
    (("notepad",), "notepad"),
    (("calculator", "calc"), "calculator"),
    (("file explorer", "explorer", "files"), "explorer"),
    (("paint",), "paint"),
    (("clock", "alarm", "alarms"), "clock"),
    (("camera",), "camera"),
    (("calendar",), "calendar"),
    (("downloads",), "downloads"),
    (("documents",), "documents"),
    (("desktop",), "desktop"),
    (("pictures",), "pictures"),
    (("volume up", "louder", "increase volume", "turn up volume"), "volume_up"),
    (("volume down", "quieter", "decrease volume", "lower volume", "turn down volume"), "volume_down"),
    (("mute volume", "toggle mute", "silence volume"), "volume_mute"),
    (("lock laptop", "lock pc", "lock computer", "lock screen"), "lock"),
    (("sleep laptop", "sleep pc", "put to sleep", "go to sleep"), "sleep"),
    (("shutdown my laptop", "shut down my laptop", "shutdown laptop", "shutdown pc", "shut down pc", "shutdown computer"), "shutdown"),
    (("restart my laptop", "restart laptop", "restart pc", "reboot laptop", "reboot pc"), "restart"),
)

_NOTE_RE = re.compile(
    r"^(?:save|add|take|create)\s+(?:a\s+)?note(?:\s+called|\s+titled)?\s+([^:]+):\s*(.+)$",
    re.IGNORECASE,
)
_REMIND_RE = re.compile(
    r"^remind\s+me\s+in\s+(\d+(?:\.\d+)?)\s*(second|seconds|sec|secs|minute|minutes|min|mins|hour|hours|hr|hrs)\s+(?:to\s+)?(.+)$",
    re.IGNORECASE,
)
_GOOGLE_RE = re.compile(r"^(?:search\s+google\s+for|google\s+search|google)\s+(.+)$", re.IGNORECASE)
_YOUTUBE_RE = re.compile(r"^(?:search\s+youtube\s+for|youtube\s+search|play\s+on\s+youtube)\s+(.+)$", re.IGNORECASE)
_SOCIAL_DRAFT_RE = re.compile(
    r"^(?:draft|write|create)\s+(?:a\s+)?(?:(witty|professional|friendly|educational|inspiring)\s+)?"
    r"(linkedin|x(?:\s*/\s*twitter)?|twitter|instagram|youtube)\s+"
    r"(?:post|caption)\s+(?:about|for)\s+(.+)$",
    re.IGNORECASE,
)


def parse_local_command(text: str) -> CommandMatch:
    """Inspect user input and return a structured safe local command match."""
    raw = (text or "").strip()
    if not raw:
        return CommandMatch()
    lowered = raw.lower().rstrip(".!?")

    social_m = _SOCIAL_DRAFT_RE.match(raw.rstrip(".!?"))
    if social_m:
        platform_text = re.sub(r"\s*/\s*twitter", "", social_m.group(2).lower()).strip()
        platform = "x" if platform_text == "twitter" else platform_text
        return CommandMatch(
            kind="social_studio",
            payload=social_m.group(3).strip(),
            title=platform,
            reply_text=(social_m.group(1) or "professional").lower(),
        )
    if lowered in ("show my scheduled posts", "show scheduled posts", "list scheduled posts"):
        return CommandMatch(kind="reply", payload="scheduled_posts")

    if lowered in ("start focus", "start focus timer", "start 25 minute focus", "start pomodoro", "focus mode", "25 minute timer"):
        return CommandMatch(kind="focus_timer", payload="start_focus")
    if lowered in ("start deep work", "start deep work timer", "start 50 minute focus"):
        return CommandMatch(kind="focus_timer", payload="start_deep_work")
    if lowered in ("start break", "start break timer", "start 5 minute break", "5 minute break"):
        return CommandMatch(kind="focus_timer", payload="start_break")
    if lowered in ("stop timer", "stop focus timer", "cancel focus timer", "stop focus", "stop pomodoro", "cancel timer"):
        return CommandMatch(kind="focus_timer", payload="stop_timer")

    # Notes
    note_m = _NOTE_RE.match(raw)
    if note_m:
        return CommandMatch(
            kind="note_saved",
            title=note_m.group(1).strip(),
            payload=note_m.group(2).strip(),
        )
    if lowered in ("list my notes", "show my notes", "show notes", "my notes", "notes"):
        return CommandMatch(kind="reply", payload="list_notes")

    # Reminders
    rem_m = _REMIND_RE.match(raw.rstrip(".!?"))
    if rem_m:
        amount = float(rem_m.group(1))
        unit = rem_m.group(2).lower()
        body = rem_m.group(3).strip()
        if unit.startswith("sec"):
            secs = amount
        elif unit.startswith("min"):
            secs = amount * 60.0
        else:
            secs = amount * 3600.0
        return CommandMatch(kind="reminder_saved", payload=body, delay_seconds=secs)

    # Web shortcuts
    google_m = _GOOGLE_RE.match(raw.rstrip(".!?"))
    if google_m:
        return CommandMatch(kind="web_google", payload=google_m.group(1).strip())
    yt_m = _YOUTUBE_RE.match(raw.rstrip(".!?"))
    if yt_m:
        return CommandMatch(kind="web_youtube", payload=yt_m.group(1).strip())
    for site in ("github", "youtube", "gmail", "stackoverflow"):
        if lowered in (f"open {site}", site):
            return CommandMatch(kind="web_open", payload=site)

    # Clipboard & active window
    if lowered in (
        "what i just copied",
        "summarize what i just copied",
        "summarize clipboard",
        "read clipboard",
        "summarize my clipboard",
    ):
        return CommandMatch(kind="clipboard_summarize")
    if lowered in (
        "what window do i have open",
        "active window",
        "current window",
    ):
        return CommandMatch(kind="reply", payload="active_window")

    # Diagnostics
    if lowered in (
        "what's using my ram",
        "whats using my ram",
        "top processes",
        "memory hogs",
    ):
        return CommandMatch(kind="reply", payload="top_processes")
    if lowered in ("system status", "status report", "diagnostics", "system diagnostics", "health check"):
        return CommandMatch(kind="reply", payload="system_status")
    if lowered in ("battery status", "battery", "how is my battery", "check battery"):
        return CommandMatch(kind="reply", payload="battery")
    if lowered in ("cpu usage", "cpu", "check cpu"):
        return CommandMatch(kind="reply", payload="cpu")
    if lowered in ("ram usage", "ram", "memory usage", "check ram"):
        return CommandMatch(kind="reply", payload="ram")
    if lowered in ("wifi", "wi-fi", "network", "network status", "internet status"):
        return CommandMatch(kind="reply", payload="network")
    if lowered in ("time", "what time is it", "current time", "date", "date and time", "what is the date"):
        return CommandMatch(kind="reply", payload="time")

    # Apps, folders, audio, settings, and power controls
    for aliases, app_id in _APP_ALIASES:
        for alias in aliases:
            if lowered == alias or lowered == f"open {alias}" or lowered == f"launch {alias}":
                return CommandMatch(kind="app_launch", payload=app_id)

    return CommandMatch()
