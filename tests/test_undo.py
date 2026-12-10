"""Undoing word fixes: the latest change first, then the one before it, also after a restart; every line back exactly as
it was; and what the change taught the dictionary gone with it, unless another fix taught the same."""

import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.helpers import DeferredExecutor, stop_search_at_end
from tests.test_web_changes import DISMISS, FIX_ALL, FIX_ONE, LocalTalk
from transcriber.speech.dictionary import MAX_EXAMPLES, forget, reject, remember, set_mode, unlearn
from web.server import create_app
from web.undo import for_page

NEWER = "A newer fix was made since. Undo that one first."
MOVED = "Its line has changed since."


def named(change: dict, name: str, **more) -> dict:
    return {**change, "id": name * 8, **more}


def undo(name: str) -> dict:
    return {"kind": "undo", "id": name * 8}


class TestUndo(LocalTalk):
    def talk(self) -> dict:
        return self.client.get(f"/api/jobs/{self.job_id}").json

    def whole(self) -> tuple[dict, dict]:
        """The talk's files and the dictionary, all of it."""
        return self.talk_files(), json.loads((self.root / "dictionary.json").read_text(encoding="utf-8"))

    def ok(self, *items):
        response = self.changes(*items)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(all(result["ok"] for result in response.json["results"]), response.json["results"])
        return response.json

    def test_each_undo_takes_back_the_change_before_it(self):
        self.ok(named(FIX_ONE, "0", correct="વાત!", remember=True))  # writes every file, as later saves do
        states = [self.whole()]
        for change in (named(FIX_ALL, "a"), named(DISMISS, "b"), named(FIX_ONE, "c", heard="વાત!")):
            self.ok(change)
            states.append(self.whole())
        states.pop()
        for name in "cba":
            answer = self.ok(undo(name))
            self.assertEqual(answer["results"], [{"ok": True, "undone": True}])
            self.assertEqual(self.whole(), states.pop(), name)
        self.assertEqual([entry["id"] for entry in answer["undo"]], ["0" * 8])

    def test_the_lines_come_back_with_their_marks_and_gujlish(self):
        before = self.talk()
        self.ok(named(FIX_ALL, "a"))
        answer = self.ok(undo("a"))
        after = self.talk()
        for key in ("segments", "gujlish_tokens", "text", "gujlish_text", "undo"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual([line["segment"] for line in answer["lines"]], [0, 1])
        self.assertEqual(answer["lines"][1]["suggestions"], before["segments"][1]["suggestions"])

    def test_a_restart_forgets_no_change(self):
        for name in "abcdefghijkl":
            heard = self.talk()["segments"][2]["text"].split()[0]
            self.ok(named(FIX_ONE, name, start=0, end=1, heard=heard, correct=name))
        self.app = create_app(executor=DeferredExecutor())
        stop_search_at_end(self, self.app)
        self.client = self.app.test_client()
        self.client.get("/api/history")
        shown = self.talk()["undo"]
        self.assertEqual([entry["id"][0] for entry in shown], list("cdefghijkl"))  # the latest ten, the next one last
        self.assertEqual(
            {key: shown[-1][key] for key in ("kind", "segment", "start", "heard", "correct", "remembered")},
            {"kind": "fix", "segment": 2, "start": 0, "heard": "k", "correct": "l", "remembered": False},
        )
        for name in reversed("abcdefghijkl"):
            answer = self.ok(undo(name))
        self.assertEqual(answer["undo"], [])
        self.assertEqual(self.talk()["segments"][2]["text"], "આજે વાત")

    def test_only_the_latest_change_can_be_undone(self):
        self.ok(named(FIX_ALL, "a"), named(FIX_ONE, "b"))
        before = self.whole()
        response = self.changes(undo("a"), named(FIX_ALL, "c", heard="સુરેશ", correct="રમેશ"))
        self.assertEqual(response.json["results"][0], {"ok": False, "error": NEWER})
        self.assertFalse(response.json["results"][1]["ok"])  # made on top of it
        self.assertEqual(self.whole(), before)

    def test_undone_twice_is_undone_once(self):
        """An answer that got lost: the page sends the same changes again."""
        self.ok(named(FIX_ONE, "a"))
        before = self.whole()
        self.ok(named(FIX_ALL, "b"))
        for _ in range(2):
            self.assertEqual(self.ok(undo("b"))["results"], [{"ok": True, "undone": True}])
            self.assertEqual(self.whole()[0]["talk.flex.json"], before[0]["talk.flex.json"])
            self.assertEqual(self.whole()[1]["corrections"], before[1]["corrections"])
        again = self.ok(named(FIX_ONE, "a"))  # made already, and so not made again
        self.assertEqual(again["results"], [{"ok": True, "replaced": 1, "remembered": False}])
        self.assertEqual([line["segment"] for line in again["lines"]], [2])
        self.assertEqual([entry["id"][0] for entry in again["undo"]], ["a"])

    def test_a_fix_and_its_undo_can_be_saved_together(self):
        before = self.whole()[1]["corrections"]
        answer = self.ok(named(FIX_ALL, "a"), undo("a"), named(FIX_ONE, "b"))
        self.assertEqual([entry["id"][0] for entry in answer["undo"]], ["b"])
        self.assertEqual(self.whole()[1]["corrections"], before)
        self.assertEqual(self.talk()["segments"][0]["text"], "સુરેસ આવ્યો, સુરેસ!")

    def test_a_line_changed_behind_its_back_is_left_alone(self):
        self.ok(named(FIX_ALL, "a"), named(FIX_ONE, "b"))
        path = self.run_dir / "talk.flex.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["segments"][2]["text"] = "કાલે બીજી વાત"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        response = self.changes(undo("b"))
        self.assertEqual(response.json["results"], [{"ok": False, "error": MOVED}])
        self.assertEqual(self.talk()["segments"][2]["text"], "કાલે બીજી વાત")
        self.ok(undo("a"))  # the ones before it can still be

    def test_a_save_that_failed_partway_is_no_change_to_undo(self):
        self.ok(named(FIX_ONE, "a"))
        with (
            patch("transcriber.speech.edits.write_json", side_effect=OSError("storage unreachable")),
            patch.object(self.app.logger, "error"),
        ):
            self.assertEqual(self.changes(named(FIX_ALL, "b")).status_code, 500)
        self.assertEqual([entry["id"][0] for entry in self.talk()["undo"]], ["a"])
        self.ok(undo("a"))

    def test_undos_the_history_missed_are_not_asked_for_again(self):
        self.ok(named(DISMISS, "a"))
        self.ok(named(FIX_ONE, "b"), named(FIX_ONE, "c", heard=FIX_ONE["correct"], correct="વાર્તાઓ"))
        with (
            patch("web.undo.write_json", side_effect=OSError("storage unreachable")),
            patch.object(self.app.logger, "error"),
        ):
            self.assertEqual(self.changes(undo("c"), undo("b")).status_code, 500)  # the transcript is written by then
        self.ok(undo("a"))
        self.assertEqual(self.talk()["undo"], [])

    def test_a_fix_whose_history_was_not_saved_is_not_made(self):
        """In the transcript but not in the history, it could not be undone, nor could the one before it in its line."""
        self.ok(named(FIX_ONE, "a"))
        before = self.whole()
        with (
            patch("web.undo.write_json", side_effect=OSError("storage unreachable")),
            patch.object(self.app.logger, "error"),
        ):
            again = named(FIX_ONE, "b", heard=FIX_ONE["correct"], correct="વાર્તાઓ", remember=True)
            self.assertEqual(self.changes(again).status_code, 500)
        self.assertEqual(self.whole(), before)
        self.ok(undo("a"))
        self.assertEqual(self.talk()["segments"][2]["text"], "આજે વાત")

    def test_an_undo_that_was_not_all_saved_leaves_no_rule_behind(self):
        rules = self.whole()[1]["corrections"]
        for failing in ("web.fixes.save_dictionary", "transcriber.speech.edits.write_json", "web.undo.write_json"):
            with self.subTest(failing=failing):
                self.ok(named(FIX_ALL, "a"))
                self.assertNotEqual(self.whole()[1]["corrections"], rules)
                with (
                    patch(failing, side_effect=OSError("storage unreachable")),
                    patch.object(self.app.logger, "error"),
                ):
                    self.assertEqual(self.changes(undo("a")).status_code, 500)
                left = self.talk()["undo"]
                self.assertEqual(len(left), 0 if failing == "web.undo.write_json" else 1)  # else it can be undone again
                if left:
                    self.ok(undo("a"))
                self.assertEqual(self.whole()[1]["corrections"], rules)
                self.assertEqual(self.talk()["segments"][0]["text"], "સુરેસ આવ્યો, સુરેસ!")
                self.run_dir.joinpath(".talk.flex.fixes.json").unlink(missing_ok=True)

    def test_a_fix_undone_meanwhile_is_not_made_again(self):
        """Its answer was lost on the phone, it was undone on the laptop, and the phone sends it once more."""
        self.ok(named(FIX_ALL, "a"))
        self.ok(undo("a"))
        before = self.whole()
        answer = self.ok(named(FIX_ALL, "a"))
        self.assertEqual(self.whole(), before)
        self.assertEqual([line["segment"] for line in answer["lines"]], [0, 1])  # as they are: the page is put right
        self.assertEqual(answer["lines"][0]["text"], "સુરેસ આવ્યો, સુરેસ!")
        self.assertEqual(answer["undo"], [])

    def test_an_undo_sent_again_answers_as_it_did_with_the_lines(self):
        self.ok(named(FIX_ONE, "a"))
        self.assertEqual([line["text"] for line in self.ok(undo("a"))["lines"]], ["આજે વાત"])
        self.assertEqual([line["text"] for line in self.ok(undo("a"))["lines"]], ["આજે વાત"])
        self.ok(named(FIX_ONE, "b"))
        path = self.run_dir / "talk.flex.json"
        path.write_text(path.read_text(encoding="utf-8").replace("આજે", "કાલે"), encoding="utf-8")
        for _ in range(2):
            answer = self.changes(undo("b")).json
            self.assertEqual(answer["results"], [{"ok": False, "error": MOVED}])
            self.assertEqual(len(answer["lines"]), 1)

    def test_a_damaged_history_is_set_aside(self):
        path = self.run_dir / ".talk.flex.fixes.json"
        self.ok(named(FIX_ONE, "a"), undo("a"))
        for damaged in (b'{"changes": [', '{"changes": "આ'.encode()[:-1], b"[]"):
            with self.subTest(damaged=damaged):
                path.write_bytes(damaged)
                self.app.extensions["asr_site"].views.forget(str(self.run_dir))
                with patch("builtins.print"):
                    self.assertEqual(self.talk()["undo"], [])  # the talk still opens
                self.assertEqual(path.with_name(".talk.flex.fixes.json.damaged").read_bytes(), damaged)
                self.ok(named(FIX_ONE, "b"), undo("b"))

    def test_the_page_gets_the_latest_changes_without_every_line_of_them(self):
        """Fixes made everywhere can each touch most of a talk, and the page gets its changes with every answer."""

        def entry(name, lines):
            line = {"text": "", "fixes": [], "suggestions": [], "gujlish": None, "now": ""}
            lines = [{"segment": n, **line} for n in range(lines)]
            rest = {"kind": "fix", "segment": 0, "start": 0, "heard": "", "correct": "", "remembered": False}
            return {"id": name, **rest, "lines": lines}

        def shown(*sizes):
            return [change["id"] for change in for_page({"changes": [entry(n, size) for n, size in enumerate(sizes)]})]

        self.assertEqual(shown(60, 60, 30, 10), [1, 2, 3])
        self.assertEqual(shown(5, 500), [1])
        self.assertEqual(shown(*[1] * 12), list(range(2, 12)))

    def test_a_fix_whose_lesson_was_not_saved_can_be_undone(self):
        self.ok(named(FIX_ONE, "a", remember=True))
        states = [self.whole()]
        with (
            patch("web.fixes.save_dictionary", side_effect=OSError("storage unreachable")),
            patch.object(self.app.logger, "error"),
        ):
            self.assertEqual(self.changes(named(FIX_ALL, "b")).status_code, 500)
        self.ok(undo("b"))
        self.assertEqual(self.whole(), states[0])

    def test_a_history_that_cannot_be_read_is_not_started_again(self):
        self.ok(named(FIX_ONE, "a"))
        real = Path.read_text

        def read_text(path, *args, **kwargs):
            if path.name.endswith(".fixes.json"):
                raise OSError("storage unreachable")
            return real(path, *args, **kwargs)

        with patch.object(Path, "read_text", read_text), patch.object(self.app.logger, "error"):
            self.assertEqual(self.changes(named(FIX_ALL, "b")).status_code, 500)
        self.assertEqual([entry["id"][0] for entry in self.talk()["undo"]], ["a"])

    def test_undo_waits_while_the_gujlish_is_written(self):
        self.ok(named(FIX_ONE, "a"))
        self.app.extensions["asr_jobs"][self.job_id]["gujlish"] = {"status": "running"}
        self.assertEqual(self.changes(undo("a")).status_code, 503)

    def test_gujlish_written_since_is_kept_in_step(self):
        (self.run_dir / "talk.flex.gujlish.json").rename(self.root / "none.json")
        self.ok(named(FIX_ONE, "a"))
        segments = [{"start": 0, "end": 1, "tokens": line} for line in (["a", "b", "c"], ["d", "e"], ["aaje", "katha"])]
        data = {"kind": "gujlish", "engine": "indicxlit", "segments": segments}
        (self.run_dir / "talk.flex.gujlish.json").write_text(json.dumps(data), encoding="utf-8")
        answer = self.ok(undo("a"))
        self.assertEqual([len(line["gujlish"]) for line in answer["lines"]], [2])
        self.assertEqual(len(self.talk()["gujlish_tokens"][2]), 2)

    def test_names_that_are_not_names_are_refused(self):
        for name in (None, "", "x" * 65, "../a", 5):
            with self.subTest(name=name):
                (result,) = self.changes({"kind": "undo", "id": name}).json["results"]
                self.assertEqual(result, {"ok": False, "error": "Choose the fix to undo."})

    def test_an_undone_fix_leaves_no_clip(self):
        self.use_recording()

        def save_clip(source, start, end, target):
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(b"ogg")
            return True

        with patch("web.fixes.save_clip", side_effect=save_clip):
            self.ok(named(FIX_ALL, "a"))
            self.assertEqual(self.clips(1), 1)
            self.ok(undo("a"))
        self.assertEqual(self.clips(0), 0)

    def use_recording(self):
        recording = self.root / "recordings" / "talk.wav"
        recording.parent.mkdir(exist_ok=True)
        recording.write_bytes(b"RIFF")
        self.app.extensions["asr_jobs"][self.job_id]["source"] = str(recording)

    def clips(self, count: int) -> int:
        """How many clips there are, once there are `count` (they are cut in the background)."""
        end = time.monotonic() + 5
        while True:
            found = len(list((self.root / "dictionary-clips").glob("*.ogg")))
            if found == count or time.monotonic() > end:
                return found
            time.sleep(0.01)


class TestUnlearn(unittest.TestCase):
    """What a fix taught goes; what another fix taught, or you set in the dictionary list, stays."""

    def setUp(self):
        self.data = {"corrections": [], "gujlish": {}}
        self.count = 0

    def teach(self, correct="સુરેશ", latin="Suresh", heard="સુરેસ", always=False) -> str:
        """Make a fix; its id."""
        self.count += 1
        example = {"run": "r", "start": self.count, "context": heard}
        remember(self.data, heard, correct, "sures", latin, example, always, fix=f"fix-{self.count}")
        return f"fix-{self.count}"

    def undo(self, *fixes):
        for fix in fixes:
            unlearn(self.data, fix, [])

    def rule(self) -> tuple:
        (rule,) = self.data["corrections"]
        return rule["correct"], rule["correct_gujlish"], rule["mode"]

    def test_the_only_fix_takes_its_rule_and_spelling_along(self):
        self.undo(self.teach())
        self.assertEqual(self.data, {"corrections": [], "gujlish": {}})

    def test_taught_twice_it_stays_until_both_are_undone(self):
        for order in ((0, 1), (1, 0)):
            with self.subTest(order=order):
                self.setUp()
                fixes = [self.teach(), self.teach()]
                self.undo(fixes[order[0]])
                self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "ask"))
                self.assertEqual(len(self.data["corrections"][0]["examples"]), 1)
                self.assertEqual(self.data["gujlish"], {"સુરેશ": "Suresh"})
                self.undo(fixes[order[1]])
                self.assertEqual(self.data, {"corrections": [], "gujlish": {}})

    def test_however_often_it_was_taught_the_last_undo_takes_it_along(self):
        """More often than it keeps examples."""
        fixes = [self.teach() for _ in range(MAX_EXAMPLES + 2)]
        self.undo(*reversed(fixes[1:]))
        self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "ask"))
        self.undo(fixes[0])
        self.assertEqual(self.data, {"corrections": [], "gujlish": {}})

    def test_the_rule_goes_back_to_what_it_was(self):
        self.teach()
        fix = self.teach("રમેશ", "Ramesh", always=True)
        self.assertEqual(self.rule(), ("રમેશ", "Ramesh", "always"))
        self.undo(fix)
        self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "ask"))
        self.assertEqual(self.data["gujlish"], {"સુરેશ": "Suresh"})

    def test_a_later_fix_has_the_last_word(self):
        first = self.teach()
        self.teach("સુરેશ", "Sureshbhai")
        self.undo(first)
        self.assertEqual(self.data["gujlish"], {"સુરેશ": "Sureshbhai"})
        self.assertEqual(self.rule(), ("સુરેશ", "Sureshbhai", "ask"))

    def test_fixes_undone_out_of_order_leave_what_the_others_taught(self):
        """As when they were made in several talks, each with its own history."""
        fixes = [self.teach("સુરેશ", "Suresh"), self.teach("રમેશ", "Ramesh"), self.teach("મહેશ", "Mahesh")]
        self.undo(fixes[1], fixes[2])
        self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "ask"))
        self.assertEqual(self.data["gujlish"], {"સુરેશ": "Suresh"})

    def test_fixing_without_asking_ends_with_the_fix_that_asked_for_it(self):
        fix = self.teach(always=True)
        self.teach()
        self.undo(fix)
        self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "ask"))

    def test_the_mode_you_set_in_the_list_stays(self):
        self.teach()
        fix = self.teach("રમેશ", "Ramesh")
        (rule,) = self.data["corrections"]
        self.assertTrue(set_mode(self.data, rule["id"], "always"))
        self.undo(fix)
        self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "always"))
        set_mode(self.data, rule["id"], "ask")
        self.undo(self.teach("રમેશ", "Ramesh", always=True))
        self.assertEqual(self.rule(), ("સુરેશ", "Suresh", "ask"))

    def test_a_dictionary_from_before_undo_stays_as_it_was(self):
        """It says nothing of which fix taught what, and an old correction may have no example."""
        rule = {"id": "r1", "heard": "સુરેસ", "correct": "સુરેશ", "correct_gujlish": "Suresh", "mode": "always"}
        before = {"corrections": [{**rule, "examples": []}], "gujlish": {"સુરેશ": "Suresh"}}
        self.data = json.loads(json.dumps(before))
        fixes = [self.teach("રમેશ", "Ramesh"), self.teach(), self.teach("સુરેશ", "Sureshbhai")]
        self.undo(*fixes)
        self.assertEqual(self.data, before)

    def test_undone_twice_is_undone_once(self):
        self.teach()
        fix = self.teach()
        self.undo(fix)
        once = json.dumps(self.data)
        self.undo(fix, "a fix whose lesson was never saved")
        self.assertEqual(json.dumps(self.data), once)

    def test_a_dismissal_is_taken_back_alone(self):
        self.teach()
        (rule,) = self.data["corrections"]
        before = json.dumps(self.data)
        reject(self.data, rule["id"], {"run": "r", "start": 1, "clip": "no.ogg"}, fix="dismissal")
        dropped: list[str] = []
        unlearn(self.data, "dismissal", dropped)
        self.assertEqual((json.dumps(self.data), dropped), (before, ["no.ogg"]))

    def test_what_you_removed_from_the_list_stays_removed(self):
        fix = self.teach()
        (rule,) = self.data["corrections"]
        with patch("transcriber.files.storage.DATA", Path("/nowhere")):
            self.assertTrue(forget(self.data, correction=rule["id"]) and forget(self.data, gujlish="સુરેશ"))
        self.undo(fix)
        self.assertEqual(self.data, {"corrections": [], "gujlish": {}})


if __name__ == "__main__":
    unittest.main()
