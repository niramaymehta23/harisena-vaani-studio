"""The studio's looks: the clips and the tool must list the same ones, each light and easy to read. No node needed."""

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "studio" / "remotion" / "src"
MANNERS = SOURCE / "manners"
spec = importlib.util.spec_from_file_location("studio_tool_looks", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)

SHARED = ["paper", "engraving", "editorial", "pixel"]  # drawn inside the shared parts
OWN = ["folk", "watercolour", "riso", "sketchbook", "clay"]  # each drawn in a file of its own


def look_names() -> list[str]:
    """The names types.ts allows a clip's style to be."""
    listed = re.search(r"export type LookName =(.*?);", (SOURCE / "types.ts").read_text(encoding="utf-8"), re.S)
    return re.findall(r'"(\w+)"', listed.group(1))


def look_blocks() -> dict[str, str]:
    """Each look in looks.ts, as it is written there."""
    text = (SOURCE / "looks.ts").read_text(encoding="utf-8")
    body = text.split("export const LOOKS", 1)[1].split("\n};", 1)[0]
    return dict(re.findall(r"^  (\w+): \{\n(.*?)^  \},", body, re.S | re.M))


def looks() -> dict[str, dict[str, str]]:
    """Each look's one-line values (colours, flags)."""
    return {
        name: dict(re.findall(r'^    (\w+): "?([^",\n{(]+)"?,', block, re.M)) for name, block in look_blocks().items()
    }


def luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


class TestEveryLook(unittest.TestCase):
    def test_the_clips_and_the_tool_list_the_same_looks(self):
        self.assertEqual(look_names(), SHARED + OWN)
        self.assertEqual(list(looks()), SHARED + OWN)
        self.assertEqual(list(studio.STYLES), SHARED + OWN)
        self.assertEqual(set(studio.PICTURE_STYLES), set(SHARED + OWN))
        self.assertEqual(set(studio.LOOK_GROUNDS), set(SHARED + OWN))

    def test_a_picture_sheet_has_the_look_s_own_ground(self):
        for name, look in looks().items():
            self.assertEqual(studio.LOOK_GROUNDS[name], look["ground"], name)

    def test_every_look_is_light(self):
        for name, look in looks().items():
            with self.subTest(name):
                self.assertEqual(look["name"], name)
                self.assertEqual(look["dark"], "false")
                self.assertGreater(luminance(look["ground"]), 0.7)

    def test_the_text_is_easy_to_read(self):
        for name, look in looks().items():
            with self.subTest(name):
                self.assertGreaterEqual(contrast(look["ink"], look["ground"]), 7)
                if name in OWN:
                    self.assertGreaterEqual(contrast(look["soft"], look["ground"]), 4.5)
                    # emphasised words are headline size, which needs 3:1
                    self.assertGreaterEqual(contrast(look["accent"], look["ground"]), 3)

    def test_a_storyboard_may_use_any_of_them_and_nothing_else(self):
        clip = {"title": "A title", "format": "short", "duration": 30.0}
        for name in [*studio.STYLES, "pastel"]:
            board = {"style": name, "scenes": [{"type": "speaker", "from": 0, "to": 30}]}
            refused = any("needs a style" in e for e in studio.check_storyboard(board, clip)[0])
            self.assertEqual(refused, name == "pastel", name)

    def test_every_look_says_how_its_pictures_are_drawn(self):
        prompts = {name: studio.picture_prompt("A brass bell.", name) for name in studio.STYLES}
        self.assertEqual(len(set(prompts.values())), len(studio.STYLES))
        for name, prompt in prompts.items():
            with self.subTest(name):
                self.assertIn("A brass bell. Drawn as ", prompt)
                self.assertIn("die-cut sticker", prompt)
                self.assertNotRegex(prompt.lower(), r"neon|dark background|glow")


class TestLooksOfTheirOwn(unittest.TestCase):
    def test_each_has_its_own_file(self):
        for name in OWN:
            text = (MANNERS / f"{name}.tsx").read_text(encoding="utf-8")
            self.assertIn(f"export const {name}: Manner = {{", text, name)
            self.assertIn(f"const look = LOOKS.{name};", text, name)

    def test_each_is_drawn_by_its_own_file_and_not_a_stand_in(self):
        text = (MANNERS / "index.ts").read_text(encoding="utf-8")
        listed = re.search(r"export const MANNERS[^=]*= \{(.*?)\};", text, re.S).group(1)
        self.assertEqual([entry.strip() for entry in listed.split(",") if entry.strip()], OWN)
        for name in OWN:
            self.assertIn(f'import {{ {name} }} from "./{name}";', text)

    def test_it_fetches_just_the_fonts_it_is_set_in(self):
        text = (SOURCE / "looks.ts").read_text(encoding="utf-8")
        fetched_by = dict(re.findall(r"fontFamily as (\w+),\s+loadFont as (\w+),", text))
        for name, block in look_blocks().items():
            if name not in OWN:
                continue
            fonts = re.findall(r"^    (?:display|flair|body|label|caption): \{(.*?)\},$", block, re.S | re.M)
            self.assertEqual(len(fonts), 5, name)
            needed = set()
            for font in fonts:
                family, weight = re.search(r"family: (\w+)", font), re.search(r"weight: (\d+)", font)
                style = "italic" if 'style: "italic"' in font else "normal"
                needed.add((fetched_by[family.group(1)], style, weight.group(1)))
            fetched = {
                (load, style, weight)
                for load, style, weights in re.findall(r'(load\w+)\("(\w+)", \{ weights: \[(.*?)\]', block)
                for weight in re.findall(r'"(\d+)"', weights)
            }
            self.assertEqual(fetched, needed, name)

    def test_its_fonts_are_not_fetched_for_clips_in_other_looks(self):
        head = (SOURCE / "looks.ts").read_text(encoding="utf-8").split("export const LOOKS")[0]
        own = {load for name in OWN for load in re.findall(r"(load\w+)\(", look_blocks()[name])}
        self.assertEqual({load for load in re.findall(r"(load\w+)\(", head)} & own, set())
        # and the clip does fetch them, and waits: graphics are measured in them
        clip = (SOURCE / "Clip.tsx").read_text(encoding="utf-8")
        self.assertIn("useFonts(useLook())", clip)
        self.assertIn("look.load().map((font) => font.waitUntilDone())", clip)

    def test_its_filters_have_names_of_their_own(self):
        # a second filter by the same name on a page is ignored, so a look that reused a shared name would be drawn with
        # the shared filter
        named = re.compile(r'\bid="([a-z][a-z0-9-]+)"')
        shared = {i for file in SOURCE.glob("*.tsx") for i in named.findall(file.read_text(encoding="utf-8"))}
        self.assertIn("pc-shadow", shared)
        for name in OWN:
            ids = named.findall((MANNERS / f"{name}.tsx").read_text(encoding="utf-8"))
            self.assertEqual(len(ids), len(set(ids)), name)
            self.assertEqual(set(ids) & shared, set(), name)


if __name__ == "__main__":
    unittest.main()
