"""The English should read without a string of dashes, and a subtitle should not end on a mark that leaves its sentence
hanging until the next one."""

import json
import re
import unittest
from unittest.mock import patch

from tests.test_captions import EN, GU, TIMES, FakeAligner
from tests.test_captions import Base as CaptionsBase
from tests.test_captions import FakeLLM as CaptionsLLM
from tests.test_enrich import Base as TranslationBase
from tests.test_enrich import FakeLLM, asked
from transcriber.english import captions as cap
from transcriber.english import translate
from transcriber.files.subtitles import MAX_CUE_CHARS, segment_cues

HANGING = "—–;:"


def cues(text: str) -> list[str]:
    return [body.replace("\n", " ") for _, _, body in segment_cues({"start": 0.0, "end": 20.0, "text": text})]


class TestTheInstructions(unittest.TestCase):
    def test_the_translator_is_told_to_leave_out_dashes_in_both_tones(self):
        for tone in translate.STYLES:
            told = translate.system_prompt(tone)
            self.assertIn("Do not use em dashes", told)
            self.assertIn("Keep colons and semicolons rare", told)

    def test_the_caption_maker_is_told_not_to_end_on_a_hanging_mark(self):
        told = cap.system_prompt()
        self.assertIn("Never end a caption on a dash, a colon or a semicolon", told)
        self.assertNotIn("comma or dash", told)

    def test_the_caption_example_follows_its_own_rules(self):
        told = cap.system_prompt()
        example = told[told.index("Never end a caption on") :]
        wrong, right = (
            re.findall(r'"([^"]+)"', part)
            for part in example.split("\n")[0].split("For example, not ")[1].split(" but ")
        )
        self.assertEqual(" ".join(wrong), " ".join(right))
        self.assertGreater(len(" ".join(right)), MAX_CUE_CHARS)  # or it should have been one caption
        for piece in right:
            self.assertTrue(25 <= len(piece) <= 80, piece)
            self.assertNotIn(piece[-1], HANGING)
        self.assertIn(wrong[0][-1], HANGING)


class TestEarlierTranslationsAreKept(TranslationBase):
    def fix_a_word(self):
        data = json.loads(self.transcript.read_text(encoding="utf-8"))
        data["segments"][2]["text"] = "અરે, જુઓ, એ ખૂબ સારી વાત હતી"  # the second spoken one: 1 is skipped
        self.transcript.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def translated_with(self, version: str) -> FakeLLM:
        """The model after a word fix in a talk that was translated with instruction `version`."""
        with patch.object(translate, "PROMPT_VERSION", version):
            translate.run_translation(self.transcript, FakeLLM())
        self.fix_a_word()
        llm = FakeLLM()
        translate.run_translation(self.transcript, llm)
        return llm

    def test_a_word_fix_in_a_talk_made_with_the_earlier_instruction_translates_only_that_part(self):
        self.assertEqual([asked(call) for call in self.translated_with("flow-v2").calls], [["2"]])

    def test_a_talk_made_with_an_older_instruction_is_translated_again(self):
        self.assertEqual([asked(call) for call in self.translated_with("flow-v1").calls], [["1", "2", "3"]])

    @patch("transcriber.english.translate.BATCH_SEGMENTS", 1)
    def test_a_translation_interrupted_before_the_change_goes_on(self):
        llm = FakeLLM()
        llm.fail_at = 3
        with patch.object(translate, "PROMPT_VERSION", "flow-v2"), self.assertRaises(RuntimeError):
            translate.run_translation(self.transcript, llm)
        resumed = FakeLLM()
        translate.run_translation(self.transcript, resumed)
        self.assertEqual([asked(call) for call in resumed.calls], [["3"]])

    @patch("transcriber.english.translate.BATCH_SEGMENTS", 1)
    def test_one_interrupted_before_the_change_starts_over_after_a_word_fix_and_can_stop_again(self):
        llm = FakeLLM()
        llm.fail_at = 3
        with patch.object(translate, "PROMPT_VERSION", "flow-v2"), self.assertRaises(RuntimeError):
            translate.run_translation(self.transcript, llm)
        self.fix_a_word()
        again = FakeLLM()
        again.fail_at = 3
        with self.assertRaisesRegex(RuntimeError, "stopped at segment 3/3"):  # not "use --reset": the site has none
            translate.run_translation(self.transcript, again)
        last = FakeLLM()
        translate.run_translation(self.transcript, last)
        self.assertEqual([asked(call) for call in last.calls], [["3"]])


