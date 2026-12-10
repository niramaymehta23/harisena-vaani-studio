"""The word fixer as it behaves on 7 Dec 2026, pinned down before fixes start saving in the background. Whatever the
page does with a fix after Save (wait for the server, or show it at once and send it later), these must still hold.

The whole of web/static/app.js runs in Node, in a page built from web/templates/index.html, with a fake server and fake
timers. A user double-clicks words (shift + double-click adds words), types, and presses Save, Accept or Dismiss.
Timers and pending promises are run before anything is checked, and only what is sent and what the page shows is
checked: a fix's fields are read from a POST to /edit or from a `changes` item sent to /changes, a dismissal's from
/dismiss or a /changes item."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import jinja2

ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "web" / "static" / "app.js"
TALK_ID = "talk-1"
TYPE_A_WORD = "Type the correct word."
KEEP_TO_1000 = "Keep a fix to 1000 characters."  # web.fixes.parse_fix
REMEMBERED_UP_TO_200 = "Fixes of up to 200 characters are remembered. Untick Remember to fix a longer passage."
FIX_FIELDS = ("segment", "start", "end", "heard", "correct", "correct_gujlish", "everywhere", "remember", "always")
DISMISS_FIELDS = ("segment", "start", "end", "rule")

# The talk: Gujarati lines, their Gujlish word for word, and two dictionary suggestions on line 6. Line 1 is silent, so
# the page shows it as no line at all and every later line's number differs from its place on screen.
PASSAGE = " ".join(f"passage{n:02d}" for n in range(1, 26))  # 249 characters
LINES = [
    ("આજે આપણે સત્સંગ કરીશું.", "aaje aapne satsang karishu."),
    ("", ""),
    ("સત્સંગ, સત્સંગ ભજન કરો", "satsang, satsang bhajan karo"),
    ("ભજન કરો ભજન કરો ભજન", "bhajan karo bhajan karo bhajan"),
    ("Meeting meeting MEETING હા હા હા", "Meeting meeting MEETING ha ha ha"),
    ("café café મહારાજ", "café café maharaj"),  # the same word, composed and not
    ("ગુરુજી બોલ્યા સત્સંગ", "guruji bolya satsang"),
    (PASSAGE, PASSAGE),
]
SUGGESTIONS = {
    6: [
        {"start": 0, "end": 2, "correct": "ગુરુજીએ કહ્યું", "correct_gujlish": "", "rule": "rule-guruji"},
        {"start": 2, "end": 3, "correct": "સત્સંગમાં", "correct_gujlish": "satsangma", "rule": "rule-satsang"},
    ]
}
TALK = {
    "id": TALK_ID,
    "segments": [
        {"start": 4.0 * n, "end": 4.0 * n + 3.5, "text": text, "fixes": [], "suggestions": SUGGESTIONS.get(n, [])}
        for n, (text, _) in enumerate(LINES)
    ],
    "gujlish_tokens": [latin.split() for _, latin in LINES],
}
# What the fake server's /api/transliterate offers; anything else gets no options.
TRANSLITERATE = {"latin": {"આપણી": ["aapni"], "સત્સંગમાં": ["satsangma"], "ગુરુજીએ કહ્યું": ["gurujie kahyu"]}}

GU, LATIN = "ed-gu", "ed-latin"


def pick(line, word):
    return ["pick", line, word]  # double-click a word


def extend(line, word):
    return ["extend", line, word]  # shift + double-click: the words up to this one join the pick


def type_in(field, text):
    return ["type", field, text]


def press(button):
    return ["click", button]


def snap(name):
    return ["snap", name]  # what the fixer shows now


SAVE = press("ed-save")  # "Save ↵", or "Accept ↵" on a suggestion
NOT_EVERYWHERE = press("ed-all")  # untick "All N in this talk"
REMEMBER, ALWAYS, DISMISS = press("ed-remember"), press("ed-always"), press("ed-dismiss")  # untick, tick, dismiss
WORD_AFTER = [press("ed-more-toggle"), press("ed-right")]  # More, then "+ word after"


def fix(segment, start, end, heard, correct, correct_gujlish, everywhere=False, remember=True, always=False):
    return dict(zip(FIX_FIELDS, (segment, start, end, heard, correct, correct_gujlish, everywhere, remember, always)))


FIXES = {
    "fix_one_word": (
        [pick(0, 1), type_in(GU, "આપણી"), SAVE],
        fix(0, 1, 2, "આપણે", "આપણી", "aapni"),  # the Gujlish the transliterator offered for the typed word
    ),
    "fix_everywhere": (
        [pick(2, 1), type_in(GU, "સત્સંગમાં"), type_in(LATIN, "satsangmaa"), SAVE],
        fix(2, 1, 2, "સત્સંગ", "સત્સંગમાં", "satsangmaa", everywhere=True),
    ),
    "fix_not_everywhere_and_always": (
        [pick(2, 1), type_in(GU, "સત્સંગમાં"), NOT_EVERYWHERE, ALWAYS, SAVE],
        fix(2, 1, 2, "સત્સંગ", "સત્સંગમાં", "satsangma", always=True),
    ),
    "fix_not_remembered": (  # "Fix without asking" was ticked first: not remembered, so not always either
        [pick(0, 2), type_in(GU, "સત્સંગમાં"), ALWAYS, REMEMBER, SAVE],
        fix(0, 2, 3, "સત્સંગ", "સત્સંગમાં", "satsangma", everywhere=True, remember=False),
    ),
    "fix_two_words": (
        [pick(3, 0), extend(3, 1), type_in(GU, "ભજન કરજો"), type_in(LATIN, "bhajan karjo"), SAVE],
        fix(3, 0, 2, "ભજન કરો", "ભજન કરજો", "bhajan karjo", everywhere=True),
    ),
    "fix_three_words_picked_backwards": (  # found once, so "everywhere" is hidden and false though still ticked
        [pick(3, 3), extend(3, 1), REMEMBER, type_in(GU, "કરો ભજન કરજો"), type_in(LATIN, "karo bhajan karjo"), SAVE],
        fix(3, 1, 4, "કરો ભજન કરો", "કરો ભજન કરજો", "karo bhajan karjo", remember=False),
    ),
    "fix_with_the_word_after": (  # More, then "+ word after"; heard keeps its full stop
        [pick(0, 2), *WORD_AFTER, type_in(GU, "સત્સંગ કરીએ"), type_in(LATIN, "satsang kariye"), SAVE],
        fix(0, 2, 4, "સત્સંગ કરીશું.", "સત્સંગ કરીએ", "satsang kariye"),
    ),
    "fix_only_the_gujlish": (
        [pick(5, 2), type_in(LATIN, "mahaaraaj"), SAVE],
        fix(5, 2, 3, "મહારાજ", "મહારાજ", "mahaaraaj"),
    ),
    "accept_a_suggestion": (
        [pick(6, 2), snap("opened"), SAVE],
        fix(6, 2, 3, "સત્સંગ", "સત્સંગમાં", "satsangma"),
    ),
    "accept_a_suggestion_everywhere": (
        [pick(6, 2), press("ed-all"), SAVE],
        fix(6, 2, 3, "સત્સંગ", "સત્સંગમાં", "satsangma", everywhere=True),
    ),
    "accept_a_two_word_suggestion": (  # it has no Gujlish: the transliterator's spelling of the suggested words goes
        [pick(6, 0), SAVE],
        fix(6, 0, 2, "ગુરુજી બોલ્યા", "ગુરુજીએ કહ્યું", "gurujie kahyu"),
    ),
}
DISMISSALS = {
    "dismiss": ([pick(6, 2), DISMISS], {"segment": 6, "start": 2, "end": 3, "rule": "rule-satsang"}),
    "dismiss_two_words": ([pick(6, 1), DISMISS], {"segment": 6, "start": 0, "end": 2, "rule": "rule-guruji"}),
}
NO_WORD = {"empty": [pick(0, 1), type_in(GU, ""), SAVE], "spaces": [pick(0, 1), type_in(GU, "   "), SAVE]}
UNCHANGED = {
    "unchanged": [pick(0, 1), snap("opened"), SAVE],
    "unchanged_with_a_full_stop": [pick(0, 3), SAVE],  # "કરીશું." is offered as "કરીશું"
    "unchanged_but_spaced": [pick(0, 1), type_in(GU, "  આપણે  "), SAVE],
    "unchanged_gujlish_retyped": [pick(0, 1), type_in(LATIN, "aapne"), SAVE],
    "unchanged_gujlish_emptied": [pick(0, 1), type_in(LATIN, ""), SAVE],
    "unchanged_two_words": [pick(3, 0), extend(3, 1), SAVE],
}
WHOLE_PASSAGE = [pick(7, 0), extend(7, 24)]  # heard: 249 characters
OVER_LIMITS = {
    "over_1000": ([pick(0, 1), REMEMBER, type_in(GU, "ક" * 1001)], KEEP_TO_1000),
    "over_1000_remembered": ([pick(0, 1), type_in(GU, "ક" * 1001)], KEEP_TO_1000),
    "over_200_remembered": ([pick(0, 1), type_in(GU, "ક" * 201)], REMEMBERED_UP_TO_200),
    "gujlish_over_1000": ([pick(0, 1), REMEMBER, type_in(LATIN, "a" * 1001)], KEEP_TO_1000),
    "gujlish_over_200_remembered": ([pick(0, 1), type_in(LATIN, "a" * 201)], REMEMBERED_UP_TO_200),
    "heard_over_200_remembered": ([*WHOLE_PASSAGE, type_in(GU, "ટૂંકું"), type_in(LATIN, "tunku")], REMEMBERED_UP_TO_200),
}
WITHIN_LIMITS = {  # (steps, heard, correct, remember)
    "exactly_1000": ([pick(0, 1), REMEMBER, type_in(GU, "ક" * 1000), SAVE], "આપણે", "ક" * 1000, False),
    "exactly_200_remembered": ([pick(0, 1), type_in(GU, "ક" * 200), SAVE], "આપણે", "ક" * 200, True),
    "over_200_not_remembered": ([pick(0, 1), REMEMBER, type_in(GU, "ક" * 201), SAVE], "આપણે", "ક" * 201, False),
    "heard_over_200_not_remembered": (
        [*WHOLE_PASSAGE, REMEMBER, type_in(GU, "ટૂંકું"), type_in(LATIN, "tunku"), SAVE],
        PASSAGE,
        "ટૂંકું",
        False,
    ),
}
COUNTS = {  # snap: (what the user did since the last snap, "fix everywhere" shown, the count it shows, ticked)
    "once": ([pick(0, 0)], False, None, None),
    "four": ([pick(0, 2)], True, "4", True),
    "four_unticked": ([NOT_EVERYWHERE], True, "4", False),
    "with_a_comma": ([pick(2, 0)], True, "4", True),  # "સત્સંગ," counts as "સત્સંગ"; a new pick starts ticked again
    "two_words": ([pick(3, 0), extend(3, 1)], True, "3", True),
    "any_case": ([pick(4, 0)], True, "3", True),
    "three_ha": ([pick(4, 3)], True, "3", True),
    "ha_ha_without_overlaps": ([extend(4, 4)], False, None, None),  # "હા હા" in "હા હા હા" is found once
    "composed_or_not": ([pick(5, 0)], True, "2", True),
    "on_a_suggestion": ([pick(6, 2)], True, "4", False),
    "after_a_suggestion": ([pick(0, 2)], True, "4", True),
    "three_words_once": ([pick(3, 3), extend(3, 1)], False, None, None),
}
SCENARIOS = {
    **{name: steps for name, (steps, _) in FIXES.items()},
    **{name: steps for name, (steps, _) in DISMISSALS.items()},
    **NO_WORD,
    **UNCHANGED,
    **{name: [*steps, snap("before"), SAVE] for name, (steps, _) in OVER_LIMITS.items()},
    **{name: steps for name, (steps, *_) in WITHIN_LIMITS.items()},
    "counts": [step for name, (steps, *_) in COUNTS.items() for step in (*steps, snap(name))],
}


def page_html() -> str:
    """index.html as the local site serves it: one model, no password."""
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(ROOT / "web" / "templates"), autoescape=True)
    return env.get_template("index.html").render(
        hosted=False,
        has_password=False,
        models=["flex"],
        max_upload_mb=4096,
        upload_limit="4 GB",
        max_minutes=0,
        retention_hours=0,
        chunk_bytes=8 * 1024 * 1024,
        url_for=lambda endpoint, **values: f"/{endpoint}/{values.get('filename', '')}",
    )


HARNESS = r"""
'use strict';
const fs = require('fs');
const vm = require('vm');
const SRC = fs.readFileSync(process.argv[1], 'utf8');
const INPUT = JSON.parse(fs.readFileSync(0, 'utf8'));
const describe = error => (error && error.stack ? error.stack.split('\n').slice(0, 4).join(' | ') : String(error));
let pageErrors = null;  // the scenario running now: errors the page would print to its console
process.on('unhandledRejection', reason => { if (pageErrors) pageErrors.push(`unhandled rejection: ${describe(reason)}`); });

