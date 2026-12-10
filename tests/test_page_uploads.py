"""Adding several recordings at once. The page runs as in tests/test_page_fixes.py: all of web/static/app.js in Node, in a
page built from web/templates/index.html, with fake timers. Here the fake server also takes recordings, and a fake
storage bucket holds what is sent to it until the scenario says it arrived, was cut off or can't be reached."""

import json
import shutil
import subprocess
import unittest

from tests import test_page_fixer_compat as compat
from tests.test_page_fixer_compat import press, snap
from tests.test_page_fixes import harness, horizon, leave, run, swap

REASON = "This recording is 2 h 21 min long, and recordings up to 90 minutes are accepted here."

# ---- The site and the bucket, as far as adding a recording goes ----
WORLD = r"""
  const site = { jobs: [], sessions: {}, stored: [], refuse: {}, opened: 0, bucketOff: false, signedOut: false, holdStart: false, starting: [] };
  const bucket = { hold: false, held: [], sent: [], unreachable: 0 };  // sent: each PUT's file, range and session
  class FormData_ { constructor() { this.fields = {}; } append(k, v) { this.fields[k] = v; } delete(k) { delete this.fields[k]; } get(k) { return this.fields[k] ?? null; } toJSON() { return this.fields; } }
  class XHR_ {
    constructor() { this.upload = {}; this.status = 0; this.headers = {}; }
    open(method, url) { this.method = method; this.url = url; }
    setRequestHeader(name, value) { this.headers[name.toLowerCase()] = value; }
    abort() { this.aborted = true; bucket.held = bucket.held.filter(xhr => xhr !== this); if (this.onabort) this.onabort(); }
    send(blob) {
      const session = site.sessions[this.url];
      this.session = session; this.blob = blob;
      bucket.sent.push({ method: this.method, name: session.name, range: this.headers['content-range'] || null, bytes: blob.size });
      if (bucket.unreachable) { bucket.unreachable--; setTimeoutF(() => this.onerror(), 0); return; }
      if (bucket.hold) bucket.held.push(this); else setTimeoutF(() => this.arrive(), 0);
    }
    arrive() { bucket.held = bucket.held.filter(xhr => xhr !== this); this.session.received = this.session.size; this.status = 200; this.onload(); }
    progress(bytes) { this.upload.onprogress({ loaded: bytes, total: this.blob.size, lengthComputable: true }); }
    cut(received) { bucket.held = bucket.held.filter(xhr => xhr !== this); this.session.received = received; this.onerror(); }
  }
  const being = name => {
    const xhr = bucket.held.find(item => item.session.name === name);
    if (!xhr) throw new Error(`${name} is not being sent: ${bucket.held.map(item => item.session.name)}`);
    return xhr;
  };
  function takeRecording(method, path, url, body) {  // null: not about adding a recording
    const job = id => site.jobs.find(item => item.id === id);
    if (method === 'GET' && path === '/api/history') return [200, site.jobs.slice().reverse()];
    if (method === 'GET' && path.startsWith('/api/recordings/')) {
      const print = path.split('/').pop(), known = site.stored.filter(item => item.print === print);
      return [200, { stored: known.length > 0, runs: known.map(item => ({ id: item.id, name: item.name, title: null, started: null, status: 'complete' })) }];
    }
    if (method === 'POST' && path === '/api/uploads') {
      if (site.refuse.start) return [429, { error: site.refuse.start }];
      const id = `u${++site.opened}`, name = body && body.type ? body.type.replace('audio/x-', '') : '';  // see choose
      const direct = body && body.size && !site.bucketOff, address = `https://storage.googleapis.com/upload/${id}`;
      site.sessions[id] = { id, name, size: (body && body.size) || 0, received: 0 };
      if (direct) site.sessions[address] = site.sessions[id];
      return [201, direct ? { id, url: address } : { id }];
    }
    const upload = /^\/api\/uploads\/(u\d+)$/.exec(path);
    if (upload && method === 'GET') {
      const session = site.sessions[upload[1]];
      if (!session) return [404, { error: 'Not found' }];
      return [200, { received: session.received, complete: session.received === session.size }];
    }
    if (upload && method === 'PUT') {
      const session = site.sessions[upload[1]];
      session.received = Number(url.searchParams.get('offset')) + body.size;
      return [200, { received: session.received }];
    }
    if (upload && method === 'DELETE') return [200, { removed: true }];
    if (method === 'POST' && path === '/api/jobs') {
      const name = body.get('name');
      if (site.refuse[name]) return [400, { error: site.refuse[name] }];
      const id = String(site.jobs.length + 1).padStart(32, '0');
      site.jobs.push({ id, name, title: null, status: 'queued', duration: 60, started: '2026-12-10T10:00:00Z' });
      return [202, { id }];
    }
    const removed = /^\/api\/jobs\/(\w+)\/delete$/.exec(path);
    if (removed && method === 'POST') { site.jobs = site.jobs.filter(item => item.id !== removed[1]); return [200, { deleted: true }]; }
    const pause = /^\/api\/jobs\/(\w+)\/pause$/.exec(path);
    if (pause && method === 'POST') { job(pause[1]).status = 'paused'; return [200, { paused: true }]; }
    return null;
  }
  async function fetchSite(input, init = {}) {  // `holdStart`: the site makes the talk at once, and its answer waits
    const reply = await fetchF(input, init);
    if (!site.holdStart || String(input) !== '/api/jobs') return reply;
    return new Promise((resolve, reject) => {
      site.starting.push(() => resolve(reply));
      if (init.signal) init.signal.addEventListener('abort', () => reject(new DOMException('The operation was aborted.', 'AbortError')));
    });
  }
  function answer(method, url, body) {
    if (site.signedOut) return [401, { error: 'Sign in again: your session has ended.' }];
    return takeRecording(method, url.pathname, url, body) || answerTalk(method, url, body);
  }
"""
FILES = r"""
  // [name, its content, its size]; the type carries the name to the fake bucket. Read at once: a real file is read by
  // another thread, which the page's fake clock does not wait for.
  function choose(files) {
    return files.map(([name, text, size]) => {
      const content = size ? 'x'.repeat(size) : text || name, file = new Blob([content], { type: `audio/x-${name}` });
      return Object.assign(file, { name, arrayBuffer: async () => new TextEncoder().encode(content).buffer });
    });
  }
"""
SHOWN = r"""
function adding(page) {
  const $ = id => find(page, id), text = node => (node && visible(node) ? node.textContent : null);
  return {
    shown: visible($('busy')), label: text($('busy-label')), name: text($('busy-name')), detail: text($('busy-detail')),
    percent: text($('busy-percent')), action: text($('busy-action')), phases: visible($('busy-phases')), wave: visible($('busy-wave')),
    rows: visible($('busy-list')) ? $('busy-list').children.map(row => ({
      name: row.querySelector('.busy-row-name').textContent, detail: row.querySelector('.busy-row-detail').textContent,
      percent: row.querySelector('.busy-row-percent').textContent, buttons: row.querySelectorAll('button').map(b => b.textContent),
      failed: row.classList.contains('failed'),
    })) : [],
    question: $('modal').open ? $('modal-title').textContent : null, questionText: $('modal').open ? $('modal-text').textContent : null,
    running: JSON.parse(page.run('JSON.stringify(activities().map(item => [item.label, item.sub, item.percent]))')),
    talks: page.site.jobs.map(job => job.name), sent: page.bucket.sent.slice(), held: page.bucket.held.map(xhr => xhr.session.name),
    log: JSON.parse(page.run('JSON.stringify(feed.items.map(item => [item.kind, item.text, item.detail || ""]))')),
    kept: page.run('sessionStorage.length'),
    requests: page.requests.filter(r => /\/api\/uploads/.test(r.url)).map(r => `${r.method} ${r.url.split('/api/')[1]}`),
    starts: page.requests.filter(r => r.method === 'POST' && r.url === '/api/jobs').map(r => [r.body.name, r.body.mode]),
  };
}
"""
STEPS = r"""  else if (kind === 'add') {
    const files = page.choose(args[0]), input = find(page, 'audio-input');
    Object.defineProperty(input, 'files', { value: files, configurable: true });
    input.dispatchEvent(new page.events.Event_('change', { bubbles: true }));
  }
  else if (kind === 'site') Object.assign(page.site, args[0]);
  else if (kind === 'started') page.site.starting.shift()();
  else if (kind === 'bucket') Object.assign(page.bucket, args[0]);
  else if (kind === 'progress') page.being(args[0]).progress(args[1]);
  else if (kind === 'arrive') page.being(args[0]).arrive();
  else if (kind === 'cut') page.being(args[0]).cut(args[1]);
  else if (kind === 'row') {  // a button on the card's row for a recording
    const row = find(page, 'busy-list').children.find(item => item.querySelector('.busy-row-name').textContent === args[0]);
    if (!row) throw new Error(`no row for ${args[0]}`);
    const button = row.querySelectorAll('button').find(item => item.textContent === args[1]);
    if (!button) throw new Error(`no ${args[1]} for ${args[0]}`);
    press(page, button); button.click();
  }
  else if (kind === 'choice') {  // a button of the question on screen
    const button = find(page, 'modal-actions').children.find(item => item.textContent === args[0]);
    if (!button) throw new Error(`no ${args[0]} in the question`);
    press(page, button); button.click();
  }
  else if (kind === 'stored') page.store(...args);
  else if (kind === 'job') Object.assign(page.site.jobs.find(item => item.name === args[0]), args[1]);
  else throw new Error(`unknown step ${kind}`);"""
