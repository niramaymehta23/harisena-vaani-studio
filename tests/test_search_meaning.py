"""Finding talks by meaning: a question about a theme reaches the stories that make its point without its words.

The embeddings are fakes. A text "means" what its marker words say, so the tests can place a story close to the
question, further from it, or only close once its events and its point are read together."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from web.search import gemini
from web.search.index import TalkIndex
from web.search.passages import Passage, build_passages

QUESTION = [1.0, 0.0, 0.0, 0.0]  # what "the value of a human soul" means
MEANINGS = [  # (marker words that must all be in the text, its vector); the first that fits wins
    (("mango", "precious"), [1.0, 0.0, 0.0, 0.0]),  # a story read together with its point: as close as can be
    (("chain",), [0.9, 0.436, 0.0, 0.0]),  # similarity 0.9
    (("shawl",), [0.6, 0.8, 0.0, 0.0]),  # 0.6: well within the floor, but more than 0.15 below the best
    (("thirsty",), [0.6, 0.0, 0.8, 0.0]),
]
NAMES = {"given": "", "auto": "", "file": "talk.mp3"}


def meaning(text):
    for markers, vector in MEANINGS:
        if all(marker in text for marker in markers):
            return vector
    return [0.0, 0.0, 0.0, 1.0]  # about something else


def line(n, gu="", en="", gl=""):
    return Passage(kind="line", n=n, start=n * 40.0, end=n * 40.0 + 10, seg=n, gu=gu, gl=gl, en=en)


class Base(unittest.TestCase):
    def setUp(self):
        self.index = TalkIndex(model="test-embed", dims=4)
        self.addCleanup(self.index.close)

    def put(self, talk, passages):
        self.index.put_talk(talk, NAMES, passages, stamp="s1")

    def embed(self):
        missing = self.index.missing_vectors()
        self.index.put_vectors({key: meaning(text) for key, text in missing})
        return [text for _, text in missing]

    def talks(self, text, **options):
        return [found["talk"] for found in self.index.find(text, **options)["talks"]]

    def word_talks(self, count, text="It is a part of the human body"):
        for number in range(count):
            self.put(f"words{number:02}", [line(0, en=text)])


class TestCommonWords(Base):
    def test_common_words_match_nothing_beside_other_words(self):
        self.put("filler", [line(0, en="And of a the, of a the; what is it")])
        self.put("human", [line(0, en="The human body")])
        self.put("gujarati", [line(0, gu="એટલે શું છે")])
        self.assertEqual(self.talks("value of a human soul"), ["human"])
        self.assertEqual(self.talks("સેવા એટલે શું"), [])  # only the common Gujarati words were in that talk

    def test_pieces_of_shortened_words_and_gujlish_common_words_match_nothing(self):
        self.put("filler", [line(0, en="It's God's will, isn't it", gl="aa vaat nu pan che")])
        self.put("human", [line(0, en="The human body")])
        self.assertEqual(self.talks("what's the value of a human soul"), ["human"])  # no "s"
        self.assertEqual(self.talks("bhakti nu mahatva shu che"), [])

    def test_common_words_alone_are_still_searched(self):
        self.put("filler", [line(0, en="And of a the")])
        self.assertEqual(self.talks("of the"), ["filler"])

    def test_while_typing_a_common_word_may_be_the_start_of_another(self):
        self.put("offering", [line(0, en="The human offering")])
        self.put("human", [line(0, en="A human being")])
        self.put("only", [line(0, en="An offering")])
        found = self.talks("human of", live=True)
        self.assertEqual((found[0], sorted(found)), ("offering", ["human", "offering", "only"]))


class TestMeaningRanking(Base):
    def test_a_story_found_by_meaning_is_not_buried(self):
        self.word_talks(30)
        self.put("story", [line(0, en="The boy gave his gold chain for one mango")])
        self.embed()
        found = self.talks("value of a human soul", vector=QUESTION)
        self.assertIn("story", found[:3])

    def test_a_question_reads_the_stories_found_by_meaning(self):
        self.word_talks(20)
        self.put("chain", [line(0, en="The boy gave his gold chain for one mango")])
        self.put("shawl", [line(0, en="Akbar asked Birbal the price of the shawl")])
        self.put("well", [line(0, en="Arjun was thirsty and Krishna showed him the well")])
        self.embed()
        context = self.index.context("What is the value of a human soul?", QUESTION, limit=10, per_talk=4)
        self.assertEqual(len(context), 10)
        self.assertLessEqual({"chain", "shawl", "well"}, {source["talk"] for source in context})

    def test_stories_are_read_even_when_ten_passages_have_every_word(self):
        self.word_talks(12, text="The value of the human soul is great")
        self.put("chain", [line(0, en="The boy gave his gold chain for one mango")])
        self.put("shawl", [line(0, en="Akbar asked Birbal the price of the shawl")])
        self.put("well", [line(0, en="Arjun was thirsty and Krishna showed him the well")])
        self.embed()
        context = self.index.context("What is the value of a human soul?", QUESTION, limit=10, per_talk=4)
        talks = [source["talk"] for source in context]
        self.assertEqual(talks[0], "chain")  # the closest in meaning comes first, then the best overall, in turn
        self.assertLessEqual({"chain", "shawl", "well"}, set(talks))

    def test_without_meaning_a_question_reads_the_word_matches(self):
        self.word_talks(3)
        self.put("story", [line(0, en="The boy gave his gold chain for one mango")])
        context = self.index.context("What is the value of a human soul?", None, limit=10, per_talk=4)
        self.assertEqual(sorted(source["talk"] for source in context), ["words00", "words01", "words02"])


STORY = build_passages(
    [
        {"start": 0.0, "end": 30.0, "text": "છોકરાએ સોનાની ચેન કેરી માટે આપી"},
        {"start": 40.0, "end": 70.0, "text": "આ મનુષ્ય દેહ અમૂલ્ય છે"},
        {"start": 80.0, "end": 110.0, "text": "હવે ભજન ગાઈએ"},
    ],
    english=[
        "The boy gave his gold necklace for a mango.",
        "This precious human birth is wasted on small pleasures.",
        "Now let us sing a bhajan.",
    ],
)


class TestStoryWindows(Base):
    def test_a_story_and_its_point_are_found_together(self):
        self.put("talk", STORY)
        texts = self.embed()
        self.assertIn(
            "The boy gave his gold necklace for a mango. This precious human birth is wasted on small pleasures. "
            "Now let us sing a bhajan.",
            texts,
        )  # passage 1's English with the passages either side, embedded on its own
        hits = self.index.find("worth of a life", vector=QUESTION)["talks"][0]["hits"]
        self.assertEqual([hit["why"] for hit in hits], [["meaning"]])  # passages 0 and 1 both match: shown once
        self.assertIn(hits[0]["n"], (0, 1))

    def test_a_gujarati_fix_keeps_the_english_windows_and_dropping_frees_them(self):
        self.put("talk", STORY)
        self.embed()
        segments = [{"start": p.start, "end": p.end, "text": p.gu} for p in STORY]
        segments[1]["text"] = "આ મનુષ્ય દેહ અમોલ છે"
        self.put("talk", build_passages(segments, english=[p.en for p in STORY]))
        self.assertEqual(self.embed(), ["આ મનુષ્ય દેહ અમોલ છે\nThis precious human birth is wasted on small pleasures."])
        self.assertTrue(self.index.drop_talk("talk"))
        self.assertEqual(self.index.stats()["vectors"], 0)

    def test_a_passage_without_english_has_one_text_to_embed(self):
        self.put("talk", [line(0, gu="ભક્તિ")])
        self.assertEqual(self.embed(), ["ભક્તિ"])

    def test_an_english_change_reembeds_the_windows_around_it(self):
        segments = [{"start": n * 40.0, "end": n * 40.0 + 5, "text": f"વાત {n}"} for n in range(3)]
        english = ["One.", "Two.", "Three."]
        before = build_passages(segments, english=english)
        fixed = [dict(segment) for segment in segments]
        fixed[1]["text"] = "વાર્તા 1"
        self.assertEqual(
            [a.digest == b.digest for a, b in zip(before, build_passages(fixed, english=english))], [True, False, True]
        )  # a Gujarati fix still changes one passage
        retranslated = build_passages(segments, english=["One.", "Second.", "Three."])
        self.assertEqual([a.digest == b.digest for a, b in zip(before, retranslated)], [False, False, False])
        self.put("talk", before)
        self.embed()
        self.put("talk", retranslated)
        self.assertEqual(
            sorted(self.embed()),
            ["One. Second.", "One. Second. Three.", "Second. Three.", "વાત 1\nSecond."],
        )

    def test_a_question_reads_the_moments_either_side_as_their_own_sources(self):
        self.put("talk", STORY)
        sources = self.index.context("precious human birth", None, limit=10, per_talk=4)  # found by its words
        self.assertEqual([source["n"] for source in sources], [0, 1, 2])  # in the order they were said
        self.assertEqual(
            [source["en"] for source in sources],
            [
                "The boy gave his gold necklace for a mango.",
                "This precious human birth is wasted on small pleasures.",
                "Now let us sing a bhajan.",
            ],
        )  # each its own 40 seconds, so a citation opens the moment its words are in
        self.assertEqual([source["gu"] for source in sources], ["", "આ મનુષ્ય દેહ અમૂલ્ય છે", ""])  # Gujarati: found only
        self.assertEqual([source["start"] for source in sources], [0.0, 40.0, 80.0])

    def test_a_question_reads_each_passage_once(self):
        english = ["We sing a bhajan.", "The bhajan was old.", "That bhajan moves us.", "The end."]
        segments = [{"start": n * 40.0, "end": n * 40.0 + 5, "text": f"વાત {n}"} for n in range(4)]
        self.put("talk", build_passages(segments, english=english))
        sources = self.index.context("bhajan", None, limit=10, per_talk=4)
        self.assertEqual([source["n"] for source in sources], [0, 1, 2, 3])  # three found, and the one after them
        self.assertEqual([source["en"] for source in sources], english)

    def test_a_talk_s_sources_come_together_in_the_order_said(self):
        english = ["A bhajan.", "One.", "Two.", "Three.", "Four.", "The bhajan again.", "Six."]
        segments = [{"start": n * 40.0, "end": n * 40.0 + 5, "text": f"વાત {n}"} for n in range(7)]
        self.put("long", build_passages(segments, english=english))
        self.put("short", [line(0, en="A bhajan, sung once.")])
        sources = self.index.context("bhajan", None, limit=10, per_talk=4)
        talks = [source["talk"] for source in sources]
        self.assertEqual(talks, sorted(talks, key=talks.index))  # a talk's sources are never split by another's
        self.assertEqual(talks.count("short"), 1)
        long = [source["n"] for source in sources if source["talk"] == "long"]
        self.assertEqual(long, [0, 1, 4, 5, 6])  # both moments found, each with those either side

    def test_the_answer_model_is_told_stories_can_answer_a_theme(self):
        self.assertIn("without using its words", gemini.ANSWER_SYSTEM)


def moment(number, start, seg, english, gujarati=(), talk="t1", name="Diwali"):
    """A question source for one 40-second passage: its lines' English (and Gujarati), with where each line starts."""
    gujarati = list(gujarati) + [""] * (len(english) - len(gujarati))
    lines = [[seg + at, start + 12.0 * at, len(gu), 0, len(en)] for at, (gu, en) in enumerate(zip(gujarati, english))]
    return {
        "n": number, "talk": talk, "name": name, "kind": "line", "label": "", "time": "", "start": start, "seg": seg,
        "gu": " ".join(filter(None, gujarati)), "en": " ".join(english), "sm": "", "lines": lines,
    }  # fmt: skip


