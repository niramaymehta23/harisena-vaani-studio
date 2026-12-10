"""Undo on the page: the latest change goes back at once and is saved like any other, one press after another; and the
sound of the chosen words is fetched as the fixer opens. The page runs as in tests/test_page_fixes.py; here the fake
server also keeps each change's history, as web/undo.py does, and answers ▶ with a sound."""

import json
import shutil
import subprocess
import unittest

from tests import test_page_fixer_compat as compat
from tests.test_page_fixer_compat import DISMISS, GU, pick, press, snap, type_in
from tests.test_page_fixes import (
    ELSEWHERE,
    FIX_APNI,
    FIX_EVERYWHERE,
    FIX_MAHARAJ,
    TRANSLITERATE,
    answer,
    harness,
    hold,
    horizon,
    release,
    run,
    server_edit,
    swap,
)

NEWER = "A newer fix was made since. Undo that one first."
HISTORY = r"""
  const NEWER = 'A newer fix was made since. Undo that one first.';
  const changes = [], clone = value => JSON.parse(JSON.stringify(value));
  const lineNow = n => clone({ segment: n, text: talk.segments[n].text, fixes: talk.segments[n].fixes || [], suggestions: talk.segments[n].suggestions || [], gujlish: talk.gujlish_tokens[n] });
  function makeChange(item, changed, held) {
    const at = changes.findIndex(entry => entry.id === item.id), known = changes[at];
    if (item.kind !== 'undo') {
      if (known) { for (const line of known.lines) changed.add(line.segment); return known.result; }
      const before = talk.segments.map((_, n) => lineNow(n)), mine = new Set(), result = changeLines(item, mine, held);
      for (const n of mine) changed.add(n);
      if (result.ok) changes.push({ id: item.id, kind: item.kind, segment: item.segment, start: item.start, heard: item.heard || '', correct: item.correct || '', remembered: Boolean(item.remember), result, lines: [...mine].map(n => before[n]) });
      return result;
    }
    if (!known) return { ok: true, undone: true };
    if (at < changes.length - 1) { for (const line of known.lines) held.add(line.segment); return { ok: false, error: NEWER }; }
    changes.pop(); rev++;
    for (const { segment, gujlish, ...line } of known.lines) { Object.assign(talk.segments[segment], line); talk.gujlish_tokens[segment] = gujlish; changed.add(segment); }
    return { ok: true, undone: true };
  }
"""
KEYS = r"""  else if (kind === 'undo') {  // Cmd+Z, as a browser sends it: to the focused element, or else the page
    const target = page.doc.activeElement || page.doc.body;
    const event = new page.events.Event_('keydown', { bubbles: true, cancelable: true });
    Object.assign(event, { key: 'z', code: 'KeyZ', metaKey: true, ctrlKey: false, shiftKey: false, altKey: false });
    target.dispatchEvent(event);
  }
  else throw new Error(`unknown step ${kind}`);"""


def page_harness() -> str:
    text = harness()
    text = swap(text, "  function makeChange(item, changed, held) {", "  function changeLines(item, changed, held) {")
    text = swap(
        text,
        "const items = body && body.changes;",
        "const ids = (body && body.ids) || [], items = body && body.changes && body.changes.map((item, i) => ({ id: ids[i], ...item }));",
    )
    text = swap(text, "  const stages = { gujlish:", HISTORY.lstrip("\n") + "  const stages = { gujlish:")
    text = swap(
        text, "    gujlish: { ...stages.gujlish },\n", "    gujlish: { ...stages.gujlish }, undo: changes.slice(-2),\n"
    )
    text = swap(text, "return [200, { results, lines, rev: String(rev) }];", "return [200, { results, lines, rev: String(rev), undo: changes.slice(-2) }];")  # fmt: skip
    text = swap(
        text,
        "    return [404, { error: 'Not found.' }];\n  }\n",
        "    if (path === `${talkPath}/word-audio`) return [url.searchParams.has('ahead') && url.searchParams.get('segment') === '2' ? 204 : 200, {}];\n    return [404, { error: 'Not found.' }];\n  }\n",
    )
    text = swap(
        text,
        "  return { ...screen(page),\n",
        "  const undo = $('undo-button');\n  return { ...screen(page), undo: visible(undo) ? undo.title : null,\n"
        "    sounds: page.requests.filter(r => /word-audio/.test(r.url)).map(r => r.url.split('?')[1]),\n"
        "    posted: page.requests.filter(r => /changes$/.test(r.url)).map(r => r.body.changes.map(c => c.kind).join(' ')),\n",
    )
    return swap(text, "  else throw new Error(`unknown step ${kind}`);", KEYS)


