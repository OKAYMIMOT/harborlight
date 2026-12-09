import json
import os
import unittest
from unittest.mock import patch

import main


class _FakeResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class GeminiIntegrationTests(unittest.TestCase):
    def test_local_mode_skips_gemini(self):
        with patch.dict(os.environ, {"AI_MODE": "local", "GEMINI_API_KEY": "test-key"}, clear=False):
            text, _ = main._call_gemini("hello")
            self.assertIsNone(text)

    def test_gemini_mode_calls_api_and_parses_text(self):
        captured = {}

        def fake_urlopen(req, timeout=12):
            captured["url"] = req.full_url
            captured["key"] = req.get_header("X-goog-api-key")
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeResponse({"candidates": [{"content": {"parts": [{"text": "2 urgent requests need attention."}]}}]})

        with patch.dict(os.environ, {"AI_MODE": "gemini", "GEMINI_API_KEY": "secret-key", "GEMINI_MODEL": "gemini-2.5-flash"}, clear=False):
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                text, model = main._call_gemini("Summarize metrics")
        self.assertEqual(text, "2 urgent requests need attention.")
        self.assertEqual(model, "gemini-2.5-flash")
        self.assertEqual(captured["key"], "secret-key")
        self.assertNotIn("secret-key", captured["url"])

    def test_gemini_failure_falls_back_cleanly(self):
        with patch.dict(os.environ, {"AI_MODE": "gemini", "GEMINI_API_KEY": "secret-key"}, clear=False):
            with patch("urllib.request.urlopen", side_effect=RuntimeError("network down")):
                text, _ = main._call_gemini("Summarize metrics")
        self.assertIsNone(text)


if __name__ == "__main__":
    unittest.main()
