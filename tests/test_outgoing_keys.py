"""API keys and tokens go only to the address they were sent to: urllib follows a redirect with every header it was
given, so a key sent as an ordinary header would go on to wherever a redirect points."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_llm import FakeServer
from transcriber.english.llm import GeminiLLM, LLMError, _request
from web.cloudjobs import CloudRunJobs

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_tool_keys", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)

SECRETS = ("authorization", "x-goog-api-key")


class TestKeysStayPut(unittest.TestCase):
    def setUp(self):
        self.elsewhere = FakeServer(lambda *_: (200, {"choices": [{"message": {"content": "ok"}}]}))
        self.addCleanup(self.elsewhere.close)
        self.moved = FakeServer(lambda *_: (302, {}, {"Location": f"{self.elsewhere.url}/landed"}))
        self.addCleanup(self.moved.close)

    def assert_sent_only_where_asked(self):
        asked = [{k.lower() for k in headers} for _, _, headers in self.moved.requests]
        landed = [{k.lower() for k in headers} for _, _, headers in self.elsewhere.requests]
        self.assertTrue(asked and all(set(SECRETS) & names for names in asked), asked)  # the key went where asked
        self.assertTrue(landed, "the redirect was not followed")
        for names in landed:
            self.assertFalse(set(SECRETS) & names, names)  # and not on to where the redirect pointed

    def test_gemini_text_and_search_requests(self):
        try:
            GeminiLLM("m", self.moved.url, api_key="text-key").complete("s", "u")
        except LLMError:
            pass  # whatever the other address answers
        _request(f"{self.moved.url}/embed", {"a": 1}, {"x-goog-api-key": "search-key"}, 5, retries=0)
        self.assert_sent_only_where_asked()

    def test_studio_pictures(self):
        with patch.object(studio, "GEMINI_API", self.moved.url):
            try:
                studio._gemini("models", "picture-key")
            except studio.StudioError:
                pass
        self.assert_sent_only_where_asked()

    def test_the_gpu_job_calls(self):
        jobs = CloudRunJobs("p", "r", "job")
        jobs._token = ("cloud-token", float("inf"))
        jobs._call("GET", f"{self.moved.url}/execution")
        self.assert_sent_only_where_asked()
