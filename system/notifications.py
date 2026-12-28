"""Desktop notification service for BLACK DRANZER on Windows 11.

Supports two safe backends:
1. A registered UI handler (e.g. PySide6 `QSystemTrayIcon.showMessage` in Stage 5).
2. Native Windows Toast notifications via PowerShell WinRT, passing title and
   body strictly through environment variables so untrusted text can never be
   interpreted as script code.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

# Fixed script reading inputs only from environment variables (no string interpolation).
_WIN_TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$title = $env:DRANZER_NOTIFY_TITLE
$body = $env:DRANZER_NOTIFY_BODY
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$escapedTitle = [System.Security.SecurityElement]::Escape($title)
$escapedBody = [System.Security.SecurityElement]::Escape($body)
$template = "<toast><visual><binding template='ToastGeneric'><text>$escapedTitle</text><text>$escapedBody</text></binding></visual></toast>"
$xml.LoadXml($template)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('BLACK DRANZER')
$notifier.Show($toast)
"""

NotificationHandler = Callable[[str, str], None]


@dataclass(frozen=True)
class NotificationResult:
    """Result returned after attempting to display a desktop notification."""

    ok: bool
    backend: str
    title: str
    message: str
    error: str | None = None


class NotificationService:
    """Sends non-blocking desktop notifications with safe fallbacks."""

    def __init__(
        self,
        *,
        app_name: str = "BLACK DRANZER",
        handler: NotificationHandler | None = None,
        run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        is_windows: bool | None = None,
    ) -> None:
        self.app_name = app_name
        self._handler = handler
        self._run = run_fn
        self._is_windows = (os.name == "nt") if is_windows is None else is_windows

    def set_handler(self, handler: NotificationHandler | None) -> None:
        """Attach or clear a custom notification handler (e.g. Qt tray icon)."""
        self._handler = handler

    def notify(self, title: str, message: str, *, timeout_seconds: int = 5) -> NotificationResult:
        """Display a desktop notification safely.

        Args:
            title: Short notification heading.
            message: Body text shown in the notification.
            timeout_seconds: Maximum wait time when invoking Windows toast API.
        """
        clean_title = (title or self.app_name).strip()[:120]
        clean_message = (message or "").strip()[:500]
        if not clean_message:
            return NotificationResult(
                ok=False,
                backend="none",
                title=clean_title,
                message="",
                error="Notification message cannot be empty.",
            )

        if self._handler is not None:
            try:
                self._handler(clean_title, clean_message)
                return NotificationResult(
                    ok=True,
                    backend="ui_handler",
                    title=clean_title,
                    message=clean_message,
                )
            except Exception as exc:
                return NotificationResult(
                    ok=False,
                    backend="ui_handler",
                    title=clean_title,
                    message=clean_message,
                    error=str(exc),
                )

        if not self._is_windows:
            return NotificationResult(
                ok=False,
                backend="unsupported",
                title=clean_title,
                message=clean_message,
                error="Native Windows toast notifications are only available on Windows.",
            )

        env = os.environ.copy()
        env["DRANZER_NOTIFY_TITLE"] = clean_title
        env["DRANZER_NOTIFY_BODY"] = clean_message

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = self._run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    _WIN_TOAST_SCRIPT,
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
                creationflags=creation_flags,
            )
            if proc.returncode == 0:
                return NotificationResult(
                    ok=True,
                    backend="windows_toast",
                    title=clean_title,
                    message=clean_message,
                )
            stderr = (proc.stderr or "").strip() or f"Exit code {proc.returncode}"
            return NotificationResult(
                ok=False,
                backend="windows_toast",
                title=clean_title,
                message=clean_message,
                error=stderr,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return NotificationResult(
                ok=False,
                backend="windows_toast",
                title=clean_title,
                message=clean_message,
                error=str(exc),
            )
