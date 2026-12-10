"""Word times made in the GPU job, so playing a word never waits for the timing model: the job times the words once the
transcript is saved and never fails over it, and a line fixed since keeps the times of its other words."""

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from scripts import run_job
from tests.test_parallel_talks import ParallelBase, until, write_transcript
from tests.test_web_changes import FIX_ONE, LocalTalk
from transcriber.files.storage import stage_paths
from transcriber.files.textutil import write_json
from transcriber.speech import align, cli
from transcriber.speech.audio_stream import AudioChunk
from web.cloudjobs import events_file

LINE = "આજે વાત"


class FakeAligner:
    """Each word lasts as many tenths of a second as the sound has samples per word: enough to tell what it was given."""

    made: list = []
    name = align.Aligner.name

    def __init__(self, device="cpu"):
        self.made.append(device)

    def align(self, samples, start, end, text):
        words = text.split()
        return [{"start": start + n, "end": start + n + len(samples) / 10} for n in range(len(words))]


class TestTimingInTheJob(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "talk.wav"
        self.source.write_bytes(b"RIFF")
        FakeAligner.made = []

    def transcribe(self, *flags, aligner=FakeAligner) -> dict:
        """Run the command on two spoken chunks with a silent one between them; its transcript and its events."""
        chunks = [
            AudioChunk(0.0, 2.0, np.zeros(3, dtype=np.float32), True, 0.0, None),
            AudioChunk(2.0, 4.0, np.zeros(0, dtype=np.float32), False, 0.0, None),
            AudioChunk(4.0, 8.0, np.zeros(5, dtype=np.float32), True, 0.0, None),
        ]

        class Backend:
            def transcribe(self, samples, start, end, mode):
                return {"start": start, "end": end, "text": LINE}

        args = cli.build_parser().parse_args(
            [str(self.source), "flex", "--output-dir", str(self.root / "run"), "--detector", "energy", *flags]
        )
        self.assertIsInstance(args, argparse.Namespace)
        events = []
        with (
            patch.object(cli, "audio_chunks", return_value=iter(chunks)),
            patch.object(cli, "load_backend", return_value=Backend()),
            patch.object(cli, "choose_device", return_value="cuda"),
            patch.object(cli, "check_segment", return_value=[]),
            patch.object(cli, "require_ffmpeg"),
            patch("transcriber.speech.align.Aligner", aligner),
            patch("transcriber.speech.align.read_audio", side_effect=AssertionError("the sound was read again")),
            patch("builtins.print"),
        ):
            _, path, _ = cli.run(args, progress=events.append)
        return {"json": path, "events": events}

    def test_the_words_are_timed_from_the_sound_already_decoded(self):
        path = self.transcribe("--word-times")["json"]
        segments = json.loads(path.read_text(encoding="utf-8"))["segments"]
        times = align.load_word_times(path, segments)
        self.assertEqual(times[0], [{"start": 0.0, "end": 0.3}, {"start": 1.0, "end": 1.3}])
        self.assertIsNone(times[1])
        self.assertEqual(times[2], [{"start": 4.0, "end": 4.5}, {"start": 5.0, "end": 5.5}])
        self.assertEqual(FakeAligner.made, ["cuda"])

    def test_without_the_flag_nothing_is_timed(self):
        path = self.transcribe()["json"]
        self.assertFalse(stage_paths(path)["words_json"].exists())
        self.assertEqual(FakeAligner.made, [])

    def test_a_timing_that_fails_leaves_a_finished_transcript(self):
        def broken(device):
            raise RuntimeError("no memory left on the GPU")

        done = self.transcribe("--word-times", aligner=broken)
        self.assertTrue(done["json"].exists())
        self.assertEqual(done["events"][-1]["stage"], "complete")

    def test_the_job_accepts_the_flag(self):
        progress = self.root / "run" / ".job-transcribe.json"
        command = ["python", str(run_job.TRANSCRIBE), "/data/recordings/talk.wav", "flex", "--output-dir",
                   str(progress.parent), "--word-times", "--progress-json"]  # fmt: skip
        self.assertIn("--word-times", run_job.checked(command, progress))


class TestAskingForTimes(ParallelBase):
    def test_the_site_asks_its_gpu_job_for_word_times(self):
        client = self.app().test_client()
        self.assertEqual(self.add(client)[0].status_code, 202)
        self.assertTrue(until(lambda: self.gpu.started))
        self.assertIn("--word-times", json.loads(self.gpu.started[0]["env"]["VAANI_JOB_COMMAND"]))

    def timing(self, client) -> str:
        """Add a talk, up to where its GPU job has saved the transcript and times the words; its id."""
        (answer,) = self.add(client)
        self.assertTrue(until(lambda: self.gpu.started))
        job = self.gpu.started[0]
        write_transcript(job["run_dir"])
        self.saved(job)
        talk = client.application.extensions["asr_jobs"][answer.json["id"]]
        self.assertTrue(until(lambda: talk.get("txt")))
        self.assertNotEqual(talk["status"], "complete")
        return answer.json["id"]

    def saved(self, job, **ended):
        """The progress file of a job that has saved its transcript."""
        stem = next(job["run_dir"].glob("*.flex.json")).with_suffix("")
        event = {"stage": "complete", "txt": f"{stem}.txt", "json": f"{stem}.json"}
        state = {"count": 1, "events": [event], "logs": [], "done": False, "execution": job["name"].rsplit("/", 1)[-1]}
        write_json(events_file(job["run_dir"], "transcribe"), {**state, **ended})

    def test_a_job_killed_while_it_times_the_words_has_transcribed_the_talk(self):
        client = self.app().test_client()
        self.timing(client)
        self.saved(self.gpu.started[0], done=True, code=-9)
        self.gpu.running.clear()
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))

    def test_so_has_one_you_pause_then(self):
        client = self.app().test_client()
        talk = self.timing(client)
        self.assertEqual(client.post(f"/api/jobs/{talk}/pause").status_code, 200)
        self.assertTrue(until(lambda: self.statuses(client) == ["complete"]))
        self.assertTrue(until(lambda: client.get(f"/api/jobs/{talk}").json["gujlish"]["status"] == "complete"))
        self.assertNotIn("paused", self.meta(self.gpu.started[0]["run_dir"]))
        self.assertEqual(client.post(f"/api/jobs/{talk}/resume").status_code, 409)  # and is not paid for again
        self.assertEqual(len(self.gpu.started), 1)


