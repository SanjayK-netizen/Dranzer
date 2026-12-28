"""Unit tests for core.brain (mocked Gemini SDK client)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from google.genai import errors as genai_errors

from core.brain import BlackDranzerBrain
from core.config import AppConfig
from core.memory import MemoryManager


class TestBlackDranzerBrain(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "brain_test.db"
        self.memory = MemoryManager(self.db_path)
        self.config = AppConfig(
            gemini_api_key="AIzaSyMockSecretValue1234",
            model="gemini-2.5-flash",
            max_history=4,
            user_name="Sir",
            db_path=self.db_path,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_fake_client(self, reply_text: str = "At your service, Sir.") -> MagicMock:
        client = MagicMock()
        client.models.generate_content.return_value = SimpleNamespace(text=reply_text)
        return client

    def test_chat_creates_conversation_and_sends_history(self) -> None:
        fake_client = self._make_fake_client("Good morning, Sir. All systems are online.")
        brain = BlackDranzerBrain(self.config, memory=self.memory, client=fake_client)

        first = brain.chat("Hello BLACK DRANZER, I am working on a robotics project.")
        self.assertTrue(first.ok)
        self.assertIsNotNone(first.conversation_id)
        self.assertIn("online", first.text)

        second = brain.chat("What project did I mention?", conversation_id=first.conversation_id)
        self.assertTrue(second.ok)

        call_kwargs = fake_client.models.generate_content.call_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-2.5-flash")
        contents = call_kwargs["contents"]
        # Expect: previous user, previous assistant ("model"), new user
        self.assertEqual([c.role for c in contents], ["user", "model", "user"])
        self.assertIn("robotics", contents[0].parts[0].text)

        saved = self.memory.get_messages(first.conversation_id)
        self.assertEqual(len(saved), 4)

    def test_unconfigured_brain_returns_error_without_creating_empty_conversation(self) -> None:
        unconfigured = AppConfig(gemini_api_key="", ai_provider="gemini", db_path=self.db_path)
        brain = BlackDranzerBrain(unconfigured, memory=self.memory, client=None)

        self.assertFalse(brain.is_configured)
        response = brain.chat("Hello")
        self.assertFalse(response.ok)
        self.assertIn("GEMINI_API_KEY", response.error or "")
        self.assertEqual(self.memory.list_conversations(), [])

    def test_set_model_updates_requests(self) -> None:
        fake_client = self._make_fake_client("Model switched.")
        brain = BlackDranzerBrain(self.config, memory=self.memory, client=fake_client)
        brain.set_model("gemini-2.5-pro")

        res = brain.generate_reply("Confirm model.")
        self.assertTrue(res.ok)
        self.assertEqual(res.model, "gemini-2.5-pro")
        self.assertEqual(
            fake_client.models.generate_content.call_args.kwargs["model"],
            "gemini-2.5-pro",
        )

    def test_api_error_is_friendly_and_redacts_secret(self) -> None:
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = RuntimeError(
            f"Bad request using key={self.config.gemini_api_key}"
        )
        brain = BlackDranzerBrain(self.config, memory=self.memory, client=fake_client)

        res = brain.chat("Test error")
        self.assertFalse(res.ok)
        self.assertNotIn(self.config.gemini_api_key, res.error or "")
        self.assertIn("[REDACTED]", res.error or "")

    def test_http_auth_error_message(self) -> None:
        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = genai_errors.APIError(
            code=401,
            response_json={"error": {"message": "Invalid API key"}},
        )
        brain = BlackDranzerBrain(self.config, memory=self.memory, client=fake_client)

        res = brain.generate_reply("Ping")
        self.assertFalse(res.ok)
        self.assertIn("Authentication failed", res.error or "")

    def test_gemini_executes_safe_tool_calls_and_blocks_disallowed(self) -> None:
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(
            text="",
            function_calls=[
                SimpleNamespace(name="search_youtube", args={"query": "PySide6"}),
                SimpleNamespace(name="run_shell_cmd", args={"cmd": "whoami"}),
            ],
        )
        executed: list[tuple[str, dict]] = []

        def fake_executor(name: str, args: dict) -> dict:
            executed.append((name, args))
            return {"ok": True, "message": f"Executed {name}"}

        brain = BlackDranzerBrain(
            self.config,
            memory=self.memory,
            client=fake_client,
            tool_executor=fake_executor,
        )
        res = brain.generate_reply("Search YouTube and run shell")
        self.assertTrue(res.ok)
        self.assertEqual(executed, [("search_youtube", {"query": "PySide6"})])
        self.assertIn("Executed search_youtube", res.text)
        self.assertIn("Blocked disallowed tool 'run_shell_cmd'", res.text)


if __name__ == "__main__":
    unittest.main()
