"""Sealed acceptance tests for instant word fixes on the server (REQ-001 to REQ-006).

POST /api/jobs/<id>/changes saves a batch of word fixes and dismissed suggestions as the old endpoints would one by
one: each item sees the earlier items' words and dictionary, the talk's files are written once and at the same time
(the dictionary after them), one line logs the step times, a trusted site keeps its copy of the talk up to date, and
the answer carries the lines that changed. /edit and /dismiss answer as before."""

import io
import json
import os
import pathlib
import re
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from tests.helpers import DeferredExecutor, stop_search
from tests.test_web_catalogue import CatalogueBase
from web.server import create_app

REPO = Path(__file__).resolve().parents[2]
CHANGED = "This part of the transcript has changed. Reload the page and try again."
HELD = "An earlier fix in this line wasn't saved."
SEND = "Send between 1 and 50 changes."
WAIT = "Gujlish is still being written. Your fixes will be saved when it finishes."
OLD_WAIT = "Gujlish is still being written. Try again in a moment."
UNFINISHED = "Finish the transcript first."
CHOOSE_WORDS = "Choose the words to replace."
CHOOSE_SUGGESTION = "Choose the suggestion to dismiss."
NUMBER = r"\d+(?:\.\d+)?"
LOG_LINE = re.compile(
    rf"word changes saved · (\d+) saved, (\d+) refused · read {NUMBER} s · apply {NUMBER} s · write {NUMBER} s"
    rf" · total {NUMBER} s\s*$"
)

SUGGESTION = {"start": 1, "end": 2, "correct": "વાર્તા", "correct_gujlish": "vaarta", "rule": "r1"}
SEGMENTS = [
    {"start": 0, "end": 4, "text": "સુરેસ આવ્યો, સુરેસ!"},
    {"start": 4, "end": 6, "text": "હા સુરેસ"},
    {"start": 6, "end": 9, "text": "આજે વાત છે", "suggestions": [SUGGESTION]},
]
TOKENS = [["sures", "aavyo,", "sures!"], ["ha", "sures"], ["aaje", "vaat", "che"]]
RULE = {
    "id": "r1", "heard": "વાત", "heard_gujlish": "vaat", "correct": "વાર્તા", "correct_gujlish": "vaarta",
    "mode": "ask", "examples": [], "added": "2026-11-01T09:00:00",
}  # fmt: skip
ENGLISH = {"kind": "translation", "segments": [
    {"start": 0, "end": 4, "source": "સુરેસ આવ્યો, સુરેસ!", "text": "Sures came, Sures!"},
    {"start": 4, "end": 6, "source": "હા સુરેસ", "text": "Yes Sures"},
    {"start": 6, "end": 9, "source": "આજે વાત છે", "text": "Today is a talk"},
]}  # fmt: skip
RUN = Path("transcripts", "talk", "flex-mixed", "20261014-120000-000001")
OUTPUTS = (
    "talk.flex.json", "talk.flex.txt", "talk.flex.srt",
    "talk.flex.gujlish.json", "talk.flex.gujlish.txt", "talk.flex.gujlish.srt",
)  # fmt: skip


def fix(segment, start, end, heard, correct, latin="", line=None, **options):
    """A fix as the page sends it; `options` are everywhere, remember and always."""
    item = {"kind": "fix", "segment": segment, "start": start, "end": end, "heard": heard, "correct": correct,
            "correct_gujlish": latin, **options}  # fmt: skip
    if line is not None:
        item["line"] = line
    return item


def dismiss(segment, start, end, rule, line=None):
    item = {"kind": "dismiss", "segment": segment, "start": start, "end": end, "rule": rule}
    if line is not None:
        item["line"] = line
    return item


def old_body(item):
    """The same change as /edit or /dismiss takes it."""
    return {key: value for key, value in item.items() if key not in ("kind", "line")}


def plain(result):
    """A refusal with a typographic apostrophe made plain, so "wasn’t" and "wasn't" read alike."""
    if isinstance(result, dict) and isinstance(result.get("error"), str):
        return {**result, "error": result["error"].replace("’", "'")}
    return result


