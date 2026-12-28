"""Unit tests for core.commands natural-language router."""

from __future__ import annotations

import unittest

from core.commands import parse_local_command


class TestLocalCommands(unittest.TestCase):
    def test_diagnostics_commands(self) -> None:
        self.assertEqual(parse_local_command("battery status").payload, "battery")
        self.assertEqual(parse_local_command("cpu usage").payload, "cpu")
        self.assertEqual(parse_local_command("What's using my RAM?").payload, "top_processes")
        self.assertEqual(parse_local_command("wifi").payload, "network")
        self.assertEqual(parse_local_command("time").payload, "time")

    def test_apps_audio_and_power_commands(self) -> None:
        self.assertEqual(parse_local_command("open notepad").payload, "notepad")
        self.assertEqual(parse_local_command("open downloads").payload, "downloads")
        self.assertEqual(parse_local_command("wifi settings").payload, "wifi_settings")
        self.assertEqual(parse_local_command("volume up").payload, "volume_up")
        self.assertEqual(parse_local_command("mute volume").payload, "volume_mute")
        self.assertEqual(parse_local_command("shutdown my laptop").payload, "shutdown")
        self.assertEqual(parse_local_command("cancel shutdown").payload, "cancel_shutdown")

    def test_web_shortcuts(self) -> None:
        self.assertEqual(parse_local_command("Open GitHub").kind, "web_open")
        self.assertEqual(parse_local_command("Search Google for PySide6 docs").kind, "web_google")
        self.assertEqual(parse_local_command("Search YouTube for Iron Man soundtrack").kind, "web_youtube")

    def test_notes_and_reminders(self) -> None:
        note = parse_local_command("Save a note called Ideas: build a portfolio site")
        self.assertEqual(note.kind, "note_saved")
        self.assertEqual(note.title, "Ideas")
        self.assertEqual(note.payload, "build a portfolio site")

        rem = parse_local_command("Remind me in 5 minutes to drink water")
        self.assertEqual(rem.kind, "reminder_saved")
        self.assertEqual(rem.delay_seconds, 300.0)
        self.assertEqual(rem.payload, "drink water")

    def test_social_studio_and_focus_shortcuts(self) -> None:
        social = parse_local_command("Draft a witty X post about BLACK DRANZER")
        self.assertEqual(social.kind, "social_studio")
        self.assertEqual(social.payload, "BLACK DRANZER")
        self.assertEqual(social.title, "x")
        self.assertEqual(social.reply_text, "witty")
        self.assertEqual(parse_local_command("Write a LinkedIn post about Python").title, "linkedin")
        self.assertEqual(parse_local_command("show my scheduled posts").payload, "scheduled_posts")
        self.assertEqual(parse_local_command("start deep work").payload, "start_deep_work")
        self.assertEqual(parse_local_command("start pomodoro").payload, "start_focus")
        self.assertEqual(parse_local_command("25 minute timer").payload, "start_focus")
        self.assertEqual(parse_local_command("start break").payload, "start_break")
        self.assertEqual(parse_local_command("stop timer").payload, "stop_timer")
        self.assertEqual(parse_local_command("cancel timer").payload, "stop_timer")

    def test_clipboard_active_window_and_memory_commands_require_whole_match(self) -> None:
        self.assertEqual(parse_local_command("summarize clipboard").kind, "clipboard_summarize")
        self.assertEqual(parse_local_command("what i just copied").kind, "clipboard_summarize")
        self.assertEqual(parse_local_command("active window").payload, "active_window")
        self.assertEqual(parse_local_command("top processes").payload, "top_processes")
        self.assertEqual(parse_local_command("memory hogs").payload, "top_processes")

        self.assertEqual(
            parse_local_command("How do I resize the active window in tkinter?").kind,
            "none",
        )
        self.assertEqual(
            parse_local_command("What are memory hogs in C++?").kind,
            "none",
        )
        self.assertEqual(
            parse_local_command("Briefly summarize what I just copied in Python").kind,
            "none",
        )

    def test_regular_chat_falls_through_to_ai(self) -> None:
        self.assertEqual(parse_local_command("Explain quantum tunneling simply").kind, "none")


if __name__ == "__main__":
    unittest.main()
