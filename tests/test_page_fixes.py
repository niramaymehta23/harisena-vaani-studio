"""Word fixes show at once and are saved in the background (REQ-007 to REQ-012 of the instant-fixes plan).

The page runs as in tests/test_page_fixer_compat.py: all of web/static/app.js in Node, in a page built from
web/templates/index.html, with fake timers and a fake server. Here the fake server saves as web.fixes.Fixes.make_changes
does (punctuation kept, marks shifted, a refused change holding back later ones in its lines, the answer carrying the
lines it changed), and a scenario can hold its answers, make the next one fail or get lost, or change a line behind
the page's back, as another tab would. Where the page puts the new words is checked against the real server."""

import json
import shutil
import subprocess
import unittest
from urllib.parse import urlsplit

from tests import test_page_fixer_compat as compat
from tests.test_page_fixer_compat import DISMISS, GU, LATIN, SAVE, pick, snap, type_in
from tests.test_web_changes import LocalTalk

APP_JS = compat.APP_JS
TALK_ID = compat.TALK_ID
TALK_PATH = f"/api/jobs/{TALK_ID}"
CHANGED = "This part of the transcript has changed. Reload the page and try again."
HELD_BACK = "An earlier fix in this line wasn't saved."
BUSY = "Gujlish is still being written. Your fixes will be saved when it finishes."
LINE_CHANGED = "This line just changed. Pick the words again."
TRANSLITERATE = {"latin": {**compat.TRANSLITERATE["latin"], "બધા": ["badha"]}}