UNDO, BUTTON, PLAY = ["undo"], press("undo-button"), press("ed-play")
UNDO_ELSEWHERE = run(
    "const { id } = current.undo.at(-1); postJson(`/api/jobs/${jobId}/changes`, { changes: [{ kind: 'undo', id }] })"
)
FIX_AGAIN = [pick(0, 1), type_in(GU, "આપણા"), press("ed-save")]  # the word FIX_APNI fixed, another way
SCENARIOS = {
    "at_once": [snap("before"), hold("save"), *FIX_EVERYWHERE, release("save"), snap("fixed"), hold("save"), UNDO, snap("undone"), release("save"), snap("saved")],
    "before_the_fix_is_saved": [snap("before"), hold("save"), *FIX_APNI, UNDO, snap("undone"), release("save"), snap("saved")],
    "one_after_another": [*FIX_APNI, *FIX_MAHARAJ, pick(6, 2), DISMISS, snap("made"), UNDO, snap("one"), BUTTON, BUTTON, snap("all"), UNDO, snap("more")],
    "while_typing": [*FIX_APNI, pick(5, 2), type_in(GU, "મહારાજે"), UNDO, snap("typing")],
    "lost_answer": [*FIX_APNI, answer("save", "lost"), UNDO],
    "lost_then_fixed_again": [*FIX_APNI, horizon(500), answer("save", "lost"), UNDO, *FIX_AGAIN, snap("waiting"), horizon(60000)],
    "undone_elsewhere": [snap("before"), *FIX_APNI, UNDO_ELSEWHERE, server_edit(3, "બીજી વાત.", "biji vaat."), snap("there"), UNDO],
    "refused_fix": [server_edit(0, ELSEWHERE, "aaje aapne badha satsang karishu."), hold("save"), *FIX_APNI, UNDO, release("save")],
    "another_tab": [*FIX_APNI, run("postJson(`/api/jobs/${jobId}/changes`, { changes: [{ kind: 'fix', id: 'elsewhere', segment: 5, start: 2, end: 3, heard: 'મહારાજ', correct: 'મહારાજે' }] })"), UNDO],
    "sound": [pick(0, 1), snap("open"), PLAY, snap("played"), press("ed-more-toggle"), press("ed-right"), snap("wider")],
    "sound_found_later": [pick(2, 1), snap("open"), PLAY, snap("played"), PLAY, PLAY, snap("again")],
    "sound_pressed_at_once": [pick(2, 1), run("dropSound(); askSound(true); askSound()"), snap("pressed")],
    "sound_asked_before_the_fix_is_saved": [horizon(700), hold("save"), *FIX_APNI, pick(0, 2), PLAY, snap("saving"), release("save"), PLAY, PLAY, snap("saved")],
    "sound_waits_for_the_fix": [horizon(700), hold("save"), *FIX_APNI, pick(0, 2), snap("saving"), release("save"), horizon(3000), snap("saved")],
}  # fmt: skip


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PageUndoTest(unittest.TestCase):
    maxDiff = None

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
        result = self.results[name]
        if result["failed"]:
            self.fail(f"{name} could not be played: {result['failed']} · page errors: {result['errors']}")
        self.assertEqual(result["errors"], [])
        return result["snaps"]

    def said(self, name: str, where: str) -> list[str]:
        """What the fix note or the notice line said, in order: both go blank after a while."""
        return [entry["text"] for entry in self.results[name]["said"] if entry["where"] == where]

    def same_talk(self, one: dict, other: dict):
        for key in ("lines", "gujlish", "suggested"):
            self.assertEqual(one[key], other[key], key)

    def test_an_undo_shows_at_once_and_is_saved(self):
        page = self.page("at_once")
        self.assertIsNone(page["before"]["undo"])  # nothing to undo: no button
        self.assertIn("“સત્સંગ” → “સત્સંગમાં”", page["fixed"]["undo"])
        self.assertNotEqual(page["fixed"]["lines"], page["before"]["lines"])
        self.same_talk(page["undone"], page["before"])  # before the server answers
        self.same_talk(page["saved"], page["before"])
        self.assertEqual(page["saved"]["posted"], ["fix", "undo"])
        self.assertEqual(self.said("at_once", "edit-note")[-1], "Undone · “સત્સંગ” is back")
        self.assertIsNone(page["saved"]["undo"])

    def test_a_fix_still_being_saved_can_be_undone(self):
        page = self.page("before_the_fix_is_saved")
        self.same_talk(page["undone"], page["before"])
        self.same_talk(page["saved"], page["before"])
        self.assertEqual(page["end"]["posted"], ["fix", "undo"])

    def test_undoing_goes_back_one_change_at_a_time(self):
        page = self.page("one_after_another")
        self.assertEqual(page["made"]["suggested"]["6"], [0, 1])
        self.assertEqual(page["one"]["suggested"]["6"], [0, 1, 2])  # the suggestion is back
        self.assertIn("મહારાજે", page["one"]["lines"]["5"])
        self.assertIn("મહારાજ", page["all"]["lines"]["5"])
        self.assertNotIn("મહારાજે", page["all"]["lines"]["5"])
        self.assertIn("આપણે", page["all"]["lines"]["0"])  # further back than the server's first list went
        self.assertEqual(page["all"]["posted"], page["more"]["posted"])  # nothing left: nothing sent

    def test_while_typing_the_keys_undo_the_typing(self):
        shown = self.page("while_typing")["typing"]
        self.assertIn("આપણી", shown["lines"]["0"])
        self.assertEqual(shown["posted"], ["fix"])

    def test_after_a_lost_answer_it_is_undone_once(self):
        end = self.page("lost_answer")["end"]
        self.assertIn("આપણે", end["lines"]["0"])
        self.assertEqual(end["posted"], ["fix", "undo", "undo"])
        self.assertEqual(self.said("lost_answer", "run-notice"), [])

    def test_a_word_undone_and_fixed_again_is_saved_though_the_undos_answer_was_lost(self):
        page = self.page("lost_then_fixed_again")
        self.assertEqual(page["waiting"]["posted"], ["fix", "undo"])
        self.assertEqual(page["end"]["posted"], ["fix", "undo", "undo", "fix"])
        self.assertIn("આપણા", page["end"]["lines"]["0"])
        self.assertEqual(self.said("lost_then_fixed_again", "run-notice"), [])

    def test_a_fix_undone_on_another_device_does_not_come_back(self):
        page = self.page("undone_elsewhere")
        self.assertIn("આપણી", page["there"]["lines"]["0"])  # this page doesn't know yet
        expected = {**page["before"]["lines"], "3": "બીજી વાત."}  # what else changed there shows too
        self.assertEqual(page["end"]["lines"], expected)
        self.assertIsNone(page["end"]["undo"])

    def test_undoing_a_fix_the_server_refused_says_so_once(self):
        end = self.page("refused_fix")["end"]
        self.assertEqual(end["lines"]["0"], ELSEWHERE)
        (told,) = self.said("refused_fix", "run-notice")
        self.assertEqual(told.count("Couldn’t"), 1)

    def test_a_newer_fix_from_another_tab_is_not_undone(self):
        end = self.page("another_tab")["end"]
        self.assertIn("આપણી", end["lines"]["0"])
        self.assertEqual(self.said("another_tab", "run-notice"), [f"Couldn’t undo “આપણે” → “આપણી”: {NEWER}"])

    def test_the_sound_is_fetched_as_the_fixer_opens(self):
        page = self.page("sound")
        self.assertEqual(page["open"]["sounds"], ["segment=0&start=1&end=2&ahead=1"])
        self.assertEqual(page["played"]["sounds"], page["open"]["sounds"])  # played from what was fetched
        self.assertEqual(page["wider"]["sounds"], [*page["open"]["sounds"], "segment=0&start=1&end=3&ahead=1"])

    def test_a_sound_not_ready_is_found_when_it_is_played(self):
        """A talk from before the GPU job timed the words: opening the fixer keeps no server busy."""
        page = self.page("sound_found_later")
        self.assertEqual(page["open"]["sounds"], ["segment=2&start=1&end=2&ahead=1"])
        self.assertEqual(page["played"]["sounds"], [*page["open"]["sounds"], "segment=2&start=1&end=2"])
        self.assertEqual(page["again"]["sounds"], page["played"]["sounds"])  # kept from then on

    def test_play_pressed_before_the_page_knows_whether_the_sound_is_ready(self):
        sounds = self.page("sound_pressed_at_once")["pressed"]["sounds"]
        self.assertEqual(sounds[-2:], ["segment=2&start=1&end=2&ahead=1", "segment=2&start=1&end=2"])

    def test_a_sound_asked_for_before_the_fix_was_saved_is_asked_for_again(self):
        """The server's line may have had other words there."""
        page = self.page("sound_asked_before_the_fix_is_saved")
        mine = "segment=0&start=2&end=3"
        self.assertEqual([sound for sound in page["saving"]["sounds"] if sound.startswith(mine)], [mine])
        self.assertEqual(len([sound for sound in page["saved"]["sounds"] if sound.startswith(mine)]), 2)

    def test_the_sound_waits_until_the_fixes_are_saved(self):
        page = self.page("sound_waits_for_the_fix")
        self.assertNotIn("segment=0&start=2&end=3&ahead=1", page["saving"]["sounds"])
        self.assertIn("segment=0&start=2&end=3&ahead=1", page["saved"]["sounds"])


if __name__ == "__main__":
    unittest.main()
