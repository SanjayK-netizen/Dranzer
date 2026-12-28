"""Unit tests for system.windows safe allowlisted app launcher."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from system.windows import WindowsAppLauncher, get_approved_app, list_approved_apps


class TestWindowsAppLauncher(unittest.TestCase):
    def test_allowlist_contains_expected_apps(self) -> None:
        apps = list_approved_apps()
        ids = {app.app_id for app in apps}
        self.assertIn("notepad", ids)
        self.assertIn("calculator", ids)
        self.assertIn("explorer", ids)
        self.assertIn("settings", ids)
        self.assertTrue(get_approved_app("terminal").requires_confirmation)

        system_apps = list_approved_apps(category="System")
        self.assertTrue(all(a.category == "System" for a in system_apps))

    def test_blocks_unlisted_and_arbitrary_commands(self) -> None:
        popen = MagicMock()
        launcher = WindowsAppLauncher(popen_fn=popen, is_windows=True)

        for attempt in ("cmd.exe /c del *", "rm -rf /", "regedit", ""):
            res = launcher.launch(attempt, confirmed=True)
            self.assertFalse(res.ok)
            self.assertIn("allowlist", (res.error or "").lower())

        popen.assert_not_called()

    def test_requires_confirmation_for_consequential_apps(self) -> None:
        popen = MagicMock()
        launcher = WindowsAppLauncher(
            popen_fn=popen,
            which_fn=lambda exe: f"C:\\Windows\\System32\\{exe}",
            is_windows=True,
        )

        blocked = launcher.launch("task_manager", confirmed=False)
        self.assertFalse(blocked.ok)
        self.assertTrue(blocked.needs_confirmation)
        popen.assert_not_called()

        allowed = launcher.launch("task_manager", confirmed=True)
        self.assertTrue(allowed.ok)
        popen.assert_called_once()
        self.assertFalse(popen.call_args.kwargs.get("shell"))

    def test_launches_standard_executable_without_shell(self) -> None:
        popen = MagicMock()
        launcher = WindowsAppLauncher(
            popen_fn=popen,
            which_fn=lambda exe: f"C:\\Windows\\System32\\{exe}",
            is_windows=True,
        )

        res = launcher.launch("notepad")
        self.assertTrue(res.ok)
        popen.assert_called_once_with(
            ["C:\\Windows\\System32\\notepad.exe"],
            shell=False,
            close_fds=True,
        )

    def test_launches_uri_settings_with_confirmation(self) -> None:
        startfile = MagicMock()
        launcher = WindowsAppLauncher(startfile_fn=startfile, is_windows=True)

        blocked = launcher.launch("settings", confirmed=False)
        self.assertTrue(blocked.needs_confirmation)
        startfile.assert_not_called()

        res = launcher.launch("settings", confirmed=True)
        self.assertTrue(res.ok)
        startfile.assert_called_once_with("ms-settings:")

    def test_missing_executable_reports_error(self) -> None:
        popen = MagicMock()
        launcher = WindowsAppLauncher(
            popen_fn=popen,
            which_fn=lambda _exe: None,
            is_windows=True,
        )
        res = launcher.launch("snipping_tool")
        self.assertFalse(res.ok)
        self.assertIn("not available", (res.error or "").lower())
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
