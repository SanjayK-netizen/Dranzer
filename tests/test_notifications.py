"""Unit tests for system.notifications."""

from __future__ import annotations

import subprocess
import unittest
from unittest.mock import MagicMock

from system.notifications import NotificationService


class TestNotificationService(unittest.TestCase):
    def test_rejects_empty_message(self) -> None:
        svc = NotificationService(is_windows=True)
        res = svc.notify("BLACK DRANZER", "   ")
        self.assertFalse(res.ok)
        self.assertIn("empty", (res.error or "").lower())

    def test_uses_registered_ui_handler_first(self) -> None:
        handler = MagicMock()
        run_fn = MagicMock()
        svc = NotificationService(handler=handler, run_fn=run_fn, is_windows=True)

        res = svc.notify("System Alert", "CPU temperature elevated.")
        self.assertTrue(res.ok)
        self.assertEqual(res.backend, "ui_handler")
        handler.assert_called_once_with("System Alert", "CPU temperature elevated.")
        run_fn.assert_not_called()

    def test_windows_toast_passes_text_via_env_not_script(self) -> None:
        run_fn = MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="",
                stderr="",
            )
        )
        svc = NotificationService(run_fn=run_fn, is_windows=True)

        evil_body = "Test'; Remove-Item C:\\Important #"
        res = svc.notify("BLACK DRANZER", evil_body)
        self.assertTrue(res.ok)
        self.assertEqual(res.backend, "windows_toast")

        call_args = run_fn.call_args
        command_list = call_args.args[0]
        self.assertNotIn(evil_body, " ".join(command_list))
        self.assertEqual(call_args.kwargs["env"]["DRANZER_NOTIFY_BODY"], evil_body)

    def test_windows_toast_failure_returns_error(self) -> None:
        run_fn = MagicMock(
            return_value=subprocess.CompletedProcess(
                args=[],
                returncode=1,
                stdout="",
                stderr="Toast disabled",
            )
        )
        svc = NotificationService(run_fn=run_fn, is_windows=True)
        res = svc.notify("BLACK DRANZER", "Hello")
        self.assertFalse(res.ok)
        self.assertEqual(res.error, "Toast disabled")

    def test_non_windows_without_handler_returns_unsupported(self) -> None:
        svc = NotificationService(is_windows=False)
        res = svc.notify("BLACK DRANZER", "Hello")
        self.assertFalse(res.ok)
        self.assertEqual(res.backend, "unsupported")


if __name__ == "__main__":
    unittest.main()
