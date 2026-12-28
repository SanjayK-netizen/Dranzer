"""Unit tests for core.config."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.config import DEFAULT_MODEL, load_config, mask_secret, sanitize_text


class TestConfig(unittest.TestCase):
    def test_mask_secret(self) -> None:
        self.assertEqual(mask_secret(None), "<not set>")
        self.assertEqual(mask_secret(""), "<not set>")
        self.assertEqual(mask_secret("your_gemini_api_key_here"), "<placeholder>")
        self.assertEqual(mask_secret("short"), "****")
        self.assertEqual(mask_secret("AIzaSyFakeKey123456"), "AIza...3456")

    def test_sanitize_text_redacts_secret(self) -> None:
        secret = "AIzaSySuperSecret9876"
        msg = f"Connection failed with key={secret}"
        self.assertNotIn(secret, sanitize_text(msg, secret))
        self.assertIn("[REDACTED]", sanitize_text(msg, secret))

    def test_load_config_reads_env_file_without_exposing_repr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "GEMINI_API_KEY=AIzaSyTestSecretKey9999\n"
                "DRANZER_MODEL=gemini-2.5-pro\n"
                "DRANZER_TEMPERATURE=0.9\n"
                "DRANZER_MAX_HISTORY=12\n"
                "DRANZER_USER_NAME=Tony\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                cfg = load_config(env_path=env_file, use_env_file=True)

            self.assertTrue(cfg.has_valid_api_key)
            self.assertEqual(cfg.model, "gemini-2.5-pro")
            self.assertEqual(cfg.temperature, 0.9)
            self.assertEqual(cfg.max_history, 12)
            self.assertEqual(cfg.user_name, "Tony")
            self.assertEqual(cfg.assistant_name, "BLACK DRANZER")
            self.assertNotIn("AIzaSyTestSecretKey9999", repr(cfg))
            self.assertNotIn("AIzaSyTestSecretKey9999", str(cfg.safe_summary()))
            self.assertEqual(cfg.masked_api_key, "AIza...9999")

    def test_invalid_numeric_env_values_fall_back_safely(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "your_gemini_api_key_here",
                "DRANZER_TEMPERATURE": "not-a-float",
                "DRANZER_MAX_HISTORY": "abc",
                "DRANZER_MODEL": "",
            },
            clear=True,
        ):
            cfg = load_config(use_env_file=False)

        self.assertFalse(cfg.has_valid_api_key)
        self.assertEqual(cfg.model, DEFAULT_MODEL)
        self.assertEqual(cfg.temperature, 0.7)
        self.assertEqual(cfg.max_history, 20)


if __name__ == "__main__":
    unittest.main()
