"""The outbox: finished clips, their posts and the whole talk's SRT and YouTube text, ready to drag to the team."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_tool", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)

SUMMARY = """# The Necessity of Satsang

*A discourse.*

## YouTube title

Why We Need Satsang

Other options:

- Finding Freedom From Worry

## YouTube description

Discover why satsang steadies the mind.

00:00 We are all Arjunas

## YouTube tags

satsang, peace of mind

## Overview

Not for YouTube.
"""


class FullVideoYouTubeTests(unittest.TestCase):
    def test_keeps_only_the_youtube_sections(self):
        text = studio.full_video_youtube(SUMMARY, "Why We Need Satsang")
        self.assertTrue(text.startswith("# Why We Need Satsang: the full video\n"))
        for kept in ("## YouTube title", "Other options:", "00:00 We are all Arjunas", "satsang, peace of mind"):
            self.assertIn(kept, text)
        self.assertNotIn("Overview", text)
        self.assertNotIn("A discourse", text)

    def test_none_without_youtube_sections(self):
        self.assertIsNone(studio.full_video_youtube("# Talk\n\n## Overview\n\nText.\n", "Talk"))


class DeliverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        for name, value in (("TALKS", home / "talks"), ("OUTBOX", home / "outbox")):
            patch = mock.patch.object(studio, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.outbox = home / "outbox" / "Guest - 2019 Lecture (My Talk)"
        self.talk = home / "talks" / "My Talk"
        (self.talk / "source").mkdir(parents=True)
        (self.talk / "source" / "My Talk.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n")
        (self.talk / "source" / "My Talk.summary.md").write_text(SUMMARY)
        self.record = {
            "title": "My Talk",
            "srt": "source/My Talk.srt",
            "summary": "source/My Talk.summary.md",
            "link": "https://www.youtube.com/watch?v=a1B2c3D4e5F",
            "speaker": "Speaker One",
            "label": "Guest - 2019 Lecture",
        }
        (self.talk / "talk.json").write_text(json.dumps(self.record))
        self.clip(1, "First clip", rendered=True)
        self.clip(2, "Second clip", rendered=False)

    def clip(self, number, title, rendered):
        folder = self.talk / "clips" / f"{number:02d}-{title}"
        folder.mkdir(parents=True)
        if rendered:
            (folder / f"{title}.mp4").write_bytes(b"video")
            (folder / "post.md").write_text(f"# {title}\n")

    def deliver(self, *numbers):
        studio.cmd_deliver(SimpleNamespace(talk="My Talk", numbers=list(numbers)))

    def test_copies_finished_clips_with_their_post_and_the_talk_files(self):
        self.deliver()
        self.assertEqual(
            sorted(p.name for p in self.outbox.iterdir()),
            [
                "01 - First clip.mp4",
                "01 - First clip.post.md",
                "My Talk - full video YouTube.md",
                "My Talk.srt",
                "Original video.txt",
            ],
        )
        self.assertEqual(
            (self.outbox / "Original video.txt").read_text(),
            "Talk: My Talk\nSpeaker: Speaker One\nOriginal video: https://www.youtube.com/watch?v=a1B2c3D4e5F\n",
        )
        self.assertEqual((self.outbox / "01 - First clip.mp4").read_bytes(), b"video")
        self.assertIn("## YouTube description", (self.outbox / "My Talk - full video YouTube.md").read_text())
        self.assertTrue((self.talk / "clips" / "01-First clip" / "First clip.mp4").exists(), "copied, never moved")

    def test_a_hand_written_youtube_text_wins_over_the_summary(self):
        (self.talk / "source" / studio.HAND_WRITTEN_YOUTUBE).write_text("# Our own words\n")
        self.deliver()
        self.assertEqual((self.outbox / "My Talk - full video YouTube.md").read_text(), "# Our own words\n")

    def test_talk_files_go_only_once(self):
        self.deliver()
        for path in self.outbox.iterdir():
            path.unlink()  # the user hands them on and empties the folder
        self.clip(3, "Third clip", rendered=True)
        self.deliver(3)
        self.assertEqual(
            sorted(p.name for p in self.outbox.iterdir()), ["03 - Third clip.mp4", "03 - Third clip.post.md"]
        )

    def test_refuses_a_named_clip_that_is_not_finished(self):
        with self.assertRaises(studio.StudioError):
            self.deliver(2)
        self.assertFalse(self.outbox.exists())

    def test_refuses_a_talk_with_no_link_speaker_or_label(self):
        del self.record["link"]
        (self.talk / "talk.json").write_text(json.dumps(self.record))
        with self.assertRaises(studio.StudioError):
            self.deliver()

    def test_refuses_a_talk_with_nothing_finished(self):
        (self.talk / "clips" / "01-First clip" / "post.md").unlink()
        with self.assertRaises(studio.StudioError):
            self.deliver()


class AboutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.speakers = Path(temp.name) / "speakers.txt"
        patch = mock.patch.object(studio, "SPEAKERS_FILE", self.speakers)
        patch.start()
        self.addCleanup(patch.stop)

    def test_checks_link_and_speaker(self):
        self.speakers.write_text("# who speaks\nSpeaker One\nSpeaker Two\n")
        record = {}
        studio.set_about(record, "https://youtu.be/a1B2c3D4e5F", "Speaker Two", " Guest - Boston ")
        self.assertEqual((record["speaker"], record["label"]), ("Speaker Two", "Guest - Boston"))
        for link, speaker in (("https://example.com/watch?v=a1B2c3D4e5F", None), (None, "Speaker")):
            with self.assertRaises(studio.StudioError):
                studio.set_about({}, link, speaker, None)

    def test_any_speaker_will_do_without_a_list(self):
        record = {}
        studio.set_about(record, None, " Anyone ", None)
        self.assertEqual(record["speaker"], "Anyone")
        with self.assertRaises(studio.StudioError):
            studio.set_about({}, None, "  ", None)

    def test_outbox_name_falls_back_to_the_talk_folder(self):
        self.assertEqual(studio.outbox_name({"title": "T"}, Path("/talks/T")), "T")
        self.assertEqual(studio.outbox_name({"title": "T", "label": "Guest - Q&A"}, Path("/x")), "Guest - Q&A (T)")


if __name__ == "__main__":
    unittest.main()
