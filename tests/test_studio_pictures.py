"""The studio's picture making: which Gemini model each picture uses, and the log kept of it. No network or Pillow."""

import argparse
import base64
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_tool_pictures", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)

CHEAP, FLASH, PRO = "gemini-nano-banana-2.1", "gemini-3.1-flash-image", "gemini-3-pro-image"


def listing(*names, method="generateContent"):
    return {"models": [{"name": f"models/{name}", "supportedGenerationMethods": [method]} for name in names]}


class Cut:
    """Stands in for the cut-out picture: only its save is used."""

    def save(self, path):
        Path(path).write_bytes(b"png")


class TestImageModels(unittest.TestCase):
    def models(self, *names, env=None, **kwargs):
        with (
            mock.patch.object(studio, "_gemini", return_value=listing(*names, **kwargs)),
            mock.patch.dict(studio.os.environ, env or {}),
        ):
            if not env:
                studio.os.environ.pop("STUDIO_IMAGE_MODEL", None)
            return studio.image_models("key")

    def test_the_cheap_model_is_the_default_even_when_pro_is_listed(self):
        self.assertEqual(self.models(PRO, FLASH, "gemini-2.5-flash-image", CHEAP), {"cheap": CHEAP, "pro": PRO})

    def test_the_next_cheap_model_takes_over_when_one_is_retired(self):
        self.assertEqual(self.models(PRO, FLASH)["cheap"], FLASH)

    def test_with_no_cheap_model_it_stops_rather_than_use_pro(self):
        with self.assertRaisesRegex(studio.StudioError, "STUDIO_IMAGE_MODEL"):
            self.models(PRO)

    def test_a_model_that_cannot_make_pictures_this_way_is_not_used(self):
        with self.assertRaises(studio.StudioError):
            self.models(CHEAP, method="predict")

    def test_a_key_without_pro_still_works(self):
        self.assertEqual(self.models(CHEAP), {"cheap": CHEAP, "pro": None})

    def test_the_environment_can_choose_the_everyday_model(self):
        self.assertEqual(self.models(PRO, env={"STUDIO_IMAGE_MODEL": "my-model"}), {"cheap": "my-model", "pro": PRO})

    def test_the_environment_cannot_make_pro_the_everyday_model(self):
        for name in (PRO, "gemini-4-pro-image-preview"):
            with self.assertRaisesRegex(studio.StudioError, "Pro"):
                self.models(CHEAP, PRO, env={"STUDIO_IMAGE_MODEL": name})

    def test_a_cheaper_model_is_taken_before_a_dearer_one(self):
        self.assertEqual(self.models(PRO, FLASH, "gemini-2.5-flash-image")["cheap"], "gemini-2.5-flash-image")


class TestGeminiReplies(unittest.TestCase):
    """What a reply means: a picture, no picture (which may move to Pro), or a failure (which never does)."""

    def ask(self, reply):
        opened = mock.Mock(side_effect=reply) if isinstance(reply, Exception) else mock.MagicMock()
        if not isinstance(reply, Exception):
            opened.return_value.__enter__.return_value.read.return_value = reply
        with mock.patch("urllib.request.urlopen", opened):
            return studio.generate_picture("a ripe golden mango", "paper", "key", CHEAP)

    def test_the_picture_in_a_reply(self):
        data = base64.b64encode(b"picture").decode()
        reply = {"candidates": [{"content": {"parts": [{"text": "here"}, {"inlineData": {"data": data}}]}}]}
        self.assertEqual(self.ask(json.dumps(reply).encode()), b"picture")

    def test_a_reply_with_no_picture_says_so(self):
        for reply in (
            {"candidates": [{"finishReason": "IMAGE_OTHER"}]},
            {"candidates": [{"content": None, "finishReason": "IMAGE_OTHER"}]},
            {"candidates": [{"content": {"parts": [{"text": "no"}]}, "finishReason": "IMAGE_OTHER"}]},
            {"promptFeedback": {"blockReason": "IMAGE_OTHER"}},
        ):
            with self.assertRaisesRegex(studio.NoPicture, "IMAGE_OTHER"):
                self.ask(json.dumps(reply).encode())

    def test_every_failure_is_a_studio_error_and_never_no_picture(self):
        for failure in (
            urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO(b"quota")),
            urllib.error.HTTPError("u", 503, "Unavailable", {}, io.BytesIO(b"overloaded")),
            urllib.error.URLError("no network"),
            TimeoutError("timed out"),
            ConnectionResetError("dropped"),
            b"not json",
        ):
            with self.assertRaises(studio.StudioError) as caught:
                self.ask(failure)
            self.assertNotIsInstance(caught.exception, studio.NoPicture, failure)


