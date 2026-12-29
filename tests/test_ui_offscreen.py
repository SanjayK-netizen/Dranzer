"""Offscreen PySide6 UI tests verifying widgets, Dashboard, and Floating PC Bot."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class TestOffscreenUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_dashboard_and_floating_construct_and_update(self) -> None:
        from interface import theme
        from interface.dashboard import DashboardWindow
        from interface.floating import FloatingAssistantWindow
        from interface.hud import HudState
        from system.diagnostics import BatteryInfo, SystemSnapshot

        self.app.setStyleSheet(theme.BLACK_DRANZER_QSS)

        dash = DashboardWindow()
        self.assertFalse(dash._hud._timer.isActive())
        dash.set_provider_badge("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b", True)
        dash.set_hud_state(HudState.LISTENING, "LISTENING")
        self.assertEqual(dash._mic_btn.text(), "Listening...")
        dash.set_hud_state(HudState.THINKING, "THINKING")
        self.assertEqual(dash._mic_btn.text(), "Mic")
        dash.set_audio_level(0.6)
        dash.append_message("user", "Hello")
        dash.append_message("assistant", "Good evening, Sir.", "nemotron")
        dash.append_streaming_delta("Part 1 ", "nemotron")
        dash.append_streaming_delta("Part 2", "nemotron")
        self.assertEqual(dash._streaming_bubble._text, "Part 1 Part 2")
        dash.finalize_streaming_message("Part 1 Part 2", "nemotron-final")
        self.assertIsNone(dash._streaming_bubble)
        dash.update_telemetry(
            SystemSnapshot(
                cpu_percent=15.0,
                cpu_cores_logical=16,
                ram_percent=52.0,
                ram_used_gb=8.3,
                ram_total_gb=16.0,
                disk_percent=40.0,
                disk_used_gb=200.0,
                disk_total_gb=500.0,
                battery=BatteryInfo(78.0, True, None),
                uptime_text="3h 12m",
                date_text="Monday, 28 Dec 2026",
                time_text="11:30:00 AM",
                platform_name="Windows 11",
                timestamp_iso="2026-12-28T11:30:00",
                network_name="Wi-Fi",
                network_connected=True,
                top_processes=(),
            )
        )
        from system.diagnostics import ProcessInfo

        snap_procs = SystemSnapshot(
            cpu_percent=15.0,
            cpu_cores_logical=16,
            ram_percent=52.0,
            ram_used_gb=8.3,
            ram_total_gb=16.0,
            disk_percent=40.0,
            disk_used_gb=200.0,
            disk_total_gb=500.0,
            battery=BatteryInfo(78.0, True, None),
            uptime_text="3h 12m",
            date_text="Monday, 28 Dec 2026",
            time_text="11:30:00 AM",
            platform_name="Windows 11",
            timestamp_iso="2026-12-28T11:30:00",
            network_name="Wi-Fi",
            network_connected=True,
            top_processes=(ProcessInfo(1, "python.exe", 200.0), ProcessInfo(2, "code.exe", 150.0)),
        )
        dash.update_telemetry(snap_procs)
        first_item = dash._proc_list.item(0)
        dash._proc_list.setCurrentRow(1)
        dash.update_telemetry(snap_procs)
        self.assertIs(dash._proc_list.item(0), first_item)
        self.assertEqual(dash._proc_list.currentRow(), 1)
        dash.allow_close_exit()
        dash.close()

        floating = FloatingAssistantWindow()
        self.assertFalse(floating._anim_timer.isActive())
        floating.set_state(HudState.SPEAKING)
        floating.set_audio_level(0.5)
        floating.toggle_dock()
        self.assertTrue(floating._dock.isVisible())
        floating.close()

    def test_notes_and_settings_dialogs_construct(self) -> None:
        from core.config import AppConfig
        from core.memory import MemoryManager
        from interface.widgets import ConfirmActionDialog, NotesTimersDialog, SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            memory = MemoryManager(Path(tmp) / "ui.db")
            cfg = AppConfig(nvidia_api_key="nvapi-MockKey1234", db_path=Path(tmp) / "ui.db")

            notes_dlg = NotesTimersDialog(memory)
            notes_dlg._note_title.setText("Test")
            notes_dlg._note_body.setText("Remember stage 6")
            notes_dlg._on_add_note()
            self.assertEqual(len(memory.list_notes()), 1)
            notes_dlg.close()

            settings_dlg = SettingsDialog(
                cfg,
                memory,
                active_provider="nvidia",
                active_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
                active_voice_id="en-GB-RyanNeural",
                wake_target="floating",
            )
            self.assertEqual(settings_dlg.values()["provider"], "nvidia")
            self.assertFalse(settings_dlg.values()["voice_lock_enabled"])
            settings_dlg.close()

            confirm = ConfirmActionDialog("Lock", "Lock laptop?")
            confirm.close()

    def test_social_studio_saves_drafts_and_floating_focus_timer_completes(self) -> None:
        from core.memory import MemoryManager
        from core.social import SocialPublisher
        from interface.floating import FloatingAssistantWindow
        from interface.social_dialog import SocialStudioDialog
        from PySide6.QtTest import QSignalSpy

        with tempfile.TemporaryDirectory() as tmp:
            memory = MemoryManager(Path(tmp) / "social.db")
            studio = SocialStudioDialog(memory, SocialPublisher())
            studio._content_edit.setPlainText("A useful post")
            post = studio._save_post("draft")
            self.assertIsNotNone(post)
            self.assertEqual(memory.list_social_posts()[0].content, "A useful post")
            studio.close()

        floating = FloatingAssistantWindow()
        completed = QSignalSpy(floating.focus_timer_finished)
        floating.set_telemetry(96, 82)
        self.assertEqual(floating._bot._cpu_percent, 96)
        self.assertEqual(floating._bot._ram_percent, 82)
        with patch("interface.floating.time.monotonic", side_effect=[10.0, 10.0, 12.0]):
            floating._start_focus_timer("Test focus", 1)
            self.assertFalse(floating._focus_badge.isHidden())
            floating._update_focus_timer()
        self.assertEqual(completed.count(), 1)
        self.assertEqual(completed.at(0)[0], "Test focus")
        self.assertFalse(floating.focus_timer_active)

        with patch("interface.floating.time.monotonic", side_effect=[100.0, 100.0, 120.0, 150.0, 150.0]):
            floating._start_focus_timer("Pause test", 60)
            self.assertTrue(floating.toggle_pause_focus_timer())
            self.assertTrue(floating.focus_timer_paused)
            self.assertTrue(floating.focus_timer_active)
            self.assertFalse(floating.toggle_pause_focus_timer())
            self.assertFalse(floating.focus_timer_paused)
        floating.stop_focus_timer()
        self.assertTrue(floating._focus_badge.isHidden())
        floating.close()

    def test_summarize_clipboard_reaches_ai_once_without_recursion(self) -> None:
        from unittest.mock import MagicMock

        import main as app_main

        controller = app_main.BlackDranzerApp.__new__(app_main.BlackDranzerApp)
        controller.dashboard = MagicMock()
        controller.bridge = MagicMock()
        controller.brain = MagicMock()
        controller.brain.chat.return_value = MagicMock(ok=True, text="Summary")
        controller._set_state = MagicMock()
        controller._busy = False
        controller._active_conv_id = None

        class _SyncThread:
            def __init__(self, target, name=None, daemon=None) -> None:
                self._target = target

            def start(self) -> None:
                self._target()

        with (
            patch.object(app_main, "read_clipboard_text", return_value=(True, "Copied sample text")),
            patch.object(app_main.threading, "Thread", _SyncThread),
        ):
            controller.summarize_clipboard()

        controller.brain.chat.assert_called_once()
        sent_prompt = controller.brain.chat.call_args.args[0]
        self.assertIn("Copied sample text", sent_prompt)
        self.assertTrue(callable(controller.brain.chat.call_args.kwargs.get("on_delta")))

    def test_format_duration_handles_seconds_minutes_and_hours(self) -> None:
        import main as app_main

        self.assertEqual(app_main._format_duration(0), "1 second")
        self.assertEqual(app_main._format_duration(15), "15 seconds")
        self.assertEqual(app_main._format_duration(60), "1 minute")
        self.assertEqual(app_main._format_duration(3600), "1 hour")
        self.assertEqual(app_main._format_duration(7200), "2 hours")
        self.assertEqual(app_main._format_duration(5400), "1h 30m")


if __name__ == "__main__":
    unittest.main()