# Five changes, each depending on the ones before: the line each was made on is the line as the page saw it then.
ITEMS = [
    fix(0, 2, 3, "સુરેસ!", "સુરેશ", "Suresh", line="સુરેસ આવ્યો, સુરેસ!"),
    fix(1, 1, 2, "સુરેસ", "સુરેશ", "Suresh", line="હા સુરેસ", remember=False),
    dismiss(2, 1, 2, "r1", line="આજે વાત છે"),
    fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", line="સુરેસ આવ્યો, સુરેશ!", always=True),
    fix(2, 0, 1, "આજે", "આજ સવારે", "aaj savaare", line="આજે વાત છે", everywhere=True, remember=False),
]
ONE_BY_ONE = [
    {"replaced": 1, "remembered": True},
    {"replaced": 1, "remembered": False},
    {"dismissed": True},
    {"replaced": 1, "remembered": True},
    {"replaced": 1, "remembered": False},
]


class Site:
    """A local site with one finished talk: three lines with Gujlish, a dictionary suggestion in the third."""

    def __init__(self, root, app):
        self.root, self.app, self.client = root, app, app.test_client()
        self.run_dir = root / RUN
        self.job_id = self.client.get("/api/history").json[0]["id"]

    def post(self, path, body):
        return self.client.post(f"/api/jobs/{self.job_id}/{path}", json=body)

    def changes(self, items):
        return self.post("changes", {"changes": items})

    def status(self):
        response = self.client.get(f"/api/jobs/{self.job_id}")
        assert response.status_code == 200, response.json
        return response.json

    def job(self):
        return self.app.extensions["asr_jobs"][self.job_id]

    def read(self, name):
        return (self.run_dir / name).read_text(encoding="utf-8")

    def outputs(self):
        return {name: (self.run_dir / name).read_bytes() for name in OUTPUTS if (self.run_dir / name).exists()}

    def dictionary(self):
        return json.loads((self.root / "dictionary.json").read_text(encoding="utf-8"))

    def tree(self):
        """Every file the site keeps, but for the search index."""
        files = (path.relative_to(self.root) for path in self.root.rglob("*") if path.is_file())
        return sorted(path.as_posix() for path in files if path.parts[0] != ".search")


