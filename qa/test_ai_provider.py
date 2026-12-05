"""Claude provider safety and response-validation tests; all network calls mocked."""
import json
import os
import unittest
from unittest.mock import patch

import httpx

from ai_provider import AIUnavailable, answer_staff_question, extract_intake


class ClaudeProviderTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "CLAUDE_INTAKE_ENABLED": "true",
            "CLAUDE_ASSISTANT_ENABLED": "true",
            "CLAUDE_EXTERNAL_DATA_APPROVED": "true",
            "ANTHROPIC_API_KEY": "test-key",
            "ANTHROPIC_MODEL": "claude-test-model",
        }, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_requires_both_feature_and_data_approval_flags(self):
        for key in ("CLAUDE_INTAKE_ENABLED", "CLAUDE_EXTERNAL_DATA_APPROVED"):
            with patch.dict(os.environ, {key: "false"}):
                with patch("ai_provider.httpx.post") as post:
                    with self.assertRaises(AIUnavailable):
                        extract_intake("Fictional household needs food.")
                    post.assert_not_called()

    def test_requires_api_key(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            with self.assertRaises(AIUnavailable):
                extract_intake("Fictional household needs food.")

    def test_extracts_and_marks_staff_review(self):
        result = {
            "need": "Food assistance",
            "urgency": "Urgent",
            "household_size": 3,
            "missing_information": ["Preferred contact method"],
            "staff_summary": "Fictional family requests food.",
            "suggested_next_step": "Staff should confirm details.",
        }
        response = httpx.Response(200, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"), json={
            "content": [{"type": "text", "text": json.dumps(result)}]
        })
        with patch("ai_provider.httpx.post", return_value=response) as post:
            output = extract_intake("Fictional household of three needs food today.")
        self.assertEqual(output["need"], "Food assistance")
        self.assertEqual(output["urgency"], "Urgent")
        self.assertTrue(output["requires_staff_verification"])
        self.assertFalse(output["eligibility_decision"])
        self.assertEqual(post.call_args.kwargs["headers"]["x-api-key"], "test-key")
        self.assertNotIn("temperature", post.call_args.kwargs["json"])
        self.assertIn("system", post.call_args.kwargs["json"])
        self.assertEqual(post.call_args.kwargs["json"]["messages"][0]["content"], "Fictional household of three needs food today.")

    def test_invalid_model_fields_are_safely_normalized(self):
        response = httpx.Response(200, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"), json={
            "content": [{"type": "text", "text": json.dumps({
                "need": "x" * 2000, "urgency": "Guaranteed", "household_size": 999,
                "missing_information": ["y" * 300], "staff_summary": "ok",
                "suggested_next_step": "review",
            })}]
        })
        with patch("ai_provider.httpx.post", return_value=response):
            output = extract_intake("Fictional test text.")
        self.assertIsNone(output["urgency"])
        self.assertIsNone(output["household_size"])
        self.assertEqual(len(output["need"]), 1000)
        self.assertEqual(len(output["missing_information"][0]), 160)

    def test_invalid_json_is_rejected(self):
        response = httpx.Response(200, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"), json={"content": [{"type": "text", "text": "not json"}]})
        with patch("ai_provider.httpx.post", return_value=response):
            with self.assertRaises(AIUnavailable):
                extract_intake("Fictional test text.")



    def test_staff_assistant_requires_separate_feature_flag(self):
        with patch.dict(os.environ, {"CLAUDE_ASSISTANT_ENABLED": "false"}):
            with patch("ai_provider.httpx.post") as post:
                with self.assertRaises(AIUnavailable):
                    answer_staff_question("What needs restocking?", {"low_stock_items": []})
                post.assert_not_called()

    def test_staff_assistant_uses_only_supplied_aggregate_context(self):
        response = httpx.Response(200, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"), json={
            "content": [{"type": "text", "text": "Two inventory categories need attention."}]
        })
        context = {
            "request_status_counts": [{"status": "New", "count": 4}],
            "low_stock_items": [{"name": "Rice", "quantity": 2, "reorder_at": 5}],
        }
        with patch("ai_provider.httpx.post", return_value=response) as post:
            result = answer_staff_question("What needs restocking?", context)
        self.assertIn("Two inventory categories", result["answer"])
        self.assertTrue(result["requires_staff_verification"])
        self.assertFalse(result["personal_records_shared"])
        sent = post.call_args.kwargs["json"]
        self.assertIn(json.dumps(context), sent["messages"][0]["content"])
        self.assertNotIn("applicant@example.com", sent["messages"][0]["content"])

if __name__ == "__main__":
    unittest.main()
