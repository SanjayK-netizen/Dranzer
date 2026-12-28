"""On-demand clipboard reading helper for BLACK DRANZER.

Reads clipboard text only when the user explicitly clicks the Clip button
or asks BLACK DRANZER to summarize copied content. Never monitors in the background.
"""

from __future__ import annotations

import os


def read_clipboard_text(max_chars: int = 8000) -> tuple[bool, str]:
    """Read current plain text from the Windows clipboard safely."""
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            text = (app.clipboard().text() or "").strip()
            if not text:
                return False, "Clipboard is currently empty."
            return True, text[:max_chars]
    except Exception:
        pass

    if os.name == "nt":
        try:
            import subprocess

            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            text = (proc.stdout or "").strip()
            if not text:
                return False, "Clipboard is currently empty."
            return True, text[:max_chars]
        except Exception as exc:
            return False, f"Unable to read clipboard: {exc}"

    return False, "Clipboard access is unavailable in this environment."