CITED = [
    moment(1, 0.0, 0, ["We sang a bhajan together."]),
    moment(
        2,
        40.0,
        3,
        ["Then everyone laughed.", "The boy gave his gold necklace for a mango."],
        ["પછી બધા હસ્યા", "છોકરાએ સોનાની ચેન કેરી માટે આપી"],
    ),
    {
        "n": 3,
        "talk": "t2",
        "name": "Holi",
        "kind": "point",
        "label": "Story: The shawl",
        "time": "05:00",
        "start": 300.0,
        "seg": 9,
        "gu": "",
        "en": "",
        "sm": "Akbar asked Birbal the price of a shawl.",
        "lines": [],
    },  # fmt: skip
]


class FakeModel:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, system, user, max_tokens=2048):
        from transcriber.english.llm import Completion

        self.calls.append((system, user))
        return Completion(self.reply)


class TestCitations(unittest.TestCase):
    def ask(self, answer, quotes, sources=CITED):
        model = FakeModel(json.dumps({"answer": answer, "quotes": quotes}, ensure_ascii=False))
        result = gemini.answer("What is a human life worth?", sources, make_llm=lambda name: model)
        return result, model

    def test_a_citation_opens_the_line_its_words_are_in(self):
        result, _ = self.ask("A boy gave a necklace for a mango [2].", {"2": "gave his gold necklace for a mango"})
        self.assertEqual((result["answer"], result["cited"]), ("A boy gave a necklace for a mango [2].", [2]))
        self.assertEqual(result["moments"], {2: (4, 52.0)})  # the second line of that passage, not its start

    def test_a_citation_moves_to_the_source_its_words_are_in(self):
        result, _ = self.ask("A boy gave a necklace for a mango [1].", {"1": "The boy gave his gold necklace"})
        self.assertEqual((result["answer"], result["cited"]), ("A boy gave a necklace for a mango [2].", [2]))
        self.assertEqual(result["moments"], {2: (4, 52.0)})

    def test_two_numbers_moved_onto_one_source_are_cited_once(self):
        result, _ = self.ask("A necklace for a mango [1][2].", {"1": "gold necklace for a mango", "2": "a mango"})
        self.assertEqual((result["answer"], result["cited"]), ("A necklace for a mango [2].", [2]))

    def test_a_gujarati_quote_opens_its_line(self):
        result, _ = self.ask("છોકરાએ ચેન આપી [2].", {"2": "સોનાની ચેન કેરી"})
        self.assertEqual(result["moments"], {2: (4, 52.0)})

    def test_a_quote_copied_loosely_is_still_found(self):
        result, _ = self.ask("A necklace for a mango [1].", {"1": "“the boy gave his GOLD necklace, for a mango!”"})
        self.assertEqual((result["cited"], result["moments"]), ([2], {2: (4, 52.0)}))
        result, _ = self.ask(
            "A necklace [2].", {"2": "Then everyone laughed. The boy handed his gold necklace for a mango"}
        )
        self.assertEqual(result["moments"], {2: (3, 40.0)})  # a changed word: found by its first or last words

    def test_a_quote_found_nowhere_keeps_its_citation_at_its_passage(self):
        result, _ = self.ask("They sang [1].", {"1": "something said nowhere at all"})
        self.assertEqual((result["answer"], result["cited"], result["moments"]), ("They sang [1].", [1], {}))
        result, _ = self.ask("They sang [1].", {})
        self.assertEqual((result["cited"], result["moments"]), ([1], {}))

    def test_quotes_given_as_a_list_or_several_to_a_source_are_read(self):
        result, _ = self.ask("A mango [2].", [{"n": 2, "quote": "gold necklace for a mango"}])
        self.assertEqual(result["moments"], {2: (4, 52.0)})
        result, _ = self.ask("A mango [2].", {"2": ["words found nowhere here", "gold necklace for a mango"]})
        self.assertEqual(result["moments"], {2: (4, 52.0)})
        result, _ = self.ask("A mango [2].", {"2": 7, "x": "gold necklace", "9": "gold necklace"})
        self.assertEqual((result["cited"], result["moments"]), ([2], {}))  # nothing usable: the passage's start

    def test_a_loose_or_short_quote_never_moves_a_citation(self):
        sources = [
            moment(1, 0.0, 0, ["Maharaj said that the mind is like a monkey."], talk="a"),
            moment(5, 0.0, 0, ["Maharaj said this human body is a boat."], talk="b", name="Holi"),
        ]
        result, _ = self.ask("The body is a boat [5].", {"5": "Maharaj said that the human body is a boat"}, sources)
        self.assertEqual((result["cited"], result["moments"]), ([5], {5: (0, 0.0)}))  # by its last words, in source 5
        result, _ = self.ask("The mind wanders [5].", {"5": "the mind"}, sources)
        self.assertEqual((result["cited"], result["moments"]), ([5], {}))  # two words found elsewhere move nothing

    def test_a_line_is_found_by_where_the_words_are_in_the_text_itself(self):
        sources = [moment(1, 0.0, 0, ["Oh... oh!!!   yes", "Jay Swaminarayan"])]  # folded, the first line is shorter
        result, _ = self.ask("He greeted them [1].", {"1": "jay swaminarayan"}, sources)
        self.assertEqual(result["moments"], {1: (1, 12.0)})

    def test_a_source_s_own_quote_sets_its_line(self):
        quotes = {"1": "Then everyone laughed. The boy", "2": "gold necklace for a mango"}
        result, _ = self.ask("They laughed [1]. A mango [2].", quotes)
        self.assertEqual((result["cited"], result["moments"]), ([2], {2: (4, 52.0)}))

    def test_gujarati_words_with_a_zero_width_joiner_are_found(self):
        sources = [moment(1, 0.0, 0, ["Swamiji says"], ["સ્વામી‌જી કહે છે"])]  # a zero-width non-joiner inside
        result, _ = self.ask("સ્વામીજી કહે છે [1].", {"1": "સ્વામીજી કહે છે"}, sources)
        self.assertEqual(result["moments"], {1: (0, 0.0)})
        result, _ = self.ask("x [1].", {"²": "સ્વામીજી કહે", "૧": "સ્વામીજી કહે છે"}, sources)  # odd digits: no crash
        self.assertEqual(result["cited"], [1])

    def test_an_answer_without_numbers_cites_the_sources_it_quoted(self):
        result, _ = self.ask("They sang together.", {"1": "sang a bhajan together"})
        self.assertEqual((result["cited"], result["moments"]), ([1], {1: (0, 0.0)}))

    def test_a_summary_source_keeps_its_own_time(self):
        result, _ = self.ask("Birbal priced a shawl [3].", {"3": "the price of a shawl"})
        self.assertEqual((result["cited"], result["moments"]), ([3], {}))

    def test_the_model_quotes_what_it_cites_and_cites_the_moment_itself(self):
        _, model = self.ask("Sang [1].", {"1": "sang a bhajan"})
        system, user = model.calls[0]
        self.assertIn('"quotes"', system)
        self.assertIn("next to each other", system)
        self.assertIn('"time"', user)


class TestFormat(Base):
    def test_an_index_saved_in_the_old_format_is_rebuilt(self):
        self.put("talk", STORY)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "index.sqlite"
            self.index.save(path)
            with sqlite3.connect(path) as db:
                db.execute("UPDATE meta SET value = '2' WHERE key = 'schema'")
            db.close()
            with self.assertRaises(ValueError):
                TalkIndex.load(path, model="test-embed", dims=4)


if __name__ == "__main__":
    unittest.main()
