"""When the site turns a talk down, the person can see why (7 Dec 2026: a 2 h 21 min talk was refused for the hosted
site's 90-minute limit, and the page only said "Upload failed"). The server names the recording's length and the
limit; the page's upload card and Activity log say the talk was not transcribed and show the server's reason, while a
failure to send the file still reads as an upload failure. The page's functions run in Node with a fake page."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.test_hosted import HostedBase
from web.names import spoken_length

APP_JS = Path(__file__).resolve().parents[1] / "web" / "static" / "app.js"
REASON = "This recording is 2 h 21 min long, and recordings up to 90 minutes are accepted here."


class SpokenLengthTest(unittest.TestCase):
    def test_lengths_read_as_people_say_them(self):
        for seconds, said in ((8460, "2 h 21 min"), (7200, "2 h"), (2700, "45 min"), (3570, "1 h"), (12, "12 seconds")):
            with self.subTest(seconds):
                self.assertEqual(spoken_length(seconds), said)

    def test_a_talk_just_over_the_limit_reads_as_over_it(self):
        self.assertEqual(spoken_length(90 * 60 + 10), "1 h 31 min")  # never "1 h 30 min" against a 90-minute limit


class LengthRefusalTest(HostedBase):
    def test_message_names_the_length_and_the_limit(self):
        client = self.app(max_minutes=0.1).test_client()  # the test talk is 12 seconds long
        response = self.start_job(client)
        self.assertEqual(response.status_code, 400)
        self.assertIn("12 seconds long", response.json["error"])
        self.assertIn("up to 0 minutes", response.json["error"])
        self.assertEqual(list((self.root / "recordings").glob("*")), [])  # still not kept


HARNESS = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
function grab(name) {
  const at = src.search(new RegExp(`(async )?function ${name}\\(`));
  if (at < 0) throw new Error(`no function ${name}`);
  let depth = 0;
  for (let k = src.indexOf('{', at); k < src.length; k++) {
    if (src[k] === '{') depth++;
    if (src[k] === '}' && --depth === 0) return src.slice(at, k + 1);
  }
}
function block(start) {  // a multi-line constant, from its first line to its closing "};"
  const at = src.indexOf(start);
  if (at < 0) throw new Error(`no ${start}`);
  return src.slice(at, src.indexOf('\n};', at) + 3);
}
const line = re => src.split('\n').filter(l => re.test(l)).join('\n');
const consts = [line(/^const (ACTIVE|KINDS|el|uploads|shownUploads|sendingNow|failedLabel|refusal|runPercent|reading|RUN_LABELS|keep|takingBack) /),
  block('const needSignIn = '), block('const UPLOAD_PHASES = {'), 'let uploadCount = 0, keeping = true;'].join('\n');
function node(tag) {
  return { tag, className: '', textContent: '', hidden: false, dataset: {}, attrs: {}, children: [],
           append(...kids) { this.children.push(...kids); }, replaceChildren(...kids) { this.children = kids; },
           setAttribute(name, value) { this.attrs[name] = value; } };
}
const linesOf = n => (n.className === 'activity-why' ? [n.textContent] : []).concat(n.children.flatMap(linesOf));
async function scenario(s) {
  const document = { createElement: node };
  const nodes = {};
  const $ = id => (nodes[id] = nodes[id] || node(id));
  const sessionStorage = { store: {}, getItem(key) { return this.store[key] ?? null; }, setItem(key, value) { this.store[key] = value; } };
  if (s.saved) sessionStorage.setItem('vaani-activity', JSON.stringify(s.saved));
  const HOSTED = true, MAX_UPLOAD_MB = 300, SERVER = 'the server';
  let runs = [], page = 'home';
  const mb = size => `${size} bytes`, signedOut = () => false, uploadChanged = () => {}, loadRuns = async () => {};
  const select = () => {}, ask = async () => null, modalClosed = async () => {}, closePop = () => {};
  const renderPhases = () => {}, drawWave = () => {}, displayName = run => run.name;
  const forgetUpload = () => {}, FormData = class { append() {} };
  const fingerprintOf = async () => null;  // no copy check: straight to the upload
  const sendFile = async () => { if (s.sendFails) throw new Error(s.sendFails); return 'abc123'; };
  const fetch = async (url) => ({ ok: false, status: s.status, json: async () => s.reply });
  eval(consts + '\n' + ['loadFeed', 'saveFeed', 'logActivity', 'renderActivity', 'renderBusy', 'line', 'addRecordings', 'sendRecording', 'checkCopy', 'startTalk'].map(grab).join('\n'));
  const feed = loadFeed();
  if (s.file) await addRecordings([{ name: s.file, size: 1000 }]);
  renderBusy(); renderActivity();
  const saved = JSON.parse(sessionStorage.getItem('vaani-activity') || '{"items": []}');
  return {
    items: feed.items.map(({ kind, text, detail }) => ({ kind, text, detail: detail ?? null })),
    savedDetails: saved.items.map(item => item.detail ?? null),
    label: $('busy-label').textContent, cardDetail: $('busy-detail').textContent,
    reasonLines: linesOf($('activity-list')),
  };
}
(async () => {
  const cases = JSON.parse(process.argv[2]);
  const out = {};
  for (const [name, s] of Object.entries(cases)) out[name] = await scenario(s);
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""

CASES = {
    "refused": {"file": "talk.mp3", "status": 400, "reply": {"error": REASON}},
    "full": {"file": "talk.mp3", "status": 429, "reply": {"error": "This month's GPU limit is used up."}},
    "send_failed": {"file": "talk.mp3", "sendFails": "Lost the connection to the server during upload."},
    "no_reason": {"file": "talk.mp3", "status": 502, "reply": {}},
    "saved_from_an_older_tab": {
        "saved": {
            "unread": 0,
            "items": [
                {"kind": "fail", "text": "Upload failed · “old.mp3”", "id": None, "at": 1},
                {"kind": "fail", "text": "Bad detail", "id": None, "at": 2, "detail": 42},
                {"kind": "fail", "text": "Not transcribed · “new.mp3”", "id": None, "at": 3, "detail": REASON},
            ],
        }
    },
}


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PageRefusalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            ["node", "-e", HARNESS, str(APP_JS), json.dumps(CASES)], capture_output=True, text=True, timeout=30
        )
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.results = json.loads(result.stdout)

    def test_a_turned_down_talk_says_why(self):
        for case, reason in (("refused", REASON), ("full", "This month's GPU limit is used up.")):
            with self.subTest(case):
                result = self.results[case]
                self.assertEqual(
                    result["items"][0], {"kind": "fail", "text": "Not transcribed · “talk.mp3”", "detail": reason}
                )
                self.assertEqual((result["label"], result["cardDetail"]), ("Not transcribed", reason))

    def test_a_failed_upload_still_says_upload_failed(self):
        result = self.results["send_failed"]
        reason = "Lost the connection to the server during upload."
        self.assertEqual(result["items"][0], {"kind": "fail", "text": "Upload failed · “talk.mp3”", "detail": reason})
        self.assertEqual((result["label"], result["cardDetail"]), ("Upload failed", reason))
        result = self.results["no_reason"]  # the server gave no reason (a proxy's error page, say)
        self.assertEqual(result["items"][0]["text"], "Upload failed · “talk.mp3”")
        self.assertEqual(result["label"], "Upload failed")
        self.assertIn("502", result["items"][0]["detail"])  # something more than "Upload failed" said twice

    def test_activity_shows_the_reason(self):
        result = self.results["refused"]
        self.assertEqual(result["reasonLines"], [REASON])
        self.assertEqual(result["savedDetails"], [REASON, None])  # kept with the tab's saved log
        self.assertEqual(
            [item["text"] for item in result["items"]], ["Not transcribed · “talk.mp3”", "Upload started · “talk.mp3”"]
        )

    def test_saved_activity_keeps_its_reasons(self):
        result = self.results["saved_from_an_older_tab"]
        self.assertEqual(
            [item["text"] for item in result["items"]], ["Upload failed · “old.mp3”", "Not transcribed · “new.mp3”"]
        )
        self.assertEqual(result["reasonLines"], [REASON])  # an entry with no reason gets no empty line


if __name__ == "__main__":
    unittest.main()
