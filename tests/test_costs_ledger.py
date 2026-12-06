"""Cost records: one small file per paid event, and one per Gemini reply sent through `_request`."""

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import transcriber.files.storage as storage
from tests.test_llm import FakeServer
from transcriber.costs import ledger
from transcriber.english.llm import GeminiLLM, LLMError, _request, usage_units

NOON = 1764936000.0  # 2025-12-05 12:00:00 UTC


def written(folder: Path) -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.rglob("*.json"))]


class TestRecord(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        patcher = patch.object(storage, "DATA", self.data)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_file_per_event_in_the_month_folder(self):
        path = ledger.record("gemini", {"stage": "summary", "input_tokens": 10}, now=NOON)
        self.assertEqual(path.parent, self.data / "usage" / "costs" / "2025-12")
        self.assertRegex(path.name, r"^20251205-120000-[0-9a-f]{8}\.json$")
        self.assertEqual(
            json.loads(path.read_text(encoding="utf-8")),
            {"version": 1, "time": NOON, "service": "gemini", "stage": "summary", "input_tokens": 10},
        )

    def test_two_events_in_one_second_are_two_files(self):
        first = ledger.record("gemini", {}, now=NOON)
        second = ledger.record("gemini", {}, now=NOON)
        self.assertNotEqual(first, second)
        self.assertEqual(len(written(self.data)), 2)

    def test_another_folder(self):
        path = ledger.record("gemini", {"input_tokens": 1}, folder=self.data / "talk" / "costs", now=NOON)
        self.assertEqual(path.parent, self.data / "talk" / "costs" / "2025-12")

    def test_a_failed_write_warns_once_and_never_raises(self):
        blocked = self.data / "blocked"
        blocked.write_text("a file where the folder should be", encoding="utf-8")
        for fields in ({}, {"bad": object()}):  # an unwritable folder; a value that isn't JSON
            folder = blocked if not fields else self.data / "costs"
            warning = io.StringIO()
            with redirect_stderr(warning):
                self.assertIsNone(ledger.record("gemini", fields, folder=folder, now=NOON))
            self.assertEqual(len(warning.getvalue().strip().splitlines()), 1)
        self.assertEqual(list(self.data.rglob("*.json*")), [])  # no record, and no half-written one

    def test_a_half_written_record_is_removed(self):
        real = Path.write_text

        def breaks(path, text, **options):
            real(path, text[:5], **options)
            raise OSError("no space left")

        with patch.object(Path, "write_text", breaks), redirect_stderr(io.StringIO()):
            self.assertIsNone(ledger.record("gemini", {}, now=NOON))
        self.assertEqual(list(self.data.rglob("*.json")), [])
        self.assertIsNotNone(ledger.record("gemini", {}, now=NOON))  # and the next one is written

    def test_its_own_keys_win_over_a_tag(self):
        path = ledger.record("gemini", {"service": "search", "time": 5, "version": 9}, now=NOON)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((data["service"], data["time"], data["version"]), ("gemini", NOON, 1))

    def test_run_tags(self):
        run = self.data / "transcripts" / "talk" / "label" / "20251205-120000-000001"
        run.mkdir(parents=True)
        transcript = run / "talk.json"
        transcript.write_text(json.dumps({"source": "Talk one.mp3"}), encoding="utf-8")
        with patch.object(storage, "TRANSCRIPTS", self.data / "transcripts"):
            self.assertEqual(
                ledger.run_tags(transcript), {"run": "talk/label/20251205-120000-000001", "recording": "Talk one.mp3"}
            )
            # A transcript outside the transcripts folder, or one that can't be read, still gets tags.
            other = self.data / "elsewhere" / "speech.json"
            self.assertEqual(ledger.run_tags(other), {"run": "elsewhere", "recording": "speech"})


class TestUsageUnits(unittest.TestCase):
    def test_openai_style_usage_counts_thinking_as_output(self):
        reply = {"usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 150,
                           "prompt_tokens_details": {"cached_tokens": 40}}}  # fmt: skip
        self.assertEqual(
            usage_units({}, reply), {"input_tokens": 100, "output_tokens": 50, "cached_tokens": 40, "estimated": False}
        )

    def test_native_usage(self):
        reply = {"usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3, "thoughtsTokenCount": 5}}
        self.assertEqual(
            usage_units({}, reply), {"input_tokens": 7, "output_tokens": 8, "cached_tokens": 0, "estimated": False}
        )
        reply["usageMetadata"].update(totalTokenCount=15, cachedContentTokenCount=4)
        self.assertEqual(
            usage_units({}, reply), {"input_tokens": 7, "output_tokens": 8, "cached_tokens": 4, "estimated": False}
        )

    def test_a_reply_without_usage_is_estimated_from_the_texts_sent(self):
        payload = {"requests": [{"model": "models/x", "content": {"parts": [{"text": "a" * 30}]}}],
                   "messages": [{"role": "user", "content": "b" * 11}]}  # fmt: skip
        self.assertEqual(
            usage_units(payload, {"embeddings": []}),
            {"input_tokens": 11, "output_tokens": 0, "cached_tokens": 0, "estimated": True},  # 41 characters
        )

    def test_odd_values_never_raise(self):
        for reply in (
            {"usage": "none"},
            {"usage": {"prompt_tokens": "x", "total_tokens": None}},
            {"usageMetadata": []},
        ):
            self.assertEqual(usage_units(None, reply)["input_tokens"], 0)


class TestRequestRecords(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        patcher = patch.object(storage, "DATA", self.data)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.answers = []
        usage = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 20}
        reply = {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}], "usage": usage}
        self.server = FakeServer(lambda *_: self.answers.pop(0) if self.answers else (200, reply))
        self.addCleanup(self.server.close)

    def costs(self):
        return written(self.data / "usage" / "costs")

    def test_a_reply_is_recorded_with_its_tags_model_and_tries(self):
        self.answers = [(503, {"error": "busy"}, {"Retry-After": "0"})]
        url = f"{self.server.url}/v1beta/models/gemini-embedding-2:batchEmbedContents"
        _request(url, {"text": "hi"}, {}, 5, retries=1, cost={"stage": "search-query"})
        [record] = self.costs()
        self.assertEqual(record["service"], "gemini")
        self.assertEqual(record["stage"], "search-query")
        self.assertEqual(record["model"], "gemini-embedding-2")
        self.assertEqual((record["input_tokens"], record["output_tokens"], record["attempts"]), (12, 8, 2))

    def test_an_embedding_reply_without_counts_is_estimated(self):
        self.answers = [(200, {"embeddings": [{"values": [1.0]}]})]
        url = f"{self.server.url}/v1beta/models/gemini-embedding-2:batchEmbedContents"
        body = {"requests": [{"model": "models/gemini-embedding-2", "content": {"parts": [{"text": "x" * 41}]}}]}
        _request(url, body, {}, 5, cost={"stage": "search-index"})
        [record] = self.costs()
        self.assertEqual((record["input_tokens"], record["output_tokens"], record["estimated"]), (11, 0, True))

    def test_a_record_is_not_a_request(self):
        """The daily limit counts requests sent to Google; writing their records doesn't count."""
        with patch.dict(os.environ, {"VAANI_GEMINI_CALLS_PER_DAY": "1"}):
            _request(f"{self.server.url}/x", {"model": "m"}, {}, 5, cost={"stage": "summary"})
        [day] = (self.data / "usage" / "gemini").glob("*.json")
        self.assertEqual(json.loads(day.read_text(encoding="utf-8"))["calls"], 1)
        self.assertEqual(len(self.costs()), 1)

    def test_nothing_about_the_record_can_fail_a_paid_reply(self):
        url, failures = (
            f"{self.server.url}/x",
            [
                patch("transcriber.english.llm.usage_units", side_effect=KeyError("an odd reply")),
                patch.object(ledger, "keep", side_effect=RuntimeError("dictionary changed size during iteration")),
                patch("builtins.print", side_effect=ValueError("I/O operation on closed file")),  # and no stderr either
            ],
        )
        for failure in failures:
            with (
                failure,
                redirect_stderr(io.StringIO()) as warning,
                patch.object(Path, "write_text", side_effect=OSError),
            ):
                reply = _request(url, {"model": "m"}, {}, 5, cost={"stage": "summary"})
            self.assertEqual(reply["choices"][0]["message"]["content"], "hello")
            self.assertLessEqual(len(warning.getvalue().strip().splitlines()), 1)
        self.assertEqual(self.costs(), [])

    def test_a_call_someone_waits_for_writes_its_record_on_another_thread(self):
        real, writers = ledger.record, []

        def slow(*args, **options):
            time.sleep(1.0)
            return real(*args, **options)

        def keep(*args):
            writers.append(real_keep(*args))
            return writers[-1]

        real_keep = ledger.keep
        with patch.object(ledger, "record", slow), patch.object(ledger, "keep", keep):
            with ledger.soon():
                started = time.monotonic()
                _request(f"{self.server.url}/x", {"model": "m"}, {}, 5, cost={"stage": "search-query"})
                self.assertLess(time.monotonic() - started, 0.8)
            for writer in writers:
                writer.join(5)
        [record] = self.costs()
        self.assertEqual(record["stage"], "search-query")
        _request(f"{self.server.url}/x", {"model": "m"}, {}, 5, cost={"stage": "summary"})  # outside: written at once
        self.assertEqual(len(self.costs()), 2)

    def test_a_writer_that_cannot_start_is_not_waited_for(self):
        with patch.object(ledger.threading.Thread, "start", side_effect=RuntimeError("can't start new thread")):
            with ledger.soon(), self.assertRaises(RuntimeError):
                ledger.keep("gemini", {})
        started = time.monotonic()
        ledger.settle(1.0)  # nothing left to wait for, and no error
        self.assertLess(time.monotonic() - started, 0.5)

    def test_a_record_written_later_keeps_the_folder_and_time_of_its_call(self):
        real = ledger.record

        def slow(*args, **options):
            time.sleep(0.3)
            return real(*args, **options)

        elsewhere = self.data / "elsewhere"
        with patch.object(ledger, "record", slow), ledger.soon():
            ledger.keep("gemini", {"stage": "search-query"})
            called = time.time()
            with patch.object(storage, "DATA", elsewhere):  # the data folder changes before the record is written
                ledger.settle()
        [record] = self.costs()
        self.assertLessEqual(abs(record["time"] - called), 0.2)
        self.assertFalse(elsewhere.exists())

    def test_no_cost_tags_and_failures_write_nothing(self):
        _request(f"{self.server.url}/x", {"model": "m"}, {}, 5)
        self.answers = [(400, {"error": "bad"})]
        with self.assertRaises(LLMError):
            _request(f"{self.server.url}/x", {"model": "m"}, {}, 5, cost={"stage": "summary"})
        self.assertEqual(self.costs(), [])

    def test_a_failed_record_still_returns_the_reply(self):
        with patch.object(ledger, "costs_dir", return_value=Path("/dev/null/costs")), redirect_stderr(io.StringIO()):
            reply = _request(f"{self.server.url}/x", {"model": "m"}, {}, 5, cost={"stage": "summary"})
        self.assertEqual(reply["choices"][0]["message"]["content"], "hello")

    def test_the_client_passes_its_tags(self):
        llm = GeminiLLM(model="gemini-3.8-flash", base_url=self.server.url, api_key="example-key")
        self.assertEqual(llm.complete("system", "user").text, "hello")
        self.assertEqual(self.costs(), [])  # untagged: nothing
        llm.cost = {"stage": "translation", "run": "a/b/c", "recording": "Talk.mp3"}
        llm.complete("system", "user")
        [record] = self.costs()
        self.assertEqual(
            {key: record[key] for key in ("stage", "run", "recording", "model", "input_tokens", "output_tokens")},
            {"stage": "translation", "run": "a/b/c", "recording": "Talk.mp3", "model": "gemini-3.8-flash",
             "input_tokens": 12, "output_tokens": 8},
        )  # fmt: skip


if __name__ == "__main__":
    unittest.main()
