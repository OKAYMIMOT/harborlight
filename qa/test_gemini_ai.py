import os
import unittest
from unittest.mock import patch

import main


class GeminiIntegrationTests(unittest.TestCase):
    def test_local_mode_skips_gemini(self):
        with patch.dict(os.environ, {"AI_MODE": "local", "GEMINI_API_KEY": "test-key"}, clear=False):
            text, _ = main._call_gemini("hello")
            self.assertIsNone(text)

    def test_gemini_mode_calls_api_and_parses_text(self):
        from unittest.mock import Mock

        fake_response = Mock()
        fake_response.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "2 urgent requests need attention."}]}}]
        }

        with patch.dict(os.environ, {"AI_MODE": "gemini", "GEMINI_API_KEY": "secret-key", "GEMINI_MODEL": "gemini-2.5-flash"}, clear=False):
            with patch("httpx.post", return_value=fake_response) as send:
                text, model = main._call_gemini("Summarize metrics")

        self.assertEqual(text, "2 urgent requests need attention.")
        self.assertEqual(model, "gemini-2.5-flash")
        self.assertEqual(send.call_args.kwargs["headers"]["x-goog-api-key"], "secret-key")
        self.assertNotIn("secret-key", send.call_args.args[0])
        self.assertEqual(send.call_args.kwargs["timeout"], 12)
        self.assertFalse(send.call_args.kwargs["follow_redirects"])
        self.assertEqual(send.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"], "Summarize metrics")
        fake_response.raise_for_status.assert_called_once()

    def test_gemini_failure_falls_back_cleanly(self):
        with patch.dict(os.environ, {"AI_MODE": "gemini", "GEMINI_API_KEY": "secret-key"}, clear=False):
            with patch("httpx.post", side_effect=RuntimeError("network down")):
                text, _ = main._call_gemini("Summarize metrics")
        self.assertIsNone(text)


if __name__ == "__main__":
    unittest.main()