class TestPictureSpecs(unittest.TestCase):
    def test_a_picture_may_be_marked_complex_with_a_reason(self):
        names, errors = studio._check_pictures(
            {
                "mango": "a ripe golden mango with one leaf",
                "shawl": {"description": "a fine Kashmiri shawl, folded", "complex": "the woven border must be exact"},
            }
        )
        self.assertEqual((names, errors), ({"mango", "shawl"}, []))

    def test_complex_needs_a_reason_and_nothing_else_is_accepted(self):
        for value in (
            {"description": "a fine shawl, folded", "complex": True},
            {"description": "a fine shawl, folded", "complex": ""},
            {"description": "a fine shawl, folded", "model": PRO},
            {"description": "a fine shawl, folded", "complex": "the border must be exact", "model": PRO},
            {"complex": "the border must be exact"},
        ):
            names, errors = studio._check_pictures({"shawl": value})
            self.assertEqual(names, set(), value)
            self.assertTrue(errors, value)

    def test_a_reason_that_is_too_long_is_told_the_limit(self):
        value = {"description": "a fine shawl, folded", "complex": "x" * (studio.COMPLEX_REASON[1] + 1)}
        self.assertIn(str(studio.COMPLEX_REASON[1]), studio._check_pictures({"shawl": value})[1][0])

    def test_a_complex_picture_still_may_not_show_people(self):
        self.assertTrue(
            studio._check_pictures({"court": {"description": "King Akbar on a throne", "complex": "x y z"}})[1]
        )

    def test_the_channel_s_own_speakers_count_as_people(self):
        with tempfile.TemporaryDirectory() as temp:
            speakers = Path(temp) / "speakers.txt"
            speakers.write_text("# who speaks\nPujya Dev Swami\n")
            with mock.patch.object(studio, "SPEAKERS_FILE", speakers):
                errors = studio._check_pictures({"seat": "an empty seat where Dev sat, with a garland"})[1]
            self.assertTrue([e for e in errors if "would show a person (dev)" in e], errors)
            with mock.patch.object(studio, "SPEAKERS_FILE", Path(temp) / "none.txt"):
                self.assertEqual(studio._check_pictures({"seat": "an empty seat where Dev sat, with a garland"})[1], [])

    def test_the_storyboard_check_says_which_pictures_cost_more(self):
        board = {
            "style": "paper",
            "pictures": {"shawl": {"description": "a fine Kashmiri shawl, folded", "complex": "the woven border"}},
            "scenes": [{"type": "hook", "from": 0, "to": 4, "headline": "One?", "art": ["shawl"]}],
            "post": {"youtube_title": "T", "youtube_description": "D", "instagram_caption": "C"},
        }
        with mock.patch.object(studio, "icon_names", return_value=None):
            errors, warnings = studio.check_storyboard(board, {"format": "short", "duration": 4, "has_video": False})
        self.assertEqual(errors, [])
        self.assertTrue(any("shawl" in w and "Pro" in w for w in warnings), warnings)


