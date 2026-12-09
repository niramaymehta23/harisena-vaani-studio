"""Word fixes saved together (POST /api/jobs/<id>/changes): a batch equals the same fixes sent one at a time, a refused
fix holds back later ones in its lines, every save logs how long its steps took, the talk's files are written at the
same time, and the talk kept in memory is updated in place, so the answer and the next open need no file reads."""

import io
import json
import re
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import web.server as server
from tests.helpers import DeferredExecutor, stop_search_at_end
from tests.test_web_catalogue import VISITOR, CatalogueBase
from tests.test_web_talks import held_once
from transcriber.english.captions import english_key
from web.server import create_app

CHANGED = "This part of the transcript has changed. Reload the page and try again."
HELD = "An earlier fix in this line wasn't saved."
GUJLISH_BUSY = "Gujlish is still being written. Your fixes will be saved when it finishes."
LOG = re.compile(
    r"word changes saved · (\d+) saved, (\d+) refused · read \d+\.\d\d s · apply \d+\.\d\d s · write \d+\.\d\d s"
    r" · total \d+\.\d\d s"
)
NOTHING = {"listing": 0, "read": 0, "write": 0}

SEGMENTS = [
    {"start": 0, "end": 4, "text": "સુરેસ આવ્યો, સુરેસ!"},
    {"start": 4, "end": 6, "text": "હા સુરેસ", "suggestions": [
        {"start": 0, "end": 1, "correct": "હાં", "correct_gujlish": "haan", "rule": "r1"}
    ]},
    {"start": 6, "end": 9, "text": "આજે વાત"},
]  # fmt: skip
TOKENS = [["sures", "aavyo,", "sures!"], ["ha", "sures"], ["aaje", "vaat"]]
DICTIONARY = {
    "corrections": [
        {"id": "r1", "heard": "હા", "heard_gujlish": "ha", "correct": "હાં", "correct_gujlish": "haan", "mode": "ask"}
    ],
    "gujlish": {},
}
FIX_ALL = {
    "kind": "fix", "segment": 0, "start": 0, "end": 1, "heard": "સુરેસ", "correct": "સુરેશ", "correct_gujlish": "Suresh",
    "everywhere": True,
}  # fmt: skip
DISMISS = {"kind": "dismiss", "segment": 1, "start": 0, "end": 1, "rule": "r1"}
FIX_ONE = {"kind": "fix", "segment": 2, "start": 1, "end": 2, "heard": "વાત", "correct": "કથા", "remember": False}


def fields(item: dict) -> dict:
    """A change as /edit or /dismiss takes it."""
    return {key: value for key, value in item.items() if key != "kind"}


