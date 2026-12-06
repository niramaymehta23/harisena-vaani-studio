"""An opt-in daily limit on the requests the app sends to Gemini (VAANI_GEMINI_CALLS_PER_DAY), so a loop or a busy
day cannot run up the owner's Gemini bill. Off unless it is set."""

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import transcriber.files.storage as storage
from tests.test_llm import FakeServer
from transcriber.english.llm import LLMError, _request

ROOT = Path(__file__).resolve().parents[1]
LIMIT = "VAANI_GEMINI_CALLS_PER_DAY"


class TestGeminiDailyLimit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        patcher = patch.object(storage, "DATA", self.data)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.answers = []  # scripted answers; once they run out, every request succeeds
        self.server = FakeServer(lambda *_: self.answers.pop(0) if self.answers else (200, {"ok": True}))
        self.addCleanup(self.server.close)
        self.url = f"{self.server.url}/embed"

    def call(self, retries=0):
        return _request(self.url, {"text": "an example"}, {"x-goog-api-key": "example-key"}, 5, retries=retries)

    def limited(self, limit):
        return patch.dict(os.environ, {LIMIT: str(limit)})

    def test_off_unless_set(self):
        with patch.dict(os.environ):
            os.environ.pop(LIMIT, None)
            for _ in range(5):
                self.call()
        with self.limited(0):  # 0 is off too
            self.call()
        self.assertEqual(len(self.server.requests), 6)
        self.assertEqual(list(self.data.iterdir()), [])  # and nothing is kept

    def test_requests_stop_at_the_limit(self):
        with self.limited(2):
            self.call()
            self.call()
            with self.assertRaises(LLMError) as raised:
                self.call()
        self.assertEqual(len(self.server.requests), 2)  # the third never left this computer
        self.assertIn("allowance", str(raised.exception))
        self.assertIsNone(raised.exception.status)  # not a Gemini answer, so the page does not call Gemini busy

    def test_each_try_counts(self):
        """A request that is tried again reaches Gemini each time, and each may be billed."""
        self.answers = [(503, {"error": "busy"}, {"Retry-After": "0"})]
        with self.limited(1), self.assertRaises(LLMError):
            self.call(retries=1)
        self.assertEqual(len(self.server.requests), 1)

    def test_requests_at_the_same_moment_never_pass_the_limit(self):
        failed = []

        def call():
            try:
                self.call()
            except LLMError:
                failed.append(1)

        with self.limited(5):
            threads = [threading.Thread(target=call) for _ in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual((len(self.server.requests), len(failed)), (5, 7))

    def test_the_count_is_shared_with_the_workers_and_starts_again_each_day(self):
        """Translation and summaries run as separate worker processes, and the site may restart: the count is kept
        in the data folder."""
        environment = {**os.environ, LIMIT: "2", "VAANI_DATA_DIR": str(self.data), "PYTHONPATH": str(ROOT)}
        worker = f"from transcriber.english.llm import _request; _request({self.url!r}, {{}}, {{}}, 5, retries=0)"

        def run_worker():
            return subprocess.run(
                [sys.executable, "-c", worker], env=environment, capture_output=True, text=True, timeout=60
            )

        with self.limited(2):
            self.call()
            first = run_worker()
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_worker()
            self.assertIn("LLMError", second.stderr)
            self.assertEqual(len(self.server.requests), 2)
            tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d")
            with patch("transcriber.english.llm._today", return_value=tomorrow):  # a new day (UTC)
                self.call()
        self.assertEqual(len(self.server.requests), 3)

    def test_a_setting_that_is_not_a_number_stops_requests(self):
        """It was set to limit spending, so a typo must not quietly turn the limit off."""
        with self.limited("a hundred"), self.assertRaises(LLMError) as raised:
            self.call()
        self.assertEqual(self.server.requests, [])
        self.assertIn(LIMIT, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