class TestMakingPictures(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.asked = []  # (description, model) for every picture asked of Gemini
        self.empty = set()  # models that return no picture
        self.error = None  # what every request fails with
        self.error_on = None  # only for this description
        self.boards = {}
        self.printed = []

    def board(self, number, pictures, style="paper"):
        target = self.folder / "clips" / f"{number:02d}-clip"
        target.mkdir(parents=True, exist_ok=True)
        board = {"style": style, "pictures": pictures, "scenes": []}
        (target / "captions.json").write_text("[]")
        (target / "storyboard.json").write_text(json.dumps(board))
        self.boards[number] = (target, {}, board, [])

    def make(self, *numbers, models=None, **flags):
        def generate(description, style, key, model, shape=None):
            self.asked.append((description, model))
            if self.error and self.error_on in (None, description):
                raise self.error
            if model in self.empty:
                raise studio.NoPicture("Gemini returned no image (IMAGE_OTHER).")
            return b"raw"

        args = argparse.Namespace(talk="talk", numbers=list(numbers), redo=None, pro=None, why=None)
        for key, value in flags.items():
            setattr(args, key, value)
        with (
            mock.patch.object(studio, "talk_folder", return_value=self.folder),
            mock.patch.object(studio, "load_board", side_effect=lambda _folder, number: self.boards[number]),
            mock.patch.object(studio, "gemini_key", return_value="key"),
            mock.patch.object(studio, "image_models", return_value=models or {"cheap": CHEAP, "pro": PRO}),
            mock.patch.object(studio, "generate_picture", side_effect=generate),
            mock.patch.object(studio, "key_out", return_value=Cut()),
            mock.patch.object(studio, "picture_sheet"),
            mock.patch("builtins.print", side_effect=lambda *words, **_: self.printed.append(" ".join(words))),
        ):
            studio.cmd_pictures(args)

    def log(self):
        path = self.folder / "pictures-log.md"
        return [line for line in path.read_text().splitlines() if line.startswith("- ")] if path.exists() else []

    def note(self, name, style="paper"):
        return json.loads((self.folder / "pictures" / style / f"{name}.json").read_text())

    def models_used(self):
        return [model for _, model in self.asked]

    def test_every_picture_starts_on_the_cheap_model_and_is_logged(self):
        self.board(1, {"mango": "a ripe golden mango", "watch": "a silver pocket watch"})
        self.make(1)
        self.assertEqual(self.models_used(), [CHEAP, CHEAP])
        self.assertEqual(self.note("mango")["model"], CHEAP)
        self.assertEqual(len(self.log()), 2)
        self.assertRegex(self.log()[0], rf"^- \d{{4}}-\d\d-\d\d · clip 1 · paper · mango · new · {CHEAP}$")

    def test_a_finished_picture_is_not_made_again(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.make(1)
        self.assertEqual(len(self.asked), 1)

    def test_a_reworded_picture_is_made_again_on_the_cheap_model(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.board(1, {"mango": "a ripe golden Alphonso mango, whole"})
        self.make(1)
        self.assertEqual(self.models_used(), [CHEAP, CHEAP])
        self.assertIn("· redo ·", self.log()[1])

    def test_a_complex_picture_uses_pro_and_says_why(self):
        self.board(1, {"shawl": {"description": "a fine Kashmiri shawl", "complex": "the woven border must be exact"}})
        self.make(1)
        self.assertEqual(self.asked, [("a fine Kashmiri shawl", PRO)])
        self.assertIn("the woven border must be exact", self.log()[0])

    def test_redo_stays_on_the_cheap_model(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.make(1, redo=["mango"], why="it looked like a pear")
        self.assertEqual(self.models_used(), [CHEAP, CHEAP])
        self.assertTrue(self.log()[1].endswith(f"· redo · {CHEAP} · it looked like a pear"), self.log()[1])

    def test_redo_of_a_complex_picture_uses_pro_again(self):
        self.board(1, {"shawl": {"description": "a fine Kashmiri shawl", "complex": "the woven border"}})
        self.make(1)
        self.make(1, redo=["shawl"], why="the border smeared")
        self.assertEqual(self.models_used(), [PRO, PRO])
        self.assertIn("the woven border; the border smeared", self.log()[1])

    def test_the_reason_is_kept_when_a_reworded_picture_is_made_again(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.board(1, {"mango": "a ripe golden Alphonso mango, whole"})
        self.make(1, why="it looked like a pear")
        self.assertIn("it looked like a pear", self.log()[1])

    def test_pro_is_refused_until_the_cheap_model_has_tried(self):
        self.board(1, {"mango": "a ripe golden mango"})
        with self.assertRaisesRegex(studio.StudioError, "mango"):
            self.make(1, pro=["mango"], why="it looked like a pear")
        self.assertEqual(self.asked, [])

    def test_pro_is_refused_when_the_note_shows_no_cheap_try(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        path = self.folder / "pictures" / "paper" / "mango.json"
        for change in ({"cheap_tries": 0}, {}):
            note = {k: v for k, v in self.note("mango").items() if k != "cheap_tries"}
            path.write_text(json.dumps({**note, **change}))
            with self.assertRaisesRegex(studio.StudioError, "mango"):
                self.make(1, pro=["mango"], why="it looked like a pear")
        self.assertEqual(self.models_used(), [CHEAP])

    def test_pro_is_refused_for_words_the_cheap_model_has_not_tried(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.board(1, {"mango": "a ripe golden Alphonso mango, whole"})
        with self.assertRaisesRegex(studio.StudioError, "this description"):
            self.make(1, pro=["mango"], why="it looked like a pear")
        self.make(1)
        self.assertEqual(self.note("mango")["cheap_tries"], 1)
        self.make(1, pro=["mango"], why="it still looks like a pear")
        self.assertEqual(self.models_used(), [CHEAP, CHEAP, PRO])

    def test_pro_needs_the_reason_the_cheap_one_failed(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        with self.assertRaisesRegex(studio.StudioError, "--why"):
            self.make(1, pro=["mango"])
        self.assertEqual(self.models_used(), [CHEAP])

    def test_pro_on_a_complex_picture_points_to_redo(self):
        self.board(1, {"shawl": {"description": "a fine Kashmiri shawl", "complex": "the woven border"}})
        self.make(1)
        with self.assertRaisesRegex(studio.StudioError, "--redo"):
            self.make(1, pro=["shawl"], why="the border smeared")
        self.assertEqual(self.models_used(), [PRO])

    def test_pro_steps_in_after_the_cheap_model_got_it_wrong(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.make(1, pro=["mango"], why="it looked like a pear")
        self.assertEqual(self.models_used(), [CHEAP, PRO])
        self.assertEqual(self.note("mango")["model"], PRO)
        self.assertTrue(self.log()[1].endswith(f"· redo · {PRO} · it looked like a pear"), self.log()[1])

    def test_a_stopped_pro_run_never_pays_for_the_same_picture_twice(self):
        self.board(1, {"mango": "a ripe golden mango", "watch": "a silver pocket watch"})
        self.make(1)
        self.error, self.error_on = studio.StudioError("Gemini said 429: quota"), "a silver pocket watch"
        for _again in range(2):
            with self.assertRaisesRegex(studio.StudioError, "429"):
                self.make(1, pro=["mango", "watch"], why="wrong")
        self.assertEqual(self.asked.count(("a ripe golden mango", PRO)), 1)
        self.error = None
        self.make(1, pro=["mango", "watch"], why="wrong")
        self.assertEqual(self.asked.count(("a ripe golden mango", PRO)), 1)
        self.make(1, pro=["mango"], redo=["mango"], why="wrong again")
        self.assertEqual(self.asked.count(("a ripe golden mango", PRO)), 2)

    def test_a_stopped_run_says_what_it_made_and_with_which_model(self):
        self.board(1, {"mango": "a ripe golden mango", "watch": "a silver pocket watch"})
        self.empty = {CHEAP}
        self.error, self.error_on = studio.StudioError("Gemini said 429: quota"), "a silver pocket watch"
        with self.assertRaisesRegex(studio.StudioError, "429"):
            self.make(1)
        self.assertIn(f"Made 1 with {PRO}: mango", self.printed)
        self.assertTrue(any("mango" in line and PRO in line and "IMAGE_OTHER" in line for line in self.printed))

    def test_marking_a_picture_complex_later_makes_it_once_with_pro(self):
        self.board(1, {"shawl": "a fine Kashmiri shawl"})
        self.make(1)
        self.board(1, {"shawl": {"description": "a fine Kashmiri shawl", "complex": "the woven border"}})
        self.make(1)
        self.make(1)
        self.assertEqual(self.models_used(), [CHEAP, PRO])

    def test_a_picture_the_cheap_model_cannot_make_goes_to_pro(self):
        self.board(1, {"mango": "a ripe golden mango", "watch": "a silver pocket watch"})
        self.empty = {CHEAP}
        self.make(1)
        self.assertEqual(self.models_used(), [CHEAP, CHEAP, PRO, CHEAP, CHEAP, PRO])
        self.assertIn("IMAGE_OTHER", self.log()[0])
        self.assertIn(PRO, self.log()[0])
        self.assertEqual((self.note("mango")["model"], self.note("mango")["cheap_tries"]), (PRO, 1))

    def test_a_cheap_model_that_is_down_does_not_send_a_whole_run_to_pro(self):
        self.board(1, {name: f"a fine old {name}" for name in ("mango", "watch", "shawl", "crown")})
        self.empty = {CHEAP}
        with self.assertRaisesRegex(studio.StudioError, "may be down"):
            self.make(1)
        self.assertEqual(self.models_used().count(PRO), studio.PRO_FALLBACKS)

    def test_the_cheap_model_gets_a_second_try(self):
        self.board(1, {"mango": "a ripe golden mango"})
        replies = [studio.NoPicture("Gemini returned no image (IMAGE_OTHER)."), b"raw"]
        with mock.patch.object(studio, "generate_picture", side_effect=replies) as generate:
            models = {"cheap": CHEAP, "pro": PRO}
            made = studio.make_picture({"description": "a mango"}, "paper", "key", models, pro=False, fallbacks=2)
        self.assertEqual(made, (b"raw", CHEAP, ""))
        self.assertEqual(generate.call_count, 2)

    def test_with_no_pro_model_an_empty_reply_is_the_error(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.empty = {CHEAP}
        with self.assertRaises(studio.NoPicture):
            self.make(1, models={"cheap": CHEAP, "pro": None})
        self.assertEqual(self.models_used(), [CHEAP, CHEAP])

    def test_redo_may_end_in_pro_when_the_cheap_model_returns_nothing(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.make(1)
        self.empty = {CHEAP}
        self.make(1, redo=["mango"], why="it looked like a pear")
        self.assertEqual(self.models_used(), [CHEAP, CHEAP, CHEAP, PRO])
        self.assertIn("IMAGE_OTHER", self.log()[1])
        self.assertIn("it looked like a pear", self.log()[1])

    def test_a_network_or_quota_error_never_moves_a_picture_to_pro(self):
        self.board(1, {"mango": "a ripe golden mango"})
        self.error = studio.StudioError("Gemini said 429: quota")
        with self.assertRaisesRegex(studio.StudioError, "429"):
            self.make(1)
        self.assertEqual(self.models_used(), [CHEAP])
        self.assertEqual(self.log(), [])

    def test_a_picture_two_clips_share_is_made_once(self):
        self.board(1, {"shawl": "a fine Kashmiri shawl"})
        self.board(2, {"shawl": "a fine Kashmiri shawl"})
        self.make(1, 2)
        self.make(1, 2, redo=["shawl"])
        self.assertEqual(len(self.asked), 2)

    def test_a_shared_picture_marked_complex_in_one_clip_is_made_once_with_its_reason(self):
        self.board(1, {"shawl": "a fine Kashmiri shawl"})
        self.board(2, {"shawl": {"description": "a fine Kashmiri shawl", "complex": "the woven border"}})
        self.make(1, 2)
        self.make(1, 2)
        self.assertEqual(self.models_used(), [PRO])
        self.assertIn("the woven border", self.log()[0])

    def test_one_name_described_two_ways_is_refused_before_paying(self):
        self.board(1, {"shawl": "a fine Kashmiri shawl"})
        self.board(2, {"shawl": "an old cotton shawl"})
        for numbers in ((1, 2), (1,), (2,)):
            with self.assertRaisesRegex(studio.StudioError, r"shawl \(paper, clips 01, 02\)"):
                self.make(*numbers)
        self.assertEqual(self.asked, [])
        self.board(2, {"shawl": "an old cotton shawl"}, style="pixel")  # another look keeps its own pictures
        self.make(1, 2)
        self.assertEqual(len(self.asked), 2)

    def test_another_clip_that_is_not_ready_does_not_stop_this_one(self):
        self.board(1, {"mango": "a ripe golden mango"})
        for number, text in ((2, "{"), (3, "[]"), (4, '{"style": "paper", "pictures": ["mango"]}')):
            other = self.folder / "clips" / f"{number:02d}-clip"
            other.mkdir()
            (other / "storyboard.json").write_text(text)
        self.make(1)
        self.assertEqual(self.models_used(), [CHEAP])

    def test_a_name_no_storyboard_has_is_refused(self):
        self.board(1, {"mango": "a ripe golden mango"})
        for flags in ({"redo": ["mangoe"]}, {"pro": ["mangoe"], "why": "wrong"}):
            with self.assertRaisesRegex(studio.StudioError, "mangoe"):
                self.make(1, **flags)
        self.assertEqual(self.asked, [])

    def test_complex_with_no_pro_model_stops_before_making_anything(self):
        shawl = {"description": "a fine Kashmiri shawl", "complex": "the woven border"}
        self.board(1, {"mango": "a ripe golden mango", "shawl": shawl})
        with self.assertRaisesRegex(studio.StudioError, "shawl"):
            self.make(1, models={"cheap": CHEAP, "pro": None})
        self.assertEqual(self.asked, [])

    def test_a_note_is_never_left_half_written(self):
        path = self.folder / "note.json"
        studio.write_json(path, {"a": 1})
        with mock.patch.object(studio.Path, "write_bytes", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                studio.write_json(path, {"a": 2})
        self.assertEqual(json.loads(path.read_text()), {"a": 1})


if __name__ == "__main__":
    unittest.main()