class TestPlayingAFixedLine(LocalTalk):
    """The talk's third line, "આજે વાત" (6 to 9 s), with its words timed before any fix."""

    def setUp(self):
        super().setUp()
        recording = self.root / "recordings" / "talk.wav"
        recording.parent.mkdir(exist_ok=True)
        recording.write_bytes(b"RIFF")
        self.app.extensions["asr_jobs"][self.job_id]["source"] = str(recording)
        times = [{"start": 6.5, "end": 7.0}, {"start": 7.5, "end": 8.5}]
        self.words = stage_paths(self.run_dir / "talk.flex.json")["words_json"]
        saved = {"version": align.VERSION, "segments": [{"key": [6.0, 9.0, LINE], "words": times}]}
        self.words.write_text(json.dumps(saved), encoding="utf-8")

    def play(self, start, end):
        with (
            patch("transcriber.speech.align.Aligner", side_effect=AssertionError("the model was loaded")),
            patch("web.listening.clip_audio", return_value=b"RIFF") as clip,
        ):
            address = f"/api/jobs/{self.job_id}/word-audio?segment=2&start={start}&end={end}"
            response = self.client.get(address)
        self.assertEqual((response.status_code, response.headers["X-Word-Timing"]), (200, "aligned"))
        return clip.call_args.args[1:]

    def test_a_fixed_word_plays_where_the_old_one_was(self):
        self.assertEqual(self.play(1, 2), (7.1, 8.9))
        before = self.words.read_text(encoding="utf-8")
        self.assertEqual(self.changes({**FIX_ONE, "correct": "સરસ કથા"}).status_code, 200)
        self.assertEqual(self.play(0, 1), (6.1, 7.4))  # its neighbour keeps its time
        self.assertEqual(self.play(1, 3), (7.1, 8.9))  # two words in the place of one
        self.assertEqual(self.words.read_text(encoding="utf-8"), before)  # captions still time the new words afresh

    def test_a_line_that_could_not_be_timed_is_not_tried_again(self):
        saved = {"version": align.VERSION, "segments": [{"key": [6.0, 9.0, LINE], "words": None}]}
        self.words.write_text(json.dumps(saved), encoding="utf-8")
        for more in ("", "&ahead=1"):
            self.assertEqual(self.ask(0, 1, more), (200, "estimated"))

    def test_the_model_is_only_loaded_for_a_word_you_play(self):
        """An older talk has no times, and the page asks for the sound of every word you open the fixer on."""
        self.words.unlink()
        self.assertEqual(self.ask(0, 1, "&ahead=1"), (204, None))
        FakeAligner.made = []
        with patch("transcriber.speech.align.read_audio", return_value=np.zeros(4, dtype=np.float32)):
            self.assertEqual(self.ask(0, 1, aligner=FakeAligner), (200, "aligned"))
            self.assertEqual(self.ask(1, 2, "&ahead=1", aligner=FakeAligner), (200, "aligned"))  # there by now
        self.assertEqual(FakeAligner.made, ["cpu"])

    def ask(self, start, end, more="", aligner=None) -> tuple:
        aligner = aligner or Mock(side_effect=AssertionError("the model was loaded"))
        with (
            patch("transcriber.speech.align.Aligner", aligner),
            patch("web.listening.clip_audio", return_value=b"RIFF"),
        ):
            address = f"/api/jobs/{self.job_id}/word-audio?segment=2&start={start}&end={end}{more}"
            response = self.client.get(address)
        return response.status_code, response.headers.get("X-Word-Timing")

    def test_captions_time_a_fixed_line_again(self):
        self.assertEqual(self.changes(FIX_ONE).status_code, 200)
        segments = json.loads((self.run_dir / "talk.flex.json").read_text(encoding="utf-8"))["segments"]
        self.assertEqual(align.load_word_times(self.run_dir / "talk.flex.json", segments), [None, None, None])

    def test_words_put_between_others_get_the_time_between_them(self):
        times = [{"start": 1.0, "end": 2.0}, {"start": 4.0, "end": 5.0}]
        carried = align.carry_times("a b".split(), times, "a new b".split(), 0.0, 6.0)
        self.assertEqual(carried, [times[0], {"start": 2.0, "end": 4.0}, times[1]])
        self.assertEqual(align.carry_times("a b".split(), times, ["b"], 0.0, 6.0), [times[1]])


if __name__ == "__main__":
    unittest.main()
