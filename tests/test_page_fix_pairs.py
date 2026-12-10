"""A fix never pairs a word with another word's spelling, however fast it is saved.

The fixer fills one box for what you type in the other, about half a second later. Pressing Enter before that, adding a
word beside the fix or opening another word must not save the Gujarati of one word with the Gujlish of another. The page
runs as in tests/test_page_fixes.py; here the answers to its spelling questions can be held back or fail too."""

import json
import shutil
import subprocess
import unittest
from urllib.parse import urlsplit

from tests import test_page_fixer_compat as compat
from tests.test_page_fixer_compat import GU, LATIN, SAVE, WORD_AFTER, pick, press, snap, type_in
from tests.test_page_fixes import BOTH, answer, harness, hold, horizon, leave, release, run, swap

CANCEL = press("ed-cancel")
QUICK = horizon(100)  # what follows comes before the page asks for a spelling (200 ms after the last key)
UNHURRIED = horizon(60000)
LONG = compat.PASSAGE.replace("passage07", "passagg07")  # 249 characters: the server looks up 200
TRANSLITERATE = {
    "latin": {
        "આપણી": ["aapni"],
        "આપ": ["aap"],
        "આપણો સત્સંગ": ["aapno satsang"],
        "સત્સંગી": ["satsangi"],
        "મહારાજ": ["maharaaj"],  # not as the talk spells it
        "ગુરુજી બોલ્યા સત્સંગ": ["gurujee bolyaa satsang"],  # nor this
        "ગુરુજીએ કહ્યું": ["gurujie kahyu"],
    },
    "gu": {
        "aapni": ["આપણી", "આપની"],
        "aap": ["આપ"],
        "satsang": ["સત્સંગી"],  # not as the talk writes it
        "aapno satsang": ["આપણો સત્સંગ"],
        LONG: ["passage01"],  # what the server makes of the part it reads
    },
}
SCENARIOS = {
    "gujarati_quick": [QUICK, pick(0, 1), type_in(GU, "આપણી"), SAVE],
    "gujarati_quick_after_a_part": [pick(0, 1), type_in(GU, "આપ"), QUICK, type_in(GU, "આપણી"), SAVE],
    "gujarati_answer_on_its_way": [hold("spell"), pick(0, 1), type_in(GU, "આપણી"), SAVE, pick(5, 2), release("spell"), snap("next"), SAVE],
    "gujarati_typed_then_back": [pick(0, 1), type_in(GU, "આપણી"), QUICK, type_in(GU, "આપણે"), SAVE],
    "gujarati_answer_never_came": [answer("spell", "network"), pick(0, 1), type_in(GU, "આપણી"), SAVE],
    "gujarati_unhurried": [pick(0, 1), type_in(GU, "આપણી"), SAVE],
    "gujlish_quick": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, snap("waiting"), release("spell")],
    "gujlish_quick_after_a_part": [pick(0, 1), type_in(LATIN, "aap"), snap("part"), QUICK, type_in(LATIN, "aapni"), SAVE],
    "gujlish_answer_on_its_way": [hold("spell"), pick(0, 1), horizon(300), type_in(LATIN, "aapni"), SAVE, SAVE, release("spell")],
    "gujlish_closed_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, CANCEL, pick(5, 2), release("spell"), snap("next")],
    "gujlish_typed_on_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aap"), SAVE, type_in(LATIN, "aapni"), release("spell"), snap("open"), SAVE],
    "gujarati_typed_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aap"), SAVE, type_in(GU, "આપણી"), release("spell"), snap("open"), SAVE],
    "next_word_picked_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, pick(5, 2), snap("waiting"), release("spell"), snap("next")],
    "next_word_picked_in_a_line_that_moves": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapno satsang"), SAVE, pick(0, 2), release("spell"), snap("next")],
    "gujlish_answer_never_came": [QUICK, answer("spell", "network"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, snap("asked"), SAVE],
    "gujlish_nothing_offered_quick": [QUICK, pick(0, 1), type_in(LATIN, "aapnne"), SAVE, snap("asked"), SAVE],
    "gujlish_never_answered": [hold("spell"), pick(0, 1), horizon(300), type_in(LATIN, "aapni"), SAVE, horizon(14000), snap("waiting"), horizon(60000), snap("asked"), release("spell"), snap("late"), SAVE],
    "gujlish_word_added_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, *WORD_AFTER, release("spell"), snap("open")],
    "gujlish_script_switched_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), leave("typing"), SAVE, leave("waiting"), BOTH, release("spell"), snap("after"), leave("after it")],
    "gujlish_talk_left_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, run("select(null)"), release("spell"), snap("home")],
    "gujlish_too_long_to_look_up": [QUICK, *compat.WHOLE_PASSAGE, compat.REMEMBER, type_in(LATIN, LONG), SAVE, snap("asked"), SAVE],
    "spelling_chosen_while_waiting": [pick(0, 1), press("ed-more-toggle"), type_in(LATIN, "aapni"), QUICK, hold("spell"), type_in(LATIN, "aap"), SAVE, ["clickq", "#ed-suggest .chip:nth-child(2)"], release("spell"), snap("chosen"), SAVE],
    "gujlish_emptied_then_word_added": [pick(0, 1), type_in(LATIN, ""), *WORD_AFTER, snap("wider"), SAVE],
    "suggestion_left_before_its_answer": [QUICK, pick(6, 0), *WORD_AFTER, UNHURRIED, snap("wider")],
    "suggestion_left_with_its_answer_on_its_way": [hold("spell"), pick(6, 0), *WORD_AFTER, release("spell"), snap("wider")],
    "gujarati_typed_and_saved_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aap"), SAVE, type_in(GU, "આપણી"), SAVE, release("spell"), snap("after")],
    "gujlish_typed_on_and_back_while_waiting": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, type_in(LATIN, "aap"), type_in(LATIN, "aapni"), release("spell"), snap("open")],
    "gujlish_left_for_another_word_and_cancelled": [QUICK, hold("spell"), pick(0, 1), type_in(LATIN, "aapni"), SAVE, BOTH, pick(5, 2), CANCEL, release("spell"), snap("after")],
    "next_word_spelled_the_same": [hold("spell"), pick(0, 1), type_in(LATIN, "satsang"), CANCEL, pick(0, 2), release("spell"), snap("next")],
    "gujlish_nothing_offered": [pick(0, 1), type_in(LATIN, "aap"), type_in(LATIN, "aapnne"), snap("typed"), SAVE],
    "word_added_after_typing_gujarati": [pick(0, 1), type_in(GU, "આપણો સત્સંગ"), *WORD_AFTER, snap("wider"), SAVE],
    "word_added_after_typing_gujlish": [pick(0, 1), type_in(LATIN, "aapno satsang"), *WORD_AFTER, snap("wider"), SAVE],
    "suggestion_changed": [pick(6, 2), type_in(GU, "સત્સંગી"), snap("typed"), SAVE],
    "suggestion_changed_quick": [QUICK, pick(6, 2), type_in(GU, "સત્સંગી"), SAVE],
    "another_word_opened": [QUICK, pick(0, 1), type_in(GU, "આપણી"), CANCEL, pick(5, 2), UNHURRIED, snap("next"), SAVE],
}  # fmt: skip