@contextmanager
def local_site(test, english=False):
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        run_dir = root / RUN
        run_dir.mkdir(parents=True)
        data = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 9.0, "segments": SEGMENTS}
        (run_dir / "talk.flex.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (run_dir / "talk.flex.txt").write_text(" ".join(s["text"] for s in SEGMENTS) + "\n", encoding="utf-8")
        gujlish = {"kind": "gujlish", "engine": "indicxlit", "segments": [
            {"start": s["start"], "end": s["end"], "tokens": t} for s, t in zip(SEGMENTS, TOKENS)
        ]}  # fmt: skip
        (run_dir / "talk.flex.gujlish.json").write_text(json.dumps(gujlish), encoding="utf-8")
        (run_dir / "talk.flex.gujlish.txt").write_text(" ".join(" ".join(t) for t in TOKENS) + "\n", encoding="utf-8")
        if english:
            (run_dir / "talk.flex.en.json").write_text(json.dumps(ENGLISH, ensure_ascii=False), encoding="utf-8")
            (run_dir / "talk.flex.en.txt").write_text(
                "Sures came, Sures! Yes Sures Today is a talk\n", encoding="utf-8"
            )
        dictionary = {"corrections": [RULE], "gujlish": {}}
        (root / "dictionary.json").write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
        for name, value in (("TRANSCRIPTS", root / "transcripts"), ("DATA", root), ("RECORDINGS", root / "recordings")):
            stack.enter_context(patch(f"transcriber.files.storage.{name}", value))
        stack.enter_context(patch("web.fixes.xlit_installed", return_value=False))
        stack.enter_context(patch.dict("os.environ", {}, clear=False))
        app = create_app(executor=DeferredExecutor())
        try:
            yield Site(root, app)
        finally:
            stop_search(test, app)


def comparable(dictionary):
    """The dictionary without what differs between two runs of the same fixes: when rules were added, their random
    ids (numbered in order of appearance instead) and audio clip names."""
    names = {"r1": "r1"}
    corrections = []
    for rule in dictionary["corrections"]:
        rule = {key: value for key, value in rule.items() if key != "added"}
        rule["id"] = names.setdefault(rule.get("id"), f"rule {len(names)}")
        for field in ("examples", "rejected"):
            if isinstance(rule.get(field), list):
                rule[field] = [{k: v for k, v in example.items() if k != "clip"} for example in rule[field]]
        corrections.append(rule)
    return {"corrections": corrections, "gujlish": dictionary.get("gujlish", {})}


class Writes:
    """Counts the writes under `root` by path: files opened for writing, and files renamed or replaced onto a path (a
    JSON file written through a temporary file counts once for its own name). `fail(name)` makes the chosen writes
    fail as an unreachable storage bucket would."""

    def __init__(self, root, fail=None):
        self.root, self.fail, self.counts, self.lock = Path(root).resolve(), fail, Counter(), threading.Lock()

    def name(self, path):
        try:
            path = Path(os.fsdecode(os.fspath(path))).resolve()
        except TypeError:
            return None  # a file descriptor
        return path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else None

    def count(self, name):
        if name is not None:
            with self.lock:
                self.counts[name] += 1

    @contextmanager
    def watching(self):
        real_open, real_replace, real_rename = io.open, os.replace, os.rename

        def opened(file, mode="r", *args, **kwargs):
            if isinstance(mode, str) and set(mode) & set("wax+"):
                name = self.name(file)
                if name is not None and self.fail and self.fail(name):
                    raise OSError(f"storage unreachable: {name}")
                self.count(name)
            return real_open(file, mode, *args, **kwargs)

        def moved(real):
            def call(source, target, *args, **kwargs):
                result = real(source, target, *args, **kwargs)
                self.count(self.name(target))
                return result

            return call

        watched = [
            patch("io.open", opened),
            patch("builtins.open", opened),
            patch("os.replace", moved(real_replace)),
            patch("os.rename", moved(real_rename)),
        ]
        if accessor := getattr(pathlib, "_NormalAccessor", None):  # Python 3.10: Path keeps its own copies of these
            watched += [
                patch.object(accessor, "open", staticmethod(opened)),
                patch.object(accessor, "replace", staticmethod(moved(real_replace))),
                patch.object(accessor, "rename", staticmethod(moved(real_rename))),
            ]
        with ExitStack() as stack:
            for change in watched:
                stack.enter_context(change)
            yield self


class Flushed(io.StringIO):
    """sys.stdout for a test: `seen` is what was flushed, all a log reader would have been sent."""

    seen = ""

    def flush(self):
        super().flush()
        self.seen = self.getvalue()


@contextmanager
def stdout_lines():
    """The lines written to stdout and flushed meanwhile, through sys.stdout or straight to file 1."""
    lines = []
    for stream in (sys.stdout, sys.__stdout__):
        if stream is not None:
            stream.flush()
    saved = os.dup(1)
    fake = Flushed()
    with tempfile.TemporaryFile() as raw:
        os.dup2(raw.fileno(), 1)
        try:
            with patch("sys.stdout", fake):
                yield lines
        finally:
            os.dup2(saved, 1)
            os.close(saved)
            raw.seek(0)
            lines.extend((fake.seen + raw.read().decode("utf-8", "replace")).splitlines())


class SaveLogTest(unittest.TestCase):
    def test_each_save_logs_its_step_times(self):
        # nicodeen-req: REQ-001
        with local_site(self) as site:
            saves = (
                ("/dismiss", lambda: site.post("dismiss", {"segment": 2, "start": 1, "end": 2, "rule": "r1"}), (1, 0)),
                (
                    "/edit",
                    lambda: site.post("edit", old_body(fix(1, 1, 2, "સુરેસ", "સુરેશ", "Suresh", remember=False))),
                    (1, 0),
                ),
                (
                    "/changes",
                    lambda: site.changes([
                        fix(0, 2, 3, "સુરેસ!", "સુરેશ", "Suresh", remember=False),
                        fix(2, 0, 1, "ના", "હા", "ha", remember=False),  # not the words there: refused
                        fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", remember=False),
                    ]),
                    (2, 1),
                ),
            )  # fmt: skip
            for name, save, (saved, refused) in saves:
                with self.subTest(name):
                    with stdout_lines() as lines:
                        response = save()
                    self.assertEqual(response.status_code, 200, response.json)
                    logged = [match for match in map(LOG_LINE.search, lines) if match]
                    self.assertEqual(len(logged), 1, lines)
                    self.assertEqual((int(logged[0][1]), int(logged[0][2])), (saved, refused))


class ChangesTest(unittest.TestCase):
    def test_a_batch_equals_one_at_a_time(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            with Writes(site.root).watching() as writes:
                response = site.changes(ITEMS)
            self.assertEqual(response.status_code, 200, response.json)
            batch, batch_files, batch_dictionary = response.json, site.outputs(), comparable(site.dictionary())
        with local_site(self) as site:
            answers = []
            for item in ITEMS:
                response = site.post("edit" if item["kind"] == "fix" else "dismiss", old_body(item))
                self.assertEqual(response.status_code, 200, response.json)
                answers.append(response.json)
            files, dictionary = site.outputs(), comparable(site.dictionary())
        self.assertEqual(answers, ONE_BY_ONE)
        self.assertEqual(batch["results"], [{"ok": True, **answer} for answer in ONE_BY_ONE])
        self.assertEqual(sorted(batch_files), sorted(OUTPUTS))
        self.assertEqual(batch_files, files)
        self.assertEqual(batch_dictionary, dictionary)
        texts = [line.split() for line in batch_files["talk.flex.txt"].decode("utf-8").splitlines()]
        self.assertEqual(texts, [["સુરેશ", "આવ્યો,", "સુરેશ!", "હા", "સુરેશ", "આજ", "સવારે", "વાત", "છે"]])
        for name in OUTPUTS:
            self.assertEqual(writes.counts[(RUN / name).as_posix()], 1, name)
        self.assertEqual(writes.counts["dictionary.json"], 1)

    def test_a_refused_change_holds_back_later_ones_in_its_lines(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            response = site.changes([
                fix(1, 0, 1, "ના", "હાં", "haan"),  # the words there are હા: refused
                fix(1, 1, 2, "સુરેસ", "સુરેશ", "Suresh", remember=False),  # later, in the same line
                fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", remember=False),  # another line
                dismiss(2, 1, 2, "r1"),
            ])  # fmt: skip
            self.assertEqual(response.status_code, 200, response.json)
            results = [plain(result) for result in response.json["results"]]
            self.assertEqual(results, [
                {"ok": False, "error": CHANGED},
                {"ok": False, "error": HELD},
                {"ok": True, "replaced": 1, "remembered": False},
                {"ok": True, "dismissed": True},
            ])  # fmt: skip
            status = site.status()
            self.assertEqual([s["text"] for s in status["segments"]], ["સુરેશ આવ્યો, સુરેસ!", "હા સુરેસ", "આજે વાત છે"])
            self.assertEqual(status["segments"][2]["suggestions"], [])

    def test_an_item_whose_line_differs_is_refused(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            response = site.changes([
                fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", line="સુરેસ આવ્યો!", remember=False),
                fix(0, 2, 3, "સુરેસ!", "સુરેશ", "Suresh", remember=False),
                fix(1, 0, 1, "હા", "હાં", "haan", line="હા સુરેસ", remember=False),
            ])  # fmt: skip
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual([plain(result) for result in response.json["results"]], [
                {"ok": False, "error": CHANGED},
                {"ok": False, "error": HELD},
                {"ok": True, "replaced": 1, "remembered": False},
            ])  # fmt: skip
            texts = [s["text"] for s in site.status()["segments"]]
            self.assertEqual(texts, ["સુરેસ આવ્યો, સુરેસ!", "હાં સુરેસ", "આજે વાત છે"])

    def test_a_refused_fix_everywhere_holds_back_every_line_with_its_words(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            response = site.changes([
                fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", line="સુરેસ આવ્યો, ખોટું!", everywhere=True, remember=False),
                fix(1, 0, 1, "હા", "હાં", "haan", remember=False),  # this line holds સુરેસ too
                fix(2, 0, 1, "આજે", "આજ", "aaj", remember=False),  # this one does not
            ])  # fmt: skip
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual([plain(result) for result in response.json["results"]], [
                {"ok": False, "error": CHANGED},
                {"ok": False, "error": HELD},
                {"ok": True, "replaced": 1, "remembered": False},
            ])  # fmt: skip
            texts = [s["text"] for s in site.status()["segments"]]
            self.assertEqual(texts, ["સુરેસ આવ્યો, સુરેસ!", "હા સુરેસ", "આજ વાત છે"])

    def test_a_malformed_or_unknown_item_is_refused_alone(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            response = site.changes([
                "x",
                {"kind": "fix"},
                {"kind": "rename"},
                {"kind": "dismiss", "segment": 2},
                fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", remember=False),
            ])  # fmt: skip
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["results"], [
                {"ok": False, "error": CHOOSE_WORDS},
                {"ok": False, "error": CHOOSE_WORDS},
                {"ok": False, "error": CHOOSE_WORDS},
                {"ok": False, "error": CHOOSE_SUGGESTION},
                {"ok": True, "replaced": 1, "remembered": False},
            ])  # fmt: skip
            self.assertEqual(site.status()["segments"][0]["text"], "સુરેશ આવ્યો, સુરેસ!")

    def test_whole_batch_answers(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            before, dictionary = site.outputs(), site.dictionary()
            good = [fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh")]
            for body in ({"changes": []}, {"changes": "x"}, {}, {"changes": good * 51}):
                with self.subTest(body=str(body)[:40]):
                    response = site.post("changes", body)
                    self.assertEqual((response.status_code, response.json), (400, {"error": SEND}))
            response = site.client.post("/api/jobs/nope/changes", json={"changes": good})
            self.assertEqual(response.status_code, 404)
            job = site.job()
            gujlish = job.get("gujlish")
            job["gujlish"] = {"status": "running"}
            response = site.changes(good)
            self.assertEqual((response.status_code, response.json), (503, {"error": WAIT}))
            job["gujlish"] = gujlish
            job["status"] = "paused"
            response = site.changes(good)
            self.assertEqual((response.status_code, response.json), (409, {"error": UNFINISHED}))
            job["status"] = "complete"
            self.assertEqual(site.outputs(), before)
            self.assertEqual(site.dictionary(), dictionary)
            response = site.changes([dismiss(0, 0, 1, "r7")] * 50)  # fifty is allowed
            self.assertEqual(response.status_code, 200, response.json)
            results = [plain(result) for result in response.json["results"]]
            # The first is refused; the other forty-nine are in its line, so each is held back.
            self.assertEqual(results, [{"ok": False, "error": CHANGED}] + [{"ok": False, "error": HELD}] * 49)

    def test_a_deleted_talk_is_not_found(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            self.assertEqual(site.post("delete", None).status_code, 200)
            response = site.changes([fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", remember=False)])
            self.assertEqual(response.status_code, 404)
            deadline = time.monotonic() + 10
            while site.run_dir.exists() and time.monotonic() < deadline:  # removed in the background
                time.sleep(0.05)

    def test_dismissals_are_saved_while_gujlish_is_written(self):
        # nicodeen-req: REQ-002
        with local_site(self) as site:
            site.job()["gujlish"] = {"status": "running"}
            response = site.changes([dismiss(2, 1, 2, "r1")])
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["results"], [{"ok": True, "dismissed": True}])
            self.assertEqual(site.status()["segments"][2]["suggestions"], [])


HOSTED_SEGMENTS = [
    {"start": 0, "end": 5, "text": "આજે વાત સુરેસ"},
    {"start": 5, "end": 10, "text": "હા સુરેસ",
     "suggestions": [{"start": 0, "end": 1, "correct": "હાં", "correct_gujlish": "haan", "rule": "r1"}]},
]  # fmt: skip
HOSTED_TOKENS = [["aaje", "vaat", "sures"], ["ha", "sures"]]


class HostedChangesTest(CatalogueBase):
    """The hosted (trusted) site, whose opened talks are kept in memory."""

    def setUp(self):
        super().setUp()
        self.run_dir = self.add_talk(1, stages=("gujlish",))
        self.write_transcript(self.run_dir, HOSTED_SEGMENTS)
        self.write_output(self.run_dir, "gujlish", HOSTED_TOKENS)
        self.start()
        self.job_id = self.history()[0]["id"]
        self.open(self.job_id)  # now held in memory

    def changes(self, items):
        return self.client.post(f"/api/jobs/{self.job_id}/changes", json={"changes": items})

    def test_a_failed_write_answers_500_and_drops_the_cache(self):
        # nicodeen-req: REQ-002
        item = fix(0, 1, 2, "વાત", "વાર્તા", "vaarta", remember=False)
        failing = Writes(self.root, fail=lambda name: name.endswith(".srt"))
        with failing.watching(), patch.object(self.app.logger, "error"):  # Flask logs the failure
            response = self.changes([item])
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.open(self.job_id), self.fresh_open(self.job_id))

    def test_the_talk_in_memory_is_updated_in_place(self):
        # nicodeen-req: REQ-004
        steps = (
            ("a fix", [fix(0, 1, 2, "વાત", "વાર્તા", "vaarta", remember=False)]),
            ("a fix everywhere", [fix(0, 2, 3, "સુરેસ", "સુરેશ", "Suresh", everywhere=True, remember=False)]),
            ("a dismissal", [dismiss(1, 0, 1, "r1")]),
        )
        for name, items in steps:
            with self.subTest(name):
                response = self.changes(items)
                self.assertEqual(response.status_code, 200, response.json)
                self.assertTrue(all(result["ok"] for result in response.json["results"]), response.json)
                with self.storage.counting() as trips:
                    after = self.open(self.job_id)
                self.assertEqual(trips.count("read", self.run_dir), 0, trips.paths("read", self.run_dir))
                self.assertEqual(trips.count("listing", self.run_dir), 0)
                self.assertEqual(after, self.fresh_open(self.job_id))
        after = self.open(self.job_id)
        self.assertEqual([s["text"] for s in after["segments"]], ["આજે વાર્તા સુરેશ", "હા સુરેશ"])
        self.assertEqual(after["gujlish_tokens"], [["aaje", "vaarta", "Suresh"], ["ha", "Suresh"]])
        self.assertEqual(after["segments"][1]["suggestions"], [])


class SimultaneousWritesTest(unittest.TestCase):
    def test_files_are_written_at_the_same_time(self):
        # nicodeen-req: REQ-003
        with local_site(self) as site:
            run_dir, search = site.run_dir.resolve(), (site.root / ".search").resolve()
            root, real = site.root.resolve(), Path.write_text
            lock, active, peak, spans = threading.Lock(), [0], [0], []

            def slow(path, data, *args, **kwargs):
                where = Path(path).resolve()
                if not where.is_relative_to(root) or where.is_relative_to(search):
                    return real(path, data, *args, **kwargs)
                with lock:
                    active[0] += 1
                    peak[0] = max(peak[0], active[0])
                began = time.monotonic()
                try:
                    time.sleep(0.2)
                    return real(path, data, *args, **kwargs)
                finally:
                    with lock:
                        active[0] -= 1
                        spans.append((where, began, time.monotonic()))

            with patch.object(Path, "write_text", slow):
                began = time.monotonic()
                response = site.changes([fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh")])  # remembered
                took, left = time.monotonic() - began, active[0]
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["results"], [{"ok": True, "replaced": 1, "remembered": True}])
            self.assertGreaterEqual(peak[0], 3)
            self.assertLess(took, 0.8)
            self.assertEqual(left, 0)  # the answer came after every write ended
            talk = [span for span in spans if span[0].is_relative_to(run_dir)]
            others = [span for span in spans if not span[0].is_relative_to(run_dir)]
            self.assertTrue(talk)
            self.assertTrue(others)  # the dictionary
            self.assertGreaterEqual(min(start for _, start, _ in others), max(end for _, _, end in talk))
            self.assertEqual(site.read("talk.flex.txt"), "સુરેશ આવ્યો, સુરેસ! હા સુરેસ આજે વાત છે\n")
            self.assertEqual(site.read("talk.flex.gujlish.txt"), "Suresh aavyo, sures! ha sures aaje vaat che\n")
            self.assertIn("સુરેશ આવ્યો, સુરેસ!", site.read("talk.flex.srt"))
            self.assertIn("Suresh aavyo, sures!", site.read("talk.flex.gujlish.srt"))
            saved = comparable(site.dictionary())
            self.assertEqual(saved["gujlish"], {"સુરેશ": "Suresh"})
            self.assertEqual([(rule["heard"], rule["correct"]) for rule in saved["corrections"]],
                             [("વાત", "વાર્તા"), ("સુરેસ", "સુરેશ")])  # fmt: skip


class ChangedLinesTest(unittest.TestCase):
    def assert_lines_as_shown(self, answer, status, segments):
        self.assertEqual([line["segment"] for line in answer["lines"]], segments)
        for line in answer["lines"]:
            number = line["segment"]
            shown = status["segments"][number]
            expected = {"segment": number, "text": shown["text"], "fixes": shown["fixes"],
                        "suggestions": shown["suggestions"], "gujlish": status["gujlish_tokens"][number]}  # fmt: skip
            self.assertEqual(line, expected)
        self.assertEqual(answer["rev"], status["rev"])
        stale = {key: value for key, value in status.items() if key.endswith("_stale")}
        self.assertEqual({key: answer.get(key) for key in stale}, stale)

    def test_the_answer_carries_the_changed_lines(self):
        # nicodeen-req: REQ-005
        with local_site(self, english=True) as site:
            response = site.changes([fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", everywhere=True, remember=False)])
            self.assertEqual(response.status_code, 200, response.json)
            status = site.status()
            self.assertTrue(status["english_stale"])
            self.assert_lines_as_shown(response.json, status, [0, 1])
            self.assertEqual([line["text"] for line in response.json["lines"]], ["સુરેશ આવ્યો, સુરેશ!", "હા સુરેશ"])
            self.assertIs(response.json["english_stale"], True)

    def test_lines_of_refused_items_come_too(self):
        # nicodeen-req: REQ-005
        with local_site(self) as site:
            response = site.changes([
                fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", remember=False),
                fix(0, 2, 3, "સુરેસ!", "સુરેશ", "Suresh", remember=False),
                fix(1, 0, 1, "ના", "હાં", "haan"),  # refused
                dismiss(2, 1, 2, "r1"),
            ])  # fmt: skip
            self.assertEqual(response.status_code, 200, response.json)
            self.assert_lines_as_shown(response.json, site.status(), [0, 1, 2])
            self.assertEqual(response.json["lines"][1]["text"], "હા સુરેસ")


class CompatibilityTest(unittest.TestCase):
    def test_edit_and_dismiss_answer_as_before(self):
        # nicodeen-req: REQ-006
        with local_site(self) as site:
            body = old_body(fix(0, 0, 1, "સુરેસ", "સુરેશ", "Suresh", everywhere=True))
            response = site.post("edit", body)
            self.assertEqual((response.status_code, response.json), (200, {"replaced": 3, "remembered": True}))
            status = site.status()
            self.assertEqual([s["text"] for s in status["segments"]], ["સુરેશ આવ્યો, સુરેશ!", "હા સુરેશ", "આજે વાત છે"])
            self.assertEqual(status["gujlish_tokens"], [["Suresh", "aavyo,", "Suresh!"], ["ha", "Suresh"], TOKENS[2]])
            undo = {"segment": 2, "start": 1, "end": 2, "rule": "r1"}
            response = site.post("dismiss", undo)
            self.assertEqual((response.status_code, response.json), (200, {"dismissed": True}))
            response = site.post("dismiss", undo)
            self.assertEqual((response.status_code, response.json), (409, {"error": CHANGED}))
            response = site.post("edit", old_body(fix(1, 0, 1, "ના", "હાં", "haan")))
            self.assertEqual((response.status_code, response.json), (409, {"error": CHANGED}))
            site.job()["gujlish"] = {"status": "running"}
            response = site.post("edit", old_body(fix(1, 0, 1, "હા", "હાં", "haan")))
            self.assertEqual((response.status_code, response.json), (409, {"error": OLD_WAIT}))

    def test_saves_keep_no_new_storage(self):
        # nicodeen-req: REQ-006
        with local_site(self) as site:
            self.assertEqual(site.changes(ITEMS).status_code, 200)
            batch = site.tree()
        with local_site(self) as site:
            for item in ITEMS:
                self.assertEqual(
                    site.post("edit" if item["kind"] == "fix" else "dismiss", old_body(item)).status_code, 200
                )
            one_by_one = site.tree()
        self.assertEqual(batch, one_by_one)  # no database, edit log or other new file
        self.assertFalse([name for name in batch if name.endswith(".tmp")])

    def test_bucket_metadata_caching_stays_off(self):
        # nicodeen-req: REQ-006
        self.assertIn("metadata-cache-ttl-secs=0", (REPO / "deploy" / "deploy.sh").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
# nicodeen-sealed: nicodeen-canary-9c05c786c389bb8dcdc79000884d47de
