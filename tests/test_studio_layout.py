"""A Short's layout, read from the clip's source as test_studio_looks.py does: room under the speaker's video for the
captions. No node needed."""

import re
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "studio" / "remotion" / "src"
SHORT_HEIGHT = 1920


def theme() -> str:
    return (SOURCE / "theme.ts").read_text(encoding="utf-8")


def short_card() -> dict[str, int]:
    """The speaker's video in a Short while he is on screen alone (`stage` in theme.ts)."""
    card = re.search(r"\bstage(?:: Rect)?\s*[:=]\s*vertical\s*\?\s*\{([^}]*)\}", theme()).group(1)
    return {key: int(value) for key, value in re.findall(r"\b(\w+): (\d+)\b", card)}


def platform_title_top() -> float:
    """Where the platform's title, channel and music begin in a Short (`SHORTS_RAIL.bottom`)."""
    return float(re.search(r"SHORTS_RAIL = \{[^}]*\bbottom: ([\d.]+)", theme()).group(1)) * SHORT_HEIGHT


def caption_line() -> float:
    """A Short's caption line height: its font size times its leading (Captions in parts.tsx)."""
    parts = (SOURCE / "parts.tsx").read_text(encoding="utf-8")
    leading = float(re.search(r"CAPTION_LEADING = ([\d.]+)", parts).group(1))
    size = int(re.search(r"const size = \(layout\.vertical \? (\d+) :", parts).group(1))
    return size * leading


class TestCaptionsUnderHisVideo(unittest.TestCase):
    def test_a_three_line_caption_fits_under_his_video_with_room_either_side(self):
        # the user (1 Dec 2026): the caption under him "has to be centered in the space beneath it", not touching it
        card = short_card()
        space = platform_title_top() - (card["y"] + card["h"])
        room = (space - 3 * caption_line()) / 2
        self.assertGreaterEqual(room, caption_line(), f"{room:.0f}px either side of a three-line caption")

    def test_his_video_stays_the_main_thing(self):
        self.assertGreaterEqual(short_card()["h"], SHORT_HEIGHT / 2)

    def test_the_caption_is_centred_between_his_video_and_the_platforms_title(self):
        # the user chose the space above the platform's title (1 Dec 2026), where its channel and Subscribe button
        # never cover the caption, over all the space to the frame's foot
        space = re.search(r"captionSpace:\s*vertical\s*\?\s*\{([^}]*)\}", theme()).group(1)
        self.assertRegex(space, r"\btop:\s*stage\.y \+ stage\.h\b")
        self.assertRegex(space, r"\bbottom:\s*height \* SHORTS_RAIL\.bottom\b")

    def test_the_caption_glides_with_his_video(self):
        clip = (SOURCE / "Clip.tsx").read_text(encoding="utf-8")
        self.assertRegex(clip, r"<Captions\b[^>]*\bunderCard=\{move\.fullness\}")


if __name__ == "__main__":
    unittest.main()