STORE = r"""
  // Hashes at once: the real one works in another thread, which the page's fake clock does not wait for.
  const sha256 = { subtle: { digest: async (_, data) => new Uint8Array(require('crypto').createHash('sha256').update(Buffer.from(data)).digest()).buffer } };
  async function store(name, text) {  // a recording the site has already
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text || name));
    site.stored.push({ id: `${site.stored.length + 1}`.padStart(32, 'a'), name: `old ${name}`, print: [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('') });
  }
"""


def page_harness() -> str:
    text = harness()
    text = swap(text, "  function answer(method, url, body) {\n", "  function answerTalk(method, url, body) {\n")
    text = swap(
        text,
        "  function response(status, data, url) {\n",
        WORLD + FILES + STORE + "  function response(status, data, url) {\n",
    )
    text = swap(
        text,
        "    fetch: fetchF, setTimeout: setTimeoutF,",
        "    FormData: FormData_, XMLHttpRequest: XHR_, fetch: fetchSite, setTimeout: setTimeoutF,",
    )
    # A browser fires a dialog's `close` event as a task of its own, after the code that closed it.
    text = swap(
        text,
        "      this.dispatchEvent(new Event_('close'));",
        "      setTimeoutF(() => this.dispatchEvent(new Event_('close')), 0);",
    )
    text = swap(text, "crypto: globalThis.crypto,", "crypto: sha256,")
    # A file in a request's body is noted by its size, and the fake server reads the form itself.
    text = swap(text, "    gate, said, requests,", "    site, bucket, being, choose, store, gate, said, requests,")
    text = swap(
        text,
        "    if (!page.doc.querySelector('#sheet .w')) throw new Error('the talk did not open: no words on the sheet');\n",
        "",
    )
    text = swap(text, "function snap(page) {\n  const $ = id => find(page, id);\n", SHOWN.lstrip("\n") + "function snap(page) {\n  return adding(page);\n  const $ = id => find(page, id);\n")  # fmt: skip
    text = swap(text, "sessionStorage: storage({ 'asr-job': INPUT.talk.id })", "sessionStorage: storage({})")
    return swap(text, "  else throw new Error(`unknown step ${kind}`);", STEPS)