// ---- CSS selectors: type, #id, .class, [attr], [attr="v"] (and ~= |= ^= $= *=), a few pseudo-classes, and the
// descendant, >, + and ~ combinators ----
const parsed = new Map();
function splitTop(text, sep) {
  const parts = []; let depth = 0, quote = null, start = 0;
  for (let k = 0; k < text.length; k++) {
    const ch = text[k];
    if (quote) { if (ch === quote) quote = null; continue; }
    if (ch === '"' || ch === "'") quote = ch;
    else if (ch === '(' || ch === '[') depth++;
    else if (ch === ')' || ch === ']') depth--;
    else if (ch === sep && depth === 0) { parts.push(text.slice(start, k)); start = k + 1; }
  }
  return [...parts, text.slice(start)];
}
function closing(text, at, open, close) {
  let depth = 0, quote = null;
  for (let k = at; k < text.length; k++) {
    const ch = text[k];
    if (quote) { if (ch === quote) quote = null; continue; }
    if (ch === '"' || ch === "'") quote = ch;
    else if (ch === open) depth++;
    else if (ch === close && --depth === 0) return k;
  }
  throw new Error(`bad selector: ${text}`);
}
function parseSelector(text) {
  text = String(text);
  if (!parsed.has(text)) parsed.set(text, splitTop(text, ',').map(group => parseComplex(group.trim())));
  return parsed.get(text);
}
function parseComplex(text) {
  const parts = []; let k = 0, combinator = null;
  while (k < text.length) {
    let space = false;
    while (k < text.length && /\s/.test(text[k])) { k++; space = true; }
    if (k >= text.length) break;
    if ('>+~'.includes(text[k])) { combinator = text[k++]; continue; }
    if (space && parts.length && !combinator) combinator = ' ';
    const [compound, next] = parseCompound(text, k);
    if (next === k) throw new Error(`unsupported selector: ${text}`);
    compound.combinator = parts.length ? combinator || ' ' : null;
    parts.push(compound); combinator = null; k = next;
  }
  if (!parts.length) throw new Error(`empty selector: ${text}`);
  return parts;
}
function parseCompound(text, k) {
  const c = { tag: null, ids: [], classes: [], attrs: [], pseudos: [] };
  let m = /^(\*|[a-zA-Z][\w-]*)/.exec(text.slice(k));
  if (m) { if (m[1] !== '*') c.tag = m[1].toLowerCase(); k += m[0].length; }
  for (;;) {
    const rest = text.slice(k);
    if (text[k] === '#' && (m = /^#([\w-]+)/.exec(rest))) { c.ids.push(m[1]); k += m[0].length; }
    else if (text[k] === '.' && (m = /^\.([\w-]+)/.exec(rest))) { c.classes.push(m[1]); k += m[0].length; }
    else if (text[k] === '[') {
      const end = closing(text, k, '[', ']');
      m = /^\s*([\w:-]+)\s*(?:([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\s"']*)))?\s*$/.exec(text.slice(k + 1, end));
      if (!m) throw new Error(`unsupported selector: ${text}`);
      c.attrs.push({ name: m[1].toLowerCase(), op: m[2] || null, value: m[3] ?? m[4] ?? m[5] ?? '' });
      k = end + 1;
    } else if (text[k] === ':' && (m = /^::?([\w-]+)/.exec(rest))) {
      k += m[0].length;
      let arg = null;
      if (text[k] === '(') { const end = closing(text, k, '(', ')'); arg = text.slice(k + 1, end).trim(); k = end + 1; }
      const name = m[1].toLowerCase();
      c.pseudos.push({ name, arg: ['not', 'is', 'where', 'has'].includes(name) ? parseSelector(arg) : arg });
    } else break;
  }
  return [c, k];
}
function matchAttr(node, { name, op, value }) {
  const actual = node.getAttribute(name);
  if (actual == null) return false;
  if (!op) return true;
  if (op === '=') return actual === value;
  if (op === '~=') return actual.split(/\s+/).includes(value);
  if (op === '|=') return actual === value || actual.startsWith(`${value}-`);
  if (op === '^=') return value !== '' && actual.startsWith(value);
  if (op === '$=') return value !== '' && actual.endsWith(value);
  return value !== '' && actual.includes(value);
}
const siblingsOf = node => (node.parentNode ? node.parentNode.childNodes.filter(n => n.nodeType === 1) : [node]);
function descendantsOf(root) {
  const out = [];
  const walk = node => { for (const child of node.childNodes) if (child.nodeType === 1) { out.push(child); walk(child); } };
  walk(root);
  return out;
}
function matchCompound(node, c, scope) {
  if (!node || node.nodeType !== 1) return false;
  if (c.tag && node.localName.toLowerCase() !== c.tag) return false;
  for (const id of c.ids) if (node.getAttribute('id') !== id) return false;
  if (c.classes.length) {
    const list = (node.getAttribute('class') || '').split(/\s+/);
    for (const name of c.classes) if (!list.includes(name)) return false;
  }
  for (const attr of c.attrs) if (!matchAttr(node, attr)) return false;
  for (const { name, arg } of c.pseudos) {
    const siblings = siblingsOf(node), active = node.ownerDocument.activeElement;
    const ok = {
      not: () => !matchesAny(node, arg, scope), is: () => matchesAny(node, arg, scope), where: () => matchesAny(node, arg, scope),
      has: () => descendantsOf(node).some(d => matchesAny(d, arg, node)), scope: () => node === scope,
      'first-child': () => siblings[0] === node, 'last-child': () => siblings[siblings.length - 1] === node,
      'only-child': () => siblings.length === 1, 'nth-child': () => String(siblings.indexOf(node) + 1) === arg,
      checked: () => Boolean(node.checked || (node.localName === 'option' && node.selected)),
      disabled: () => Boolean(node.disabled), enabled: () => !node.disabled, empty: () => node.childNodes.length === 0,
      focus: () => active === node, 'focus-visible': () => active === node, 'focus-within': () => node.contains(active),
      hover: () => false, active: () => false,
    }[name];
    if (!ok) throw new Error(`unsupported selector :${name}`);
    if (!ok()) return false;
  }
  return true;
}
function matchComplex(node, parts, k, scope) {
  if (!matchCompound(node, parts[k], scope)) return false;
  if (k === 0) return true;
  const how = parts[k].combinator;
  if (how === '>') return matchComplex(node.parentElement, parts, k - 1, scope);
  if (how === ' ') {
    for (let up = node.parentElement; up; up = up.parentElement) if (matchComplex(up, parts, k - 1, scope)) return true;
    return false;
  }
  const siblings = siblingsOf(node), at = siblings.indexOf(node);
  if (how === '+') return at > 0 && matchComplex(siblings[at - 1], parts, k - 1, scope);
  return siblings.slice(0, at).some(sibling => matchComplex(sibling, parts, k - 1, scope));
}
const matchesAny = (node, groups, scope) => groups.some(parts => matchComplex(node, parts, parts.length - 1, scope));

// ---- HTML ----
const VOID = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr']);
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', times: '×', hellip: '…', middot: '·' };
const decode = text => text.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (whole, code) => (code[0] !== '#' ? ENTITIES[code] ?? whole
  : String.fromCodePoint(code[1].toLowerCase() === 'x' ? parseInt(code.slice(2), 16) : parseInt(code.slice(1), 10))));
const escapeText = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

// ---- One page: a document from the template, the window it runs in, a fake server and fake timers ----
function makePage(errors, requests) {
  let doc = null, clock = 0, order = 0, ids = 0, ctxJSON = JSON;
  const timers = new Map();
  const talk = JSON.parse(JSON.stringify(INPUT.talk));
  let rev = 1;

  class Target {
    constructor() { this._listeners = new Map(); }
    addEventListener(type, fn, options) {
      if (!fn) return;
      const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
      const once = Boolean(options && typeof options === 'object' && options.once);
      const list = this._listeners.get(type) || [];
      if (!list.some(l => l.fn === fn && l.capture === capture)) list.push({ fn, capture, once });
      this._listeners.set(type, list);
    }
    removeEventListener(type, fn, options) {
      const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
      this._listeners.set(type, (this._listeners.get(type) || []).filter(l => !(l.fn === fn && l.capture === capture)));
    }
    _invoke(event, phase) {
      event.currentTarget = this;
      for (const l of [...(this._listeners.get(event.type) || [])]) {
        if (event._stopNow) return;
        if ((phase === 'capture' && !l.capture) || (phase === 'bubble' && l.capture)) continue;
        if (l.once) this.removeEventListener(event.type, l.fn, l.capture);
        try { if (typeof l.fn === 'function') l.fn.call(this, event); else l.fn.handleEvent(event); }
        catch (error) { errors.push(describe(error)); }
      }
      const handler = phase === 'capture' ? null : (this._handlers || this)[`on${event.type}`];
      if (typeof handler === 'function' && !event._stopNow) {
        try { if (handler.call(this, event) === false) event.preventDefault(); } catch (error) { errors.push(describe(error)); }
      }
    }
    dispatchEvent(event) {
      event.target = this;
      const path = [this];
      if (this instanceof Node_) {
        for (let n = this.parentNode; n; n = n.parentNode) path.push(n);
        if (path[path.length - 1] === doc) path.push(windowTarget);
      }
      event._path = path;
      for (let k = path.length - 1; k > 0 && !event._stop; k--) path[k]._invoke(event, 'capture');
      if (!event._stop) path[0]._invoke(event, 'target');
      if (event.bubbles) for (let k = 1; k < path.length && !event._stop; k++) path[k]._invoke(event, 'bubble');
      event.currentTarget = null;
      return !event.defaultPrevented;
    }
  }
  const windowTarget = new Target();

  class Event_ {
    constructor(type, init = {}) {
      this.type = String(type); this.bubbles = Boolean(init.bubbles); this.cancelable = Boolean(init.cancelable);
      this.composed = Boolean(init.composed); this.defaultPrevented = false; this.isTrusted = true;
      this.target = null; this.currentTarget = null; this.timeStamp = clock;
      this._stop = false; this._stopNow = false; this._path = []; this._returnValue = undefined;
      for (const [key, value] of Object.entries(init)) if (!(key in this)) this[key] = value;
    }
    preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
    stopPropagation() { this._stop = true; }
    stopImmediatePropagation() { this._stop = this._stopNow = true; }
    composedPath() { return [...this._path]; }
    get srcElement() { return this.target; }
    get returnValue() { return this._returnValue === undefined ? !this.defaultPrevented : this._returnValue; }
    set returnValue(value) { this._returnValue = value; if (value === false) this.preventDefault(); }
  }
  const MOUSE = { detail: 0, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, button: 0, buttons: 0, clientX: 0, clientY: 0, relatedTarget: null };
  class MouseEvent_ extends Event_ { constructor(type, init = {}) { super(type, { ...MOUSE, ...init }); } }
  class PointerEvent_ extends MouseEvent_ { constructor(type, init = {}) { super(type, { pointerType: 'mouse', pointerId: 1, isPrimary: true, ...init }); } }
  class KeyboardEvent_ extends Event_ { constructor(type, init = {}) { super(type, { key: '', code: '', shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, repeat: false, isComposing: false, ...init }); } }
  class InputEvent_ extends Event_ { constructor(type, init = {}) { super(type, { data: null, inputType: '', isComposing: false, ...init }); } }
  class FocusEvent_ extends Event_ { constructor(type, init = {}) { super(type, { relatedTarget: null, ...init }); } }
  class SubmitEvent_ extends Event_ { constructor(type, init = {}) { super(type, { submitter: null, ...init }); } }
  class CustomEvent_ extends Event_ { constructor(type, init = {}) { super(type, { detail: null, ...init }); } }

  class Node_ extends Target {
    constructor(nodeType) { super(); this.nodeType = nodeType; this.parentNode = null; this.childNodes = []; }
    get ownerDocument() { return doc; }
    get parentElement() { const p = this.parentNode; return p && p.nodeType === 1 ? p : null; }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    get nextSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null; }
    get previousSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) - 1] || null : null; }
    get nextElementSibling() { const s = siblingsOf(this); return this.parentNode ? s[s.indexOf(this) + 1] || null : null; }
    get previousElementSibling() { const s = siblingsOf(this); return this.parentNode ? s[s.indexOf(this) - 1] || null : null; }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === doc; }
    get textContent() { return this.childNodes.map(c => (c.nodeType === 8 ? '' : c.textContent)).join(''); }
    set textContent(value) { this.replaceChildren(...(value == null || value === '' ? [] : [new Text_(String(value))])); }
    hasChildNodes() { return this.childNodes.length > 0; }
    contains(other) { for (let n = other; n; n = n.parentNode) if (n === this) return true; return false; }
    getRootNode() { let n = this; while (n.parentNode) n = n.parentNode; return n; }
    _take(nodes) {  // strings become text; a fragment gives its children; each leaves its old place
      const out = [];
      for (const n of nodes) {
        if (n && typeof n === 'object' && n.nodeType === 11) out.push(...n.childNodes);
        else out.push(n && typeof n === 'object' && n.nodeType ? n : new Text_(String(n)));
      }
      for (const n of out) {
        if (n.contains(this)) throw new Error('HierarchyRequestError: a node cannot go inside itself');
        if (n.parentNode) n.parentNode._detach(n);
      }
      return out;
    }
    _detach(child) { const k = this.childNodes.indexOf(child); if (k >= 0) this.childNodes.splice(k, 1); child.parentNode = null; }
    _insert(nodes, at) { this.childNodes.splice(at, 0, ...nodes); for (const n of nodes) n.parentNode = this; }
    append(...nodes) { const list = this._take(nodes); this._insert(list, this.childNodes.length); }
    prepend(...nodes) { const list = this._take(nodes); this._insert(list, 0); }
    appendChild(node) { this.append(node); return node; }
    insertBefore(node, ref) {
      if (!ref) return this.appendChild(node);
      const list = this._take([node]); this._insert(list, this.childNodes.indexOf(ref)); return node;
    }
    removeChild(child) { this._detach(child); return child; }
    replaceChild(node, old) { this.insertBefore(node, old); this._detach(old); return old; }
    replaceChildren(...nodes) { const list = this._take(nodes); for (const c of [...this.childNodes]) this._detach(c); this._insert(list, 0); }
    remove() { if (this.parentNode) this.parentNode._detach(this); }
    before(...nodes) { const p = this.parentNode; if (!p) return; const list = p._take(nodes); p._insert(list, p.childNodes.indexOf(this)); }
    after(...nodes) { const p = this.parentNode; if (!p) return; const list = p._take(nodes); p._insert(list, p.childNodes.indexOf(this) + 1); }
    replaceWith(...nodes) {
      const p = this.parentNode; if (!p) return;
      const list = p._take(nodes.filter(n => n !== this)), at = p.childNodes.indexOf(this);
      p._detach(this); p._insert(list, at);
    }
    querySelectorAll(selector) {
      const groups = parseSelector(selector), scope = this.nodeType === 1 ? this : null;
      return descendantsOf(this).filter(n => matchesAny(n, groups, scope));
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
    getElementsByTagName(name) { return this.querySelectorAll(name); }
    getElementsByClassName(names) { return this.querySelectorAll(names.trim().split(/\s+/).map(n => `.${n}`).join('')); }
  }
  class Text_ extends Node_ {
    constructor(data, nodeType = 3) { super(nodeType); this.data = String(data); }
    get textContent() { return this.data; }
    set textContent(value) { this.data = value == null ? '' : String(value); }
    get nodeValue() { return this.data; }
    set nodeValue(value) { this.data = String(value); }
    get wholeText() { return this.data; }
    get length() { return this.data.length; }
    get nodeName() { return this.nodeType === 8 ? '#comment' : '#text'; }
    cloneNode() { return new Text_(this.data, this.nodeType); }
  }
  class Fragment_ extends Node_ {
    constructor() { super(11); }
    get nodeName() { return '#document-fragment'; }
    get children() { return this.childNodes.filter(c => c.nodeType === 1); }
    getElementById(id) { return descendantsOf(this).find(n => n.getAttribute('id') === id) || null; }
    cloneNode(deep) { const copy = new Fragment_(); if (deep) copy.append(...this.childNodes.map(c => c.cloneNode(true))); return copy; }
  }

  function makeClassList(node) {
    const read = () => (node.getAttribute('class') || '').split(/\s+/).filter(Boolean);
    const write = list => node.setAttribute('class', list.join(' '));
    const list = {
      add: (...names) => { const now = read(); for (const n of names) if (!now.includes(n)) now.push(n); write(now); },
      remove: (...names) => { if (node.hasAttribute('class')) write(read().filter(n => !names.includes(n))); },
      contains: name => read().includes(name),
      toggle: (name, force) => {
        const want = force === undefined ? !read().includes(name) : Boolean(force);
        if (want) list.add(name); else list.remove(name);
        return want;
      },
      replace: (from, to) => { const now = read(); const k = now.indexOf(from); if (k < 0) return false; now[k] = to; write(now); return true; },
      item: k => read()[k] ?? null,
      forEach: (fn, self) => read().forEach(fn, self),
      toString: () => node.getAttribute('class') || '',
      [Symbol.iterator]: () => read()[Symbol.iterator](),
    };
    Object.defineProperty(list, 'length', { get: () => read().length });
    Object.defineProperty(list, 'value', { get: () => node.getAttribute('class') || '', set: v => node.setAttribute('class', v) });
    return list;
  }
  function makeDataset(node) {
    const attr = key => `data-${String(key).replace(/[A-Z]/g, c => `-${c.toLowerCase()}`)}`;
    const key = name => name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
    return new Proxy({}, {
      get: (_, k) => (typeof k === 'string' && node.hasAttribute(attr(k)) ? node.getAttribute(attr(k)) : undefined),
      set: (_, k, v) => { node.setAttribute(attr(k), String(v)); return true; },
      has: (_, k) => typeof k === 'string' && node.hasAttribute(attr(k)),
      deleteProperty: (_, k) => { node.removeAttribute(attr(k)); return true; },
      ownKeys: () => node.getAttributeNames().filter(n => n.startsWith('data-')).map(key),
      getOwnPropertyDescriptor: (_, k) => (typeof k === 'string' && node.hasAttribute(attr(k))
        ? { value: node.getAttribute(attr(k)), enumerable: true, configurable: true, writable: true } : undefined),
    });
  }
  const FOCUSABLE = new Set(['a', 'button', 'input', 'select', 'textarea', 'summary']);
  const FORM_CONTROLS = new Set(['button', 'input', 'select', 'textarea', 'option', 'fieldset']);
  class Element_ extends Node_ {
    constructor(name) {
      super(1); this.localName = name; this._attrs = new Map(); this._classList = null; this._dataset = null;
      this.style = { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; }, getPropertyValue(k) { return this[k] || ''; } };
    }
    get tagName() { return this.localName.toUpperCase(); }
    get nodeName() { return this.tagName; }
    getAttribute(name) { name = String(name).toLowerCase(); return this._attrs.has(name) ? this._attrs.get(name) : null; }
    setAttribute(name, value) { this._attrs.set(String(name).toLowerCase(), String(value)); }
    removeAttribute(name) { this._attrs.delete(String(name).toLowerCase()); }
    hasAttribute(name) { return this._attrs.has(String(name).toLowerCase()); }
    toggleAttribute(name, force) {
      const want = force === undefined ? !this.hasAttribute(name) : Boolean(force);
      if (want && !this.hasAttribute(name)) this.setAttribute(name, ''); else if (!want) this.removeAttribute(name);
      return want;
    }
    getAttributeNames() { return [...this._attrs.keys()]; }
    get attributes() { return [...this._attrs].map(([name, value]) => ({ name, value })); }
    get classList() { return this._classList || (this._classList = makeClassList(this)); }
    get dataset() { return this._dataset || (this._dataset = makeDataset(this)); }
    get children() { return this.childNodes.filter(c => c.nodeType === 1); }
    get childElementCount() { return this.children.length; }
    get firstElementChild() { return this.children[0] || null; }
    get lastElementChild() { const c = this.children; return c[c.length - 1] || null; }
    get innerText() { return this.textContent; }
    set innerText(value) { this.textContent = value; }
    get innerHTML() { return this.childNodes.map(serialize).join(''); }
    set innerHTML(html) { this.replaceChildren(parseHTML(String(html))); }
    get outerHTML() { return serialize(this); }
    insertAdjacentElement(where, node) {
      ({ beforebegin: () => this.before(node), afterbegin: () => this.prepend(node), beforeend: () => this.append(node), afterend: () => this.after(node) })[where.toLowerCase()]();
      return node;
    }
    insertAdjacentHTML(where, html) { this.insertAdjacentElement(where, parseHTML(String(html))); }
    insertAdjacentText(where, text) { this.insertAdjacentElement(where, new Text_(text)); }
    cloneNode(deep) {
      const copy = new Element_(this.localName);
      for (const [name, value] of this._attrs) copy._attrs.set(name, value);
      if (deep) copy.append(...this.childNodes.map(c => c.cloneNode(true)));
      return copy;
    }
    matches(selector) { return matchesAny(this, parseSelector(selector), this); }
    closest(selector) {
      const groups = parseSelector(selector);
      for (let n = this; n && n.nodeType === 1; n = n.parentNode) if (matchesAny(n, groups, this)) return n;
      return null;
    }
    getElementById(id) { return descendantsOf(this).find(n => n.getAttribute('id') === id) || null; }
    get type() {
      const type = this.getAttribute('type');
      return type ? type.toLowerCase() : this.localName === 'button' ? 'submit' : this.localName === 'input' ? 'text' : '';
    }
    set type(value) { this.setAttribute('type', value); }
    get tabIndex() {
      const value = parseInt(this.getAttribute('tabindex'), 10);
      return Number.isNaN(value) ? (FOCUSABLE.has(this.localName) ? 0 : -1) : value;
    }
    set tabIndex(value) { this.setAttribute('tabindex', String(Math.trunc(Number(value)))); }
    get options() { return this.querySelectorAll('option'); }
    get selectedOptions() { const o = this._chosen(); return o ? [o] : []; }
    get selectedIndex() { return this.options.indexOf(this._chosen()); }
    set selectedIndex(k) { this.options.forEach((o, i) => { o._selected = i === k; }); }
    _chosen() { const options = this.options; return options.find(o => o.selected) || options[0] || null; }
    get selected() { return this._selected ?? this.hasAttribute('selected'); }
    set selected(value) { this._selected = Boolean(value); }
    get value() {
      if (this.localName === 'select') { const o = this._chosen(); return o ? o.value : ''; }
      if (this.localName === 'option') return this.hasAttribute('value') ? this.getAttribute('value') : this.textContent;
      if (this.localName === 'textarea') return this._value ?? this.textContent;
      return this._value ?? this.getAttribute('value') ?? '';
    }
    set value(value) {
      value = value == null ? '' : String(value);
      if (this.localName === 'select') { for (const o of this.options) o._selected = o.value === value; return; }
      if (this.localName === 'option') { this.setAttribute('value', value); return; }
      this._value = value;
    }
    get defaultValue() { return this.getAttribute('value') ?? ''; }
    get checked() { return this._checked ?? this.hasAttribute('checked'); }
    set checked(value) { this._checked = Boolean(value); }
    get defaultChecked() { return this.hasAttribute('checked'); }
    get form() { return this.closest('form'); }
    get elements() { return this.querySelectorAll('button, input, select, textarea, fieldset'); }
    get isContentEditable() { return false; }
    get offsetWidth() { return 0; } get offsetHeight() { return 0; } get offsetTop() { return 0; } get offsetLeft() { return 0; }
    get clientWidth() { return 0; } get clientHeight() { return 0; } get scrollWidth() { return 0; } get scrollHeight() { return 0; }
    get offsetParent() { return this.parentElement; }
    getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 }; }
    getClientRects() { return []; }
    scrollIntoView() {} scrollTo() {} scrollBy() {} setSelectionRange() {} setRangeText() {} select() {}
    setPointerCapture() {} releasePointerCapture() {} hasPointerCapture() { return false; }
    animate() { return { finished: Promise.resolve(), cancel() {}, finish() {}, play() {}, pause() {}, onfinish: null }; }
    getAnimations() { return []; }
    attachShadow() { throw new Error('no shadow DOM in this test page'); }
    focus() { if (!(FORM_CONTROLS.has(this.localName) && this.disabled)) doc._active = this; }
    blur() { if (doc._active === this) doc._active = null; }
    click() {
      if (FORM_CONTROLS.has(this.localName) && this.disabled) return;  // a disabled control is not clicked at all
      const checkable = this.localName === 'input' && ['checkbox', 'radio'].includes(this.type);
      const was = checkable ? this.checked : null;
      if (checkable) this.checked = this.type === 'radio' ? true : !was;
      const passed = this.dispatchEvent(new MouseEvent_('click', { bubbles: true, cancelable: true, composed: true, detail: 1 }));
      if (checkable) {
        if (!passed) this.checked = was;
        else if (this.checked !== was) {
          this.dispatchEvent(new Event_('input', { bubbles: true, composed: true }));
          this.dispatchEvent(new Event_('change', { bubbles: true }));
        }
        return;
      }
      if (!passed) return;
      if ((this.localName === 'button' || this.localName === 'input') && this.type === 'submit') { const form = this.form; if (form) form.requestSubmit(this); return; }
      if (this.localName === 'label') {
        const control = this.htmlFor ? doc.getElementById(this.htmlFor) : this.querySelector('input, select, textarea, button');
        if (control && control !== this) control.click();
      }
      if (this.localName === 'summary' && this.parentElement && this.parentElement.localName === 'details') this.parentElement.open = !this.parentElement.open;
    }
    requestSubmit(submitter = null) {
      if (this.dispatchEvent(new SubmitEvent_('submit', { bubbles: true, cancelable: true, submitter }))) {
        errors.push(`form #${this.id || '?'} was submitted for real: the page would have reloaded`);
      }
    }
    submit() { errors.push(`form #${this.id || '?'} was submitted for real: the page would have reloaded`); }
    reset() {}
    checkValidity() { return true; } reportValidity() { return true; } setCustomValidity() {}
    showModal() { this.setAttribute('open', ''); }
    show() { this.setAttribute('open', ''); }
    close(value) {
      if (!this.hasAttribute('open')) return;
      this.removeAttribute('open');
      if (value !== undefined) this.returnValue = String(value);
      this.dispatchEvent(new Event_('close'));
    }
  }
  const STRINGS = { id: 'id', className: 'class', title: 'title', lang: 'lang', placeholder: 'placeholder', href: 'href', htmlFor: 'for',
    name: 'name', role: 'role', src: 'src', alt: 'alt', rel: 'rel', action: 'action', method: 'method', dir: 'dir',
    autocomplete: 'autocomplete', inputMode: 'inputmode', enterKeyHint: 'enterkeyhint', accept: 'accept', download: 'download', target: 'target' };
  for (const [prop, attr] of Object.entries(STRINGS)) {
    Object.defineProperty(Element_.prototype, prop, { get() { return this.getAttribute(attr) ?? ''; }, set(v) { this.setAttribute(attr, v); }, configurable: true });
  }
  const BOOLEANS = { hidden: 'hidden', disabled: 'disabled', open: 'open', multiple: 'multiple', readOnly: 'readonly', required: 'required', autofocus: 'autofocus', noValidate: 'novalidate' };
  for (const [prop, attr] of Object.entries(BOOLEANS)) {
    Object.defineProperty(Element_.prototype, prop, { get() { return this.hasAttribute(attr); }, set(v) { this.toggleAttribute(attr, Boolean(v)); }, configurable: true });
  }

  class Document_ extends Node_ {
    constructor() {
      super(9); this._active = null; this.hidden = false; this.visibilityState = 'visible'; this.readyState = 'complete';
      this.cookie = ''; this.title = ''; this.referrer = '';
    }
    get nodeName() { return '#document'; }
    get documentElement() { return this.childNodes.find(c => c.nodeType === 1) || null; }
    get head() { const root = this.documentElement; return (root && root.children.find(c => c.localName === 'head')) || null; }
    get body() { const root = this.documentElement; return (root && root.children.find(c => c.localName === 'body')) || null; }
    get activeElement() { const a = this._active; return a && a.isConnected ? a : this.body; }
    get defaultView() { return sandbox; }
    get location() { return location; }
    createElement(name) { return new Element_(String(name).toLowerCase()); }
    createElementNS(_, name) { return new Element_(String(name)); }
    createTextNode(text) { return new Text_(text); }
    createComment(text) { return new Text_(text, 8); }
    createDocumentFragment() { return new Fragment_(); }
    createEvent() { return new Event_(''); }
    createRange() {
      return { selectNodeContents() {}, setStart() {}, setEnd() {}, setStartBefore() {}, setEndAfter() {}, collapse() {},
        intersectsNode: () => false, getBoundingClientRect: () => ({ top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }),
        commonAncestorContainer: this.body, collapsed: true, toString: () => '' };
    }
    getElementById(id) { return descendantsOf(this).find(n => n.getAttribute('id') === id) || null; }
    getSelection() { return selection; }
    hasFocus() { return true; }
    execCommand() { return false; }
    elementFromPoint() { return null; }
  }

  function serialize(node) {
    if (node.nodeType === 3) return escapeText(node.data);
    if (node.nodeType !== 1) return '';
    const attrs = [...node._attrs].map(([name, value]) => ` ${name}="${value.replace(/&/g, '&amp;').replace(/"/g, '&quot;')}"`).join('');
    return VOID.has(node.localName) ? `<${node.localName}${attrs}>` : `<${node.localName}${attrs}>${node.childNodes.map(serialize).join('')}</${node.localName}>`;
  }
  function parseHTML(html) {
    const root = new Fragment_(), stack = [root];
    let k = 0;
    while (k < html.length) {
      if (html.startsWith('<!--', k)) { const end = html.indexOf('-->', k + 4); k = end < 0 ? html.length : end + 3; continue; }
      if (html.startsWith('<!', k) || html.startsWith('<?', k)) { const end = html.indexOf('>', k); k = end < 0 ? html.length : end + 1; continue; }
      if (html.startsWith('</', k)) {
        const end = html.indexOf('>', k), name = html.slice(k + 2, end).trim().toLowerCase();
        for (let d = stack.length - 1; d > 0; d--) if (stack[d].localName === name) { stack.length = d; break; }
        k = end + 1; continue;
      }
      if (html[k] === '<' && /[a-zA-Z]/.test(html[k + 1] || '')) {
        let j = k + 1;
        while (j < html.length && !/[\s/>]/.test(html[j])) j++;
        const node = new Element_(html.slice(k + 1, j).toLowerCase());
        let selfClosing = false;
        for (;;) {
          while (j < html.length && /\s/.test(html[j])) j++;
          if (j >= html.length) break;
          if (html[j] === '>') { j++; break; }
          if (html.startsWith('/>', j)) { selfClosing = true; j += 2; break; }
          if (html[j] === '/') { j++; continue; }
          let e = j;
          while (e < html.length && !/[\s=/>]/.test(html[e])) e++;
          const name = html.slice(j, e).toLowerCase();
          j = e;
          while (j < html.length && /\s/.test(html[j])) j++;
          let value = '';
          if (html[j] === '=') {
            j++;
            while (j < html.length && /\s/.test(html[j])) j++;
            if (html[j] === '"' || html[j] === "'") { const end = html.indexOf(html[j], j + 1); value = html.slice(j + 1, end); j = end + 1; }
            else { e = j; while (e < html.length && !/[\s>]/.test(html[e])) e++; value = html.slice(j, e); j = e; }
          }
          if (!node.hasAttribute(name)) node.setAttribute(name, decode(value));
        }
        stack[stack.length - 1].appendChild(node);
        if (['script', 'style', 'textarea'].includes(node.localName)) {
          const end = html.toLowerCase().indexOf(`</${node.localName}`, j), raw = html.slice(j, end < 0 ? html.length : end);
          if (raw) node.appendChild(new Text_(node.localName === 'textarea' ? decode(raw) : raw));
          k = end < 0 ? html.length : html.indexOf('>', end) + 1; continue;
        }
        if (!selfClosing && !VOID.has(node.localName)) stack.push(node);
        k = j; continue;
      }
      let end = html.indexOf('<', k + 1);
      if (end < 0) end = html.length;
      stack[stack.length - 1].appendChild(new Text_(decode(html.slice(k, end))));
      k = end;
    }
    return root;
  }

  // ---- The window ----
  const location = {
    _url: new URL('http://localhost/'),
    get href() { return this._url.href; }, set href(value) { errors.push(`the page went to ${value}`); },
    get origin() { return this._url.origin; }, get protocol() { return this._url.protocol; }, get host() { return this._url.host; },
    get hostname() { return this._url.hostname; }, get port() { return this._url.port; }, get pathname() { return this._url.pathname; },
    get search() { return this._url.search; }, get hash() { return this._url.hash; },
    set hash(value) {
      const before = this._url.href; this._url.hash = value;
      if (this._url.href !== before) setTimeoutF(() => windowTarget.dispatchEvent(new Event_('hashchange')), 0);
    },
    assign(value) { errors.push(`the page went to ${value}`); }, replace(value) { errors.push(`the page went to ${value}`); },
    reload() { errors.push('the page reloaded'); }, toString() { return this.href; },
  };
  const history = {
    state: null, length: 1, scrollRestoration: 'auto',
    pushState(state, _, url) { this.state = state ?? null; this.length++; if (url != null) location._url = new URL(String(url), location._url); },
    replaceState(state, _, url) { this.state = state ?? null; if (url != null) location._url = new URL(String(url), location._url); },
    back() {}, forward() {}, go() {},
  };
  function storage(initial) {
    const store = new Map(Object.entries(initial || {}));
    return {
      getItem: k => (store.has(String(k)) ? store.get(String(k)) : null), setItem: (k, v) => { store.set(String(k), String(v)); },
      removeItem: k => { store.delete(String(k)); }, clear: () => store.clear(), key: k => [...store.keys()][k] ?? null,
      get length() { return store.size; },
    };
  }
  const selection = {
    isCollapsed: true, rangeCount: 0, type: 'None', anchorNode: null, focusNode: null,
    removeAllRanges() {}, addRange() {}, collapse() {}, empty() {}, toString: () => '',
    getRangeAt() { throw new Error('IndexSizeError: no range is selected'); },
  };
  class Observer { constructor() {} observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } }
  class Audio_ { constructor(src = '') { this.src = src; this.paused = true; } play() { this.paused = false; return Promise.resolve(); } pause() { this.paused = true; } addEventListener() {} removeEventListener() {} load() {} }

  // ---- Timers: they run in time order when the scenario settles; nothing waits for real time ----
  function schedule(id, fn, ms, repeat) {
    timers.set(id, { at: clock + Math.max(repeat ? 1 : 0, Number(ms) || 0), order: ++order, run: () => { if (repeat) schedule(id, fn, ms, repeat); fn(); } });
  }
  function setTimeoutF(fn, ms, ...args) { const id = ++ids; schedule(id, () => { if (typeof fn === 'function') fn(...args); }, ms, false); return id; }
  function setIntervalF(fn, ms, ...args) { const id = ++ids; schedule(id, () => { if (typeof fn === 'function') fn(...args); }, ms, true); return id; }
  function clearTimer(id) { timers.delete(id); }

  // ---- The server ----
  const CHANGED = 'This part of the transcript has changed. Reload the page and try again.';
  const wordsOf = text => String(text || '').split(/\s+/).filter(Boolean);
  const keyOf = word => word.normalize('NFC').toLowerCase().replace(/^[.,!?;:"'()[\]{}…।॥]+|[.,!?;:"'()[\]{}…।॥]+$/g, '');
  const characters = text => [...String(text || '')].length;
  function matches(heard) {  // transcriber.speech.edits.matches
    const key = wordsOf(heard).map(keyOf), found = [];
    talk.segments.forEach((segment, n) => {
      const keys = wordsOf(segment.text).map(keyOf);
      for (let k = 0; key.length && k + key.length <= keys.length;) {
        if (key.every((part, j) => keys[k + j] === part)) { found.push([n, k]); k += key.length; } else k++;
      }
    });
    return found;
  }
  function checkFix(body) {  // web.fixes.parse_fix
    if (!body || typeof body !== 'object' || [body.segment, body.start, body.end].some(v => !Number.isInteger(Number(v))) || body.heard == null || body.correct == null) {
      return 'Choose the words to replace.';
    }
    const correct = wordsOf(body.correct).join(' '), latin = wordsOf(body.correct_gujlish).join(' ');
    if (!correct) return 'Type the correct word.';
    if (Math.max(characters(correct), characters(latin)) > 1000) return 'Keep a fix to 1000 characters.';
    const remembered = body.remember === undefined ? true : Boolean(body.remember);
    if (remembered && Math.max(characters(body.heard), characters(correct), characters(latin)) > 200) {
      return 'Fixes of up to 200 characters are remembered. Untick Remember to fix a longer passage.';
    }
    return null;
  }
  function makeFix(body, changed) {
    const error = checkFix(body);
    if (error) return { ok: false, error, status: 400 };
    const number = Number(body.segment), start = Number(body.start), end = Number(body.end), segment = talk.segments[number];
    const tokens = segment ? wordsOf(segment.text) : [];
    if (!segment || (body.line != null && body.line !== segment.text) || !(start >= 0 && start < end && end <= tokens.length) || tokens.slice(start, end).join(' ') !== body.heard) {
      return { ok: false, error: CHANGED, status: 409 };
    }
    const size = end - start, correct = wordsOf(body.correct), latin = wordsOf(body.correct_gujlish);
    let places = [[number, start]];
    if (body.everywhere) places = places.concat(matches(body.heard).filter(([n, s]) => n !== number || s + size <= start || s >= end));
    places.sort((a, b) => b[0] - a[0] || b[1] - a[1]);  // the last place of a line first, so earlier places stay put
    for (const [n, s] of places) {
      const line = talk.segments[n], words = wordsOf(line.text), heard = words.slice(s, s + size).join(' '), shift = correct.length - size;
      words.splice(s, size, ...correct); line.text = words.join(' ');
      talk.gujlish_tokens[n].splice(s, size, ...(latin.length === correct.length ? latin : correct.map(() => '…')));
      const moved = marks => (marks || []).filter(m => m.end <= s || m.start >= s + size)
        .map(m => (m.start >= s + size ? { ...m, start: m.start + shift, end: m.end + shift } : m));
      line.suggestions = moved(line.suggestions);
      line.fixes = [...moved(line.fixes), { start: s, end: s + correct.length, heard, rule: null }];
      changed.add(n);
    }
    rev++;
    return { ok: true, replaced: places.length, remembered: body.remember === undefined ? true : Boolean(body.remember) };
  }
  function makeDismissal(body, changed) {
    const number = Number(body && body.segment), segment = talk.segments[number];
    const list = (segment && segment.suggestions) || [];
    const k = list.findIndex(h => h.start === Number(body.start) && h.end === Number(body.end) && h.rule === String(body.rule));
    if (k < 0 || (body.line != null && body.line !== segment.text)) return { ok: false, error: CHANGED, status: 409 };
    list.splice(k, 1); changed.add(number); rev++;
    return { ok: true, dismissed: true };
  }
  const segmentView = s => ({ start: s.start, end: s.end, text: s.text, fixes: s.fixes || [], suggestions: s.suggestions || [] });
  const job = () => ({
    id: talk.id, name: 'talk.mp3', title: null, title_from: null, status: 'complete', progress: null, message: 'Done',
    duration: 40, started: '2026-12-07T10:00:00Z', model: 'flex', mode: 'mixed', rev: String(rev),
    segments: talk.segments.map(segmentView), text: talk.segments.map(s => s.text).join('\n'),
    gujlish_tokens: talk.gujlish_tokens, gujlish_text: talk.gujlish_tokens.map(t => t.join(' ')).join('\n'),
    gujlish: { status: 'complete', progress: null, message: '' },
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
    if (method === 'POST' && path === `${talkPath}/edit`) {  // today's page: one fix, refused with 400 and the reason
      const result = makeFix(body, new Set());
      return result.ok ? [200, { replaced: result.replaced, remembered: result.remembered }] : [result.status, { error: result.error }];
    }
    if (method === 'POST' && path === `${talkPath}/dismiss`) {
      const result = makeDismissal(body, new Set());
      return result.ok ? [200, { dismissed: true }] : [result.status, { error: result.error }];
    }
    if (method === 'POST' && path === `${talkPath}/changes`) {  // as web.fixes.Fixes.save_changes answers
      const items = body && body.changes;
      if (!Array.isArray(items) || items.length < 1 || items.length > 50) return [400, { error: 'Send between 1 and 50 changes.' }];
      const changed = new Set();
      const results = items.map(item => {
        const kind = item && item.kind;
        const result = kind === 'fix' ? makeFix(item, changed) : kind === 'dismiss' ? makeDismissal(item, changed) : { ok: false, error: 'Choose the words to replace.' };
        const { status, ...rest } = result;
        return rest;
      });
      const lines = [...changed].sort((a, b) => a - b).map(n => ({ segment: n, ...segmentView(talk.segments[n]), gujlish: talk.gujlish_tokens[n] }));
      return [200, { results, lines, rev: String(rev) }];
    }
    return [404, { error: 'Not found.' }];
  }
  function response(status, data, url) {
    const text = JSON.stringify(data);
    return {
      ok: status >= 200 && status < 300, status, statusText: '', url, redirected: false, type: 'basic', bodyUsed: false,
      headers: { get: name => (String(name).toLowerCase() === 'content-type' ? 'application/json' : null), has: name => String(name).toLowerCase() === 'content-type' },
      json: async () => ctxJSON.parse(text), text: async () => text, blob: async () => new Blob([text]),
      clone: () => response(status, data, url),
    };
  }
  async function fetchF(input, init = {}) {
    const url = typeof input === 'string' ? input : String((input && input.url) || input);
    const method = String(init.method || 'GET').toUpperCase();
    let body = init.body ?? null;
    if (typeof body === 'string') { try { body = JSON.parse(body); } catch { /* kept as text */ } }
    else if (body !== null && typeof body !== 'object') body = String(body);
    requests.push({ method, url, body: JSON.parse(JSON.stringify(body ?? null)) });
    if (init.signal && init.signal.aborted) throw new DOMException('The operation was aborted.', 'AbortError');
    const [status, data] = answer(method, new URL(url, 'http://localhost/'), body);
    return response(status, data, url);
  }

  const sandbox = {
    location, history, sessionStorage: storage({ 'asr-job': INPUT.talk.id }), localStorage: storage(),
    navigator: {
      userAgent: 'test page', language: 'en', languages: ['en'], onLine: true, platform: 'test', maxTouchPoints: 0,
      clipboard: { writeText: async () => {}, readText: async () => '' },
      sendBeacon: (url, data) => { requests.push({ method: 'BEACON', url: String(url), body: typeof data === 'string' ? data : null }); return true; },
    },
    screen: { width: 1280, height: 800 },
    fetch: fetchF, setTimeout: setTimeoutF, clearTimeout: clearTimer, setInterval: setIntervalF, clearInterval: clearTimer,
    requestAnimationFrame: fn => setTimeoutF(() => fn(clock), 16), cancelAnimationFrame: clearTimer,
    requestIdleCallback: fn => setTimeoutF(() => fn({ didTimeout: false, timeRemaining: () => 50 }), 1), cancelIdleCallback: clearTimer,
    queueMicrotask, structuredClone, console, URL, URLSearchParams, AbortController, AbortSignal, TextEncoder, TextDecoder,
    Blob, crypto: globalThis.crypto, performance, atob, btoa, DOMException,
    Event: Event_, CustomEvent: CustomEvent_, UIEvent: Event_, MouseEvent: MouseEvent_, PointerEvent: PointerEvent_,
    KeyboardEvent: KeyboardEvent_, InputEvent: InputEvent_, FocusEvent: FocusEvent_, SubmitEvent: SubmitEvent_,
    EventTarget: Target, Node: Node_, Text: Text_, DocumentFragment: Fragment_, Document: Document_, Element: Element_,
    HTMLElement: Element_, HTMLInputElement: Element_, HTMLButtonElement: Element_, HTMLFormElement: Element_,
    HTMLDialogElement: Element_, HTMLSelectElement: Element_, HTMLTextAreaElement: Element_, SVGElement: Element_,
    Audio: Audio_, Image: class {}, MutationObserver: Observer, ResizeObserver: Observer, IntersectionObserver: Observer,
    matchMedia: query => ({ matches: false, media: query, onchange: null, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
    getComputedStyle: () => ({ getPropertyValue: () => '' }), getSelection: () => selection,
    scrollTo() {}, scrollBy() {}, scroll() {}, alert() {}, confirm: () => false, prompt: () => null, print() {},
    innerWidth: 1280, innerHeight: 800, outerWidth: 1280, outerHeight: 800, scrollX: 0, scrollY: 0, pageXOffset: 0, pageYOffset: 0,
    devicePixelRatio: 1, isSecureContext: true, origin: 'http://localhost', closed: false,
    CSS: { escape: text => String(text).replace(/[^\w-]/g, c => `\\${c}`), supports: () => false },
    addEventListener: (...args) => windowTarget.addEventListener(...args),
    removeEventListener: (...args) => windowTarget.removeEventListener(...args),
    dispatchEvent: event => windowTarget.dispatchEvent(event),
  };
  sandbox.window = sandbox.self = sandbox.top = sandbox.parent = sandbox.frames = sandbox;
  windowTarget._handlers = sandbox;  // window.onbeforeunload and the like
  doc = new Document_();
  sandbox.document = doc;
  doc.append(parseHTML(INPUT.html));
  if (!doc.body || !doc.getElementById('editor')) throw new Error('the page template has no body or no fixer');

  const context = vm.createContext(sandbox);
  ctxJSON = vm.runInContext('JSON', context);

  async function drain() { for (let k = 0; k < 4; k++) await new Promise(resolve => setImmediate(resolve)); }
  return {
    doc,
    load() { vm.runInContext(SRC, context, { filename: 'app.js' }); },
    // Runs pending promises and every timer due within a minute (of the page's time), in order.
    async settle() {
      const until = clock + 60000;
      for (let n = 0; n < 5000; n++) {
        await drain();
        let next = null;
        for (const [id, t] of timers) if (t.at <= until && (!next || t.at < next.t.at || (t.at === next.t.at && t.order < next.t.order))) next = { id, t };
        if (!next) return;
        timers.delete(next.id); clock = Math.max(clock, next.t.at);
        try { next.t.run(); } catch (error) { errors.push(describe(error)); }
      }
      errors.push('timers kept firing with no delay');
    },
    events: { Event_, MouseEvent_, PointerEvent_, InputEvent_ },
  };
}

// ---- What a user does, and what they see ----
function visible(node) {
  if (!node || !node.isConnected) return false;
  for (let n = node; n && n.nodeType === 1; n = n.parentNode) if (n.hidden) return false;
  return true;
}
function fire(page, node, Kind, type, init) { node.dispatchEvent(new Kind(type, { bubbles: true, cancelable: true, composed: true, ...init })); }
function press(page, node, init = {}) {
  const { MouseEvent_, PointerEvent_ } = page.events;
  fire(page, node, PointerEvent_, 'pointerdown', init); fire(page, node, MouseEvent_, 'mousedown', { detail: 1, ...init });
  fire(page, node, PointerEvent_, 'pointerup', init); fire(page, node, MouseEvent_, 'mouseup', { detail: 1, ...init });
}
function doubleClick(page, node, shiftKey) {
  const { MouseEvent_, PointerEvent_ } = page.events;
  for (const detail of [1, 2]) {
    fire(page, node, PointerEvent_, 'pointerdown', { shiftKey }); fire(page, node, MouseEvent_, 'mousedown', { detail, shiftKey });
    fire(page, node, PointerEvent_, 'pointerup', { shiftKey }); fire(page, node, MouseEvent_, 'mouseup', { detail, shiftKey });
    fire(page, node, MouseEvent_, 'click', { detail, shiftKey });
  }
  fire(page, node, MouseEvent_, 'dblclick', { detail: 2, shiftKey });
}
function find(page, id) {
  const node = page.doc.getElementById(id);
  if (!node) throw new Error(`the page has no #${id}`);
  return node;
}
function word(page, line, at) {
  const node = page.doc.querySelector(`#sheet .words[data-seg="${line}"] .w[data-i="${at}"]`);
  if (!node || !visible(node)) throw new Error(`word ${at} of line ${line} is not on screen`);
  return node;
}
function snap(page) {
  const $ = id => find(page, id);
  return {
    open: visible($('editor')), error: $('ed-error').textContent, gu: $('ed-gu').value, latin: $('ed-latin').value,
    everywhereShown: visible($('ed-all-row')), everywhereTicked: $('ed-all').checked, count: $('ed-count').textContent,
  };
}
async function step(page, [kind, ...args], snaps) {
  if (kind === 'pick' || kind === 'extend') doubleClick(page, word(page, args[0], args[1]), kind === 'extend');
  else if (kind === 'click') { const node = find(page, args[0]); press(page, node); node.click(); }
  else if (kind === 'type') {
    const node = find(page, args[0]);
    if (!visible(node)) throw new Error(`#${args[0]} is not on screen to type in`);
    node.focus(); node.value = args[1];
    node.dispatchEvent(new page.events.InputEvent_('input', { bubbles: true, composed: true, inputType: 'insertText', data: args[1] }));
  } else if (kind === 'snap') snaps[args[0]] = snap(page);
  else throw new Error(`unknown step ${kind}`);
  await page.settle();
}
async function scenario(steps) {
  const errors = [], requests = [], snaps = {};
  pageErrors = errors;
  const out = { snaps, requests, errors, failed: null };
  try {
    const page = makePage(errors, requests);
    page.load();
    await page.settle();
    if (!page.doc.querySelector('#sheet .w')) throw new Error('the talk did not open: no words on the sheet');
    for (const action of steps) await step(page, action, snaps);
    snaps.end = snap(page);
  } catch (error) { out.failed = describe(error); }
  return out;
}
(async () => {
  const out = {};
  for (const [name, steps] of Object.entries(INPUT.scenarios)) out[name] = await scenario(steps);
  pageErrors = null;
  process.stdout.write(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class FixerCompatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        payload = {"html": page_html(), "talk": TALK, "transliterate": TRANSLITERATE, "scenarios": SCENARIOS}
        result = subprocess.run(
            ["node", "-e", HARNESS, str(APP_JS)], input=json.dumps(payload), capture_output=True, text=True, timeout=120
        )
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.results = json.loads(result.stdout)

    def page(self, name: str) -> dict:
        result = self.results[name]
        if result["failed"]:
            self.fail(f"{name} could not be played: {result['failed']} · page errors: {result['errors']}")
        return result

    @staticmethod
    def why(result: dict) -> str:
        return f"page errors: {result['errors']}"

    @staticmethod
    def writes(result: dict) -> list:
        """Every request that would save a fix or a dismissal."""
        paths = {f"/api/jobs/{TALK_ID}/{name}" for name in ("edit", "dismiss", "changes")}
        return [request for request in result["requests"] if urlsplit(request["url"]).path in paths]

    @staticmethod
    def sent(result: dict, kind: str) -> list[dict]:
        """The fixes ("fix") or dismissals ("dismiss") sent, in order: from /edit or /dismiss, or /changes items."""
        single, fields = ("edit", FIX_FIELDS) if kind == "fix" else ("dismiss", DISMISS_FIELDS)
        items = []
        for request in result["requests"]:
            path, body = urlsplit(request["url"]).path, request["body"]
            if path == f"/api/jobs/{TALK_ID}/{single}":
                items.append(body if isinstance(body, dict) else {})
            elif path == f"/api/jobs/{TALK_ID}/changes" and isinstance(body, dict):
                items += [
                    item for item in body.get("changes") or [] if isinstance(item, dict) and item.get("kind") == kind
                ]
        return [{field: item.get(field) for field in fields} for item in items]

    def test_an_empty_word_asks_for_one(self):
        for name in NO_WORD:
            with self.subTest(name):
                result = self.page(name)
                end = result["snaps"]["end"]
                self.assertEqual(end["error"], TYPE_A_WORD, self.why(result))
                self.assertTrue(end["open"], self.why(result))
                self.assertEqual(self.writes(result), [], self.why(result))

    def test_unchanged_words_close_the_fixer_and_send_nothing(self):
        self.assertTrue(self.page("unchanged")["snaps"]["opened"]["open"])
        for name in UNCHANGED:
            with self.subTest(name):
                result = self.page(name)
                self.assertFalse(result["snaps"]["end"]["open"], self.why(result))
                self.assertEqual(self.writes(result), [], self.why(result))

    def test_a_fix_sends_what_was_picked_and_typed(self):
        for name, (_, expected) in FIXES.items():
            with self.subTest(name):
                result = self.page(name)
                self.assertEqual(self.sent(result, "fix"), [expected], self.why(result))
                self.assertEqual(self.sent(result, "dismiss"), [], self.why(result))
                self.assertFalse(result["snaps"]["end"]["open"], self.why(result))

    def test_dismissing_a_suggestion_sends_its_place_and_rule(self):
        for name, (_, expected) in DISMISSALS.items():
            with self.subTest(name):
                result = self.page(name)
                self.assertEqual(self.sent(result, "dismiss"), [expected], self.why(result))
                self.assertEqual(self.sent(result, "fix"), [], self.why(result))
                self.assertFalse(result["snaps"]["end"]["open"], self.why(result))

    def test_matches_are_counted_as_today(self):
        """countMatches, as the fixer shows it: words in order, punctuation, case and Unicode form ignored, no
        overlaps, across every line."""
        result = self.page("counts")
        for name, (_, shown, count, _) in COUNTS.items():
            if shown:
                with self.subTest(name):
                    self.assertEqual(result["snaps"][name]["count"], count, self.why(result))

    def test_fix_everywhere_shows_for_two_or_more_and_starts_ticked_except_on_a_suggestion(self):
        result = self.page("counts")
        for name, (_, shown, _, ticked) in COUNTS.items():
            with self.subTest(name):
                snapped = result["snaps"][name]
                self.assertTrue(snapped["open"], self.why(result))
                self.assertEqual(snapped["everywhereShown"], shown, self.why(result))
                if shown:
                    self.assertEqual(snapped["everywhereTicked"], ticked, self.why(result))
        opened = self.page("accept_a_suggestion")["snaps"]["opened"]  # the suggested words fill the fixer
        self.assertEqual(
            (opened["everywhereShown"], opened["everywhereTicked"], opened["gu"], opened["latin"]),
            (True, False, "સત્સંગમાં", "satsangma"),
        )

    def test_a_fix_over_the_limits_keeps_the_fixer_open_with_the_reason(self):
        """Today the server refuses it (400) and the fixer shows its reason; the typed words stay for a shorter try."""
        for name, (steps, message) in OVER_LIMITS.items():
            with self.subTest(name):
                result = self.page(name)
                before, end = result["snaps"]["before"], result["snaps"]["end"]
                typed = {field: text for _, field, text in (step for step in steps if step[0] == "type")}
                self.assertEqual(end["error"], message, self.why(result))
                self.assertTrue(end["open"], self.why(result))
                self.assertEqual((end["gu"], end["latin"]), (before["gu"], before["latin"]), self.why(result))
                for field, text in typed.items():
                    self.assertEqual(end["gu" if field == GU else "latin"], text, self.why(result))

    def test_fixes_within_the_limits_are_sent(self):
        for name, (_, heard, correct, remember) in WITHIN_LIMITS.items():
            with self.subTest(name):
                result = self.page(name)
                fixes = self.sent(result, "fix")
                self.assertEqual(
                    [(fix["heard"], fix["correct"], fix["remember"]) for fix in fixes],
                    [(heard, correct, remember)],
                    self.why(result),
                )
                self.assertFalse(result["snaps"]["end"]["open"], self.why(result))


if __name__ == "__main__":
    unittest.main()