# ---- What the harness adds to the compat page: a server that can hold, fail or lose its answers ----
GATE = """
  let rev = 1;
  // (test_page_fixes) "save" is a POST to /edit, /dismiss or /changes; "talk" a GET of the talk; "stage" a POST that
  // starts a step (/english, /gujlish and the like). hold: answers wait
  // for a release; next: how the next requests are answered instead ("network": no answer; "lost": saved, but the
  // answer never arrives; {status, data}: answered so before the server saw it, or after it saved with `saved`).
  // horizon: how far ahead (ms of the page's time) the timers run after each step.
  const gate = { hold: {}, held: { save: [], talk: [], stage: [] }, next: { save: [], talk: [], stage: [] }, horizon: 60000 };
  const said = [];  // every text the fix note (#edit-note) and the notice line (#run-notice) showed, in order
"""
BLUR = (
    "_detach(child) { if (doc && doc._active && child.contains(doc._active)) doc._active = null;"
    " const k = this.childNodes.indexOf(child); if (k >= 0) this.childNodes.splice(k, 1); child.parentNode = null; }"
)  # as a browser does: a focused element that leaves the page (or moves) is no longer focused
SERVER = r"""
  // ---- (test_page_fixes) The server as web.fixes.Fixes.make_changes saves ----
  const HELD_BACK = "An earlier fix in this line wasn't saved.";
  const EDGES = /^[.,!?;:"'()[\]{}…।॥]+|[.,!?;:"'()[\]{}…।॥]+$/g;  // transcriber.speech.postprocess.EDGE_PUNCTUATION
  function splitEdges(token) {
    const core = token.replace(EDGES, '');
    if (!core) return ['', token, ''];
    const at = token.indexOf(core);
    return [token.slice(0, at), core, token.slice(at + core.length)];
  }
  function withEdges(old, now) {
    if (!old.length || !now.length) return [...now];
    const out = [...now];
    out[0] = splitEdges(old[0])[0] + out[0];
    out[out.length - 1] += splitEdges(old[old.length - 1])[2];
    return out;
  }
  const spell = word => ((((INPUT.transliterate || {}).latin || {})[word]) || [word])[0];  // the transliterator
  function makeFix(body, changed) {
    const number = Number(body.segment), start = Number(body.start), end = Number(body.end), segment = talk.segments[number];
    const tokens = wordsOf(segment.text);
    if (!(start >= 0 && start < end && end <= tokens.length) || tokens.slice(start, end).join(' ') !== body.heard) return { ok: false, error: CHANGED };
    const size = end - start, correct = wordsOf(body.correct);
    let latin = wordsOf(body.correct_gujlish);
    if (latin.length !== correct.length) latin = correct.map(spell);
    let places = [[number, start]];
    if (body.everywhere) places = places.concat(matches(body.heard).filter(([n, s]) => n !== number || s + size <= start || s >= end));
    places.sort((a, b) => b[0] - a[0] || b[1] - a[1]);
    for (const [n, s] of places) {
      const line = talk.segments[n], words = wordsOf(line.text), replacement = withEdges(words.slice(s, s + size), correct);
      talk.gujlish_tokens[n].splice(s, size, ...withEdges(talk.gujlish_tokens[n].slice(s, s + size), latin));
      words.splice(s, size, ...replacement); line.text = words.join(' ');
      const moved = replacement.length - size;
      for (const field of ['fixes', 'suggestions']) {
        line[field] = (line[field] || []).filter(m => m.end <= s || m.start >= s + size)
          .map(m => (m.start >= s + size ? { ...m, start: m.start + moved, end: m.end + moved } : m));
      }
      changed.add(n);
    }
    return { ok: true, replaced: places.length, remembered: body.remember === undefined ? true : Boolean(body.remember) };
  }
  function makeDismissal(body, changed) {
    const number = Number(body.segment), list = talk.segments[number].suggestions || [];
    const k = list.findIndex(h => h.start === Number(body.start) && h.end === Number(body.end) && h.rule === String(body.rule));
    if (k < 0) return { ok: false, error: CHANGED };
    list.splice(k, 1); changed.add(number);
    return { ok: true, dismissed: true };
  }
  function makeChange(item, changed, held) {  // web.fixes.Fixes.apply_change
    if (item.kind === 'fix') { const error = checkFix(item); if (error) return { ok: false, error }; }
    const number = Number(item.segment), segment = talk.segments[number];
    let result;
    if (held.has(number)) result = { ok: false, error: HELD_BACK };
    else if (!segment || (item.line != null && item.line !== segment.text)) result = { ok: false, error: CHANGED };
    else result = item.kind === 'fix' ? makeFix(item, changed) : makeDismissal(item, changed);
    if (result.ok) { rev++; return result; }
    held.add(number);
    if (item.kind === 'fix' && item.everywhere) for (const [n] of matches(item.heard)) held.add(n);
    return result;
  }
  const stages = { gujlish: { status: 'complete', progress: null, message: '' } };
  const STEPS_STARTED = ['english', 'translate', 'captions', 'summarize', 'gujlish'];
  let english = null;  // the English of each line, once there is some
  function serverStage(key, status) { stages[key] = { status, progress: status === 'running' ? 0.5 : null, message: '' }; }
  function serverEnglish(lines) { english = lines; rev++; }
  function serverEdit(number, text, latin) {  // another tab saved a change to this line
    Object.assign(talk.segments[number], { text, fixes: [], suggestions: [] });
    talk.gujlish_tokens[number] = wordsOf(latin); rev++;
  }
  const segmentView = s => ({ start: s.start, end: s.end, text: s.text, fixes: s.fixes || [], suggestions: s.suggestions || [] });
  const job = () => ({
    id: talk.id, name: 'talk.mp3', title: null, title_from: null, status: 'complete', progress: null, message: 'Done',
    duration: 40, started: '2026-12-07T10:00:00Z', model: 'flex', mode: 'mixed', rev: String(rev),
    segments: talk.segments.map(segmentView), text: talk.segments.map(s => s.text).join('\n'),
    gujlish_tokens: talk.gujlish_tokens, gujlish_text: talk.gujlish_tokens.map(t => t.join(' ')).join('\n'),
    gujlish: { ...stages.gujlish },
    ...(english ? { translation_text: english.join(' '), english_segments: english } : {}),
  });
  function answer(method, url, body) {
    const path = url.pathname, talkPath = `/api/jobs/${talk.id}`;
    if (method === 'GET' && path === '/api/history') {
      return [200, [{ id: talk.id, name: 'talk.mp3', title: null, status: 'complete', duration: 40, started: '2026-12-07T10:00:00Z', gujlish: { status: 'complete' } }]];
    }
    if (method === 'GET' && path === talkPath) return [200, job()];
    if (method === 'GET' && path === '/api/capabilities') return [200, { gemini: false }];
    if (method === 'GET' && path === '/api/dictionary') return [200, { corrections: [], gujlish: {} }];
    if (method === 'GET' && path === '/api/usage') return [200, { gpu: false }];
    if (method === 'GET' && path === '/api/transliterate') {
      const offers = (INPUT.transliterate || {})[url.searchParams.get('to')] || {};
      return [200, { options: offers[url.searchParams.get('text') || ''] || [] }];
    }
    if (method === 'POST' && (path === `${talkPath}/edit` || path === `${talkPath}/dismiss`)) {  // one at a time
      const result = makeChange({ ...body, kind: path.endsWith('/edit') ? 'fix' : 'dismiss' }, new Set(), new Set());
      if (result.ok) { const { ok, ...rest } = result; return [200, rest]; }
      return [result.error === CHANGED ? 409 : 400, { error: result.error }];
    }
    if (method === 'POST' && STEPS_STARTED.some(name => path === `${talkPath}/${name}`)) {  // web.steps.Steps.start_stage
      if (path.endsWith('/gujlish')) serverStage('gujlish', 'queued');
      return [200, { started: true }];
    }
    if (method === 'POST' && path === `${talkPath}/changes`) {
      const items = body && body.changes;
      if (!Array.isArray(items) || items.length < 1 || items.length > 50) return [400, { error: 'Send between 1 and 50 changes.' }];
      const changed = new Set(), held = new Set();
      const results = items.map(item => makeChange(item, changed, held));
      const lines = [...new Set([...changed, ...held])].filter(n => n >= 0 && n < talk.segments.length).sort((a, b) => a - b)
        .map(n => ({ segment: n, text: talk.segments[n].text, fixes: talk.segments[n].fixes || [], suggestions: talk.segments[n].suggestions || [], gujlish: talk.gujlish_tokens[n] }));
      return [200, { results, lines, rev: String(rev) }];
    }
    return [404, { error: 'Not found.' }];
  }
"""
FETCH_OLD = """    requests.push({ method, url, body: JSON.parse(JSON.stringify(body ?? null)) });
    if (init.signal && init.signal.aborted) throw new DOMException('The operation was aborted.', 'AbortError');
    const [status, data] = answer(method, new URL(url, 'http://localhost/'), body);
    return response(status, data, url);
"""
FETCH_NEW = """    const where = new URL(url, 'http://localhost/'), talkPath = `/api/jobs/${talk.id}`;
    const kind = method === 'POST' && ['edit', 'dismiss', 'changes'].some(name => where.pathname === `${talkPath}/${name}`) ? 'save'
      : method === 'POST' && STEPS_STARTED.some(name => where.pathname === `${talkPath}/${name}`) ? 'stage'
      : method === 'GET' && where.pathname === talkPath ? 'talk' : null;
    requests.push({ method, url, body: JSON.parse(JSON.stringify(body ?? null)), at: clock, note: doc.getElementById('edit-note').textContent });
    if (init.signal && init.signal.aborted) throw new DOMException('The operation was aborted.', 'AbortError');
    const plan = kind ? gate.next[kind].shift() : undefined;
    if (plan === 'network') throw new TypeError('Failed to fetch');
    let reply;
    if (plan && typeof plan === 'object') {
      if (plan.saved) answer(method, where, body);
      reply = response(plan.status, plan.data || {}, url);
    } else {
      const [status, data] = answer(method, where, body);
      if (plan === 'lost') throw new TypeError('Failed to fetch');
      reply = response(status, data, url);  // read now, as the server answers now
    }
    if (kind && gate.hold[kind]) return new Promise(resolve => gate.held[kind].push(() => resolve(reply)));
    return reply;
"""
CHECKED = """  if (!doc.body || !doc.getElementById('editor')) throw new Error('the page template has no body or no fixer');
"""
LOGGED = """  const textOf = Object.getOwnPropertyDescriptor(Node_.prototype, 'textContent');
  for (const id of ['edit-note', 'run-notice']) {
    Object.defineProperty(doc.getElementById(id), 'textContent', {
      get() { return textOf.get.call(this); },
      set(value) { if (value) said.push({ where: id, text: String(value), at: clock }); textOf.set.call(this, value); },
      configurable: true,
    });
  }
"""
EVENTS = "    events: { Event_, MouseEvent_, PointerEvent_, InputEvent_ },\n"
EXPOSED = (
    "    gate, said, requests, serverEdit, serverStage, serverEnglish, window: sandbox,"
    " run: code => vm.runInContext(code, context),\n"
)
SCREEN = r"""
// ---- (test_page_fixes) What the sheet and the notes show ----
function screen(page) {
  const lines = {}, gujlish = {}, english = {}, kept = {}, suggested = {};
  for (const line of page.doc.querySelectorAll('#sheet .words')) {
    const n = line.dataset.seg, spans = line.querySelectorAll('.w');
    lines[n] = spans.map(w => w.querySelector('.main').textContent).join(' ');
    gujlish[n] = spans.map(w => (w.querySelector('.sub') || { textContent: '' }).textContent).join(' ');
    english[n] = (line.parentElement.querySelector(':scope > p.en') || { textContent: null }).textContent;
    kept[n] = Boolean(line._tag);
    suggested[n] = spans.filter(w => w.classList.contains('suggested')).map(w => Number(w.dataset.i));
  }
  const active = page.doc.activeElement, row = page.doc.getElementById('editor').closest('.line');
  const under = row ? row.querySelector('.words') : null;
  const onWord = active && active.classList && active.classList.contains('w');
  return {
    lines, gujlish, english, kept, suggested, resultShown: visible(page.doc.getElementById('result')),
    activity: page.run('feed.items.map(item => ({ kind: item.kind, text: item.text, detail: item.detail || "" }))'),
    focus: onWord ? `word ${active.parentElement.dataset.seg}:${active.dataset.i}` : active && active.id ? `#${active.id}` : null,
    tabStops: page.doc.querySelectorAll('#sheet .w[tabindex="0"]').length,
    sent: page.requests.filter(r => r.method === 'POST' && /\/(edit|dismiss|changes)$/.test(new URL(r.url, 'http://localhost/').pathname)).length,
    editorUnder: under ? Number(under.dataset.seg) : null,
    sel: page.run('sel && { seg: sel.seg, start: sel.start, end: sel.end }'),
    note: page.doc.getElementById('edit-note').textContent, notice: page.doc.getElementById('run-notice').textContent,
    talkShown: page.run('jobId'),
    gujlishStage: page.run('current && current.gujlish ? current.gujlish.status : null'),
  };
}
function snap(page) {
  const $ = id => find(page, id);
  return { ...screen(page),
"""
STEPS = r"""  else if (kind === 'hold') page.gate.hold[args[0]] = true;
  else if (kind === 'release') {  // the oldest answer waiting comes; later ones come at once
    page.gate.hold[args[0]] = false;
    const next = page.gate.held[args[0]].shift();
    if (!next) throw new Error(`no ${args[0]} answer is waiting`);
    next();
  } else if (kind === 'answer') page.gate.next[args[0]].push(args[1]);
  else if (kind === 'horizon') page.gate.horizon = args[0];
  else if (kind === 'run') page.run(args[0]);  // as the page itself would: select a talk, switch the view
  else if (kind === 'stage') page.serverStage(...args);
  else if (kind === 'english') page.serverEnglish(args[0]);
  else if (kind === 'server') page.serverEdit(...args);
  else if (kind === 'poll') page.run('pollFailures = 0; poll()');  // as coming back to the tab does
  else if (kind === 'tag') { for (const line of page.doc.querySelectorAll('#sheet .words')) line._tag = true; }
  else if (kind === 'clickq') { const node = page.doc.querySelector(args[0]); press(page, node); node.click(); }
  else if (kind === 'leave') {  // closing the tab or reloading: does the page ask first?
    const event = new page.events.Event_('beforeunload', { cancelable: true });
    page.window.dispatchEvent(event);
    snaps[args[0]] = { asked: event.defaultPrevented || Boolean(event._returnValue), prevented: event.defaultPrevented };
  }
  else throw new Error(`unknown step ${kind}`);"""


