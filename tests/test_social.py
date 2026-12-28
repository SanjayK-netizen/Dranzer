"""Tests for social post generation and optional API publishing."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import MagicMock, patch

from core.social import SocialPublisher, build_post_prompt, format_caption, parse_ai_draft_response


class TestSocialFeatures(unittest.TestCase):
    def test_post_prompt_includes_platform_limit_and_rejects_missing_topic(self) -> None:
        prompt = build_post_prompt("x", "launching a project", "witty")
        self.assertIn("X", prompt)
        self.assertIn("280 characters", prompt)
        self.assertIn("witty", prompt)
        with self.assertRaises(ValueError):
            build_post_prompt("x", " ", "professional")

    def test_x_publish_uses_configured_token_and_returns_post_link(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"data":{"id":"12345"}}'
        with patch.dict(os.environ, {"X_ACCESS_TOKEN": "private-token"}, clear=False):
            with patch("core.social.urlopen", return_value=response) as open_url:
                result = SocialPublisher().publish("x", "A concise update")

        self.assertTrue(result.ok)
        self.assertEqual(result.post_url, "https://x.com/i/web/status/12345")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.x.com/2/tweets")
        self.assertEqual(json.loads(request.data), {"text": "A concise update"})
        self.assertIn("private-token", request.get_header("Authorization"))

    def test_publish_rejects_missing_credentials_and_overlong_posts(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            missing = SocialPublisher().publish("x", "Hello")
            too_long = SocialPublisher().publish("x", "x" * 281)
        self.assertFalse(missing.ok)
        self.assertIn(".env", missing.message)
        self.assertFalse(too_long.ok)
        self.assertIn("280-character", too_long.message)

    def test_parse_ai_draft_and_format_caption(self) -> None:
        parsed = parse_ai_draft_response(
            "TITLE: Launch Day\nCONTENT: Building BLACK DRANZER!\nHASHTAGS: python, #PySide6, python"
        )
        self.assertEqual(parsed["title"], "Launch Day")
        self.assertEqual(parsed["content"], "Building BLACK DRANZER!")
        caption = format_caption(parsed["content"], parsed["hashtags"])
        self.assertEqual(caption, "Building BLACK DRANZER!\n\n#python #PySide6")


if __name__ == "__main__":
    unittest.main()