class TestHangingMarks(CaptionsBase):
    def test_a_caption_ending_on_a_hanging_mark_is_joined_to_the_next(self):
        for mark in HANGING:
            first, second = f"We know the old road well{mark}", "he walked it every day."
            merged = cap.join_split_phrases(
                [{"text": first, "span": (0, 6), "gu": 1}, {"text": second, "span": (6, 11), "gu": 4}]
            )
            self.assertEqual([c["text"] for c in merged], [f"{first} {second}"])
            self.assertEqual((merged[0]["span"], merged[0]["gu"]), ((0, 11), 1))

    def test_a_mark_before_a_closing_quote_hangs_too(self):
        captions = [{"text": "'The old road—'", "span": (0, 3), "gu": 1}, {"text": "he said.", "span": (3, 5), "gu": 2}]
        self.assertEqual(len(cap.join_split_phrases(captions)), 1)

    def test_a_comma_is_still_a_good_place_to_end(self):
        captions = [{"text": "When it rained,", "span": (0, 3), "gu": 1}, {"text": "we ran.", "span": (3, 5), "gu": 2}]
        self.assertEqual(len(cap.join_split_phrases(captions)), 2)

    def test_captions_too_long_to_join_stay_apart(self):
        first, second = "We know the old road well;", "he walked it every single day of the year, rain or shine, alone."
        self.assertGreater(len(first) + 1 + len(second), MAX_CUE_CHARS)
        captions = [{"text": first, "span": (0, 6), "gu": 1}, {"text": second, "span": (6, 19), "gu": 4}]
        self.assertEqual(len(cap.join_split_phrases(captions)), 2)

    def subtitles(self, first_gu: int | None, second_gu: int | None, silence: float) -> list[dict]:
        """A talk's subtitles when Gemini breaks them after a semicolon. The speaker says the first part by 2.5 s, is
        silent for `silence` seconds, says two words more and, right after them, the word the second part starts at."""
        english = ["The king's son is a prince;", "can he grow up in one day?"]
        self.write_english(english)
        after = 2.5 + silence
        times = [TIMES[0], [(after + n * 0.5, after + n * 0.5 + 0.45) for n in range(7)]]
        gu = [(GU[0][0], 0.0, after), (GU[1][0], after, after + 5.0)]
        segments = [{"start": s, "end": e, "text": t} for t, s, e in gu]
        self.transcript.write_text(json.dumps({"source": "talk.wav", "segments": segments}), encoding="utf-8")
        aligner = FakeAligner()
        aligner.align = lambda samples, start, end, text: [{"start": a, "end": b} for a, b in times[start > 0]]
        reply = {"captions": [{"gu": first_gu, "text": english[0]}, {"gu": second_gu, "text": english[1]}]}
        self.make(CaptionsLLM([reply]), aligner=aligner, reset=True)
        captions = self.captions()
        self.assertEqual(" ".join(c["text"] for c in captions), " ".join(english))
        return captions

    def test_the_subtitles_of_a_talk_come_out_joined_after_a_short_pause(self):
        for second_gu in (4, 6, None):
            (only,) = self.subtitles(1, second_gu, silence=1.9)
            self.assertEqual((only["start"], len(only["words"])), (0.5, 13))

    def test_words_said_after_a_long_pause_are_not_shown_before_it(self):
        for second_gu in (4, 6, None):  # right after the pause, a little later, and with no start word named
            first, second = self.subtitles(1, second_gu, silence=2.1)
            self.assertEqual(first["start"], 0.5)
            self.assertGreaterEqual(second["start"], 4.6)

    def test_a_pause_is_seen_when_only_the_second_chunk_has_word_times(self):
        units = [{"start": s, "end": e, "source": text, "text": english} for (text, s, e), english in zip(GU, EN)]
        late = [{"start": 9.0 + n * 0.1, "end": 9.05 + n * 0.1} for n in range(7)]
        material = cap.Material(units, [None, late])
        before, after = {"span": (0, 5), "gu": None}, {"span": (5, 10), "gu": 3}  # 3: the second chunk's first word
        self.assertAlmostEqual(cap.silence_between(material, before, after), 4.0)  # from 5.0, where chunk one ends

    def test_a_pause_is_seen_when_the_first_part_seems_to_end_after_it(self):
        texts = ["The king's son", "is a prince; can he grow up in one day?"]  # its end was given to the second chunk
        units = [{"start": s, "end": e, "source": text, "text": english} for (text, s, e), english in zip(GU, texts)]
        times = [[{"start": a, "end": b} for a, b in unit] for unit in TIMES]
        material = cap.Material(units, times)
        before, after = {"span": (0, 6), "gu": 0}, {"span": (6, 13), "gu": 3}  # 3 is said at 5.5, after 2.5 to 5.5
        self.assertAlmostEqual(cap.silence_between(material, before, after), 3.0)

    def test_a_phrase_cut_without_a_mark_is_joined_over_a_pause_as_before(self):
        captions = [{"text": "The old", "span": (0, 2), "gu": 1}, {"text": "road.", "span": (2, 3), "gu": 2}]
        self.assertEqual(len(cap.join_split_phrases(captions, lambda before, after: 60.0)), 1)

    def test_a_phrase_cut_without_a_mark_is_joined_before_one_at_a_dash(self):
        texts = [
            "It was not only the old road—",
            "he walked and looked after all of them",
            "with the same care, always.",
        ]
        captions = [{"text": text, "span": (n * 8, n * 8 + 8), "gu": n + 1} for n, text in enumerate(texts)]
        merged = [c["text"] for c in cap.join_split_phrases(captions)]
        self.assertEqual(merged, [texts[0], f"{texts[1]} {texts[2]}"])  # all three are too long for one caption

    def test_a_start_word_said_after_its_own_caption_is_dropped_before_joining(self):
        (only,) = self.subtitles(5, 7, silence=1.0)  # 5 is said after the first caption's words
        self.assertEqual(only["start"], 0.5)


