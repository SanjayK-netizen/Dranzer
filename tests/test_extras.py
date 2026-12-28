"""Unit tests for notes, reminders, web shortcuts, and wake-word token matching."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.memory import MemoryManager
from core.wakeword import WakeWordListener, text_contains_wake_word, text_is_exact_wake_word
from system.web import WebLauncher, resolve_safe_url


class TestNotesAndReminders(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.memory = MemoryManager(Path(self._tmp.name) / "extras.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_notes_crud(self) -> None:
        note = self.memory.add_note("Ideas", "Build BLACK DRANZER")
        listed = self.memory.list_notes()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0].title, "Ideas")
        self.assertTrue(self.memory.delete_note(note.id))
        self.assertEqual(self.memory.list_notes(), [])

    def test_reminders_crud_and_mark_fired(self) -> None:
        rem = self.memory.add_reminder("Drink water", 120)
        self.assertEqual(len(self.memory.list_reminders()), 1)
        self.assertTrue(self.memory.mark_reminder_fired(rem.id))
        self.assertEqual(self.memory.list_reminders(include_fired=False), [])
        self.assertEqual(len(self.memory.list_reminders(include_fired=True)), 1)
        self.assertTrue(self.memory.delete_reminder(rem.id))


class TestWebAndWakeWord(unittest.TestCase):
    def test_web_allowlist_and_encoded_queries(self) -> None:
        opener = MagicMock(return_value=True)
        web = WebLauncher(open_fn=opener)

        self.assertTrue(web.open_site("github").ok)
        self.assertFalse(web.open_site("malware-site").ok)
        self.assertTrue(web.search_google("PySide6 docs").ok)
        self.assertTrue(web.search_youtube("Iron Man soundtrack").ok)
        self.assertEqual(opener.call_count, 3)

    def test_wake_word_matches_exact_token_only(self) -> None:
        self.assertTrue(text_contains_wake_word("Dranzer veliya vaaaa"))
        self.assertTrue(text_contains_wake_word("hey dranzer veliya va!"))
        self.assertTrue(text_contains_wake_word("hey dranzer!", "dranzer"))
        self.assertFalse(text_contains_wake_word("dranzerish", "dranzer"))
        self.assertFalse(text_contains_wake_word("ARISE"))
        self.assertFalse(text_contains_wake_word(""))
        self.assertTrue(text_is_exact_wake_word("Dranzer veliya vaa!", "dranzer veliya vaaaa"))
        self.assertFalse(text_is_exact_wake_word("hey dranzer veliya vaaaa", "dranzer veliya vaaaa"))
        self.assertEqual(
            WakeWordListener(wake_word="dranzer veliya vaaaa", aliases=("dranzer",)).wake_words,
            ("dranzer veliya vaaaa", "dranzer"),
        )

    def test_resolve_safe_url_blocks_unsafe_schemes(self) -> None:
        self.assertEqual(resolve_safe_url("github"), "https://github.com")
        self.assertEqual(resolve_safe_url("https://example.com/docs"), "https://example.com/docs")
        self.assertIsNone(resolve_safe_url("javascript:alert(1)"))
        self.assertIsNone(resolve_safe_url("file:///C:/Windows/System32"))
        self.assertIsNone(resolve_safe_url("ftp://example.com"))


if __name__ == "__main__":
    unittest.main()