def swap(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise AssertionError(f"tests/test_page_fixer_compat.py's harness changed; not found once: {old[:70]!r}")
    return text.replace(old, new)


def harness() -> str:
    text = compat.HARNESS
    text = swap(text, "\n  let rev = 1;\n", GATE)
    text = swap(
        text,
        "_detach(child) { const k = this.childNodes.indexOf(child); if (k >= 0) this.childNodes.splice(k, 1);"
        " child.parentNode = null; }",
        BLUR,
    )
    start, end = (
        text.index("  function makeFix(body, changed) {"),
        text.index("  function response(status, data, url) {"),
    )
    text = text[:start] + SERVER.lstrip("\n") + text[end:]
    text = swap(text, FETCH_OLD, FETCH_NEW)
    text = swap(text, "const until = clock + 60000;", "const until = clock + gate.horizon;")
    text = swap(text, CHECKED, CHECKED + LOGGED)
    text = swap(text, EVENTS, EVENTS + EXPOSED)
    text = swap(text, "function snap(page) {\n  const $ = id => find(page, id);\n  return {\n", SCREEN.lstrip("\n"))
    text = swap(text, "  else throw new Error(`unknown step ${kind}`);", STEPS)
    return swap(
        text,
        "    const page = makePage(errors, requests);\n",
        "    const page = makePage(errors, requests); out.said = page.said;\n",
    )


# ---- What a user (and the server, and other tabs) do ----
def hold(kind):
    return ["hold", kind]  # "save" or "talk": the server works, but its answers wait


def release(kind):
    return ["release", kind]


def answer(kind, how):
    return ["answer", kind, how]


def server_edit(line, text, latin):
    return ["server", line, text, latin]


def leave(name):
    return ["leave", name]


def run(code):
    return ["run", code]


def horizon(ms):
    return ["horizon", ms]  # after each step, run only the timers due within this many ms


POLL, TAG = ["poll"], ["tag"]  # the page asks for the talk again; every line on the sheet is marked as drawn
BOTH = ["clickq", '.seg button[data-script="both"]']  # show the Gujlish under each word

FIX_APNI = [pick(0, 1), type_in(GU, "આપણી"), SAVE]  # line 0: આપણે → આપણી (found once; Gujlish "aapni" offered)
FIX_EVERYWHERE = [pick(2, 1), type_in(GU, "સત્સંગમાં"), type_in(LATIN, "satsangmaa"), SAVE]  # 4 places, lines 0, 2, 6
FIX_MAHARAJ = [pick(5, 2), type_in(GU, "મહારાજે"), SAVE]  # line 5
FIX_PASSAGE = [pick(7, 0), type_in(GU, "પેસેજ"), SAVE]  # line 7
ELSEWHERE = "આજે આપણે બધા સત્સંગ કરીશું."  # line 0 as another tab saved it

SCENARIOS = {
    "fix_shown": [hold("save"), *FIX_EVERYWHERE, snap("after")],
    "dismiss_shown": [hold("save"), pick(6, 2), DISMISS, snap("after")],
    "batched": [hold("save"), *FIX_APNI, snap("saving"), *FIX_MAHARAJ, *FIX_PASSAGE, release("save"), snap("saved")],
    "retries": [*[answer("save", "network")] * 4, answer("save", {"status": 503, "data": {"error": BUSY}}), *FIX_APNI],
    "answer_leaves_fixer": [
        BOTH,
        hold("save"),
        pick(0, 1),
        type_in(GU, "આપણી બધા"),
        type_in(LATIN, "aapni"),
        SAVE,
        snap("saving"),
        pick(0, 4),
        type_in(GU, "કરીએ"),
        snap("typing"),
        release("save"),
        snap("answered"),
    ],  # fmt: skip
    "line_changed": [
        pick(3, 1),
        type_in(GU, "કરજો"),
        server_edit(5, "café café મહારાજશ્રી", "café café maharajshri"),
        POLL,
        snap("other_line"),
        server_edit(3, "ભજન ગાઓ ભજન ગાઓ ભજન", "bhajan gao bhajan gao bhajan"),
        POLL,
        snap("its_line"),
    ],  # fmt: skip
    "redraws": [TAG, *FIX_APNI, snap("saved")],
    "poll_before_save": [hold("talk"), POLL, *FIX_APNI, release("talk"), snap("end")],
    "poll_during_save": [
        hold("save"),
        hold("talk"),
        POLL,
        *FIX_APNI,
        release("talk"),
        snap("saving"),
        release("save"),
        snap("end"),
    ],  # fmt: skip
    "refused": [
        server_edit(0, ELSEWHERE, "aaje aapne badha satsang karishu."),
        hold("save"),
        *FIX_APNI,
        pick(0, 3),
        type_in(GU, "કરીએ"),
        SAVE,
        *FIX_MAHARAJ,
        snap("saving"),
        release("save"),
        snap("end"),
    ],  # fmt: skip
    "server_error": [answer("save", {"status": 500, "data": {"error": "Internal Server Error"}}), *FIX_APNI],
    "whole_refused": [answer("save", {"status": 400, "data": {"error": "Send between 1 and 50 changes."}}), *FIX_APNI],
    "talk_gone": [answer("save", {"status": 404, "data": {"error": "Not found."}}), *FIX_APNI, leave("after")],
    "lost_answer": [answer("save", "lost"), *FIX_APNI],
    "poll_while_lost": [  # a poll answered after the server saved a fix whose answer was lost, before it is sent again
        horizon(500),
        answer("save", "lost"),
        *FIX_APNI,
        POLL,
        snap("waiting"),
        horizon(60000),
        POLL,
        snap("end"),
    ],  # fmt: skip
    "signed_out": [answer("save", {"status": 401, "data": {"error": "Sign in."}}), *FIX_APNI, *FIX_MAHARAJ],
    "leaving": [leave("idle"), hold("save"), *FIX_APNI, leave("saving"), release("save"), leave("saved")],
    # After the reviewer's findings (7 Dec):
    "lost_everywhere": [answer("save", "lost"), *FIX_EVERYWHERE],  # saved in lines 0, 2 and 6; the answer lost
    "lost_then_more": [  # a fix in the same line made while the lost one waits to go again
        horizon(500),
        answer("save", "lost"),
        *FIX_APNI,
        pick(0, 3),
        type_in(GU, "કરીએ"),
        SAVE,
        horizon(60000),
    ],  # fmt: skip
    "gateway_then_poll": [  # the gateway timed out after the server saved; a poll comes before the fix goes again
        horizon(500),
        answer("save", {"status": 502, "data": {}, "saved": True}),
        pick(0, 1),
        type_in(GU, "આપણે બધા"),
        type_in(LATIN, "aapne badha"),
        SAVE,
        POLL,
        snap("waiting"),
        horizon(60000),
    ],  # fmt: skip
    "stage_busy": [  # Gujlish is being written: saves are turned away for now, and the page keeps up with the step
        horizon(100),
        ["stage", "gujlish", "running"],
        POLL,
        hold("save"),
        *[answer("save", {"status": 503, "data": {"error": BUSY}})] * 4,
        *FIX_APNI,
        hold("talk"),
        POLL,
        release("talk"),
        release("save"),
        horizon(5000),
    ],  # fmt: skip
    "away_refused": [  # refused while another page is open; then the talk is opened again
        server_edit(0, ELSEWHERE, "aaje aapne badha satsang karishu."),
        hold("save"),
        *FIX_APNI,
        run("select(null)"),
        release("save"),
        snap("home"),
        run(f"select('{TALK_ID}')"),
        snap("back"),
    ],  # fmt: skip
    "away_lost": [  # opened again while a lost save waits to go again
        horizon(500),
        answer("save", "lost"),
        *FIX_APNI,
        run("select(null)"),
        run(f"select('{TALK_ID}')"),
        snap("back"),
        horizon(60000),
    ],  # fmt: skip
    "away_retry": [  # the save fails while live updates are paused (you were away): it waits for you to come back
        answer("save", "network"),
        pick(0, 1),
        type_in(GU, "આપણી"),
        run("napping = true; saveEdit()"),
        snap("away"),
        run("window.dispatchEvent(new Event('focus'))"),
        snap("back"),
    ],  # fmt: skip
    # After the whole-change review (8 Dec):
    "lost_then_left": [  # a fix's answer is lost, another waits behind it, and you go home before it goes again
        horizon(500),
        answer("save", "lost"),
        *FIX_APNI,
        pick(0, 3),
        type_in(GU, "કરીએ"),
        SAVE,
        run("select(null)"),
        horizon(60000),
        snap("home"),
        run(f"select('{TALK_ID}')"),
        snap("back"),
    ],  # fmt: skip
    "gateway_503": [  # the gateway's own 503 (no message from the site) after the server saved
        horizon(500),
        answer("save", {"status": 503, "data": {}, "saved": True}),
        *FIX_APNI,
        pick(0, 3),
        type_in(GU, "કરીએ"),
        SAVE,
        horizon(60000),
    ],  # fmt: skip
    "refused_then_everywhere": [  # a fix everywhere, picked in another line, made while a refused fix was on its way
        server_edit(0, ELSEWHERE, "aaje aapne badha satsang karishu."),
        hold("save"),
        *FIX_APNI,
        *FIX_EVERYWHERE,
        release("save"),
    ],  # fmt: skip
    "fix_while_starting": [  # a fix saved while a step's start is on its way
        hold("stage"),
        run("startStage('gujlish', {})"),
        *FIX_APNI,
        snap("saved"),
        release("stage"),
    ],  # fmt: skip
    "english_rows": [
        ["english", [f"English of line {n}" if text else "" for n, (text, _) in enumerate(compat.LINES)]],
        POLL,
        run("setView('translate')"),
        TAG,
        *FIX_APNI,
        snap("saved"),
    ],  # fmt: skip
}
LINE_0 = "આજે આપણે સત્સંગ કરીશું."
LINE_0_FIXED = "આજે આપણી સત્સંગ કરીશું."
LINE_5_FIXED = compat.LINES[5][0].replace("મહારાજ", "મહારાજે")
_results = None


def scenario_results() -> dict:
    """Every scenario, played once for all the tests below."""
    global _results
    if _results is None:
        payload = {
            "html": compat.page_html(),
            "talk": compat.TALK,
            "transliterate": TRANSLITERATE,
            "scenarios": SCENARIOS,
        }
        _results = run_node(harness(), payload)
    return _results


def run_node(script: str, payload: dict) -> dict:
    result = subprocess.run(
        ["node", "-e", script, str(APP_JS)], input=json.dumps(payload), capture_output=True, text=True, timeout=120
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PageFixesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = scenario_results()

    def page(self, name: str) -> dict:
        result = self.results[name]
        if result["failed"]:
            self.fail(f"{name} could not be played: {result['failed']} · page errors: {result['errors']}")
        self.assertEqual(result["errors"], [], f"{name}: the page's own errors")
        return result

    @staticmethod
    def saves(result: dict) -> list[dict]:
        """The requests that would save a fix or a dismissal."""
        paths = {f"{TALK_PATH}/{name}" for name in ("edit", "dismiss", "changes")}
        return [request for request in result["requests"] if urlsplit(request["url"]).path in paths]

    def batches(self, result: dict) -> list[list[dict]]:
        """What each save sent; every save went to /changes."""
        saves = self.saves(result)
        self.assertEqual([urlsplit(r["url"]).path for r in saves], [f"{TALK_PATH}/changes"] * len(saves))
        return [request["body"]["changes"] for request in saves]

    @staticmethod
    def said(result: dict, where: str) -> list[str]:
        return [entry["text"] for entry in result["said"] if entry["where"] == where]


class TestShownAtOnce(PageFixesTest):  # REQ-007
    def test_a_fix_shows_before_the_answer(self):
        result = self.page("fix_shown")
        after = result["snaps"]["after"]
        self.assertEqual(after["lines"]["0"], "આજે આપણે સત્સંગમાં કરીશું.")
        self.assertEqual(after["lines"]["2"], "સત્સંગમાં, સત્સંગમાં ભજન કરો")  # its comma kept
        self.assertEqual(after["lines"]["6"], "ગુરુજી બોલ્યા સત્સંગમાં")
        self.assertEqual(after["suggested"]["6"], [0, 1])  # the suggestion on the replaced word went; the other stays
        self.assertEqual((after["sel"], after["open"], after["focus"]), (None, False, "word 2:1"))
        self.assertEqual(after["note"], "Saving…")
        sent = {
            "kind": "fix", "segment": 2, "start": 1, "end": 2, "heard": "સત્સંગ", "correct": "સત્સંગમાં",
            "correct_gujlish": "satsangmaa", "everywhere": True, "remember": True, "always": False,
            "line": "સત્સંગ, સત્સંગ ભજન કરો",
        }  # fmt: skip
        self.assertEqual(self.batches(result), [[sent]])

    def test_a_dismiss_shows_before_the_answer(self):
        result = self.page("dismiss_shown")
        after = result["snaps"]["after"]
        self.assertEqual(after["suggested"]["6"], [0, 1])
        self.assertEqual(after["lines"]["6"], "ગુરુજી બોલ્યા સત્સંગ")
        self.assertEqual((after["sel"], after["open"]), (None, False))
        sent = {
            "kind": "dismiss",
            "segment": 6,
            "start": 2,
            "end": 3,
            "rule": "rule-satsang",
            "line": "ગુરુજી બોલ્યા સત્સંગ",
        }
        self.assertEqual(self.batches(result), [[sent]])


class TestSavedInOrder(PageFixesTest):  # REQ-008
    def test_changes_made_during_a_save_go_together(self):
        result = self.page("batched")
        self.assertEqual(result["snaps"]["saving"]["note"], "Saving…")
        batches = self.batches(result)
        self.assertEqual([[(c["segment"], c["correct"]) for c in batch] for batch in batches],
                         [[(0, "આપણી")], [(5, "મહારાજે"), (7, "પેસેજ")]])  # fmt: skip
        self.assertEqual(batches[0][0]["line"], LINE_0)
        saved = result["snaps"]["saved"]
        self.assertEqual((saved["lines"]["0"], saved["lines"]["5"]), (LINE_0_FIXED, LINE_5_FIXED))
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 1 place · saved to your dictionary")
        self.assertFalse([text for text in self.said(result, "edit-note")[:-1] if text.startswith("Saved")])
        first = next(k for k, r in enumerate(result["requests"]) if urlsplit(r["url"]).path.endswith("/changes"))
        reloads = [r for r in result["requests"][first:] if urlsplit(r["url"]).path == "/api/dictionary"]
        self.assertGreaterEqual(len(reloads), 2, "the dictionary is read again after each answer")

    def test_a_save_that_cannot_reach_the_server_tries_again(self):
        result = self.page("retries")
        saves = self.saves(result)
        self.assertEqual(len(saves), 6)  # four lost, one busy, then saved; nothing after
        self.assertEqual([b["at"] - a["at"] for a, b in zip(saves, saves[1:])], [1000, 2000, 4000, 8000, 10000])
        notes = [request["note"] for request in saves]  # what the note showed while each try was waited for
        self.assertEqual(notes, ["Saving…", *["Not saved yet · trying again"] * 4, BUSY])
        self.assertEqual([batch[0]["correct"] for batch in self.batches(result)], ["આપણી"] * 6)
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 1 place · saved to your dictionary")
        self.assertEqual(self.said(result, "run-notice"), [])


class TestTheOpenFixer(PageFixesTest):  # REQ-009
    def test_an_answer_leaves_the_open_fixer(self):
        result = self.page("answer_leaves_fixer")
        saving, typing, answered = (result["snaps"][name] for name in ("saving", "typing", "answered"))
        self.assertEqual(saving["lines"]["0"], "આજે આપણી બધા સત્સંગ કરીશું.")
        self.assertEqual(saving["gujlish"]["0"], "aaje … … satsang karishu.")  # two words for one typed Gujlish word
        self.assertEqual(typing["sel"], {"seg": 0, "start": 4, "end": 5})
        self.assertEqual(answered["gujlish"]["0"], "aaje aapni badha satsang karishu.")  # the server's Gujlish
        for key in ("sel", "open", "gu", "focus", "editorUnder"):
            self.assertEqual(answered[key], typing[key], key)
        self.assertEqual((answered["open"], answered["gu"], answered["focus"]), (True, "કરીએ", "#ed-gu"))
        self.assertEqual(self.said(result, "run-notice"), [])

    def test_a_changed_line_closes_its_fixer_with_a_note(self):
        result = self.page("line_changed")
        other, its = result["snaps"]["other_line"], result["snaps"]["its_line"]
        self.assertEqual(other["lines"]["5"], "café café મહારાજશ્રી")
        self.assertEqual((other["open"], other["sel"], other["gu"]), (True, {"seg": 3, "start": 1, "end": 2}, "કરજો"))
        self.assertEqual((other["focus"], other["editorUnder"]), ("#ed-gu", 3))
        self.assertEqual(its["lines"]["3"], "ભજન ગાઓ ભજન ગાઓ ભજન")
        self.assertEqual((its["open"], its["sel"]), (False, None))
        self.assertEqual(self.said(result, "run-notice"), [LINE_CHANGED])
        self.assertEqual(self.saves(result), [])


class TestOnlyChangedLines(PageFixesTest):  # REQ-010
    def test_an_answer_redraws_only_its_lines(self):
        saved = self.page("redraws")["snaps"]["saved"]
        self.assertEqual(saved["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(saved["kept"], {n: n != "0" for n in saved["kept"]})  # every line but the fixed one kept
        self.assertEqual(saved["tabStops"], 1)

    def test_polls_never_undo_a_fix(self):
        before = self.page("poll_before_save")  # a poll sent before the save, answered after it
        self.assertEqual(before["snaps"]["end"]["lines"]["0"], LINE_0_FIXED)
        during = self.page("poll_during_save")  # a poll answered while the save is on its way
        self.assertEqual(during["snaps"]["saving"]["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(during["snaps"]["end"]["lines"]["0"], LINE_0_FIXED)
        talk_reads = [r for r in during["requests"] if r["method"] == "GET" and urlsplit(r["url"]).path == TALK_PATH]
        self.assertGreaterEqual(len(talk_reads), 3, "the talk is asked for again once the save is in")


class TestRefusals(PageFixesTest):  # REQ-011
    def test_a_refused_fix_goes_back_with_its_reason(self):
        result = self.page("refused")
        self.assertEqual(result["snaps"]["saving"]["lines"]["0"], "આજે આપણી સત્સંગ કરીએ.")  # its full stop kept
        end = result["snaps"]["end"]
        self.assertEqual(end["lines"]["0"], ELSEWHERE)  # the server's words, without either fix in the line
        self.assertEqual(end["lines"]["5"], LINE_5_FIXED)  # another line's fix stays and is saved
        self.assertEqual(
            self.said(result, "run-notice"),
            [f"Couldn’t save “આપણે” → “આપણી”: {CHANGED} Couldn’t save “કરીશું.” → “કરીએ”: {HELD_BACK}"],
        )
        self.assertEqual([[c["segment"] for c in batch] for batch in self.batches(result)], [[0], [5]])
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 1 place · saved to your dictionary")

    def test_a_save_that_fails_goes_back(self):
        failed = self.page("server_error")
        self.assertEqual(failed["snaps"]["end"]["lines"]["0"], LINE_0)
        self.assertEqual(self.said(failed, "run-notice"), ["Couldn’t save 1 fix. The talk was reloaded."])
        self.assertEqual(len(self.saves(failed)), 1)
        after = failed["requests"].index(self.saves(failed)[0])
        reads = [r for r in failed["requests"][after:] if r["method"] == "GET" and urlsplit(r["url"]).path == TALK_PATH]
        self.assertTrue(reads, "the talk is read again")
        refused = self.page("whole_refused")
        self.assertEqual(refused["snaps"]["end"]["lines"]["0"], LINE_0)
        self.assertEqual(
            self.said(refused, "run-notice"), ["Couldn’t save “આપણે” → “આપણી”: Send between 1 and 50 changes."]
        )
        gone = self.page("talk_gone")
        self.assertIsNone(gone["snaps"]["end"]["talkShown"])  # the talk was deleted: it closes
        self.assertFalse(gone["snaps"]["after"]["asked"])  # and nothing is left waiting to be saved

    def test_a_save_whose_answer_was_lost_counts_once(self):
        result = self.page("lost_answer")
        self.assertEqual(
            len(self.saves(result)), 2
        )  # sent again; the server had saved it, so its line already reads so
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(self.said(result, "run-notice"), [])
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 1 place · saved to your dictionary")

    def test_a_poll_never_shows_a_save_whose_answer_was_lost(self):
        result = self.page("poll_while_lost")
        self.assertEqual(result["snaps"]["waiting"]["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(result["snaps"]["waiting"]["note"], "Not saved yet · trying again")
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(self.said(result, "run-notice"), [])  # not "Couldn't save": it was saved
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 1 place · saved to your dictionary")

    def test_changes_kept_when_signed_out_go_with_the_next(self):
        result = self.results["signed_out"]
        self.assertIsNone(result["failed"])
        self.assertEqual(result["errors"], ["the page went to /login"])  # in a browser it asks first: fixes wait
        batches = [request["body"]["changes"] for request in self.saves(result)]
        self.assertEqual([[change["segment"] for change in batch] for batch in batches], [[0], [0, 5]])


class TestReviewFindings(PageFixesTest):
    """What the section review found (7 Dec), each first seen failing."""

    def test_a_lost_answer_for_a_fix_in_several_lines_counts_as_saved(self):
        result = self.page("lost_everywhere")
        end = result["snaps"]["end"]
        fixed = (end["lines"]["0"], end["lines"]["2"], end["lines"]["6"])
        self.assertEqual(fixed, ("આજે આપણે સત્સંગમાં કરીશું.", "સત્સંગમાં, સત્સંગમાં ભજન કરો", "ગુરુજી બોલ્યા સત્સંગમાં"))
        self.assertEqual(self.said(result, "run-notice"), [])
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 4 places · saved to your dictionary")

    def test_a_lost_answer_is_sent_again_alone(self):
        result = self.page("lost_then_more")
        self.assertEqual(
            [[c["correct"] for c in batch] for batch in self.batches(result)], [["આપણી"], ["આપણી"], ["કરીએ"]]
        )
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], "આજે આપણી સત્સંગ કરીએ.")
        self.assertEqual(self.said(result, "run-notice"), [])

    def test_a_gateway_timeout_may_have_saved(self):
        result = self.page("gateway_then_poll")
        fixed = "આજે આપણે બધા સત્સંગ કરીશું."  # not "આપણે બધા બધા": the poll had the fix, and it isn't made twice
        self.assertEqual(result["snaps"]["waiting"]["lines"]["0"], fixed)
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], fixed)
        self.assertEqual(self.said(result, "run-notice"), [])

    def test_a_busy_server_does_not_stop_live_updates(self):
        result = self.page("stage_busy")
        saves = self.saves(result)
        self.assertEqual(len(saves), 3)  # turned away at once and twice more within the next 5 s
        reads = [r for r in result["requests"] if r["method"] == "GET" and urlsplit(r["url"]).path == TALK_PATH]
        self.assertGreaterEqual(len([r for r in reads if r["at"] >= saves[1]["at"]]), 2, "the step's progress is read")
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], LINE_0_FIXED)
        self.assertIn(BUSY, [request["note"] for request in saves])

    def test_a_fix_refused_while_away_is_in_the_activity_log(self):
        result = self.page("away_refused")
        log = result["snaps"]["home"]["activity"][:1]
        entry = {
            "kind": "fail",
            "text": "Couldn’t save a fix in “talk.mp3”",
            "detail": f"Couldn’t save “આપણે” → “આપણી”: {CHANGED}",
        }
        self.assertEqual(log, [entry])
        back = result["snaps"]["back"]
        self.assertEqual((back["lines"]["0"], back["note"]), (ELSEWHERE, ""))

    def test_a_talk_opened_again_mid_save_shows_at_once(self):
        result = self.page("away_lost")
        back = result["snaps"]["back"]
        self.assertTrue(back["resultShown"])
        self.assertEqual((back["lines"]["0"], back["note"]), (LINE_0_FIXED, "Saving…"))
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(self.said(result, "run-notice"), [])

    def test_retries_wait_while_you_are_away(self):
        result = self.page("away_retry")
        away, back = result["snaps"]["away"], result["snaps"]["back"]
        self.assertEqual((away["note"], away["lines"]["0"]), ("Not saved yet · trying again", LINE_0_FIXED))
        self.assertEqual((away["sent"], back["sent"]), (1, 2))  # once before you left, once when you came back
        self.assertEqual(back["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(self.said(result, "edit-note")[-1], "Saved · Fixed 1 place · saved to your dictionary")

    def test_lines_with_english_keep_it(self):
        saved = self.page("english_rows")["snaps"]["saved"]
        self.assertEqual(saved["lines"]["0"], LINE_0_FIXED)
        self.assertEqual(saved["english"], {n: f"English of line {n}" for n in saved["lines"]})
        self.assertEqual(saved["kept"], {n: n != "0" for n in saved["kept"]})


class TestWholeChangeFindings(PageFixesTest):
    """What the whole-change review found (8 Dec), each first seen failing."""

    def test_a_lost_answer_counts_as_saved_after_you_leave_the_talk(self):
        result = self.page("lost_then_left")
        sent = [[change["correct"] for change in batch] for batch in self.batches(result)]
        self.assertEqual(sent, [["આપણી"], ["આપણી"], ["કરીએ"]])
        self.assertEqual([entry for entry in result["snaps"]["home"]["activity"] if entry["kind"] == "fail"], [])
        self.assertEqual(result["snaps"]["back"]["lines"]["0"], "આજે આપણી સત્સંગ કરીએ.")

    def test_a_gateway_503_may_have_saved(self):
        result = self.page("gateway_503")
        self.assertIn("Not saved yet · trying again", self.said(result, "edit-note"))
        sent = [[change["correct"] for change in batch] for batch in self.batches(result)]
        self.assertEqual(sent, [["આપણી"], ["આપણી"], ["કરીએ"]])  # the first alone again, as after a lost answer
        self.assertEqual(result["snaps"]["end"]["lines"]["0"], "આજે આપણી સત્સંગ કરીએ.")
        self.assertEqual(self.said(result, "run-notice"), [])

    def test_later_changes_are_held_back_as_the_server_holds_them(self):
        """By the line each was picked in: a fix everywhere picked elsewhere is still saved, as in one batch."""
        result = self.page("refused_then_everywhere")
        self.assertEqual([[change["segment"] for change in batch] for batch in self.batches(result)], [[0], [2]])
        end = result["snaps"]["end"]["lines"]
        self.assertEqual(
            (end["0"], end["2"], end["6"]),
            ("આજે આપણે બધા સત્સંગમાં કરીશું.", "સત્સંગમાં, સત્સંગમાં ભજન કરો", "ગુરુજી બોલ્યા સત્સંગમાં"),
        )
        self.assertEqual(self.said(result, "run-notice"), [f"Couldn’t save “આપણે” → “આપણી”: {CHANGED}"])

    def test_a_step_just_started_stays_starting_through_a_save(self):
        self.assertEqual(self.page("fix_while_starting")["snaps"]["saved"]["gujlishStage"], "queued")


class TestLeaving(PageFixesTest):  # REQ-012
    def test_leaving_with_unsaved_fixes_asks_first(self):
        snaps = self.page("leaving")["snaps"]
        self.assertEqual([snaps[name]["asked"] for name in ("idle", "saving", "saved")], [False, True, False])
        self.assertTrue(snaps["saving"]["prevented"])


# ---- Where the page puts the new words, against the real server (REQ-007) ----
PLACE_SEGMENTS = [
    {"start": 0, "end": 4, "text": '"સુરેસ," આવ્યો. સુરેસ! (સુરેસ)'},
    {"start": 4, "end": 8, "text": "હા હા હા સુરેસ", "suggestions": [
        {"start": 0, "end": 1, "correct": "હાં", "correct_gujlish": "haan", "rule": "r1"},
        {"start": 3, "end": 4, "correct": "સુરેશ", "correct_gujlish": "suresh", "rule": "r2"},
    ]},
    {"start": 8, "end": 12, "text": "Café CAFÉ café…"},  # composed, capitals, and composed differently
    {"start": 12, "end": 16, "text": "આજે વાત કરીએ. પછી આજે વાત", "fixes": [{"start": 3, "end": 4, "heard": "પછે"}],
     "suggestions": [{"start": 2, "end": 3, "correct": "કરીએ!", "correct_gujlish": "kariye!", "rule": "r3"}]},
    {"start": 16, "end": 20, "text": "… ભજન … ભજન"},
]  # fmt: skip
PLACE_TOKENS = [
    ['"sures,"', "aavyo.", "sures!", "(sures)"],
    ["ha", "ha", "ha", "sures"],
    ["Café", "CAFÉ", "café…"],
    ["aaje", "vaat", "kariye.", "pachhi", "aaje", "vaat"],
    ["…", "bhajan", "…", "bhajan"],
]


def place(segment, start, end, heard, correct, latin, everywhere=True):
    return {
        "kind": "fix", "segment": segment, "start": start, "end": end, "heard": heard, "correct": correct,
        "correct_gujlish": latin, "everywhere": everywhere, "remember": False, "always": False,
    }  # fmt: skip


PLACE_CHANGES = [  # made one after another
    place(0, 2, 3, "સુરેસ!", "સુરેશ", "Suresh"),  # four places in two lines, each keeping its punctuation
    place(1, 1, 2, "હા", "હા જી હા", "ha ji ha"),  # one word becomes three, three times; a suggestion goes
    place(3, 0, 2, "આજે વાત", "આજ", "aaj"),  # two words become one, twice; the marks after them move back
    place(2, 0, 1, "Café", "Coffee", ""),  # any case, any composition; no Gujlish typed
    place(2, 0, 1, "Café", "Kaafi", "kaafi", everywhere=False),  # those words are no longer there
    {"kind": "dismiss", "segment": 3, "start": 1, "end": 2, "rule": "r3"},  # the suggestion where it moved to
    {"kind": "dismiss", "segment": 3, "start": 1, "end": 2, "rule": "r3"},  # already gone
    place(4, 1, 2, "ભજન", "ભજન કીર્તન", "bhajan kirtan"),
    place(4, 0, 1, "…", "—", "—"),  # a word that is only punctuation
    place(0, 1, 3, "આવ્યો. સુરેશ!", "આવ્યા સુરેશભાઈ", "aavya Sureshbhai", everywhere=False),
]
PLACEMENT = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const NAMES = ['matchPlaces', 'splitEdges', 'withEdges', 'shiftMarks', 'applyChange'];
const missing = NAMES.filter(name => !new RegExp(`\\nfunction ${name}\\(`).test(src));
if (missing.length) { process.stdout.write(JSON.stringify({ missing })); process.exit(0); }
function grab(name) {  // a top-level function of app.js, by its braces
  const at = src.search(new RegExp(`\\nfunction ${name}\\(`)) + 1;
  let depth = 0;
  for (let k = src.indexOf('{', at); k < src.length; k++) {
    if (src[k] === '{') depth++;
    if (src[k] === '}' && --depth === 0) return src.slice(at, k + 1);
  }
  throw new Error(`no end to ${name}`);
}
const constants = src.split('\n').filter(line => /^const (EDGE|words|wordKey) =/.test(line)).join('\n');
const applyChange = new Function(`${constants}\n${NAMES.map(grab).join('\n')}\nreturn applyChange;`)();
const talk = input.talk;
const out = input.changes.map(change => {
  const made = { ...change }, applied = applyChange(talk, made);
  return { applied, lines: made.lines || [], talk: JSON.parse(JSON.stringify(talk)) };
});
process.stdout.write(JSON.stringify({ out }));
"""


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class TestPlacement(LocalTalk):
    def write_talk(self):
        data = {"source": "talk.wav", "model": "flex", "mode": "mixed", "duration": 20.0, "segments": PLACE_SEGMENTS}
        (self.run_dir / "talk.flex.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (self.run_dir / "talk.flex.txt").write_text(" ".join(s["text"] for s in PLACE_SEGMENTS) + "\n", "utf-8")
        segments = [{"start": s["start"], "end": s["end"], "tokens": t} for s, t in zip(PLACE_SEGMENTS, PLACE_TOKENS)]
        gujlish = {"kind": "gujlish", "engine": "indicxlit", "segments": segments}
        (self.run_dir / "talk.flex.gujlish.json").write_text(json.dumps(gujlish, ensure_ascii=False), "utf-8")
        (self.run_dir / "talk.flex.gujlish.txt").write_text(" ".join(" ".join(t) for t in PLACE_TOKENS) + "\n", "utf-8")
        (self.root / "dictionary.json").write_text(json.dumps({"corrections": [], "gujlish": {}}), encoding="utf-8")

    def test_page_and_server_place_fixes_alike(self):
        url = f"/api/jobs/{self.job_id}"
        before = self.client.get(url).json
        self.assertEqual(len(before["gujlish_tokens"]), len(PLACE_SEGMENTS))
        talk = {"segments": before["segments"], "gujlish_tokens": before["gujlish_tokens"]}
        page = run_node(PLACEMENT, {"talk": talk, "changes": PLACE_CHANGES})
        if "missing" in page:
            self.fail(f"app.js has no {', '.join(page['missing'])}: the page can't show a fix before it is saved")
        guessed = set()  # lines whose Gujlish the page shows as "…" until the server's arrives
        for change, shown in zip(PLACE_CHANGES, page["out"]):
            with self.subTest(change=change):
                result = self.changes(change).json["results"][0]
                self.assertEqual(shown["applied"], result["ok"], result)
                saved = self.client.get(url).json
                for key in ("text", "fixes", "suggestions"):
                    self.assertEqual(
                        [s[key] for s in shown["talk"]["segments"]], [s[key] for s in saved["segments"]], key
                    )
                if change["kind"] == "fix" and len(change["correct_gujlish"].split()) != len(change["correct"].split()):
                    guessed.update(shown["lines"])
                for number, (mine, theirs) in enumerate(zip(shown["talk"]["gujlish_tokens"], saved["gujlish_tokens"])):
                    self.assertEqual(len(mine), len(theirs), number)
                    if number not in guessed:
                        self.assertEqual(mine, theirs, number)
        self.assertTrue(guessed, "a fix without its Gujlish was tried")


if __name__ == "__main__":
    unittest.main()