class LocalTalk(unittest.TestCase):
    """A finished talk with Gujlish and a suggestion, on a local site (its files are read on every request)."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run_dir = self.root / "transcripts" / "talk" / "flex-mixed" / "20261014-120000-000001"
        self.run_dir.mkdir(parents=True)
        self.write_talk()
        for name, value in (("TRANSCRIPTS", self.root / "transcripts"), ("DATA", self.root),
                            ("RECORDINGS", self.root / "recordings")):  # fmt: skip
            patcher = patch(f"transcriber.files.storage.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        no_engine = patch("web.server.xlit_installed", return_value=False)
        no_engine.start()
        self.addCleanup(no_engine.stop)
        self.app = create_app(executor=DeferredExecutor())
        stop_search_at_end(self, self.app)
        self.client = self.app.test_client()
        self.job_id = self.client.get("/api/history").json[0]["id"]

    def write_talk(self):
        """The talk's files (and the dictionary) as they were before any fix."""
        data = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 9.0, "segments": SEGMENTS}
        (self.run_dir / "talk.flex.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (self.run_dir / "talk.flex.txt").write_text(" ".join(s["text"] for s in SEGMENTS) + "\n", encoding="utf-8")
        segments = [{"start": s["start"], "end": s["end"], "tokens": t} for s, t in zip(SEGMENTS, TOKENS)]
        gujlish = {"kind": "gujlish", "engine": "indicxlit", "segments": segments}
        (self.run_dir / "talk.flex.gujlish.json").write_text(json.dumps(gujlish), encoding="utf-8")
        (self.run_dir / "talk.flex.gujlish.txt").write_text(" ".join(" ".join(t) for t in TOKENS) + "\n", "utf-8")
        for srt in self.run_dir.glob("*.srt"):
            srt.unlink()
        (self.root / "dictionary.json").write_text(json.dumps(DICTIONARY, ensure_ascii=False), encoding="utf-8")

    def talk_files(self) -> dict:
        return {path.name: path.read_text(encoding="utf-8") for path in sorted(self.run_dir.glob("talk.flex*"))}

    def saved_dictionary(self) -> dict:
        """The dictionary, but for what differs every time: new corrections' ids and dates, and clip names."""
        data = json.loads((self.root / "dictionary.json").read_text(encoding="utf-8"))
        for rule in data["corrections"]:
            rule.pop("added", None)
            if rule["id"] != "r1":
                rule.pop("id")
            for example in (*rule.get("examples", []), *rule.get("rejected", [])):
                example.pop("clip", None)
        return data

    def changes(self, *items):
        return self.client.post(f"/api/jobs/{self.job_id}/changes", json={"changes": list(items)})

    def post(self, action, item):
        return self.client.post(f"/api/jobs/{self.job_id}/{action}", json=fields(item))


class TestChanges(LocalTalk):
    def test_a_batch_equals_one_at_a_time(self):
        self.assertEqual(self.post("edit", FIX_ALL).json, {"replaced": 3, "remembered": True})
        self.assertEqual(self.post("dismiss", DISMISS).json, {"dismissed": True})
        self.assertEqual(self.post("edit", FIX_ONE).json, {"replaced": 1, "remembered": False})
        one_by_one, remembered = self.talk_files(), self.saved_dictionary()
        self.write_talk()
        written, real = Counter(), Path.write_text

        def write_text(path, *args, **kwargs):
            written[path.name] += 1
            return real(path, *args, **kwargs)

        with patch.object(Path, "write_text", write_text):
            response = self.changes(FIX_ALL, DISMISS, FIX_ONE)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(
            response.json["results"],
            [
                {"ok": True, "replaced": 3, "remembered": True},
                {"ok": True, "dismissed": True},
                {"ok": True, "replaced": 1, "remembered": False},
            ],
        )
        self.assertEqual(self.talk_files(), one_by_one)
        self.assertEqual(self.saved_dictionary(), remembered)
        for name in ("talk.flex.json", "talk.flex.gujlish.json", "dictionary.json"):  # via a temporary file
            self.assertEqual(written[f".{name}.tmp"], 1, name)
        for name in ("talk.flex.txt", "talk.flex.srt", "talk.flex.gujlish.txt", "talk.flex.gujlish.srt"):
            self.assertEqual(written[name], 1, name)

    def test_a_refused_change_holds_back_later_ones_in_its_lines(self):
        stale = {**FIX_ONE, "line": "આજે વાર્તા"}  # line 2 as the page saw it, after a fix the server never got
        later = {"kind": "fix", "segment": 2, "start": 0, "end": 1, "heard": "આજે", "correct": "કાલે", "remember": False}
        first_line = {**FIX_ALL, "everywhere": False, "remember": False}
        moved = {"kind": "fix", "segment": 1, "start": 1, "end": 2, "heard": "બીજું", "correct": "કંઈ", "remember": False}
        response = self.changes(stale, later, first_line, moved, DISMISS)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(
            response.json["results"],
            [
                {"ok": False, "error": CHANGED},
                {"ok": False, "error": HELD},
                {"ok": True, "replaced": 1, "remembered": False},
                {"ok": False, "error": CHANGED},
                {"ok": False, "error": HELD},
            ],
        )
        segments = json.loads((self.run_dir / "talk.flex.json").read_text(encoding="utf-8"))["segments"]
        self.assertEqual([s["text"] for s in segments], ["સુરેશ આવ્યો, સુરેસ!", "હા સુરેસ", "આજે વાત"])
        self.assertEqual(segments[1]["suggestions"], SEGMENTS[1]["suggestions"])
        self.assertEqual([line["segment"] for line in response.json["lines"]], [0, 1, 2])

    def test_a_refused_fix_everywhere_holds_back_every_line_with_its_words(self):
        response = self.changes({**FIX_ALL, "line": "સુરેશ આવ્યો, સુરેસ!"}, DISMISS, FIX_ONE)
        self.assertEqual(
            response.json["results"],
            [
                {"ok": False, "error": CHANGED},
                {"ok": False, "error": HELD},
                {"ok": True, "replaced": 1, "remembered": False},
            ],
        )
        self.assertEqual([line["segment"] for line in response.json["lines"]], [0, 1, 2])

    def test_whole_batch_answers(self):
        before = self.talk_files()
        for body in ({"changes": []}, {"changes": {}}, {"changes": [DISMISS] * 51}, {}, [DISMISS]):
            with self.subTest(body=str(body)[:40]):
                response = self.client.post(f"/api/jobs/{self.job_id}/changes", json=body)
                self.assertEqual(
                    (response.status_code, response.json), (400, {"error": "Send between 1 and 50 changes."})
                )
        self.assertEqual(self.client.post("/api/jobs/nope/changes", json={"changes": [DISMISS]}).status_code, 404)
        job = self.app.extensions["asr_jobs"][self.job_id]
        job["status"] = "queued"
        response = self.changes(DISMISS)
        self.assertEqual((response.status_code, response.json), (409, {"error": "Finish the transcript first."}))
        job["status"] = "complete"
        job["gujlish"] = {"status": "running"}
        response = self.changes(DISMISS, FIX_ONE)
        self.assertEqual((response.status_code, response.json), (503, {"error": GUJLISH_BUSY}))
        response = self.post("edit", FIX_ONE)  # as before
        self.assertEqual(response.json, {"error": "Gujlish is still being written. Try again in a moment."})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.talk_files(), before)
        self.assertEqual(self.changes(DISMISS).json["results"], [{"ok": True, "dismissed": True}])  # no Gujlish
        job["gujlish"] = {"status": "complete"}
        response = self.changes({"kind": "fix", "segment": 0}, {"kind": "dismiss"}, {"kind": "rename"}, "x", FIX_ONE)
        self.assertEqual(
            response.json["results"],
            [
                {"ok": False, "error": "Choose the words to replace."},
                {"ok": False, "error": "Choose the suggestion to dismiss."},
                {"ok": False, "error": "Choose the words to replace."},
                {"ok": False, "error": "Choose the words to replace."},
                {"ok": True, "replaced": 1, "remembered": False},
            ],
        )
        with (
            patch("transcriber.speech.edits.write_srt", side_effect=OSError("storage unreachable")),
            patch.object(self.app.logger, "error"),
        ):
            later = {"kind": "fix", "segment": 2, "start": 0, "end": 1, "heard": "આજે", "correct": "કાલે"}
            self.assertEqual(self.changes(later).status_code, 500)
        self.assertFalse(any("કાલે" in rule["correct"] for rule in self.saved_dictionary()["corrections"]))
        self.assertEqual(self.client.post(f"/api/jobs/{self.job_id}/delete").status_code, 200)
        self.assertEqual(self.changes(DISMISS).status_code, 404)

    def test_each_save_logs_its_step_times(self):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            self.changes(FIX_ONE, FIX_ONE)  # the second finds its words gone
            self.post("edit", FIX_ALL)
            self.post("dismiss", DISMISS)
            self.post("edit", FIX_ALL)  # its words are gone too
        lines = [line for line in out.getvalue().splitlines() if line.startswith("word changes saved")]
        found = [LOG.fullmatch(line) for line in lines]
        self.assertTrue(all(found), lines)
        self.assertEqual([(int(m[1]), int(m[2])) for m in found], [(1, 1), (1, 0), (1, 0), (0, 1)])

    def test_files_are_written_at_the_same_time(self):
        real, lock, running, most = Path.write_text, threading.Lock(), [0], [0]

        def slow(path, *args, **kwargs):
            with lock:
                running[0] += 1
                most[0] = max(most[0], running[0])
            try:
                time.sleep(0.2)
                return real(path, *args, **kwargs)
            finally:
                with lock:
                    running[0] -= 1

        with patch.object(Path, "write_text", slow):
            began = time.monotonic()
            response = self.changes(FIX_ALL)  # remembered, with Gujlish: seven files
            took = time.monotonic() - began
        self.assertEqual(response.status_code, 200, response.json)
        self.assertGreaterEqual(most[0], 3)
        self.assertLess(took, 0.8)

    def use_recording(self) -> Path:
        recording = self.root / "recordings" / "talk.wav"
        recording.parent.mkdir(exist_ok=True)
        recording.write_bytes(b"RIFF")
        self.app.extensions["asr_jobs"][self.job_id]["source"] = str(recording)
        return recording

    def test_remembered_fixes_cut_the_clips_the_dictionary_keeps(self):
        """Six fixes of one word in a batch: the dictionary keeps five examples, so the first one's clip is not cut."""
        line = [{"start": 0, "end": 6, "text": " ".join(["સુરેસ"] * 6)}]
        data = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 6.0, "segments": line}
        (self.run_dir / "talk.flex.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        gujlish = {
            "kind": "gujlish",
            "engine": "indicxlit",
            "segments": [{"start": 0, "end": 6, "tokens": ["sures"] * 6}],
        }
        (self.run_dir / "talk.flex.gujlish.json").write_text(json.dumps(gujlish), encoding="utf-8")
        self.use_recording()
        cut, done = [], threading.Event()

        def save_clip(source, start, end, target):
            cut.append(target.name)
            if len(cut) == 5:
                done.set()
            return True

        fixes = [
            {"kind": "fix", "segment": 0, "start": i, "end": i + 1, "heard": "સુરેસ", "correct": "સુરેશ"} for i in range(6)
        ]
        with patch("web.server.save_clip", side_effect=save_clip):
            self.assertEqual(self.changes(*fixes).status_code, 200)
            self.assertTrue(done.wait(5))
            time.sleep(0.1)  # a sixth would have come by now
        corrections = json.loads((self.root / "dictionary.json").read_text(encoding="utf-8"))["corrections"]
        (rule,) = [rule for rule in corrections if rule["heard"] == "સુરેસ"]
        self.assertEqual(sorted(cut), sorted(example["clip"] for example in rule["examples"]))

    def test_a_clip_cut_after_its_example_was_dropped_is_deleted(self):
        """Six fixes of one word in two saves, the second while the first one's clip is still being cut: the second
        save drops the first example, so the first clip must not stay behind once it is cut."""
        line = [{"start": 0, "end": 6, "text": " ".join(["સુરેસ"] * 6)}]
        data = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 6.0, "segments": line}
        (self.run_dir / "talk.flex.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        segments = [{"start": 0, "end": 6, "tokens": ["sures"] * 6}]
        gujlish = {"kind": "gujlish", "engine": "indicxlit", "segments": segments}
        (self.run_dir / "talk.flex.gujlish.json").write_text(json.dumps(gujlish), encoding="utf-8")
        self.use_recording()
        clips, cut, cutting, go_on = self.root / "dictionary-clips", [], threading.Event(), threading.Event()

        def save_clip(source, start, end, target):
            cut.append(target.name)
            if len(cut) == 1:
                cutting.set()
                go_on.wait(5)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"ogg")
            return True

        fixes = [
            {"kind": "fix", "segment": 0, "start": i, "end": i + 1, "heard": "સુરેસ", "correct": "સુરેશ"} for i in range(6)
        ]
        with patch("web.server.save_clip", side_effect=save_clip):
            self.assertEqual(self.changes(fixes[0]).status_code, 200)
            self.assertTrue(cutting.wait(5))
            self.assertEqual(self.changes(*fixes[1:]).status_code, 200)  # drops the first example
            go_on.set()
            deadline = time.monotonic() + 2
            while True:
                corrections = json.loads((self.root / "dictionary.json").read_text(encoding="utf-8"))["corrections"]
                (rule,) = [rule for rule in corrections if rule["heard"] == "સુરેસ"]
                named = sorted(example["clip"] for example in rule["examples"])
                kept = sorted(path.name for path in clips.glob("*.ogg"))
                if (len(cut) == 6 and kept == named) or time.monotonic() > deadline:
                    break
                time.sleep(0.02)
        self.assertEqual(len(cut), 6)
        self.assertEqual(kept, named)

    def test_changes_from_another_site_are_refused(self):
        before = self.talk_files()
        body = {"changes": [FIX_ONE]}
        for headers in ({"Origin": "http://localhost:9999"}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers):
                answer = self.client.post(f"/api/jobs/{self.job_id}/changes", json=body, headers=headers)
                self.assertEqual(answer.status_code, 403)
        self.assertEqual(self.talk_files(), before)

    def test_a_failed_save_keeps_the_clips_it_would_drop(self):
        clips = self.root / "dictionary-clips"
        clips.mkdir()
        examples = []
        for n in range(5):
            (clips / f"r2-{n}.ogg").write_bytes(b"ogg")
            examples.append({"recording": "old.wav", "start": 0, "end": 1, "context": "x", "clip": f"r2-{n}.ogg"})
        rule = {
            "id": "r2",
            "heard": "સુરેસ",
            "heard_gujlish": "sures",
            "correct": "સુરેશ",
            "mode": "ask",
            "examples": examples,
        }
        (self.root / "dictionary.json").write_text(json.dumps({"corrections": [rule], "gujlish": {}}), encoding="utf-8")
        before = (self.root / "dictionary.json").read_text(encoding="utf-8")
        fix = {"segment": 0, "start": 0, "end": 1, "heard": "સુરેસ", "correct": "સુરેશ"}
        with (
            patch("transcriber.speech.edits.write_srt", side_effect=OSError("storage unreachable")),
            patch.object(self.app.logger, "error"),
        ):
            self.assertEqual(self.client.post(f"/api/jobs/{self.job_id}/edit", json=fix).status_code, 500)
        self.assertEqual((self.root / "dictionary.json").read_text(encoding="utf-8"), before)
        self.assertTrue((clips / "r2-0.ogg").exists())
        fix["start"], fix["end"], fix["heard"] = 2, 3, "સુરેસ!"
        self.assertEqual(self.client.post(f"/api/jobs/{self.job_id}/edit", json=fix).status_code, 200)
        self.assertEqual(sorted(path.name for path in clips.iterdir()), [f"r2-{n}.ogg" for n in range(1, 5)])

    def test_a_gujlish_file_that_is_not_text_is_no_gujlish(self):
        (self.run_dir / "talk.flex.gujlish.json").write_bytes(b"\xff\xfe")
        response = self.client.get(f"/api/jobs/{self.job_id}")
        self.assertEqual((response.status_code, response.json["gujlish_tokens"]), (200, None))
        self.assertEqual(self.post("dismiss", DISMISS).json, {"dismissed": True})

    def test_the_lines_come_from_the_save_when_the_talk_does_not_read(self):
        with patch("web.server.talk_files", side_effect=OSError("storage unreachable")):
            response = self.changes(FIX_ALL)
        self.assertEqual(response.status_code, 200, response.json)
        opened = self.client.get(f"/api/jobs/{self.job_id}").json
        expected = [
            {"segment": n, **{key: opened["segments"][n][key] for key in ("text", "fixes", "suggestions")},
             "gujlish": opened["gujlish_tokens"][n]}
            for n in (0, 1)
        ]  # fmt: skip
        self.assertEqual(response.json["lines"], expected)


