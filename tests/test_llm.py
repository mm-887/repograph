import harness
from unittest import mock

import httpx
from google.genai.errors import ClientError, ServerError

from app import config
from app.llm import factory, gemini_provider
from app.llm.gemini_provider import GeminiProvider
from app.llm.interface import (
    LLMEmptyResponse,
    LLMError,
    LLMNotConfigured,
    LLMQuotaExceeded,
    LLMUnavailable,
)


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeClient:
    """Stands in for genai.Client: each call pops the next outcome (an Exception is raised, anything else returned)."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.models = self

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def client_error(code):
    return ClientError(code, {"error": {"message": "secret-key-abc leaked in provider text", "status": "X"}})


def server_error():
    return ServerError(503, {"error": {"message": "overloaded", "status": "UNAVAILABLE"}})


class GeminiProviderTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        sleep = mock.patch.object(gemini_provider.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def provider(self, *outcomes):
        self.client = FakeClient(outcomes)
        return GeminiProvider(client=self.client)

    def test_success(self):
        self.assertEqual(self.provider(FakeResponse("hi")).generate_response("sys", "user"), "hi")
        self.assertEqual(self.client.calls[0]["contents"], "user")

    def test_quota_is_not_retried(self):
        with self.assertRaises(LLMQuotaExceeded):
            self.provider(client_error(429)).generate_response("s", "u")
        self.assertEqual(len(self.client.calls), 1)
        self.sleep.assert_not_called()

    def test_auth_errors_map_to_not_configured_without_retry(self):
        for code in (401, 403):
            with self.assertRaises(LLMNotConfigured):
                self.provider(client_error(code)).generate_response("s", "u")
            self.assertEqual(len(self.client.calls), 1)

    def test_other_client_error_is_generic_and_not_retried(self):
        with self.assertRaises(LLMError) as cm:
            self.provider(client_error(400)).generate_response("s", "u")
        self.assertEqual(len(self.client.calls), 1)
        self.assertNotIn("secret", cm.exception.message)

    def test_server_error_is_retried_then_unavailable(self):
        with self.assertRaises(LLMUnavailable):
            self.provider(server_error(), server_error(), server_error()).generate_response("s", "u")
        self.assertEqual(len(self.client.calls), 3)
        self.assertEqual(self.sleep.call_count, 2)

    def test_transient_error_then_success(self):
        self.assertEqual(self.provider(server_error(), FakeResponse("ok")).generate_response("s", "u"), "ok")
        self.assertEqual(len(self.client.calls), 2)

    def test_transport_error_is_treated_as_unavailable(self):
        with self.assertRaises(LLMUnavailable):
            self.provider(*[httpx.ConnectError("down")] * 3).generate_response("s", "u")
        self.assertEqual(len(self.client.calls), 3)

    def test_empty_output_is_an_error_and_not_retried(self):
        for text in (None, "", "  \n"):
            with self.assertRaises(LLMEmptyResponse):
                self.provider(FakeResponse(text)).generate_response("s", "u")
            self.assertEqual(len(self.client.calls), 1)

    def test_model_comes_from_config(self):
        with mock.patch.object(config, "GEMINI_MODEL", "some-model"):
            p = self.provider(FakeResponse("x"))
        p.generate_response("s", "u")
        self.assertEqual(self.client.calls[0]["model"], "some-model")

    def test_client_creation_failure_is_not_configured(self):
        # the harness guard makes genai.Client raise AssertionError, like a missing key would raise
        with self.assertRaises(LLMNotConfigured) as cm:
            GeminiProvider()
        self.assertNotIn("AssertionError", cm.exception.message)


class FactoryTests(harness.IsolatedTestCase):
    def setUp(self):
        super().setUp()
        factory._reset()
        self.addCleanup(factory._reset)

    def test_provider_is_created_once_and_reused(self):
        with mock.patch.object(factory, "GeminiProvider") as cls:
            self.assertIs(factory.get_llm_provider(), factory.get_llm_provider())
            self.assertEqual(cls.call_count, 1)

    def test_failed_creation_is_not_cached(self):
        with mock.patch.object(factory, "GeminiProvider", side_effect=[LLMNotConfigured(), "provider"]):
            with self.assertRaises(LLMNotConfigured):
                factory.get_llm_provider()
            self.assertEqual(factory.get_llm_provider(), "provider")


if __name__ == "__main__":
    import unittest
    unittest.main()
