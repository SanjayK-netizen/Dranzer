"""Global Windows hotkey listener (Ctrl + Alt + A) using pure Win32 ctypes."""

from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable
from ctypes import wintypes

_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_NOREPEAT = 0x4000
_VK_A = 0x41
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_HOTKEY_ID = 0xA5B0


class GlobalHotkeyListener:
    """Registers `Ctrl + Alt + A` globally on Windows without extra dependencies."""

    def __init__(self, on_triggered: Callable[[], None]) -> None:
        self._on_triggered = on_triggered
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._registered = False
        self._error: str | None = None

    @property
    def is_registered(self) -> bool:
        return self._registered

    @property
    def last_error(self) -> str | None:
        return self._error

    def start(self) -> tuple[bool, str]:
        if os.name != "nt":
            self._error = "Global hotkey is only available on Windows."
            return False, self._error
        if self._thread is not None and self._thread.is_alive():
            return self._registered, "Global hotkey already active."

        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="dranzer-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        if self._registered:
            return True, "Global hotkey Ctrl + Alt + A active."
        return False, self._error or "Could not register Ctrl + Alt + A (may already be in use)."

    def stop(self) -> None:
        if self._thread_id is not None and os.name == "nt":
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = None
        self._registered = False

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        mods = _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT
        if not user32.RegisterHotKey(None, _HOTKEY_ID, mods, _VK_A):
            self._registered = False
            self._error = "Ctrl + Alt + A is already in use by another application."
            self._ready.set()
            return

        self._registered = True
        self._error = None
        self._ready.set()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                    try:
                        self._on_triggered()
                    except Exception:
                        pass
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnregisterHotKey(None, _HOTKEY_ID)
            self._registered = False