LINES = [
    {"start": 0, "end": 5, "text": "આજે વાત"},
    {"start": 5, "end": 10, "text": "હા સુરેસ વાત", "suggestions": [
        {"start": 1, "end": 2, "correct": "સુરેશ", "correct_gujlish": "", "rule": "r1"}
    ]},
    {"start": 10, "end": 15, "text": "બસ"},
]  # fmt: skip
LINE_TOKENS = [["aaje", "vaat"], ["ha", "sures", "vaat"], ["bas"]]
FIX_TALK = {
    "kind": "fix", "segment": 0, "start": 1, "end": 2, "heard": "વાત", "correct": "કથા", "correct_gujlish": "katha",
    "everywhere": True, "remember": False,
}  # fmt: skip


class TestTalkInMemory(CatalogueBase):
    """A hosted site, where a finished talk's files stay in memory once opened."""

    def setUp(self):
        super().setUp()
        self.run_dir = self.add_talk(1, stages=("gujlish", "translation", "captions", "summary"))
        self.write_transcript(self.run_dir, LINES)
        segments = [{"start": s["start"], "end": s["end"], "tokens": t} for s, t in zip(LINES, LINE_TOKENS)]
        gujlish = {"kind": "gujlish", "engine": "indicxlit", "segments": segments}
        self.transcript(self.run_dir, ".gujlish.json").write_text(json.dumps(gujlish), encoding="utf-8")
        texts = " ".join(" ".join(tokens) for tokens in LINE_TOKENS) + "\n"
        self.transcript(self.run_dir, ".gujlish.txt").write_text(texts, encoding="utf-8")
        english = {"kind": "translation", "segments": [
            {"start": s["start"], "end": s["end"], "source": s["text"], "text": f"line {n}"} for n, s in enumerate(LINES)
        ]}  # fmt: skip
        self.transcript(self.run_dir, ".en.json").write_text(json.dumps(english), encoding="utf-8")
        captions = {
            "kind": "captions",
            "english": english_key(english),
            "captions": [{"start": 0, "end": 15, "text": "x"}],
        }
        self.transcript(self.run_dir, ".en.captions.json").write_text(json.dumps(captions), encoding="utf-8")
        self.start()
        self.job_id = self.history()[0]["id"]
        opened = self.open(self.job_id)  # now in memory
        self.assertFalse(opened["english_stale"] or opened["captions_stale"])

    def changes(self, *items):
        response = self.client.post(f"/api/jobs/{self.job_id}/changes", json={"changes": list(items)})
        self.assertEqual(response.status_code, 200, response.json)
        return response.json

    def test_the_talk_in_memory_is_updated_in_place(self):
        fix = {"kind": "fix", "segment": 2, "start": 0, "end": 1, "heard": "બસ", "correct": "બસ.", "correct_gujlish": "bas.",
               "remember": False}  # fmt: skip
        dismiss = {"kind": "dismiss", "segment": 1, "start": 1, "end": 2, "rule": "r1"}
        for name, item in (("fix", fix), ("fix everywhere", FIX_TALK), ("dismiss", dismiss)):
            with self.subTest(name):
                self.assertTrue(self.changes(item)["results"][0]["ok"])
                with self.storage.counting() as trips:
                    opened = self.open(self.job_id)
                self.assertEqual(trips.summary(), NOTHING)
                self.assertEqual(opened, self.fresh_open(self.job_id))
        self.assertTrue(opened["english_stale"])
        self.assertEqual(opened["gujlish_tokens"], [["aaje", "katha"], ["ha", "sures", "katha"], ["bas."]])

    def test_a_failure_after_the_writes_still_counts_as_saved(self):
        real, calls = server.talk_rev, []

        def talk_rev(*args):
            calls.append(args)
            if len(calls) == 1:
                raise OSError("storage unreachable")
            return real(*args)

        with patch("web.server.talk_rev", side_effect=talk_rev):
            self.assertTrue(self.changes(FIX_TALK)["results"][0]["ok"])
        self.assertEqual(self.open(self.job_id), self.fresh_open(self.job_id))
        self.assertEqual(self.open(self.job_id)["segments"][0]["text"], "આજે કથા")

    def test_an_unexpected_error_after_the_writes_still_counts_as_saved(self):
        """Not only a storage error: whatever goes wrong while the talk in memory is brought up to date, the fix was
        saved, and the talk is read again next time rather than shown as it was."""
        real, calls = server.talk_rev, []

        def talk_rev(*args):
            calls.append(args)
            if len(calls) == 1:
                raise ValueError("not a storage error")
            return real(*args)

        with patch("web.server.talk_rev", side_effect=talk_rev):
            self.assertTrue(self.changes(FIX_TALK)["results"][0]["ok"])
        self.assertEqual(self.open(self.job_id), self.fresh_open(self.job_id))
        self.assertEqual(self.open(self.job_id)["segments"][0]["text"], "આજે કથા")

    def held_save(self):
        """A word fix being saved in another thread, held as its transcript is written; and how to let it go on."""
        save, saving, go_on = held_once(server.save_transcript, self.transcript(self.run_dir).name)
        holding = patch("web.server.save_transcript", side_effect=save)
        holding.start()
        self.addCleanup(holding.stop)
        answers = {}
        body = {"changes": [FIX_TALK]}
        fix = threading.Thread(
            target=lambda: answers.update(fix=self.client.post(f"/api/jobs/{self.job_id}/changes", json=body))
        )
        fix.start()
        self.assertTrue(saving.wait(5))

        def finish():
            go_on.set()
            fix.join(5)
            holding.stop()
            self.assertEqual(answers["fix"].status_code, 200, answers["fix"].json)

        return finish

    def test_a_stage_that_ends_during_a_save_is_shown(self):
        """The save must not put back the talk as it was before the stage's output: the stage's end wins."""
        with patch.dict("os.environ", {"GEMINI_API_KEY": "g"}):
            self.assertEqual(self.client.post(f"/api/jobs/{self.job_id}/translate").status_code, 202)
        finish = self.held_save()

        def english_writes(command):
            self.write_output(self.run_dir, "translation" if command[1].endswith("translate.py") else "captions")

        self.run_task(english_writes)
        finish()
        opened = self.open(self.job_id)
        self.assertEqual(opened, self.fresh_open(self.job_id))
        self.assertEqual(opened["segments"][0]["text"], "આજે કથા")
        self.assertEqual(opened["english_segments"], ["Today a talk", "Yes Sures", None])

    def test_the_gujlish_is_queued_after_a_save_ends(self):
        finish = self.held_save()
        answers = {}
        other = self.browser(VISITOR)
        gujlish = threading.Thread(
            target=lambda: answers.update(gujlish=other.post(f"/api/jobs/{self.job_id}/gujlish", json={}))
        )
        gujlish.start()
        gujlish.join(0.3)
        self.assertTrue(gujlish.is_alive())  # not while the words are being written
        finish()
        gujlish.join(5)
        self.assertEqual(answers["gujlish"].status_code, 202)

    def test_the_answer_carries_the_changed_lines(self):
        answer = self.changes(FIX_TALK)
        self.assertEqual(answer["results"], [{"ok": True, "replaced": 2, "remembered": False}])
        opened = self.open(self.job_id)

        def line(number):
            segment = opened["segments"][number]
            shown = {key: segment[key] for key in ("text", "fixes", "suggestions")}
            return {"segment": number, **shown, "gujlish": opened["gujlish_tokens"][number]}

        self.assertEqual(answer["lines"], [line(0), line(1)])
        self.assertEqual(answer["lines"][1]["gujlish"], ["ha", "sures", "katha"])
        for key in ("rev", "english_stale", "captions_stale", "summary_stale"):
            self.assertEqual(answer[key], opened[key], key)
        self.assertTrue(answer["english_stale"])
        refused = {**FIX_TALK, "segment": 2, "start": 0, "end": 1}  # "વાત" is not there
        answer = self.changes(refused)
        self.assertEqual(answer["results"], [{"ok": False, "error": CHANGED}])
        self.assertEqual(answer["lines"], [line(2)])


if __name__ == "__main__":
    unittest.main()
