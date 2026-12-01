"""Which captions show: never the words a graphic already shows, never text seconds before it is said."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_tool", ROOT / "studio" / "tools" / "studio.py")
studio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(studio)


def page(text, begin, end):
    return {"text": text, "from": begin, "to": end}


def shown(scenes, pages):
    return studio.shown_captions(scenes, pages)


def texts(pieces):
    return [p["text"] for p in pieces]


class TestRepeatedCaptions(unittest.TestCase):
    def test_a_page_the_graphic_shows_is_hidden(self):
        scenes = [{"type": "quote", "from": 0, "to": 6, "text": "When the results came, she passed with good marks."}]
        self.assertEqual(shown(scenes, [page("When the results came, she passed with good marks—", 0.5, 5)]), [])

    def test_a_caption_saying_the_headline_is_hidden(self):
        scenes = [{"type": "hook", "from": 0, "to": 6, "headline": "Without a second thought"}]
        pieces = shown(scenes, [page("Without a second thought, the boy took off the gold chain", 0.5, 5)])
        self.assertEqual(pieces, [])

    def test_an_unrelated_page_stays(self):
        scenes = [{"type": "quote", "from": 0, "to": 6, "text": "When the results came, she passed with good marks."}]
        pieces = shown(scenes, [page("Swamiji was serving with Bapa in those years", 0.5, 5)])
        self.assertEqual(texts(pieces), ["Swamiji was serving with Bapa in those years"])

    def test_speaker_scenes_never_hide_captions(self):
        scenes = [{"type": "speaker", "from": 0, "to": 6}]
        self.assertEqual(len(shown(scenes, [page("Who are you?", 1, 3)])), 1)

    def test_scenes_without_captions_hide_them(self):
        scenes = [{"type": "punch", "from": 0, "to": 6, "text": "Silence", "captions": False}]
        self.assertEqual(shown(scenes, [page("Something else entirely is said here", 1, 5)]), [])

    def test_small_words_count_when_a_graphic_has_nothing_else(self):
        scenes = [{"type": "punch", "from": 0, "to": 6, "text": "“Who are you?”", "sub": "he asked her"}]
        self.assertEqual(shown(scenes, [page('He asked, "Who are you?" Would we ever forget?', 0.2, 5.8)]), [])

    def test_a_sentence_over_several_pages_is_hidden_together(self):
        scene = {"type": "quote", "from": 88.89, "to": 98.99}
        scene["text"] = "She came to say thanks: “You taught me maths. That's why I passed.”"
        pages = [
            page("But when that girl went to say thanks, she said,", 88.9, 91.686),
            page("“You taught me maths,", 91.686, 92.629),
            page("and that's why I passed with such good marks.”", 92.629, 94.255),
            page("Now, Swamiji hadn't taught her maths for just one day;", 96.672, 99.854),
        ]
        self.assertEqual(texts(shown([scene], pages)), ["Now, Swamiji hadn't taught her maths for just one day;"])

    def test_numbers_match_their_words(self):
        scene = {"type": "quote", "from": 126.8, "to": 132.63, "text": "He taught her maths for 2½ months."}
        pages = [
            page("Yet, though he taught her maths", 126.8, 128.3),
            page("for two and a half months,", 130.0, 132.6),
        ]
        self.assertEqual(shown([scene], pages), [])

    def test_a_chip_that_is_up_hides_the_page_saying_it(self):
        scene = {"type": "picture", "from": 108.9, "to": 118.84, "setting": "road", "title": "When someone helps us"}
        scene["chips"] = [{"text": "On the road", "at": 113.82}, {"text": "Don't you say thanks?", "at": 117.93}]
        pages = [
            page("When someone helps us, don't we do that?", 109.255, 111.127),
            page("If you're on the road and wave down a bike for a ride, don't you say thanks?", 113.018, 118.989),
        ]
        self.assertEqual(shown([scene], pages), [])

    def test_a_chip_hides_nothing_before_it_is_up(self):
        scene = {"type": "picture", "from": 0, "to": 12, "setting": "road", "title": "A journey"}
        scene["chips"] = [{"text": "Prabhudasbhai then", "at": 9.0}]
        pages = [page("His name was Prabhudasbhai then, and he was serving with Bapa", 2.0, 11.0)]
        self.assertEqual(
            shown([scene], pages), [page("His name was Prabhudasbhai then, and he was serving with Bapa", 2.0, 9.0)]
        )

    def test_a_story_line_that_is_up_hides_the_page_saying_it(self):
        scene = {"type": "story", "from": 98.6, "to": 107.05, "layout": "split"}
        scene["lines"] = [
            {"text": "Not for just one day", "at": 98.9},
            {"text": "2–3 months, without a break", "at": 100.8},
        ]
        pages = [page("he taught her continuously for two to three months.", 100.83, 104.76)]
        self.assertEqual(shown([scene], pages), [])

    def test_a_page_never_flashes(self):
        scenes = [
            {"type": "speaker", "from": 0, "to": 355.87},
            {
                "type": "quote",
                "from": 355.87,
                "to": 364.6,
                "text": "We are his sons, and a son should take after his father.",
            },
        ]
        self.assertEqual(
            shown(scenes, [page("We are his sons, and a son should take after his father.", 355.02, 363.59)]), []
        )

    def test_a_caption_cut_short_shows_only_what_is_said_before_the_graphic(self):
        scenes = [
            {"type": "speaker", "from": 194.4, "to": 201.45},
            {"type": "quote", "from": 201.45, "to": 207.6, "text": "Because you taught me maths, I got a top rank."},
        ]
        text = 'Then the girl said, "Because you taught me maths, I got a top rank."'
        times = [199.9, 200.4, 200.7, 201.2, 202.4, 203.2, 203.5, 204.1, 204.3, 205.6, 205.7, 206.0, 206.1, 207.1]
        words = [{"text": t, "at": at} for t, at in zip(text.split(), times, strict=True)]
        pieces = studio.shown_captions(scenes, [page(text, 199.89, 207.71)], words)
        self.assertEqual(pieces, [page("Then the girl said,", 199.89, 201.45)])

    def test_a_long_remainder_still_shows(self):
        scenes = [
            {"type": "speaker", "from": 0, "to": 4},
            {"type": "quote", "from": 4, "to": 9, "text": "We are his sons."},
        ]
        pieces = shown(scenes, [page("We are his sons", 1.0, 6.0)])
        self.assertEqual(pieces, [page("We are his sons", 1.0, 4)])


class TestLongPauseBreaks(unittest.TestCase):
    def test_page_breaks_at_long_pause(self):
        words = [
            {"start": 0.0, "end": 0.3, "text": "So"},
            {"start": 0.35, "end": 0.6, "text": "she"},
            {"start": 0.65, "end": 0.9, "text": "went"},
            {"start": 3.9, "end": 4.1, "text": "to"},
            {"start": 4.15, "end": 4.5, "text": "thank"},
            {"start": 4.55, "end": 4.9, "text": "him."},
        ]
        pages = studio.caption_pages(words, 0.0, 6.0, max_chars=60)
        self.assertEqual([p["text"] for p in pages], ["So she went", "to thank him."])
        self.assertEqual(pages[1]["from"], 3.9)

    def test_a_word_or_two_before_a_long_silence_runs_on_into_its_clause(self):
        # the user saw "Sitting" alone, then "right out in the open, he taught her.": one block, they said
        words = spoken(("Sitting", 0.0, 0.15), ("right", 3.5, 3.8), ("out.", 3.85, 4.1))
        self.assertEqual(paged(words), ["Sitting right out."])
        words = spoken(('"Those', 0.0, 0.3), ("without", 0.4, 0.9), ("a", 4.2, 4.3), ('goal..."', 4.35, 4.9))
        self.assertEqual(paged(words), ['"Those without a goal..."'])

    def test_a_long_silence_still_ends_three_words_or_a_finished_phrase(self):
        self.assertEqual(
            paged(spoken(("Well?", 0.0, 0.4), ("Would", 3.5, 3.7), ("he?", 3.75, 4.0))), ["Well?", "Would he?"]
        )
        self.assertEqual(
            paged(spoken(("Years", 0.0, 0.3), ("later,", 0.35, 0.7), ("he", 3.8, 3.9), ("came.", 3.95, 4.2))),
            ["Years later,", "he came."],
        )

    def test_a_fragment_runs_on_only_so_long(self):
        words = spoken(("Sitting", 0.0, 0.15), ("right", 11.0, 11.3), ("out.", 11.35, 11.6))
        pages = studio.caption_pages(words, 0.0, 12.0, max_chars=60)
        self.assertEqual([p["text"] for p in pages], ["Sitting", "right out."])
        self.assertEqual(pages[0]["to"], 1.0)  # still up long enough to read


def spoken(*parts):
    """Words from (text, start, end)."""
    return [{"text": text, "start": start, "end": end} for text, start, end in parts]


def paged(words, end=12.0, max_chars=60):
    return [p["text"] for p in studio.caption_pages(words, 0.0, end, max_chars=max_chars)]


class TestPhrasePauses(unittest.TestCase):
    """His English is shared out over his Gujarati, so where a pause falls among the words is a guess: a pause of a
    few seconds breaks the page at the phrase's own punctuation, or not at all."""

    def texts(self, words, end=10.0, max_chars=60):
        return [p["text"] for p in studio.caption_pages(words, 0.0, end, max_chars=max_chars)]

    def test_a_pause_ends_the_page_at_the_phrase_own_punctuation(self):
        words = spoken(
            ("There", 0.0, 0.2), ("has", 0.25, 0.4), ("to", 0.45, 0.5), ("be", 0.55, 0.6), ("a", 0.65, 0.7),
            ("target:", 0.75, 1.0), ('"I', 1.05, 1.2),
            ("want", 3.2, 3.4), ("to", 3.45, 3.5), ("please", 3.55, 3.8), ('him."', 3.85, 4.1),
        )  # fmt: skip
        pages = studio.caption_pages(words, 0.0, 6.0, max_chars=60)
        self.assertEqual([p["text"] for p in pages], ["There has to be a target:", '"I want to please him."'])
        self.assertEqual(pages[1]["from"], 1.05)

    def test_with_no_punctuation_in_reach_the_phrase_runs_on_over_the_pause(self):
        words = spoken(
            ("What", 0.0, 0.3), ("should", 0.35, 0.6), ("we", 2.6, 2.7), ("be", 2.75, 2.8), ("like?", 2.85, 3.1)
        )
        self.assertEqual(self.texts(words), ["What should we be like?"])

    def test_the_break_moves_back_at_most_four_words(self):
        four = spoken(
            ("Yes,", 0.0, 0.9), ("we", 1.0, 1.1), ("want", 1.15, 1.3), ("to", 1.35, 1.4), ("please", 1.45, 1.7),
            ("him.", 3.7, 4.0),
        )  # fmt: skip
        self.assertEqual(self.texts(four), ["Yes,", "we want to please him."])
        five = spoken(
            ("Yes,", 0.0, 0.9), ("we", 1.0, 1.1), ("all", 1.12, 1.2), ("want", 1.25, 1.4), ("to", 1.45, 1.5),
            ("please", 1.55, 1.8), ("him.", 3.8, 4.1),
        )  # fmt: skip
        self.assertEqual(self.texts(five), ["Yes, we all want to please him."])

    def test_a_long_silence_still_ends_the_page_where_it_falls(self):
        words = spoken(
            ("a", 0.0, 0.1), ("target:", 0.15, 0.5), ('"I', 0.55, 0.7),
            ("want", 3.7, 3.9), ("to", 3.95, 4.0), ("please", 4.05, 4.3), ('him."', 4.35, 4.6),
        )  # fmt: skip
        self.assertEqual(self.texts(words), ['a target: "I', 'want to please him."'])

    def test_a_page_opening_a_quote_starts_after_the_pause(self):
        words = spoken(
            ("He", 0.0, 0.3), ("told", 0.35, 0.7), ("me", 0.75, 1.05), ('"I', 1.1, 1.25),
            ("want", 3.3, 3.5), ('it."', 3.55, 3.8),
        )  # fmt: skip
        self.assertEqual(self.texts(words), ["He told me", '"I want it."'])

    def test_no_break_leaves_a_page_on_a_small_word(self):
        words = spoken(
            ("He", 0.0, 0.3), ("became", 0.35, 0.7), ("the", 0.75, 1.05), ('"servant', 1.1, 1.4),
            ("of", 3.4, 3.5), ('all."', 3.55, 3.8),
        )  # fmt: skip
        self.assertEqual(self.texts(words), ['He became the "servant of all."'])

    def test_no_break_leaves_a_page_too_short_to_read(self):
        words = spoken(
            ("No,", 0.0, 0.35), ('"Missing', 0.36, 0.9), ("the", 2.3, 2.5), ("target", 2.55, 3.0),
            ("is", 6.5, 6.7), ('forgiven."', 6.75, 7.2),
        )  # fmt: skip
        self.assertEqual(self.texts(words), ['No, "Missing the target', 'is forgiven."'])

    def test_a_phrase_runs_on_over_pauses_only_so_long(self):
        words = spoken(
            ("What", 0.0, 0.3), ("should", 2.8, 3.1), ("we", 5.6, 5.9), ("be", 8.4, 8.7), ("like?", 11.2, 11.5)
        )
        pages = studio.caption_pages(words, 0.0, 12.0, max_chars=60)
        self.assertEqual([p["text"] for p in pages], ["What should we", "be like?"])  # "be" leans on "like?"
        self.assertEqual(pages[1]["from"], 8.4)

    def test_a_phrase_cut_for_running_long_keeps_a_readable_page(self):
        words = spoken(
            ("So", 0.0, 0.2), ("that", 0.25, 0.4), ("is", 2.9, 3.0), ("not", 5.5, 5.6), ("the", 8.1, 8.2),
            ("way.", 10.7, 11.0),
        )  # fmt: skip
        self.assertEqual(self.texts(words, end=12.0), ["So that is not the", "way."])

    def test_a_page_is_timed_from_where_the_clip_starts(self):
        words = spoken(("No,", 9.6, 10.2), ('"Missing', 10.6, 10.9), ("the", 12.3, 12.5), ('target."', 12.55, 13.0))
        pages = studio.caption_pages(words, 10.0, 20.0, max_chars=60, span=(9.5, 20.0))
        self.assertEqual([p["text"] for p in pages], ['No, "Missing the target."'])

    def test_a_full_page_never_ends_on_a_lone_quote_mark(self):
        words = spoken(
            ("He", 0.0, 0.1), ("said", 0.1, 0.2), ('"', 0.2, 0.25), ("come", 0.25, 0.4), ("home", 0.4, 0.6),
            ("now.", 0.6, 0.8),
        )  # fmt: skip
        pages = self.texts(words, max_chars=16)
        self.assertFalse(any(text.endswith('"') for text in pages), pages)

    def test_a_lone_quote_mark_ends_nothing(self):
        self.assertFalse(studio.ends_sentence('"'))
        self.assertTrue(studio.ends_sentence('it."'))


class TestQuoteMarks(unittest.TestCase):
    def warnings(self, text):
        board = {
            "style": "paper",
            "scenes": [{"type": "quote", "from": 0, "to": 60, "text": text}],
            "post": {"youtube_title": "Title", "youtube_description": "About it", "instagram_caption": "Caption"},
        }
        return studio.check_storyboard(board, {"format": "short", "duration": 60.0, "has_video": True})[1]

    def test_quote_with_own_marks_warns(self):
        self.assertTrue(any("quote mark" in w for w in self.warnings('"Who are you?"')))
        self.assertTrue(any("quote mark" in w for w in self.warnings("She said: “You taught me.”")))

    def test_quote_without_marks_is_quiet(self):
        self.assertFalse(any("quote mark" in w for w in self.warnings("She went to thank him. That's all.")))


if __name__ == "__main__":
    unittest.main()