def page_harness() -> str:
    """The page's harness, in which "spell" (a GET of /api/transliterate) can be held, failed or lost like a save."""
    text = harness()
    waiting, held = "{ save: [], talk: [], stage: [] }", "{ save: [], talk: [], stage: [], spell: [] }"
    text = swap(text, f"held: {waiting}, next: {waiting}", f"held: {held}, next: {held}")
    return swap(
        text,
        "where.pathname === talkPath ? 'talk' : null;",
        "where.pathname === talkPath ? 'talk' : where.pathname === '/api/transliterate' ? 'spell' : null;",
    )


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PageFixPairsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        payload = {
            "html": compat.page_html(),
            "talk": compat.TALK,
            "transliterate": TRANSLITERATE,
            "scenarios": SCENARIOS,
        }
        result = subprocess.run(
            ["node", "-e", page_harness(), str(compat.APP_JS)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.results = json.loads(result.stdout)

    def page(self, name: str) -> dict:
        """What the fixer and the sheet showed at each snap, and at the "end"."""
        result = self.results[name]
        if result["failed"]:
            self.fail(f"{name} could not be played: {result['failed']} · page errors: {result['errors']}")
        self.assertEqual(result["errors"], [])
        return result["snaps"]

    def saved(self, name: str) -> list[tuple]:
        """The fixes sent: (where, the Gujarati, its Gujlish). An empty Gujlish is spelled by the server."""
        self.page(name)
        sent = [r for r in self.results[name]["requests"] if urlsplit(r["url"]).path.endswith("/changes")]
        return [
            (change["segment"], change["start"], change["end"], change["correct"], change["correct_gujlish"])
            for request in sent
            for change in request["body"]["changes"]
        ]

    def boxes(self, snapped: dict) -> tuple:
        return snapped["open"], snapped["gu"], snapped["latin"]

    def test_gujarati_saved_at_once_leaves_its_gujlish_to_the_server(self):
        self.assertEqual(self.saved("gujarati_quick"), [(0, 1, 2, "આપણી", "")])
        for name in ("gujarati_quick_after_a_part", "gujarati_answer_on_its_way", "gujarati_answer_never_came"):
            with self.subTest(name):
                self.assertEqual(self.saved(name), [(0, 1, 2, "આપણી", "")])

    def test_gujarati_typed_and_taken_back_saves_nothing(self):
        self.assertEqual(self.saved("gujarati_typed_then_back"), [])
        self.assertFalse(self.page("gujarati_typed_then_back")["end"]["open"])

    def test_gujarati_saved_unhurried_sends_the_gujlish_shown(self):
        self.assertEqual(self.saved("gujarati_unhurried"), [(0, 1, 2, "આપણી", "aapni")])

    def test_gujlish_saved_at_once_waits_for_its_gujarati(self):
        waiting = self.page("gujlish_quick")["waiting"]
        self.assertEqual((waiting["open"], waiting["sent"]), (True, 0))
        for name in ("gujlish_quick", "gujlish_quick_after_a_part", "gujlish_answer_on_its_way"):
            with self.subTest(name):
                self.assertEqual(self.saved(name), [(0, 1, 2, "આપણી", "aapni")])
                self.assertFalse(self.page(name)["end"]["open"])
        self.assertEqual(self.boxes(self.page("gujlish_quick_after_a_part")["part"]), (True, "આપ", "aap"))

    def test_a_waiting_save_is_dropped_when_you_close_the_fixer_or_type_on(self):
        self.assertEqual(self.saved("gujlish_closed_while_waiting"), [])
        self.assertEqual(self.boxes(self.page("gujlish_closed_while_waiting")["next"]), (True, "મહારાજ", "maharaj"))
        still = self.page("gujlish_typed_on_while_waiting")["open"]
        self.assertEqual((still["open"], still["latin"], still["sent"]), (True, "aapni", 0))
        self.assertEqual(self.saved("gujlish_typed_on_while_waiting"), [(0, 1, 2, "આપણી", "aapni")])

        self.assertEqual(self.page("gujarati_typed_while_waiting")["open"]["sent"], 0)
        self.assertEqual(self.saved("gujarati_typed_while_waiting"), [(0, 1, 2, "આપણી", "aap")])  # both as typed

    def test_a_word_picked_while_a_save_waits_opens_after_it(self):
        name = "next_word_picked_while_waiting"
        self.assertEqual((self.page(name)["waiting"]["sel"]["seg"], self.page(name)["waiting"]["sent"]), (0, 0))
        self.assertEqual(self.saved(name), [(0, 1, 2, "આપણી", "aapni")])
        self.assertEqual(self.boxes(self.page(name)["next"]), (True, "મહારાજ", "maharaj"))
        name = "next_word_picked_in_a_line_that_moves"  # another word is in its place now: it is not opened instead
        self.assertEqual(self.saved(name), [(0, 1, 2, "આપણો સત્સંગ", "aapno satsang")])
        self.assertFalse(self.page(name)["next"]["open"])

    def test_gujlish_whose_gujarati_cannot_be_found_asks_before_saving(self):
        asked = self.page("gujlish_answer_never_came")["asked"]
        self.assertEqual((asked["open"], asked["sent"]), (True, 0))
        self.assertIn("Couldn’t find", asked["error"])
        self.assertEqual(self.saved("gujlish_answer_never_came"), [(0, 1, 2, "આપણે", "aapni")])  # saved as shown

    def test_gujlish_never_looked_up_is_not_saved_unseen(self):
        for name, shown in {
            "gujlish_nothing_offered_quick": (0, 1, 2, "આપણે", "aapnne"),
            "gujlish_too_long_to_look_up": (7, 0, 25, compat.PASSAGE, LONG),
        }.items():
            with self.subTest(name):
                asked = self.page(name)["asked"]
                self.assertEqual((asked["open"], asked["sent"], bool(asked["error"])), (True, 0, True))
                self.assertEqual(self.saved(name), [shown])

    def test_a_save_does_not_wait_for_ever(self):
        snaps = self.page("gujlish_never_answered")
        self.assertEqual([snaps["waiting"]["error"], snaps["waiting"]["sent"]], ["", 0])
        self.assertEqual(
            (snaps["asked"]["open"], snaps["asked"]["sent"], bool(snaps["asked"]["error"])), (True, 0, True)
        )
        late = (*self.boxes(snaps["late"]), snaps["late"]["error"])
        self.assertEqual(late, (True, "આપણી", "aapni", ""))  # the answer still fills the box
        self.assertEqual(self.saved("gujlish_never_answered"), [(0, 1, 2, "આપણી", "aapni")])

    def test_changing_the_words_or_the_choice_drops_a_waiting_save(self):
        self.assertEqual(self.saved("gujlish_word_added_while_waiting"), [])
        self.assertTrue(self.page("gujlish_word_added_while_waiting")["open"]["open"])
        chosen = self.page("spelling_chosen_while_waiting")["chosen"]
        self.assertEqual((*self.boxes(chosen), chosen["error"]), (True, "આપની", "aap", ""))
        self.assertEqual(self.saved("spelling_chosen_while_waiting"), [(0, 1, 2, "આપની", "aap")])

    def test_a_waiting_save_lost_by_leaving_is_told(self):
        snaps = self.page("gujlish_script_switched_while_waiting")
        self.assertEqual([snaps[at]["asked"] for at in ("typing", "waiting", "after it")], [False, True, False])
        self.assertIn("aapni", snaps["after"]["notice"])
        self.assertEqual(snaps["after"]["sent"], 0)
        home = self.page("gujlish_talk_left_while_waiting")["home"]
        self.assertEqual((home["activity"][0]["kind"], "aapni" in home["activity"][0]["detail"]), ("fail", True))
        elsewhere = self.page("gujlish_left_for_another_word_and_cancelled")["after"]
        self.assertEqual(("aapni" in elsewhere["notice"], elsewhere["sent"]), (True, 0))

    def test_a_waiting_save_you_dropped_or_made_again_is_not_told(self):
        self.assertEqual(self.saved("gujarati_typed_and_saved_while_waiting"), [(0, 1, 2, "આપણી", "aap")])
        back = self.page("gujlish_typed_on_and_back_while_waiting")["open"]
        self.assertEqual((back["open"], back["sent"], back["error"]), (True, 0, ""))
        for name in (
            "gujlish_closed_while_waiting",
            "gujlish_typed_on_while_waiting",
            "gujarati_typed_and_saved_while_waiting",
        ):
            self.assertEqual([said for said in self.results[name]["said"] if "wasn’t saved" in said["text"]], [])

    def test_a_word_added_to_untouched_gujarati_joins_it(self):
        self.assertEqual(self.boxes(self.page("gujlish_emptied_then_word_added")["wider"]), (True, "આપણે સત્સંગ", ""))
        self.assertEqual(self.saved("gujlish_emptied_then_word_added"), [])

    def test_a_word_added_to_a_suggestion_starts_from_the_words_heard(self):
        for name in ("suggestion_left_before_its_answer", "suggestion_left_with_its_answer_on_its_way"):
            with self.subTest(name):
                wider = self.page(name)["wider"]
                self.assertEqual(self.boxes(wider), (True, "ગુરુજી બોલ્યા સત્સંગ", "guruji bolya satsang"))

    def test_gujlish_with_nothing_offered_keeps_the_gujarati_as_heard(self):
        self.assertEqual(self.boxes(self.page("gujlish_nothing_offered")["typed"]), (True, "આપણે", "aapnne"))
        self.assertEqual(self.saved("gujlish_nothing_offered"), [(0, 1, 2, "આપણે", "aapnne")])

    def test_a_word_added_beside_a_typed_fix_leaves_both_boxes(self):
        for name in ("word_added_after_typing_gujarati", "word_added_after_typing_gujlish"):
            with self.subTest(name):
                self.assertEqual(self.boxes(self.page(name)["wider"]), (True, "આપણો સત્સંગ", "aapno satsang"))
                self.assertEqual(self.saved(name), [(0, 1, 3, "આપણો સત્સંગ", "aapno satsang")])

    def test_a_suggestion_changed_by_hand_drops_the_suggested_gujlish(self):
        self.assertEqual(self.page("suggestion_changed")["typed"]["latin"], "satsangi")
        self.assertEqual(self.saved("suggestion_changed"), [(6, 2, 3, "સત્સંગી", "satsangi")])
        self.assertEqual(self.saved("suggestion_changed_quick"), [(6, 2, 3, "સત્સંગી", "")])

    def test_another_word_opens_as_heard(self):
        """Nothing asked for the word before fills it."""
        for name in ("another_word_opened", "gujarati_answer_on_its_way"):
            with self.subTest(name):
                self.assertEqual(self.boxes(self.page(name)["next"]), (True, "મહારાજ", "maharaj"))
        self.assertEqual(self.saved("another_word_opened"), [])
        self.assertEqual(self.boxes(self.page("next_word_spelled_the_same")["next"]), (True, "સત્સંગ", "satsang"))


if __name__ == "__main__":
    unittest.main()