class TestThePlainRules(unittest.TestCase):
    def test_a_long_sentence_is_cut_at_its_comma_before_a_hanging_mark(self):
        for mark in HANGING:
            text = (
                f"When this football club was first started by the coach, it began in a field{mark} "
                "three boys came from the town."
            )
            first, second = cues(text)
            self.assertTrue(first.endswith("coach,"), first)
            self.assertEqual(f"{first} {second}", text)

    def test_a_hanging_mark_is_still_better_than_the_middle_of_a_phrase(self):
        text = "When this football club was first started by the coach; it began with just three boys from the town."
        self.assertTrue(cues(text)[0].endswith("coach;"))

    def test_a_gujarati_clause_end_comes_before_a_hanging_mark(self):
        text = "આપણો સાચો આનંદ આપણો બગીચો છે એમાં રોજ નવાં ફૂલોનું ધ્યાન રાખવાનું થાય અમે: રોજ સવારે પાણી પાઈએ છીએ hose થી"
        self.assertTrue(cues(text)[0].endswith("થાય"))

    def test_a_gujarati_clause_end_with_a_mark_is_still_a_clause_end(self):
        text = "આપણો સાચો આનંદ આપણો બગીચો અહીં ઘરની પાસે છે એમાં રોજ નવાં ફૂલોનું ધ્યાન થાય; અમે રોજ સવારે પાણી પાઈએ hose થી"
        self.assertTrue(cues(text)[0].endswith("થાય;"), cues(text))


if __name__ == "__main__":
    unittest.main()
