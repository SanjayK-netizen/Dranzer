"""Unit tests for core.memory (SQLite persistence)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.memory import MemoryManager


class TestMemoryManager(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_black_dranzer.db"
        self.memory = MemoryManager(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_conversation_crud_and_cascade_delete(self) -> None:
        conv = self.memory.create_conversation("Diagnostics Check")
        self.assertEqual(conv.title, "Diagnostics Check")
        self.assertEqual(conv.message_count, 0)

        self.memory.add_message(conv.id, "user", "Status report")
        self.memory.add_message(conv.id, "assistant", "All systems nominal, Sir.", model="gemini-2.5-flash")

        fetched = self.memory.get_conversation(conv.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.message_count, 2)

        self.assertTrue(self.memory.rename_conversation(conv.id, "Morning Briefing"))
        self.assertEqual(self.memory.get_conversation(conv.id).title, "Morning Briefing")

        listed = self.memory.list_conversations()
        self.assertEqual(len(listed), 1)

        messages = self.memory.get_messages(conv.id)
        self.assertEqual([m.role for m in messages], ["user", "assistant"])

        self.assertTrue(self.memory.delete_conversation(conv.id))
        self.assertIsNone(self.memory.get_conversation(conv.id))
        self.assertEqual(self.memory.get_messages(conv.id), [])

    def test_message_history_limit_preserves_chronological_order(self) -> None:
        conv = self.memory.create_conversation("History Test")
        for i in range(1, 6):
            role = "user" if i % 2 else "assistant"
            self.memory.add_message(conv.id, role, f"Message {i}")

        recent = self.memory.get_messages(conv.id, limit=3)
        self.assertEqual([m.content for m in recent], ["Message 3", "Message 4", "Message 5"])

    def test_preferences_roundtrip_and_blocks_secrets(self) -> None:
        self.memory.set_preference("model", "gemini-2.5-flash")
        self.memory.set_preference("voice_muted", "false")
        self.assertEqual(self.memory.get_preference("model"), "gemini-2.5-flash")
        self.assertEqual(self.memory.get_preference("missing", "fallback"), "fallback")

        self.memory.set_preference("model", "gemini-2.5-pro")
        self.assertEqual(self.memory.get_preference("model"), "gemini-2.5-pro")
        self.assertEqual(
            self.memory.list_preferences(),
            {"model": "gemini-2.5-pro", "voice_muted": "false"},
        )
        self.assertTrue(self.memory.delete_preference("voice_muted"))

        for forbidden_key in ("GEMINI_API_KEY", "api_key", "user_secret", "auth_token", "password"):
            with self.assertRaises(ValueError):
                self.memory.set_preference(forbidden_key, "never-store-this")

    def test_invalid_role_or_empty_message_rejected(self) -> None:
        conv = self.memory.create_conversation("Validation")
        with self.assertRaises(ValueError):
            self.memory.add_message(conv.id, "system", "invalid role")
        with self.assertRaises(ValueError):
            self.memory.add_message(conv.id, "user", "   ")

    def test_social_post_calendar_validates_schedule_and_tracks_due_notifications(self) -> None:
        from datetime import datetime, timedelta, timezone
        import sqlite3

        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        post = self.memory.create_social_post(
            "x",
            "A useful post",
            status="scheduled",
            scheduled_at=future,
        )
        self.assertEqual(post.status, "scheduled")
        self.assertEqual(len(self.memory.list_social_posts(status="scheduled")), 1)
        self.assertEqual(self.memory.get_due_social_posts(), [])

        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "UPDATE social_posts SET scheduled_at = ? WHERE id = ?",
                (
                    (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds"),
                    post.id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        due = self.memory.get_due_social_posts()
        self.assertEqual([item.id for item in due], [post.id])
        self.assertTrue(self.memory.mark_social_post_due_notified(post.id))
        self.assertEqual(self.memory.get_due_social_posts(), [])
        self.assertTrue(self.memory.mark_social_post_published(post.id, "https://x.com/post/123"))
        self.assertEqual(self.memory.get_social_post(post.id).status, "posted")
        with self.assertRaisesRegex(ValueError, "cannot be edited"):
            self.memory.update_social_post(post.id, "x", "Edit posted content")

    def test_social_posts_reject_invalid_and_past_schedules(self) -> None:
        from datetime import datetime, timedelta, timezone

        with self.assertRaises(ValueError):
            self.memory.create_social_post("unknown", "A post")
        with self.assertRaises(ValueError):
            self.memory.create_social_post("x", " ", status="draft")
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with self.assertRaisesRegex(ValueError, "future"):
            self.memory.create_social_post("x", "A post", status="scheduled", scheduled_at=past)


if __name__ == "__main__":
    unittest.main()
