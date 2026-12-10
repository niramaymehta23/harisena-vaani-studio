"""How long a finished talk takes to open on the hosted site. There each file is several requests to the storage bucket,
about a third of a second together, and a first open reads about ten files. Read one after another they kept "Opening…"
on the screen for seconds. So they are read side by side, and the answer is sent compressed."""

import gzip
import io
import json
import os
import pathlib
import threading
import time
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from tests.test_web_catalogue import ALL_STAGES, GUJLISH, CatalogueBase
from transcriber.files.storage import stage_paths
from web.talkfiles import talk_files

WAIT = 0.05  # seconds each file request takes here


class SlowStorage:
    """Makes each opening or checking of a file under `folder` take WAIT seconds, in every thread, and counts them."""

    def __init__(self, folder):
        self.folder, self.requests, self.lock = str(folder), [], threading.Lock()

    @contextmanager
    def waiting(self):
        real = {"open": io.open, "stat": os.stat}

        def slow(name):
            def call(path, *args, **kwargs):
                if isinstance(path, (str, os.PathLike)) and os.fspath(path).startswith(self.folder):
                    with self.lock:
                        self.requests.append((name, os.path.basename(path)))
                    time.sleep(WAIT)
                return real[name](path, *args, **kwargs)

            return call

        accessor = getattr(pathlib, "_normal_accessor", None)  # Python 3.10's pathlib calls these through it
        with ExitStack() as stack:
            for name, module in (("open", "io"), ("stat", "os")):
                stack.enter_context(patch(f"{module}.{name}", slow(name)))
                if accessor is not None and hasattr(accessor, name):
                    stack.enter_context(patch.object(accessor, name, slow(name)))
            yield self


class TestOpeningATalk(CatalogueBase):
    def setUp(self):
        super().setUp()
        self.run_dir = self.add_talk(1, stages=ALL_STAGES)
        self.start()
        self.job_id = self.history()[0]["id"]
        self.join_reconcile()
        self.assertTrue(self.app.extensions["asr_search"].wait_idle(vectors=False))  # it reads the talk's files too

    def test_a_first_open_reads_the_files_side_by_side(self):
        with SlowStorage(self.run_dir).waiting() as storage:
            began = time.perf_counter()
            talk = self.open(self.job_id)
            took = time.perf_counter() - began
        self.assertGreaterEqual(len(storage.requests), 9)  # the talk's files, none left out
        self.assertLess(took, len(storage.requests) * WAIT / 2)  # one after another takes at least the whole of that
        self.assertEqual(talk, self.fresh_open(self.job_id))
        self.assertEqual((talk["gujlish_tokens"], talk["summary_markdown"]), (GUJLISH, "# The talk\n"))

    def test_no_file_is_asked_for_twice(self):
        with SlowStorage(self.run_dir).waiting() as storage:
            self.open(self.job_id)
        self.assertEqual(sorted(storage.requests), sorted(set(storage.requests)))
        names = [name for _, name in storage.requests]
        self.assertEqual(len(names), len(set(names)))  # not opened and checked apart either

    def open_without(self, name, content=None):
        """The talk as first opened while one of its files is missing, or holds `content`."""
        path = stage_paths(self.transcript(self.run_dir))[name]
        saved = path.read_bytes()
        path.unlink()
        if content is not None:
            path.write_bytes(content)
        try:
            return self.client.get(f"/api/jobs/{self.job_id}")
        finally:
            path.write_bytes(saved)

    def test_a_file_that_is_missing_or_damaged_leaves_out_only_its_part(self):
        left_out = {  # what the page is not given without each file, the rest of the talk still opening
            "gujlish_json": ("gujlish_tokens", None),
            "captions_json": ("captions_stale", True),
            "youtube_json": ("youtube_missing", True),
        }
        for name, (key, value) in left_out.items():
            for content in (None, b"\xff not text") if name != "youtube_json" else (None,):
                with self.subTest(name, content=content):
                    response = self.open_without(name, content)
                    self.assertEqual((response.status_code, response.json[key]), (200, value))
                    self.assertEqual(response.json["text"], "આજે વાત હા સુરેસ\n")
                    self.app.extensions["asr_site"].views.forget(str(self.run_dir))
        whole = self.open(self.job_id)
        self.assertEqual((whole["gujlish_tokens"], whole["captions_stale"]), (GUJLISH, False))

    def test_a_file_the_page_needs_is_asked_for_again_next_time(self):
        with patch.object(self.app.logger, "error"):  # Flask logs the failure
            self.assertEqual(self.open_without("summary_md").status_code, 500)
        self.assertEqual(self.open(self.job_id)["summary_markdown"], "# The talk\n")

    def test_a_summary_from_before_the_english_is_shown_as_old(self):
        paths = stage_paths(self.transcript(self.run_dir))
        english = paths["translation_json"].stat().st_mtime
        for seconds, stale in ((-10, True), (10, False)):
            os.utime(paths["summary_md"], (english + seconds, english + seconds))
            self.app.extensions["asr_site"].views.forget(str(self.run_dir))
            self.assertIs(self.open(self.job_id)["summary_stale"], stale)

    def test_english_that_is_being_made_again_is_not_read(self):
        paths = stage_paths(self.transcript(self.run_dir))
        paths["translation_json"].write_bytes(b"\xff not text")
        job = {"txt": str(self.transcript(self.run_dir, ".txt")), "json": str(self.transcript(self.run_dir))}
        files = talk_files(job, ("gujlish", "summary"))
        self.assertEqual(files["summary"]["markdown"], "# The talk\n")
        self.assertTrue(files["summary"]["older"])


class TestCompressedAnswers(CatalogueBase):
    def setUp(self):
        super().setUp()
        run_dir = self.add_talk(1, stages=ALL_STAGES)
        self.write_transcript(run_dir, [{"start": n, "end": n + 1, "text": "આજે વાત"} for n in range(200)])
        self.start()
        self.job_id = self.history()[0]["id"]

    def get(self, path, encodings="gzip, deflate, br"):
        return self.client.get(path, headers={"Accept-Encoding": encodings})

    def test_a_talk_is_sent_compressed_to_a_browser_that_takes_it(self):
        plain, small = self.get(f"/api/jobs/{self.job_id}", ""), self.get(f"/api/jobs/{self.job_id}")
        self.assertNotIn("Content-Encoding", plain.headers)
        self.assertEqual(small.headers["Content-Encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(small.data)), plain.json)
        self.assertEqual(int(small.headers["Content-Length"]), len(small.data))
        self.assertLess(len(small.data), len(plain.data) / 5)
        for answer in (plain, small):
            self.assertIn("Accept-Encoding", answer.headers["Vary"])
            self.assertEqual(answer.headers["Cache-Control"], "no-store")

    def test_a_browser_that_refuses_gzip_gets_it_plain(self):
        self.assertNotIn("Content-Encoding", self.get(f"/api/jobs/{self.job_id}", "gzip;q=0").headers)

    def test_short_answers_and_files_go_as_they_are(self):
        for path in ("/api/capabilities", f"/api/jobs/{self.job_id}/download/txt", "/static/app.js"):
            with self.subTest(path):
                response = self.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Content-Encoding", response.headers)
                response.close()
