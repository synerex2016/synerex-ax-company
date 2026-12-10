"""Mocked HTTP contract tests. These do not prove live model compatibility."""
import io
import json
import os
import unittest
from unittest.mock import patch

from src.llm import OpenAIProvider, ProviderError


class ProviderTests(unittest.TestCase):
    def response(self, content, status="completed"):
        return io.BytesIO(json.dumps({
            "id": "resp_mock_only",
            "status": status,
            "output": [{"type": "message", "content": content}],
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }).encode("utf-8"))

    @patch.dict(os.environ, {}, clear=True)
    def test_key_is_required_and_no_fallback(self):
        with self.assertRaises(ProviderError):
            OpenAIProvider("test-model")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-not-a-real-key"}, clear=True)
    def test_explicit_model_required(self):
        with self.assertRaises(ProviderError):
            OpenAIProvider("")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-not-a-real-key"}, clear=True)
    def test_responses_request_and_structured_parse(self):
        expected = {"summary": "가상 요약", "findings": ["검토 필요"], "questions": [], "source_refs": ["input.quantity"]}
        with patch("src.llm.urlopen", return_value=self.response([{"type": "output_text", "text": json.dumps(expected)}])) as mock:
            actual = OpenAIProvider("test-model").advise("intake", "역할지침", {"input": {"quantity": 10}})
        request = mock.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["text"]["format"]["type"], "json_schema")
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(actual["summary"], expected["summary"])
        self.assertEqual(actual["response_id"], "resp_mock_only")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-not-a-real-key"}, clear=True)
    def test_refusal_is_an_error(self):
        with patch("src.llm.urlopen", return_value=self.response([{"type": "refusal", "refusal": "mock refusal"}])):
            with self.assertRaises(ProviderError):
                OpenAIProvider("test-model").advise("review", "", {})

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-not-a-real-key"}, clear=True)
    def test_incomplete_is_an_error(self):
        with patch("src.llm.urlopen", return_value=self.response([], status="incomplete")):
            with self.assertRaises(ProviderError):
                OpenAIProvider("test-model").advise("review", "", {})

    @patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-not-a-real-key"}, clear=True)
    def test_malformed_json_is_an_error(self):
        with patch("src.llm.urlopen", return_value=self.response([{"type": "output_text", "text": "bad JSON"}])):
            with self.assertRaises(ProviderError):
                OpenAIProvider("test-model").advise("review", "", {})


if __name__ == "__main__":
    unittest.main()
