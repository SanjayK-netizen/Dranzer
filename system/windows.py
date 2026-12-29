"""Safe Windows application launcher, audio controls, and power actions.

BLACK DRANZER never executes arbitrary AI-generated shell commands. Only explicitly
allowlisted entries in `APPROVED_APPS` can run, and all consequential system,
shell, and power actions require explicit user confirmation (`confirmed=True`).
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

LaunchKind = Literal["executable", "uri", "folder", "hotkey_vk", "power"]

# Windows Virtual Key codes for media/volume control
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_KEYEVENTF_KEYUP = 0x0002

# Power action commands (never constructed from user text!)
_POWER_COMMANDS: dict[str, list[str]] = {
    "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
    "sleep": [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-Command",
        "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState([System.Windows.Forms.PowerState]::Suspend, $false, $false)",
    ],
    "shutdown": ["shutdown.exe", "/s", "/t", "15"],
    "restart": ["shutdown.exe", "/r", "/t", "15"],
    "cancel_shutdown": ["shutdown.exe", "/a"],
}


@dataclass(frozen=True)
class ApprovedApp:
    """Metadata describing an approved Windows application, folder, or control."""

    app_id: str
    display_name: str
    description: str
    target: str
    kind: LaunchKind = "executable"
    args: tuple[str, ...] = ()
    requires_confirmation: bool = False
    category: str = "Utilities"


def _user_folder(name: str) -> str:
    return str(Path.home() / name)


APPROVED_APPS: dict[str, ApprovedApp] = {
    # Productivity & Utilities
    "notepad": ApprovedApp("notepad", "Notepad", "Windows text editor.", "notepad.exe", category="Productivity"),
    "calculator": ApprovedApp("calculator", "Calculator", "Windows calculator app.", "calc.exe", category="Utilities"),
    "explorer": ApprovedApp("explorer", "File Explorer", "Browse local files and folders.", "explorer.exe", category="Utilities"),
    "paint": ApprovedApp("paint", "Paint", "Quick image editing and sketching.", "mspaint.exe", category="Utilities"),
    "snipping_tool": ApprovedApp("snipping_tool", "Snipping Tool", "Capture screenshots and screen clips.", "SnippingTool.exe", category="Utilities"),
    "screenshot": ApprovedApp("screenshot", "Screen Clip", "Open Windows screen capture overlay.", "ms-screenclip:", kind="uri", category="Utilities"),
    "clock": ApprovedApp("clock", "Clock", "Windows alarms and timers.", "ms-clock:", kind="uri", category="Utilities"),
    "camera": ApprovedApp("camera", "Camera", "Windows camera app.", "microsoft.windows.camera:", kind="uri", category="Utilities"),
    "calendar": ApprovedApp("calendar", "Calendar", "Windows calendar.", "outlookcal:", kind="uri", category="Productivity"),
    # User folders
    "downloads": ApprovedApp("downloads", "Downloads", "Open your Downloads folder.", _user_folder("Downloads"), kind="folder", category="Folders"),
    "documents": ApprovedApp("documents", "Documents", "Open your Documents folder.", _user_folder("Documents"), kind="folder", category="Folders"),
    "desktop": ApprovedApp("desktop", "Desktop", "Open your Desktop folder.", _user_folder("Desktop"), kind="folder", category="Folders"),
    "pictures": ApprovedApp("pictures", "Pictures", "Open your Pictures folder.", _user_folder("Pictures"), kind="folder", category="Folders"),
    # Audio controls
    "volume_up": ApprovedApp("volume_up", "Volume Up", "Increase system volume.", "volume_up", kind="hotkey_vk", category="Audio"),
    "volume_down": ApprovedApp("volume_down", "Volume Down", "Decrease system volume.", "volume_down", kind="hotkey_vk", category="Audio"),
    "volume_mute": ApprovedApp("volume_mute", "Mute Volume", "Toggle system mute.", "volume_mute", kind="hotkey_vk", category="Audio"),
    # Settings panes
    "settings": ApprovedApp("settings", "Windows Settings", "Open Windows 11 Settings.", "ms-settings:", kind="uri", requires_confirmation=True, category="System"),
    "wifi_settings": ApprovedApp("wifi_settings", "Wi-Fi Settings", "Open network & Wi-Fi settings.", "ms-settings:network-wifi", kind="uri", requires_confirmation=True, category="Settings"),
    "bluetooth_settings": ApprovedApp("bluetooth_settings", "Bluetooth Settings", "Manage Bluetooth devices.", "ms-settings:bluetooth", kind="uri", requires_confirmation=True, category="Settings"),
    "display_settings": ApprovedApp("display_settings", "Display Settings", "Adjust screen & brightness.", "ms-settings:display", kind="uri", requires_confirmation=True, category="Settings"),
    "sound_settings": ApprovedApp("sound_settings", "Sound Settings", "Configure audio devices.", "ms-settings:sound", kind="uri", requires_confirmation=True, category="Settings"),
    # Consequential system & power controls (mandatory confirmation)
    "task_manager": ApprovedApp("task_manager", "Task Manager", "Inspect processes and performance.", "taskmgr.exe", requires_confirmation=True, category="System"),
    "control_panel": ApprovedApp("control_panel", "Control Panel", "Classic Windows settings console.", "control.exe", requires_confirmation=True, category="System"),
    "terminal": ApprovedApp("terminal", "Windows Terminal", "Interactive command-line shell.", "wt.exe", requires_confirmation=True, category="System"),
    "powershell": ApprovedApp("powershell", "PowerShell", "Windows PowerShell console.", "powershell.exe", requires_confirmation=True, category="System"),
    "lock": ApprovedApp("lock", "Lock Laptop", "Lock the Windows session immediately.", "lock", kind="power", requires_confirmation=True, category="Power"),
    "sleep": ApprovedApp("sleep", "Sleep Laptop", "Put the computer to sleep.", "sleep", kind="power", requires_confirmation=True, category="Power"),
    "shutdown": ApprovedApp("shutdown", "Shutdown Laptop", "Shut down Windows (15s countdown).", "shutdown", kind="power", requires_confirmation=True, category="Power"),
    "restart": ApprovedApp("restart", "Restart Laptop", "Restart Windows (15s countdown).", "restart", kind="power", requires_confirmation=True, category="Power"),
    "cancel_shutdown": ApprovedApp("cancel_shutdown", "Cancel Shutdown", "Abort a pending shutdown or restart.", "cancel_shutdown", kind="power", requires_confirmation=False, category="Power"),
}


@dataclass(frozen=True)
class LaunchResult:
    ok: bool
    app_id: str
    display_name: str
    message: str
    needs_confirmation: bool = False
    error: str | None = None


def list_approved_apps(category: str | None = None) -> list[ApprovedApp]:
    apps = list(APPROVED_APPS.values())
    if category:
        lowered = category.strip().lower()
        apps = [app for app in apps if app.category.lower() == lowered]
    return apps


def get_approved_app(app_id: str) -> ApprovedApp | None:
    key = (app_id or "").strip().lower()
    return APPROVED_APPS.get(key)


def get_active_window_title() -> str:
    """Return the title of the currently focused Windows window."""
    if os.name != "nt":
        return "Unavailable on this platform"
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "No active window"
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return "Untitled window"
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value.strip() or "Untitled window"
    except Exception:
        return "Unable to inspect active window"


def _send_volume_vk(action: str) -> None:
    vk_map = {
        "volume_up": (_VK_VOLUME_UP, 3),
        "volume_down": (_VK_VOLUME_DOWN, 3),
        "volume_mute": (_VK_VOLUME_MUTE, 1),
    }
    vk, presses = vk_map[action]
    user32 = ctypes.windll.user32
    for _ in range(presses):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


class WindowsAppLauncher:
    """Launches only explicitly allowlisted Windows applications and safe controls."""

    def __init__(
        self,
        *,
        popen_fn: Callable[..., object] = subprocess.Popen,
        startfile_fn: Callable[[str], object] | None = None,
        which_fn: Callable[[str], str | None] = shutil.which,
        is_windows: bool | None = None,
        volume_fn: Callable[[str], None] | None = None,
    ) -> None:
        self._popen = popen_fn
        self._startfile = startfile_fn or getattr(os, "startfile", None)
        self._which = which_fn
        self._is_windows = (os.name == "nt") if is_windows is None else is_windows
        self._volume_fn = volume_fn or _send_volume_vk

    def launch(self, app_id: str, *, confirmed: bool = False) -> LaunchResult:
        raw_id = (app_id or "").strip().lower()
        app = get_approved_app(raw_id)
        if app is None:
            return LaunchResult(
                ok=False,
                app_id=raw_id,
                display_name=raw_id or "Unknown",
                message="Launch blocked.",
                error=(
                    f"Application '{raw_id}' is not in the approved allowlist. "
                    "Arbitrary commands cannot be executed."
                ),
            )

        if app.requires_confirmation and not confirmed:
            return LaunchResult(
                ok=False,
                app_id=app.app_id,
                display_name=app.display_name,
                needs_confirmation=True,
                message=f"Confirmation required before running {app.display_name}.",
            )

        if not self._is_windows:
            return LaunchResult(
                ok=False,
                app_id=app.app_id,
                display_name=app.display_name,
                message="Unsupported platform.",
                error="Windows application launching is only available on Windows.",
            )

        try:
            if app.kind == "uri":
                if self._startfile is None:
                    return LaunchResult(
                        ok=False,
                        app_id=app.app_id,
                        display_name=app.display_name,
                        message="URI launcher unavailable.",
                        error="os.startfile is not available in this environment.",
                    )
                self._startfile(app.target)
                return LaunchResult(True, app.app_id, app.display_name, f"Opened {app.display_name}.")

            if app.kind == "folder":
                if self._startfile is None:
                    return LaunchResult(
                        ok=False,
                        app_id=app.app_id,
                        display_name=app.display_name,
                        message="Folder launcher unavailable.",
                        error="os.startfile is not available in this environment.",
                    )
                target_path = Path(app.target)
                if not target_path.exists():
                    return LaunchResult(
                        ok=False,
                        app_id=app.app_id,
                        display_name=app.display_name,
                        message=f"{app.display_name} folder was not found.",
                        error=f"Directory does not exist: {target_path}",
                    )
                self._startfile(str(target_path))
                return LaunchResult(True, app.app_id, app.display_name, f"Opened {app.display_name}.")

            if app.kind == "hotkey_vk":
                self._volume_fn(app.target)
                return LaunchResult(True, app.app_id, app.display_name, f"Executed {app.display_name}.")

            if app.kind == "power":
                cmd = _POWER_COMMANDS[app.target]
                creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if app.target == "sleep" else 0
                if creation_flags:
                    self._popen(cmd, shell=False, close_fds=True, creationflags=creation_flags)
                else:
                    self._popen(cmd, shell=False, close_fds=True)
                msg = (
                    "Shutdown/restart cancelled."
                    if app.target == "cancel_shutdown"
                    else f"Initiated {app.display_name}."
                )
                return LaunchResult(True, app.app_id, app.display_name, msg)

            resolved = self._which(app.target)
            if resolved is None:
                return LaunchResult(
                    ok=False,
                    app_id=app.app_id,
                    display_name=app.display_name,
                    message=f"{app.display_name} was not found.",
                    error=f"Executable '{app.target}' is not available on this system.",
                )
            self._popen([resolved, *app.args], shell=False, close_fds=True)
            return LaunchResult(True, app.app_id, app.display_name, f"Launched {app.display_name}.")
        except OSError as exc:
            return LaunchResult(
                ok=False,
                app_id=app.app_id,
                display_name=app.display_name,
                message=f"Failed to open {app.display_name}.",
                error=str(exc),
            )