def add(*names, texts=None, sizes=None):
    """Choose files: their names, and what is in them (the name itself unless told)."""
    files = [[name, (texts or {}).get(name), (sizes or {}).get(name)] for name in names]
    return ["add", files]


def site(**state):
    return ["site", state]


def bucket(**state):
    return ["bucket", state]


HOLD = bucket(hold=True)
FIVE = [f"{letter}.mp3" for letter in "abcde"]
SCENARIOS = {
    "five": [
        HOLD, add(*FIVE), snap("sending"), ["progress", "a.mp3", 2], ["progress", "b.mp3", 4], snap("moving"),
        ["arrive", "b.mp3"], snap("one_in"), ["arrive", "a.mp3"], ["arrive", "c.mp3"], ["arrive", "d.mp3"], snap("last"),
        ["arrive", "e.mp3"], snap("done"),
    ],
    "one": [HOLD, add("a.mp3"), ["progress", "a.mp3", 2], snap("sending"), ["arrive", "a.mp3"], snap("done")],
    "one_refused": [
        site(refuse={"b.mp3": REASON}), HOLD, add("a.mp3", "b.mp3", "c.mp3"), ["arrive", "b.mp3"], snap("refused"),
        ["arrive", "a.mp3"], ["arrive", "c.mp3"], snap("others_in"), press("busy-action"), snap("dismissed"),
    ],
    "refused_among_others": [
        site(refuse={"b.mp3": REASON}), HOLD, add("a.mp3", "b.mp3", "c.mp3"), ["arrive", "b.mp3"],
        site(refuse={}), ["row", "b.mp3", "Try again"], snap("again"), ["arrive", "b.mp3"], ["arrive", "a.mp3"],
        ["arrive", "c.mp3"],
    ],
    "cut_off": [HOLD, add("a.mp3"), ["progress", "a.mp3", 3], ["cut", "a.mp3", 3], snap("again"), ["arrive", "a.mp3"]],
    "stalled": [HOLD, add("a.mp3"), ["progress", "a.mp3", 3], horizon(61000), horizon(2000), snap("again")],
    "cut_off_at_the_end": [HOLD, add("a.mp3"), ["cut", "a.mp3", 5]],
    "bucket_out_of_reach": [bucket(unreachable=9), add("a.mp3")],
    "no_bucket": [site(bucketOff=True), add("a.mp3", "b.mp3")],
    "full": [site(refuse={"start": "This month's GPU limit (5 hours) is used up."}), add("a.mp3")],
    "already_there": [
        ["stored", "a.mp3"], ["stored", "b.mp3"], HOLD, add("a.mp3", "b.mp3", "c.mp3"), snap("first"),
        ["choice", "Cancel"], snap("second"), ["choice", "Transcribe again"], snap("answered"), ["arrive", "c.mp3"],
    ],
    "chosen_twice": [HOLD, ["add", [["a.mp3", "same"], ["copy.mp3", "same"]]], snap("sending"), ["arrive", "a.mp3"]],
    "cancel_one": [
        HOLD, add(*FIVE), ["row", "a.mp3", "Cancel"], snap("asked"), ["choice", "Cancel upload"], snap("cancelled"),
        ["row", "e.mp3", "Cancel"], ["choice", "Keep uploading"], snap("kept"),
    ],
    "cancel_all": [HOLD, add(*FIVE), press("busy-action"), snap("asked"), ["choice", "Cancel uploads"], snap("cancelled")],
    "too_large": [HOLD, add("big.mp3", "a.mp3", sizes={"big.mp3": 2 * 1024 * 1024}), snap("asked"), ["choice", "OK"]],
    "options_changed": [
        HOLD, add(*FIVE), run("$('mode').value = 'native'"), add("f.mp3"),
        *(["arrive", f"{letter}.mp3"] for letter in "abcdef"),
    ],
    "cancelled_as_it_starts": [
        HOLD, site(holdStart=True), add("a.mp3"), ["arrive", "a.mp3"], snap("starting"), press("busy-action"),
        ["choice", "Cancel upload"], snap("cancelled"), ["started"],
    ],
    "cancelled_once_started": [
        HOLD, site(holdStart=True), add("a.mp3"), ["arrive", "a.mp3"], press("busy-action"), ["started"], snap("started"),
        ["choice", "Cancel upload"],
    ],
    "all_cancelled_once_one_started": [
        HOLD, site(holdStart=True), add("a.mp3", "b.mp3"), ["arrive", "a.mp3"], press("busy-action"), ["started"],
        ["choice", "Cancel uploads"],
    ],
    "left_while_taken_back": [
        HOLD, site(holdStart=True), add("a.mp3"), ["arrive", "a.mp3"], press("busy-action"), ["choice", "Cancel upload"],
        leave("waiting"), ["started"], leave("taken_back"),
    ],
    "site_restarted": [
        HOLD, add("a.mp3"), ["progress", "a.mp3", 3], site(sessions={}), ["cut", "a.mp3", 3], snap("again"),
        ["arrive", "a.mp3"],
    ],
    "session_ended": [HOLD, add(*FIVE), site(signedOut=True), ["arrive", "a.mp3"], snap("ended"), ["row", "b.mp3", "Cancel"], ["choice", "Cancel upload"], snap("cancelled")],
    "leaving": [HOLD, add("a.mp3"), leave("sending"), ["arrive", "a.mp3"], leave("sent")],
    "several_talks": [
        add("a.mp3", "b.mp3", "c.mp3"),
        ["job", "a.mp3", {"status": "transcribing", "progress": 40}], run("loadRuns()"), snap("running"),
        ["row", "b.mp3", "Pause"], snap("paused"),
    ],
}  # fmt: skip
for name, steps in SCENARIOS.items():
    # How far the page's clock may run after each step: enough for the waits between tries, and short of the minute
    # after which a file on its way that moves nothing is taken for cut off.
    steps.insert(0, horizon(20000 if name == "bucket_out_of_reach" else 2000))


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PageUploadsTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        html = compat.page_html().replace('data-max-upload-mb="4096"', 'data-max-upload-mb="1"')
        payload = {"html": html, "talk": compat.TALK, "transliterate": {}, "scenarios": SCENARIOS}
        result = subprocess.run(
            ["node", "-e", page_harness(), str(compat.APP_JS)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.results = json.loads(result.stdout)

    def page(self, name: str, left_to: str = "") -> dict:
        result = self.results[name]
        if result["failed"]:
            self.fail(f"{name} could not be played: {result['failed']} · page errors: {result['errors']}")
        self.assertEqual([error for error in result["errors"] if error != left_to], [])
        return result["snaps"]

    def rows(self, shown: dict) -> dict:
        return {row["name"]: row for row in shown["rows"]}

    def test_three_are_sent_at_a_time_and_each_shows_how_far_it_is(self):
        page = self.page("five")
        self.assertEqual(page["sending"]["held"], FIVE[:3])
        rows = self.rows(page["sending"])
        self.assertEqual(list(rows), FIVE)
        self.assertEqual([rows[name]["detail"].split(" · ")[0] for name in FIVE], ["Uploading"] * 3 + ["Waiting"] * 2)
        self.assertTrue(all(row["buttons"] == ["Cancel"] for row in rows.values()))
        self.assertEqual((page["sending"]["label"], page["sending"]["name"]), ("Uploading", "5 recordings"))
        moving = self.rows(page["moving"])
        self.assertEqual([moving[name]["percent"] for name in FIVE], ["40%", "80%", "0%", "", ""])

    def test_the_next_one_starts_when_one_is_in_and_all_become_talks(self):
        page = self.page("five")
        self.assertEqual(page["one_in"]["held"], ["a.mp3", "c.mp3", "d.mp3"])
        self.assertEqual(page["one_in"]["talks"], ["b.mp3"])
        self.assertNotIn("b.mp3", self.rows(page["one_in"]))
        self.assertEqual(sorted(page["done"]["talks"]), FIVE)
        self.assertEqual(len([line for line in page["done"]["log"] if line[0] == "done"]), 5)
        self.assertEqual(page["done"]["held"], [])

    def test_one_recording_looks_as_it_always_has(self):
        page = self.page("one")
        shown = page["sending"]
        self.assertEqual((shown["label"], shown["name"], shown["percent"]), ("Uploading", "a.mp3", "40%"))
        self.assertEqual(
            (shown["action"], shown["phases"], shown["wave"], shown["rows"]), ("Cancel upload", True, True, [])
        )
        last = self.page("five")["last"]  # and so does the last one of several
        self.assertEqual((last["name"], last["rows"]), ("e.mp3", []))

    def test_the_bottom_pill_lists_what_is_being_sent_and_counts_the_rest(self):
        running = self.page("five")["sending"]["running"]
        self.assertEqual([line[:2] for line in running], [
            ["Uploading", "a.mp3"], ["Uploading", "b.mp3"], ["Uploading", "c.mp3"], ["Waiting to upload", "2 recordings"],
        ])  # fmt: skip

    def test_the_bottom_pill_leads_with_a_talk_under_way(self):
        running = self.page("several_talks")["running"]["running"]
        self.assertEqual(running[0], ["Transcribing", "a.mp3", 40])  # added first, so the list has it last
        self.assertEqual({label for label, *_ in running[1:]}, {"Waiting"})

    def test_one_turned_down_says_why_and_the_others_go_on(self):
        page = self.page("one_refused")
        row = self.rows(page["refused"])["b.mp3"]
        self.assertTrue(row["failed"])
        self.assertIn(REASON, row["detail"])
        self.assertEqual(row["buttons"], ["Try again", "Dismiss"])
        self.assertEqual(page["refused"]["log"][0], ["fail", "Not transcribed · “b.mp3”", REASON])
        self.assertEqual(sorted(page["others_in"]["talks"]), ["a.mp3", "c.mp3"])
        self.assertEqual((page["others_in"]["label"], page["others_in"]["detail"]), ("Not transcribed", REASON))
        self.assertEqual(page["dismissed"]["log"], page["others_in"]["log"])
        self.assertNotEqual(page["dismissed"]["label"], "Not transcribed")

    def test_a_failed_one_can_be_tried_again(self):
        page = self.page("refused_among_others")
        self.assertIn("b.mp3", page["again"]["held"])
        self.assertFalse(self.rows(page["again"])["b.mp3"]["failed"])
        self.assertEqual(sorted(page["end"]["talks"]), ["a.mp3", "b.mp3", "c.mp3"])

    def test_after_a_lost_connection_only_the_rest_is_sent(self):
        page = self.page("cut_off")
        self.assertEqual([sent["range"] for sent in page["end"]["sent"]], [None, "bytes 3-4/5"])
        self.assertIn("GET uploads/u1", page["end"]["requests"])
        self.assertEqual(page["end"]["talks"], ["a.mp3"])

    def test_a_connection_that_moves_nothing_for_a_minute_is_taken_for_lost(self):
        page = self.page("stalled")
        self.assertEqual(len(page["again"]["sent"]), 2)
        self.assertEqual(page["again"]["held"], ["a.mp3"])

    def test_a_file_that_had_all_arrived_is_not_sent_again(self):
        page = self.page("cut_off_at_the_end")
        self.assertEqual(len(page["end"]["sent"]), 1)
        self.assertEqual(page["end"]["talks"], ["a.mp3"])

    def test_a_browser_that_cannot_reach_the_bucket_sends_it_through_the_site(self):
        for scenario in ("bucket_out_of_reach", "no_bucket"):
            with self.subTest(scenario):
                page = self.page(scenario)
                self.assertTrue(any(line.startswith("PUT uploads/u") for line in page["end"]["requests"]))
                self.assertEqual(page["end"]["talks"][0], "a.mp3")
        self.assertLess(len(self.page("bucket_out_of_reach")["end"]["sent"]), 4)  # it does not keep trying for long
        self.assertIn("DELETE uploads/u1", self.page("bucket_out_of_reach")["end"]["requests"])

    def test_a_site_that_takes_no_more_says_so_before_anything_is_sent(self):
        page = self.page("full")
        self.assertEqual(page["end"]["sent"], [])
        self.assertEqual(page["end"]["label"], "Not transcribed")
        self.assertIn("GPU limit", page["end"]["detail"])

    def test_questions_come_one_at_a_time_while_the_others_are_sent(self):
        page = self.page("already_there")
        self.assertEqual(page["first"]["question"], "You already have this recording")
        self.assertIn("old a.mp3", page["first"]["questionText"])
        self.assertIn("c.mp3", page["first"]["held"])
        self.assertIn("old b.mp3", page["second"]["questionText"])
        self.assertIsNone(page["answered"]["question"])
        self.assertEqual(sorted(page["end"]["talks"]), ["b.mp3", "c.mp3"])

    def test_the_same_recording_chosen_twice_is_added_once(self):
        page = self.page("chosen_twice")
        self.assertEqual(page["sending"]["held"], ["a.mp3"])
        self.assertEqual(page["end"]["talks"], ["a.mp3"])
        self.assertTrue(any("copy.mp3" in line[1] for line in page["end"]["log"]))

    def test_cancelling_one_asks_first_and_leaves_the_others(self):
        page = self.page("cancel_one")
        self.assertEqual(page["asked"]["question"], "Cancel this upload?")
        self.assertEqual(page["cancelled"]["held"], ["b.mp3", "c.mp3", "d.mp3"])  # its place goes to the next
        self.assertIn("DELETE uploads/u1", page["cancelled"]["requests"])
        self.assertIn("e.mp3", self.rows(page["kept"]))

    def test_all_can_be_cancelled_together(self):
        page = self.page("cancel_all")
        self.assertEqual(page["asked"]["action"], "Cancel all")
        self.assertIn("5", page["asked"]["questionText"])
        self.assertEqual((page["cancelled"]["held"], page["cancelled"]["shown"]), ([], False))
        self.assertEqual(page["cancelled"]["talks"], [])

    def test_a_file_too_large_is_left_out_and_the_rest_are_added(self):
        page = self.page("too_large")
        self.assertIn("big.mp3", page["asked"]["questionText"])
        self.assertEqual(page["end"]["held"], ["a.mp3"])

    def test_each_keeps_the_options_it_was_added_with(self):
        page = self.page("options_changed")
        self.assertEqual(page["end"]["starts"], [*([name, "mixed"] for name in FIVE), ["f.mp3", "native"]])

    def test_one_cancelled_while_the_site_makes_its_talk_is_not_transcribed(self):
        page = self.page("cancelled_as_it_starts")
        self.assertEqual((page["starting"]["label"], page["starting"]["talks"]), ("Starting", ["a.mp3"]))
        self.assertFalse(page["cancelled"]["shown"])
        self.assertEqual(page["end"]["talks"], [])
        self.assertFalse(any(line.startswith("DELETE") for line in page["end"]["requests"]))  # the site has its file

    def test_one_that_became_a_talk_while_you_were_asked_is_not_transcribed(self):
        page = self.page("cancelled_once_started")
        self.assertEqual(page["started"]["talks"], ["a.mp3"])
        self.assertEqual(page["end"]["talks"], [])
        page = self.page("all_cancelled_once_one_started")
        self.assertEqual((page["end"]["talks"], page["end"]["shown"]), ([], False))

    def test_leaving_before_a_cancelled_one_is_taken_back_asks_first(self):
        page = self.page("left_while_taken_back")
        self.assertTrue(page["waiting"]["asked"])
        self.assertFalse(page["taken_back"]["asked"])

    def test_after_the_site_restarted_the_file_goes_to_the_bucket_again(self):
        page = self.page("site_restarted")
        self.assertEqual([sent["range"] for sent in page["again"]["sent"]], [None, None])
        self.assertEqual(page["again"]["held"], ["a.mp3"])
        self.assertFalse(any(line.startswith("PUT") for line in page["end"]["requests"]))
        self.assertEqual(page["end"]["talks"], ["a.mp3"])

    def test_once_signed_out_those_left_say_so_and_nothing_is_kept(self):
        page = self.page("session_ended", left_to="the page went to /login")
        ended = page["ended"]
        rows = self.rows(ended)
        for name in ("a.mp3", "d.mp3", "e.mp3"):
            self.assertIn("Sign in again", rows[name]["detail"])
            self.assertEqual(rows[name]["buttons"], ["Try again", "Dismiss"])
        self.assertFalse(any(kind == "fail" for kind, *_ in ended["log"]))
        self.assertEqual((ended["kept"], page["cancelled"]["kept"]), (0, 0))

    def test_leaving_while_files_are_being_sent_asks_first(self):
        page = self.page("leaving")
        self.assertTrue(page["sending"]["asked"])
        self.assertFalse(page["sent"]["asked"])

    def test_several_talks_being_transcribed_are_listed_with_a_pause_each(self):
        page = self.page("several_talks")
        rows = self.rows(page["running"])
        self.assertEqual(list(rows), ["a.mp3", "b.mp3", "c.mp3"])
        self.assertEqual((rows["a.mp3"]["detail"], rows["a.mp3"]["percent"]), ("Transcribing", "40%"))
        self.assertEqual((rows["b.mp3"]["detail"], rows["b.mp3"]["buttons"]), ("Waiting", ["Pause"]))
        self.assertNotIn("b.mp3", self.rows(page["paused"]))

    def test_the_picker_takes_several_files(self):
        self.assertRegex(compat.page_html(), r'<input id="audio-input"[^>]* multiple')


if __name__ == "__main__":
    unittest.main()
