"""Generated backdrops for picture scenes: the storyboard check, the prompt, one picture per shape, and the props."""

import argparse
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_tool_backdrops", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)

COURT = "an empty Mughal palace courtyard with carved sandstone arches and a marble floor"
CLIP = {"duration": 10, "has_video": False, "format": "short", "joins": []}


def board(scene_extra=None, pictures=None, **scene):
    picture = {"type": "picture", "from": 0, "to": 10, "setting": "palace", "title": "One day at court"}
    return {
        "style": "engraving",
        "pictures": pictures if pictures is not None else {"court": COURT, "throne": "an ornate empty Mughal throne"},
        "scenes": [{**picture, "backdrop": "court", "hero": "throne", **(scene_extra or {}), **scene}],
        "post": {},
    }


class Saved:
    def save(self, path, **_):
        Path(path).write_bytes(b"image")


class TestTheCheck(unittest.TestCase):
    def errors(self, story):
        with mock.patch.object(studio, "icon_names", return_value=set()):
            return studio.check_storyboard(story, CLIP)[0]

    def warnings(self, story):
        with mock.patch.object(studio, "icon_names", return_value=set()):
            return studio.check_storyboard(story, CLIP)[1]

    def test_a_backdrop_names_one_of_the_storyboard_pictures(self):
        self.assertFalse([e for e in self.errors(board()) if "backdrop" in e])
        self.assertFalse([w for w in self.warnings(board()) if "isn't used" in w])

    def test_an_unknown_backdrop_is_refused(self):
        self.assertTrue([e for e in self.errors(board(backdrop="garden")) if "backdrop" in e])

    def test_a_picture_is_not_both_a_backdrop_and_a_sticker(self):
        self.assertTrue([e for e in self.errors(board(hero="court")) if "backdrop and as a sticker" in e])

    def test_a_backdrop_may_not_show_people(self):
        story = board(pictures={"court": COURT + " with a man at the gate", "throne": "an ornate empty throne"})
        self.assertTrue([e for e in self.errors(story) if "would show a person" in e])


class TestFilesAndPrompt(unittest.TestCase):
    def test_a_backdrop_is_kept_per_shape_and_a_sticker_once(self):
        self.assertEqual(
            sorted(studio.picture_files(board(), "short")),
            [("court.tall", "court", "tall"), ("throne", "throne", None)],
        )
        self.assertIn(("court.wide", "court", "wide"), studio.picture_files(board(), "long"))

    def test_the_backdrop_prompt_fills_the_frame_and_keeps_the_middle_calm(self):
        prompt = studio.picture_prompt(COURT, "engraving", "wide")
        self.assertIn("wide 16:9", prompt)
        self.assertIn("middle open and calm", prompt)
        self.assertNotIn("sticker", prompt)
        self.assertNotEqual(prompt, studio.picture_prompt(COURT, "engraving", "tall"))


class TestMakingBackdrops(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.asked = []
        self.boards = {}

    def clip(self, number, clip_format):
        target = self.folder / "clips" / f"{number:02d}-clip"
        target.mkdir(parents=True, exist_ok=True)
        (target / "captions.json").write_text("[]")
        self.boards[number] = (target, {"format": clip_format}, board(), [])
        return target

    def make(self, *numbers, redo=None):
        def generate(description, style, key, model, shape=None):
            self.asked.append((description, shape))
            return b"raw"

        args = argparse.Namespace(talk="talk", numbers=list(numbers), redo=redo, pro=None, why="too dark")
        with (
            mock.patch.object(studio, "talk_folder", return_value=self.folder),
            mock.patch.object(studio, "load_board", side_effect=lambda _folder, number: self.boards[number]),
            mock.patch.object(studio, "gemini_key", return_value="key"),
            mock.patch.object(studio, "image_models", return_value={"cheap": "cheap-model", "pro": None}),
            mock.patch.object(studio, "generate_picture", side_effect=generate),
            mock.patch.object(studio, "key_out", return_value=Saved()) as cut,
            mock.patch.object(studio, "fit_backdrop", return_value=Saved()) as fit,
            mock.patch.object(studio, "picture_sheet"),
            mock.patch("builtins.print"),
        ):
            studio.cmd_pictures(args)
        return cut, fit

    def test_a_short_and_a_long_clip_each_get_the_backdrop_at_their_shape_and_share_the_sticker(self):
        short, long = self.clip(1, "short"), self.clip(2, "long")
        cut, fit = self.make(1, 2)
        self.assertEqual(sorted(shape or "" for _d, shape in self.asked), ["", "tall", "wide"])
        self.assertEqual([call.args[1] for call in fit.call_args_list], [(1080, 1920), (1920, 1080)])
        self.assertEqual(cut.call_count, 2)  # the sticker is cut out for each clip, never the backdrop
        for target in (short, long):
            self.assertTrue((target / "public" / "pictures" / "court.jpg").exists())
            self.assertTrue((target / "public" / "pictures" / "throne.png").exists())
        log = (self.folder / "pictures-log.md").read_text()
        self.assertIn("court.tall · new", log)
        self.assertIn("court.wide · new", log)

    def test_a_made_backdrop_is_kept_and_redo_by_name_makes_it_again(self):
        self.clip(1, "short")
        self.make(1)
        self.make(1)
        self.assertEqual(len(self.asked), 2)
        self.make(1, redo=["court"])
        self.assertEqual(self.asked[-1], (COURT, "tall"))
        self.assertIn("court.tall · redo · cheap-model · too dark", (self.folder / "pictures-log.md").read_text())


class TestProps(unittest.TestCase):
    def test_props_need_the_backdrop_made(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            (target / "captions.json").write_text("[]")
            pictures = target / "public" / "pictures"
            pictures.mkdir(parents=True)
            (pictures / "throne.png").write_bytes(b"png")
            with (
                mock.patch.object(studio, "motion_files", return_value={}),
                mock.patch.object(studio, "shown_captions", return_value=[]),
            ):
                with self.assertRaisesRegex(studio.StudioError, "court"):
                    studio.write_props(target, target, CLIP, board())
                (pictures / "court.jpg").write_bytes(b"jpg")
                props = json.loads(studio.write_props(target, target, CLIP, board()).read_text())
        self.assertEqual(props["scenes"][0]["backdrop"], "court")


if __name__ == "__main__":
    unittest.main()
