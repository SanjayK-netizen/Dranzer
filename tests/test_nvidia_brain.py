"""Unit tests for NVIDIA NIM provider, streaming, vision, and Gemini 404 fallback."""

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


class TestNvidiaAndFallback(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "nvidia_test.db"
        self.memory = MemoryManager(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_nvidia_streaming_separates_reasoning_from_content(self) -> None:
        chunks = [
            SimpleNamespace(choices=[]),
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content="Checking...", content=None))]
            ),
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content=None, content="All systems "))]
            ),
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content=None, content="nominal, Sir."))]
            ),
        ]
        fake_nvidia = MagicMock()
        fake_nvidia.chat.completions.create.return_value = iter(chunks)

        cfg = AppConfig(
            nvidia_api_key="nvapi-MockSecretKey1234",
            ai_provider="nvidia",
            nvidia_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
            db_path=self.db_path,
        )
        brain = BlackDranzerBrain(cfg, memory=self.memory, nvidia_client=fake_nvidia)

        streamed: list[str] = []
        res = brain.chat("Status?", on_delta=streamed.append)
        self.assertTrue(res.ok)
        self.assertEqual(res.provider, "nvidia")
        self.assertEqual(res.text, "All systems nominal, Sir.")
        self.assertEqual(res.reasoning, "Checking...")
        self.assertEqual("".join(streamed), "All systems nominal, Sir.")

        kwargs = fake_nvidia.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.assertTrue(kwargs["extra_body"]["chat_template_kwargs"]["enable_thinking"])

    def test_nvidia_vision_attaches_image_url_block(self) -> None:
        fake_nvidia = MagicMock()
        fake_nvidia.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="That is a red stop sign.", reasoning_content=None)
                )
            ]
        )
        cfg = AppConfig(
            nvidia_api_key="nvapi-MockSecretKey1234",
            ai_provider="nvidia",
            db_path=self.db_path,
        )
        brain = BlackDranzerBrain(cfg, memory=self.memory, nvidia_client=fake_nvidia)

        res = brain.generate_reply(
            "What sign is this?",
            image_url="https://example.com/sign.jpg",
        )
        self.assertTrue(res.ok)
        sent_messages = fake_nvidia.chat.completions.create.call_args.kwargs["messages"]
        user_content = sent_messages[-1]["content"]
        self.assertIsInstance(user_content, list)
        self.assertEqual(user_content[1]["type"], "image_url")
        self.assertEqual(user_content[1]["image_url"]["url"], "https://example.com/sign.jpg")

    def test_nvidia_error_redacts_api_key(self) -> None:
        secret = "nvapi-SuperSecretKey9876"
        fake_nvidia = MagicMock()
        fake_nvidia.chat.completions.create.side_effect = RuntimeError(f"Error with {secret}")
        cfg = AppConfig(nvidia_api_key=secret, ai_provider="nvidia", db_path=self.db_path)
        brain = BlackDranzerBrain(cfg, memory=self.memory, nvidia_client=fake_nvidia)

        res = brain.generate_reply("Ping")
        self.assertFalse(res.ok)
        self.assertNotIn(secret, res.error or "")
        self.assertIn("[REDACTED]", res.error or "")

    def test_gemini_404_automatically_falls_back(self) -> None:
        fake_gemini = MagicMock()
        fake_gemini.models.generate_content.side_effect = [
            genai_errors.APIError(code=404, response_json={"error": {"message": "Not found"}}),
            SimpleNamespace(text="Fallback model online, Sir."),
        ]
        cfg = AppConfig(
            gemini_api_key="AIzaSyMockKey0000",
            ai_provider="gemini",
            model="gemini-3.5-flash-lite",
            db_path=self.db_path,
        )
        brain = BlackDranzerBrain(cfg, memory=self.memory, client=fake_gemini)

        res = brain.generate_reply("Hello")
        self.assertTrue(res.ok)
        self.assertEqual(res.text, "Fallback model online, Sir.")
        self.assertEqual(res.model, "gemini-3.5-flash")
        self.assertEqual(self.memory.get_preference("gemini_model"), "gemini-3.5-flash")


if __name__ == "__main__":
    unittest.main()
