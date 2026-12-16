"""Focused tests for Gemini HTTP integration and safe fallback behavior (PR 1.14 / PR A1)."""
import logging
import os
import unittest
from unittest.mock import MagicMock, patch

import httpx

import main


def _make_response(status_code: int = 200, json_data=None, json_error: Exception | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.is_success = 200 <= status_code < 300
    if json_error is not None:
        resp.json.side_effect = json_error
    else:
        resp.json.return_value = json_data
    return resp


class TestGeminiIntegration(unittest.TestCase):
    def setUp(self):
        self._env_backup = {
            k: os.environ.get(k)
            for k in ("AI_MODE", "GEMINI_API_KEY", "GEMINI_MODEL")
        }

    def tearDown(self):
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_successful_response_uses_header_key_and_no_query_string(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "test-secret-api-key-12345"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        fake_resp = _make_response(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Inventory is healthy. "},
                                {"text": "Two urgent requests remain open."},
                            ]
                        }
                    }
                ]
            },
        )

        with patch.object(main.httpx, "post", return_value=fake_resp) as mock_post:
            text, model = main._call_gemini("Summarize current status")

        self.assertEqual(text, "Inventory is healthy. Two urgent requests remain open.")
        self.assertEqual(model, "gemini-2.5-flash")
        mock_post.assert_called_once()
        called_url = mock_post.call_args.args[0]
        called_kwargs = mock_post.call_args.kwargs
        self.assertEqual(
            called_url,
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
        )
        self.assertNotIn("?", called_url)
        self.assertNotIn("test-secret-api-key-12345", called_url)
        self.assertEqual(called_kwargs["headers"]["x-goog-api-key"], "test-secret-api-key-12345")
        self.assertEqual(called_kwargs["timeout"], 12.0)

    def test_non_success_http_responses_fail_safely(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "secret-key-xyz"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        for status_code in (400, 401, 403, 429, 500, 503):
            with self.subTest(status_code=status_code):
                fake_resp = _make_response(status_code, {"error": {"message": "upstream failure"}})
                with patch.object(main.httpx, "post", return_value=fake_resp):
                    text, model = main._call_gemini("Hello")
                self.assertIsNone(text)
                self.assertEqual(model, "gemini-2.5-flash")

    def test_timeout_fails_safely_without_leaking_secret(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "super-secret-timeout-key"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        with self.assertNoLogs(level=logging.DEBUG):
            with patch.object(main.httpx, "post", side_effect=httpx.TimeoutException("timed out")):
                text, model = main._call_gemini("Hello")

        self.assertIsNone(text)
        self.assertEqual(model, "gemini-2.5-flash")

    def test_network_error_fails_safely(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "secret-network-key"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        with patch.object(main.httpx, "post", side_effect=httpx.ConnectError("connection refused")):
            text, model = main._call_gemini("Hello")

        self.assertIsNone(text)
        self.assertEqual(model, "gemini-2.5-flash")

    def test_malformed_json_fails_safely(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "secret-json-key"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        for fake_resp in (
            _make_response(200, json_error=ValueError("Invalid JSON")),
            _make_response(200, json_data=["not", "a", "dict"]),
            _make_response(200, json_data="plain string"),
        ):
            with patch.object(main.httpx, "post", return_value=fake_resp):
                text, model = main._call_gemini("Hello")
            self.assertIsNone(text)
            self.assertEqual(model, "gemini-2.5-flash")

    def test_empty_candidates_or_blank_text_returns_none(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "secret-empty-key"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        payloads = [
            {},
            {"candidates": []},
            {"candidates": [{}]},
            {"candidates": [{"content": {}}]},
            {"candidates": [{"content": {"parts": []}}]},
            {"candidates": [{"content": {"parts": [{"text": "   \n  "}]}}]},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                fake_resp = _make_response(200, json_data=payload)
                with patch.object(main.httpx, "post", return_value=fake_resp):
                    text, model = main._call_gemini("Hello")
                self.assertIsNone(text)
                self.assertEqual(model, "gemini-2.5-flash")

    def test_disabled_integration_does_not_call_http(self):
        os.environ["AI_MODE"] = "local"
        os.environ["GEMINI_API_KEY"] = "secret-unused-key"
        os.environ["GEMINI_MODEL"] = "gemini-2.5-flash"

        with patch.object(main.httpx, "post") as mock_post:
            text, model = main._call_gemini("Hello")

        self.assertIsNone(text)
        self.assertEqual(model, "gemini-2.5-flash")
        mock_post.assert_not_called()

    def test_missing_configuration_does_not_call_http(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("GEMINI_MODEL", None)

        with patch.object(main.httpx, "post") as mock_post:
            text, model = main._call_gemini("Hello")

        self.assertIsNone(text)
        self.assertEqual(model, "gemini-2.5-flash")
        mock_post.assert_not_called()

    def test_untrusted_model_names_rejected_before_http(self):
        os.environ["AI_MODE"] = "gemini"
        os.environ["GEMINI_API_KEY"] = "secret-model-key"

        invalid_models = [
            "../other-model",
            "gemini-2.5-flash?key=leak",
            "gemini-2.5-flash#frag",
            "models/gemini-2.5-flash",
            "gemini 2.5 flash",
            "gemini..flash",
            "-leading-dash",
        ]
        for bad_model in invalid_models:
            with self.subTest(bad_model=bad_model):
                os.environ["GEMINI_MODEL"] = bad_model
                with patch.object(main.httpx, "post") as mock_post:
                    text, model = main._call_gemini("Hello")
                self.assertIsNone(text)
                self.assertEqual(model, bad_model)
                mock_post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
