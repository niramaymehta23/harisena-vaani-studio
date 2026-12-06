"""Every Gemini call says what it was for: the stage, and for a talk's stages the run and recording it belongs to."""

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transcriber.files.storage as storage
from tests.test_enrich import FakeLLM
from transcriber.costs import ledger
from transcriber.english import enrich
from transcriber.english.llm import Completion
from transcriber.speech import gujlish
from web.search import gemini

TAGS = {"run": "talk/flex/20251205-120000-000001", "recording": "Talk one.mp3"}


class TaggedLLM(FakeLLM):
    """Notes the cost tags it carries at each call."""

    def __init__(self, model=None):
        super().__init__()
        self.seen, self.soon = [], []

    def describe(self):
        return "fake"

    def complete(self, system, user, **options):
        self.seen.append(getattr(self, "cost", None))
        self.soon.append(getattr(ledger._local, "soon", False))  # whether its record is written on another thread
        return super().complete(system, user, **options)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        run = self.data / "transcripts" / TAGS["run"]
        run.mkdir(parents=True)
        self.transcript = run / "talk.flex.json"
        self.transcript.write_text(json.dumps({"source": "Talk one.mp3", "segments": []}), encoding="utf-8")
        for name, value in (("DATA", self.data), ("TRANSCRIPTS", self.data / "transcripts")):
            patcher = patch.object(storage, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.stages = []  # (stage function, the LLM's tags when it was called)

    def stage(self, name, returns):
        def run(transcript, llm, **options):
            self.stages.append((name, dict(llm.cost) if getattr(llm, "cost", None) else None))
            return {key: self.data / key for key in returns}

        return patch.object(enrich, f"run_{name}", run)


class TestTalkStages(Base):
    def test_each_stage_is_tagged_with_its_run(self):
        args = argparse.Namespace(
            llm_model=None, summary_model=None, tone="spoken", glossary=None, style_note="", label=None,
            channel=None, no_captions=False, limit=None, audio=None,
        )  # fmt: skip
        with (
            patch("transcriber.english.publish_common.DATA", self.data),
            patch.object(enrich, "GeminiLLM", TaggedLLM),
            patch.object(enrich, "caption_audio", return_value=None),
            self.stage("translation", ["translation_txt", "translation_srt", "bilingual", "translation_json"]),
            self.stage("captions", ["captions_json"]),
            self.stage("summary", ["summary_md", "summary_json"]),
            self.stage("youtube", ["youtube_md", "youtube_json"]),
        ):
            enrich.run_stages(self.transcript, args, translate=True, summarize=True)
        self.assertEqual(
            self.stages,
            [(name, {**TAGS, "stage": name}) for name in ("translation", "captions", "summary", "youtube")],
        )

    def test_the_captions_and_youtube_commands(self):
        with (
            patch("transcriber.english.publish_common.DATA", self.data),
            patch.object(enrich, "GeminiLLM", TaggedLLM),
            patch.object(enrich, "caption_audio", return_value=None),
            self.stage("captions", ["captions_json"]),
            self.stage("youtube", ["youtube_md", "youtube_json"]),
            patch("builtins.print"),
        ):
            for main in (enrich.captions_main, enrich.youtube_main):
                with patch.object(sys, "argv", ["command", str(self.transcript)]):
                    main()
            with patch.object(sys, "argv", ["command", str(self.transcript), "--plain"]):
                enrich.captions_main()  # no Gemini, so nothing to tag
        self.assertEqual(
            self.stages,
            [
                ("captions", {**TAGS, "stage": "captions"}),
                ("youtube", {**TAGS, "stage": "youtube"}),
                ("captions", None),
            ],
        )

    def test_gujlish_with_gemini(self):
        llm = TaggedLLM()
        seen = []
        with (
            patch.object(gujlish, "choose_engine", lambda name: gujlish.GeminiEngine(llm)),
            patch.object(gujlish, "xlit_installed", return_value=False),
            patch.object(
                gujlish, "run_gujlish", lambda path, t, progress: seen.append(getattr(t.engine.llm, "cost", None)) or {}
            ),
            patch.object(sys, "argv", ["gujlish", str(self.transcript), "--engine", "gemini"]),
            patch("builtins.print"),
        ):
            gujlish.main()
        self.assertEqual(seen, [{**TAGS, "stage": "gujlish"}])


class TestSearch(Base):
    def setUp(self):
        super().setUp()
        self.costs = self.data / "usage" / "costs"

        def urlopen(request, timeout):
            count = len(json.loads(request.data)["requests"])
            body = json.dumps({"embeddings": [{"values": [3.0, 4.0]} for _ in range(count)]}).encode()
            response = unittest.mock.MagicMock()
            response.__enter__.return_value.read.return_value = body
            return response

        patcher = patch("urllib.request.urlopen", urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(ledger.settle)

    def records(self):
        ledger.settle()  # a query's record is written on another thread
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(self.costs.rglob("*.json"))]

    def test_embedding_the_index_and_a_query(self):
        embedder = gemini.Embedder(api_key="test-key")
        embedder.documents(["ભક્તિ", "seva"])
        embedder.query("value of a soul")
        records = self.records()
        self.assertEqual(sorted(record["stage"] for record in records), ["search-index", "search-query"])
        for record in records:
            self.assertEqual(
                (record["service"], record["model"], record["estimated"]), ("gemini", "gemini-embedding-2", True)
            )

    def test_an_answer(self):
        made = []

        def make(name):
            made.append(TaggedLLM())
            made[-1].reply = lambda *_: Completion(json.dumps({"answer": "Yes [1].", "sources": [1]}))
            return made[-1]

        gemini.answer("Who?", [{"n": 1, "name": "Talk", "en": "text"}], make_llm=make)
        self.assertEqual(made[0].seen, [{"stage": "search-answer"}])
        self.assertEqual(made[0].soon, [True])  # someone is waiting: the record doesn't hold the answer up


if __name__ == "__main__":
    unittest.main()
