"""Sealed acceptance tests for instant word fixes on the page (REQ-007, REQ-009, REQ-012).

A fix or a dismissed suggestion shows the moment it is made, before the server answers, placed as the server places
it; an answer or a poll leaves an open fixer alone unless its own words changed; and leaving the page while changes
are unsaved asks first. The whole of web/static/app.js runs in Node on a fake page built from the real template, with
a fake fetch whose answers the tests give, and fake timers."""

import copy
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from jinja2 import Environment

from transcriber.speech.edits import matches, replace_words

REPO = Path(__file__).resolve().parents[2]
APP_JS = REPO / "web" / "static" / "app.js"
INDEX = REPO / "web" / "templates" / "index.html"
LINE_CHANGED = "This line just changed. Pick the words again."

HARNESS = r"""
'use strict';
const vm = require('vm');
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const DATA = input.data;
const ELEMENT = 1, TEXT = 3, DOCUMENT = 9, FRAGMENT = 11;
const VOID = /^(area|base|br|col|embed|hr|img|input|link|meta|source|track|wbr)$/;
let errors = [];
const report = where => error => { errors.push(`${where}: ${(error && error.stack) || error}`); };
process.on('unhandledRejection', report('unhandled rejection'));
const rootOf = node => { while (node.parentNode) node = node.parentNode; return node; };
function guard(where, fn) {
  try { const result = fn(); if (result && typeof result.then === 'function') result.then(null, report(where)); }
  catch (error) { report(where)(error); }
}

// ---- A fake page: nodes, elements, events and selectors, as much of the DOM as app.js uses ----
class Ev {
  constructor(type, init = {}) {
    Object.assign(this, { bubbles: false, cancelable: false, composed: false, detail: 0, key: '', code: '', shiftKey: false,
      ctrlKey: false, metaKey: false, altKey: false, button: 0, relatedTarget: null }, init);
    this.type = String(type); this.defaultPrevented = false; this.target = null; this.currentTarget = null;
    this.isTrusted = true; this.timeStamp = 0; this._path = []; this._stop = false; this._now = false;
  }
  preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
  stopPropagation() { this._stop = true; }
  stopImmediatePropagation() { this._stop = true; this._now = true; }
  composedPath() { return this._path.slice(); }
}
const Events = {
  addEventListener(type, fn, options) {
    if (!fn) return;
    const all = this._l || (this._l = {}), list = all[type] || (all[type] = []);
    if (!list.some(entry => entry.fn === fn)) list.push({ fn, once: Boolean(options && options.once) });
  },
  removeEventListener(type, fn) {
    const list = this._l && this._l[type], at = list ? list.findIndex(entry => entry.fn === fn) : -1;
    if (at >= 0) list.splice(at, 1);
  },
  dispatchEvent(event) {
    const path = [];
    for (let node = this; node; node = node.parentNode) path.push(node);
    const top = path[path.length - 1];
    if (top.nodeType === DOCUMENT && top.defaultView) path.push(top.defaultView);
    event.target = this; event._path = path;
    for (const node of event.bubbles ? path : [this]) {
      event.currentTarget = node;
      const handlers = [];
      for (const entry of [...((node._l && node._l[event.type]) || [])]) {
        if (entry.once) node.removeEventListener(event.type, entry.fn);
        handlers.push(entry.fn);
      }
      if (typeof node['on' + event.type] === 'function') handlers.push(node['on' + event.type]);
      for (const fn of handlers) {
        guard(`${event.type} listener`, () => (typeof fn === 'function' ? fn.call(node, event) : fn.handleEvent(event)));
        if (event._now) break;
      }
      if (event._stop) break;
    }
    event.currentTarget = null;
    return !event.defaultPrevented;
  },
};
class N {
  constructor(type) { this.nodeType = type; this.parentNode = null; this.childNodes = []; }
  get ownerDocument() { return doc; }
  get parentElement() { const up = this.parentNode; return up && up.nodeType === ELEMENT ? up : null; }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get nextSibling() { const up = this.parentNode; return (up && up.childNodes[up.childNodes.indexOf(this) + 1]) || null; }
  get previousSibling() { const up = this.parentNode; return (up && up.childNodes[up.childNodes.indexOf(this) - 1]) || null; }
  get isConnected() { return rootOf(this).nodeType === DOCUMENT; }
  get textContent() { return this.childNodes.map(child => child.textContent).join(''); }
  set textContent(value) { this.replaceChildren(...(value == null || value === '' ? [] : [String(value)])); }
  hasChildNodes() { return this.childNodes.length > 0; }
  contains(node) { for (; node; node = node.parentNode) if (node === this) return true; return false; }
  _nodes(items) { return items.flatMap(item => (item instanceof N ? (item.nodeType === FRAGMENT ? [...item.childNodes] : [item]) : [new T(String(item))])); }
  insertBefore(node, ref = null) {
    for (const item of this._nodes([node])) {
      if (item.contains(this)) throw new Error('fake page: a node cannot hold its own ancestor');
      if (item === ref) ref = item.nextSibling;
      item.remove();
      const at = ref ? this.childNodes.indexOf(ref) : -1;
      if (at < 0) this.childNodes.push(item); else this.childNodes.splice(at, 0, item);
      item.parentNode = this;
    }
    return node;
  }
  appendChild(node) { return this.insertBefore(node, null); }
  removeChild(node) { if (node.parentNode !== this) throw new Error('fake page: not a child'); node.remove(); return node; }
  replaceChild(node, old) { if (node !== old) { this.insertBefore(node, old); old.remove(); } return old; }
  append(...items) { for (const item of this._nodes(items)) this.insertBefore(item, null); }
  prepend(...items) { const ref = this.firstChild; for (const item of this._nodes(items)) this.insertBefore(item, ref); }
  replaceChildren(...items) {
    const nodes = this._nodes(items);
    for (const child of [...this.childNodes]) child.remove();
    for (const item of nodes) this.insertBefore(item, null);
  }
  before(...items) { const up = this.parentNode; if (up) for (const item of this._nodes(items)) up.insertBefore(item, this); }
  after(...items) { const up = this.parentNode; if (!up) return; const next = this.nextSibling; for (const item of this._nodes(items)) up.insertBefore(item, next); }
  replaceWith(...items) {
    const up = this.parentNode; if (!up) return;
    for (const item of this._nodes(items).filter(item => item !== this)) up.insertBefore(item, this);
    this.remove();
  }
  remove() {  // as in a browser, focus inside what leaves the page goes back to the body
    const up = this.parentNode; if (!up) return;
    const root = rootOf(this);
    up.childNodes.splice(up.childNodes.indexOf(this), 1); this.parentNode = null;
    if (root.nodeType === DOCUMENT && root._focus && this.contains(root._focus)) root._focus = null;
  }
  cloneNode(deep = false) {
    const copy = this.nodeType === TEXT ? new T(this.data) : this.nodeType === FRAGMENT ? new F() : new E(this.localName);
    if (this.attrs) for (const [name, value] of this.attrs) copy.attrs.set(name, value);
    if (deep) for (const child of this.childNodes) copy.append(child.cloneNode(true));
    return copy;
  }
}
Object.assign(N.prototype, Events);
class T extends N {
  constructor(data) { super(TEXT); this.data = String(data); }
  get textContent() { return this.data; }
  set textContent(value) { this.data = value == null ? '' : String(value); }
  get nodeValue() { return this.data; }
  set nodeValue(value) { this.data = String(value); }
  get nodeName() { return '#text'; }
  get length() { return this.data.length; }
}
function walk(root, visit) { for (const child of root.childNodes) if (child.nodeType === ELEMENT) { visit(child); walk(child, visit); } }
function find(root, test) {
  for (const child of root.childNodes) {
    if (child.nodeType !== ELEMENT) continue;
    if (test(child)) return child;
    const hit = find(child, test); if (hit) return hit;
  }
  return null;
}
function activate(target) {  // what a click does after its listeners: tick a box, send a form, or click a label's control
  const box = target.closest('input'), button = target.closest('button'), label = target.closest('label');
  if (box && (box.type === 'checkbox' || box.type === 'radio')) {
    box.checked = box.type === 'radio' ? true : !box.checked;
    box.dispatchEvent(new Ev('input', { bubbles: true })); box.dispatchEvent(new Ev('change', { bubbles: true }));
  } else if (button) {
    if (button.type === 'submit' && !button.disabled && button.form) button.form.requestSubmit(button);
  } else if (label) {
    const control = label.htmlFor ? rootOf(label).getElementById?.(label.htmlFor) : label.querySelector('input,button,select,textarea');
    if (control && control !== target) control.click();
  }
}
class E extends N {
  constructor(tag) {
    super(ELEMENT); this.localName = String(tag).toLowerCase(); this.attrs = new Map(); this._value = null; this._checked = null;
    this.style = { setProperty() {}, removeProperty() {}, getPropertyValue: () => '' }; this.scrollTop = 0; this.scrollLeft = 0;
  }
  get tagName() { return this.localName.toUpperCase(); }
  get nodeName() { return this.tagName; }
  getAttribute(name) { const value = this.attrs.get(String(name).toLowerCase()); return value === undefined ? null : value; }
  setAttribute(name, value) { this.attrs.set(String(name).toLowerCase(), String(value)); }
  removeAttribute(name) { this.attrs.delete(String(name).toLowerCase()); }
  hasAttribute(name) { return this.attrs.has(String(name).toLowerCase()); }
  toggleAttribute(name, force) {
    const on = force === undefined ? !this.hasAttribute(name) : Boolean(force);
    if (!on) this.removeAttribute(name); else if (!this.hasAttribute(name)) this.setAttribute(name, '');
    return on;
  }
  getAttributeNames() { return [...this.attrs.keys()]; }
  get attributes() { return [...this.attrs].map(([name, value]) => ({ name, value })); }
  get classList() {
    const el = this, names = () => (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
    const write = list => el.setAttribute('class', list.join(' '));
    const list = {
      add: (...more) => { const now = names(); for (const name of more) if (!now.includes(name)) now.push(name); write(now); },
      remove: (...gone) => { if (el.hasAttribute('class')) write(names().filter(name => !gone.includes(name))); },
      toggle: (name, force) => {
        const has = names().includes(name), on = force === undefined ? !has : Boolean(force);
        if (on && !has) list.add(name); if (!on && has) list.remove(name);
        return on;
      },
      contains: name => names().includes(name),
      replace: (old, now) => { if (!names().includes(old)) return false; write(names().map(name => (name === old ? now : name))); return true; },
      item: index => names()[index] ?? null,
      forEach: fn => names().forEach(fn),
      get length() { return names().length; },
      get value() { return el.getAttribute('class') || ''; },
      [Symbol.iterator]: () => names()[Symbol.iterator](),
    };
    return list;
  }
  get dataset() {
    const el = this, attr = key => `data-${String(key).replace(/[A-Z]/g, c => `-${c.toLowerCase()}`)}`;
    return new Proxy({}, {
      get: (_, key) => (typeof key === 'string' && el.hasAttribute(attr(key)) ? el.getAttribute(attr(key)) : undefined),
      set: (_, key, value) => { el.setAttribute(attr(key), value); return true; },
      deleteProperty: (_, key) => { el.removeAttribute(attr(key)); return true; },
      has: (_, key) => typeof key === 'string' && el.hasAttribute(attr(key)),
      ownKeys: () => [...el.attrs.keys()].filter(name => name.startsWith('data-')).map(name => name.slice(5).replace(/-([a-z])/g, (m, c) => c.toUpperCase())),
      getOwnPropertyDescriptor: (_, key) => (typeof key === 'string' && el.hasAttribute(attr(key))
        ? { value: el.getAttribute(attr(key)), enumerable: true, configurable: true, writable: true } : undefined),
    });
  }
  get type() { const type = this.getAttribute('type'); return type ? type.toLowerCase() : this.localName === 'button' ? 'submit' : this.localName === 'input' ? 'text' : ''; }
  set type(value) { this.setAttribute('type', value); }
  get value() {
    if (this._value !== null) return this._value;
    if (this.localName === 'select') { const option = this.querySelector('option[selected]') || this.querySelector('option'); return option ? option.value : ''; }
    if (this.localName === 'option') return this.getAttribute('value') ?? this.textContent;
    if (this.localName === 'textarea') return this.textContent;
    return this.getAttribute('value') ?? '';
  }
  set value(value) { this._value = value == null ? '' : String(value); }
  get checked() { return this._checked ?? this.hasAttribute('checked'); }
  set checked(value) { this._checked = Boolean(value); }
  get selectedOptions() { const option = this.querySelector('option[selected]') || this.querySelector('option'); return option ? [option] : []; }
  get files() { return []; }
  get tabIndex() { const value = this.getAttribute('tabindex'); return value !== null ? Number(value) : /^(a|button|input|select|textarea)$/.test(this.localName) ? 0 : -1; }
  set tabIndex(value) { this.setAttribute('tabindex', String(value)); }
  get form() { return this.closest('form'); }
  get children() { return this.childNodes.filter(child => child.nodeType === ELEMENT); }
  get childElementCount() { return this.children.length; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { const kids = this.children; return kids[kids.length - 1] || null; }
  get nextElementSibling() { const up = this.parentNode; if (!up) return null; const kids = up.children; return kids[kids.indexOf(this) + 1] || null; }
  get previousElementSibling() { const up = this.parentNode; if (!up) return null; const kids = up.children; return kids[kids.indexOf(this) - 1] || null; }
  get innerHTML() { return this.childNodes.map(serialize).join(''); }
  set innerHTML(html) { this.replaceChildren(); parseInto(this, String(html ?? '')); }
  get outerHTML() { return serialize(this); }
  get innerText() { return this.textContent; }
  set innerText(value) { this.textContent = value; }
  insertAdjacentHTML(where, html) { const box = new F(); parseInto(box, String(html)); this._adjacent(where, [...box.childNodes]); }
  insertAdjacentElement(where, node) { this._adjacent(where, [node]); return node; }
  insertAdjacentText(where, text) { this._adjacent(where, [String(text)]); }
  _adjacent(where, nodes) {
    ({ beforebegin: () => this.before(...nodes), afterbegin: () => this.prepend(...nodes), beforeend: () => this.append(...nodes),
       afterend: () => this.after(...nodes) })[String(where).toLowerCase()]();
  }
  querySelectorAll(selector) { const list = parseList(selector), found = []; walk(this, node => { if (matchesList(node, list, this)) found.push(node); }); return found; }
  querySelector(selector) { const list = parseList(selector); return find(this, node => matchesList(node, list, this)); }
  getElementsByClassName(names) { return this.querySelectorAll(String(names).trim().split(/\s+/).map(name => `.${name}`).join('')); }
  getElementsByTagName(tag) { return this.querySelectorAll(tag); }
  matches(selector) { return matchesList(this, parseList(selector), this); }
  closest(selector) {
    const list = parseList(selector);
    for (let node = this; node && node.nodeType === ELEMENT; node = node.parentNode) if (matchesList(node, list, node)) return node;
    return null;
  }
  focus() {  // only a focusable element on the page, outside anything hidden, takes the focus
    const root = rootOf(this);
    if (root.nodeType !== DOCUMENT || this.disabled) return;
    if (!this.hasAttribute('tabindex') && !/^(a|button|input|select|textarea|summary)$/.test(this.localName)) return;
    for (let node = this; node && node.nodeType === ELEMENT; node = node.parentNode) if (node.hasAttribute('hidden')) return;
    root._focus = this;
  }
  blur() { const root = rootOf(this); if (root._focus === this) root._focus = null; }
  click() {
    if (this.disabled) return;
    const event = new Ev('click', { bubbles: true, cancelable: true, detail: 1 });
    this.dispatchEvent(event);
    if (!event.defaultPrevented) activate(this);
  }
  requestSubmit(submitter = null) { this.dispatchEvent(new Ev('submit', { bubbles: true, cancelable: true, submitter })); }
  submit() {} reset() {} select() {} setSelectionRange() {} setRangeText() {} setCustomValidity() {}
  checkValidity() { return true; } reportValidity() { return true; }
  scrollIntoView() {} scrollTo() {} scrollBy() {}
  getBoundingClientRect() { return { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
  getClientRects() { return []; }
  animate() { return { finished: Promise.resolve(), cancel() {}, finish() {}, play() {}, pause() {}, addEventListener() {} }; }
  getAnimations() { return []; }
  showModal() { this.open = true; } show() { this.open = true; }
  close(value) { this.open = false; if (value !== undefined) this.returnValue = value; this.dispatchEvent(new Ev('close')); }
}
Object.assign(E.prototype, { offsetWidth: 0, offsetHeight: 0, offsetTop: 0, offsetLeft: 0, clientWidth: 0, clientHeight: 0,
  scrollWidth: 0, scrollHeight: 0, offsetParent: null, isContentEditable: false });
const STRINGS = { id: 'id', className: 'class', title: 'title', lang: 'lang', name: 'name', placeholder: 'placeholder', href: 'href',
  htmlFor: 'for', src: 'src', alt: 'alt', role: 'role', dir: 'dir', dateTime: 'datetime', enterKeyHint: 'enterkeyhint',
  inputMode: 'inputmode', autocomplete: 'autocomplete', accept: 'accept', action: 'action', method: 'method', rel: 'rel',
  target: 'target', download: 'download', min: 'min', max: 'max', step: 'step', pattern: 'pattern' };
const FLAGS = { hidden: 'hidden', disabled: 'disabled', required: 'required', multiple: 'multiple', readOnly: 'readonly',
  open: 'open', autofocus: 'autofocus', defaultChecked: 'checked', noValidate: 'novalidate', inert: 'inert', selected: 'selected' };
for (const [prop, attr] of Object.entries(STRINGS)) {
  Object.defineProperty(E.prototype, prop, { get() { return this.getAttribute(attr) ?? ''; }, set(value) { this.setAttribute(attr, value); }, configurable: true });
}
for (const [prop, attr] of Object.entries(FLAGS)) {
  Object.defineProperty(E.prototype, prop, { get() { return this.hasAttribute(attr); }, set(value) { this.toggleAttribute(attr, Boolean(value)); }, configurable: true });
}
class F extends E { constructor() { super('#fragment'); this.nodeType = FRAGMENT; } }
const range = () => ({ collapsed: true, commonAncestorContainer: null, selectNodeContents() {}, selectNode() {}, setStart() {}, setEnd() {},
  collapse() {}, intersectsNode: () => false, cloneRange: () => range(), getClientRects: () => [], toString: () => '',
  getBoundingClientRect: () => ({ top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }) });
const selection = { rangeCount: 0, isCollapsed: true, type: 'None', anchorNode: null, focusNode: null, removeAllRanges() {}, addRange() {},
  getRangeAt: () => range(), collapse() {}, empty() {}, toString: () => '' };
class D extends E {
  constructor() { super('#document'); this.nodeType = DOCUMENT; this._focus = null; this.defaultView = null; this.visibilityState = 'visible'; this.readyState = 'complete'; this.cookie = ''; }
  get documentElement() { return this.children[0] || null; }
  get head() { return this.querySelector('head'); }
  get body() { return this.querySelector('body'); }
  get activeElement() { return this._focus && rootOf(this._focus) === this ? this._focus : this.body; }
  getElementById(id) { id = String(id); return find(this, node => node.attrs.get('id') === id); }
  createElement(tag) { return new E(tag); }
  createElementNS(space, tag) { return new E(tag); }
  createTextNode(text) { return new T(text); }
  createComment() { return new T(''); }
  createDocumentFragment() { return new F(); }
  createRange() { return range(); }
  getSelection() { return selection; }
  hasFocus() { return true; }
  elementFromPoint() { return null; }
}
const escapeText = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
function serialize(node) {
  if (node.nodeType === TEXT) return escapeText(node.data);
  if (node.nodeType !== ELEMENT) return node.childNodes.map(serialize).join('');
  const attrs = [...node.attrs].map(([name, value]) => ` ${name}="${escapeText(value).replace(/"/g, '&quot;')}"`).join('');
  return `<${node.localName}${attrs}>${VOID.test(node.localName) ? '' : `${node.childNodes.map(serialize).join('')}</${node.localName}>`}`;
}
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', times: '×', middot: '·', hellip: '…', rarr: '→',
  larr: '←', uarr: '↑', darr: '↓', mdash: '—', ndash: '–', lsquo: '‘', rsquo: '’', ldquo: '“', rdquo: '”', copy: '©', bull: '•', pound: '£' };
const decode = text => text.replace(/&(#[xX][0-9a-fA-F]+|#\d+|[a-zA-Z]+);/g, (all, name) => (name[0] === '#'
  ? String.fromCodePoint(name[1] === 'x' || name[1] === 'X' ? parseInt(name.slice(2), 16) : Number(name.slice(1))) : ENTITIES[name] ?? all));
function parseInto(root, html) {
  const stack = [root], OPEN = /<([a-zA-Z][\w:-]*)((?:\s+[^\s=>\/]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]+))?)*)\s*(\/?)>/y;
  const CLOSE = /<\/([a-zA-Z][\w:-]*)\s*>/y, ATTR = /([^\s=>\/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;
  let at = 0;
  while (at < html.length) {
    const top = stack[stack.length - 1], lt = html.indexOf('<', at);
    if (lt !== at) { const end = lt < 0 ? html.length : lt; top.append(new T(decode(html.slice(at, end)))); at = end; continue; }
    if (html.startsWith('<!--', at)) { const end = html.indexOf('-->', at); at = end < 0 ? html.length : end + 3; continue; }
    if (html[at + 1] === '!' || html[at + 1] === '?') { const end = html.indexOf('>', at); at = end < 0 ? html.length : end + 1; continue; }
    CLOSE.lastIndex = at;
    let match = CLOSE.exec(html);
    if (match) {
      const k = stack.map(node => node.localName).lastIndexOf(match[1].toLowerCase());
      if (k > 0) stack.length = k;
      at = CLOSE.lastIndex; continue;
    }
    OPEN.lastIndex = at; match = OPEN.exec(html);
    if (!match) { top.append(new T('<')); at++; continue; }
    at = OPEN.lastIndex;
    const tag = match[1].toLowerCase(), node = new E(tag);
    for (const attr of match[2].matchAll(ATTR)) node.setAttribute(attr[1], decode(attr[2] ?? attr[3] ?? attr[4] ?? ''));
    top.append(node);
    if (/^(script|style|textarea|title)$/.test(tag)) {
      const end = html.toLowerCase().indexOf(`</${tag}`, at), text = html.slice(at, end < 0 ? html.length : end);
      if (text) node.append(new T(/^(textarea|title)$/.test(tag) ? decode(text) : text));
      at = end < 0 ? html.length : html.indexOf('>', end) + 1; continue;
    }
    if (!VOID.test(tag) && !match[3]) stack.push(node);
  }
}
const SIMPLE = /^(?:(\*|[a-zA-Z][\w-]*)|#((?:[\w-]|\\.)+)|\.((?:[\w-]|\\.)+)|\[\s*([\w-]+)\s*(?:([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\]\s]*)))?\s*(?:[iIsS]\s*)?\]|:{1,2}([\w-]+)(?:\(((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\))?)/;
const unescapeCss = text => text.replace(/\\(.)/g, '$1');
const selectors = new Map();
function splitTop(text) {
  const parts = []; let depth = 0, quote = null, current = '';
  for (const c of text) {
    if (quote) { if (c === quote) quote = null; } else if (c === '"' || c === "'") quote = c;
    else if (c === '(' || c === '[') depth++; else if (c === ')' || c === ']') depth--;
    else if (c === ',' && !depth) { parts.push(current.trim()); current = ''; continue; }
    current += c;
  }
  parts.push(current.trim());
  return parts;
}
function parseList(text) {
  text = String(text);
  if (!selectors.has(text)) selectors.set(text, splitTop(text).map(parseComplex));
  return selectors.get(text);
}
function parseComplex(text) {
  const parts = []; let current = '', depth = 0, quote = null, combinator = ' ';
  for (const c of text) {
    if (quote) { current += c; if (c === quote) quote = null; continue; }
    if (!depth && /[\s>+~]/.test(c)) {
      if (current) { parts.push({ combinator, test: compound(current) }); current = ''; combinator = ' '; }
      if (c.trim()) combinator = c;
      continue;
    }
    if (c === '"' || c === "'") quote = c; else if (c === '(' || c === '[') depth++; else if (c === ')' || c === ']') depth--;
    current += c;
  }
  if (current) parts.push({ combinator, test: compound(current) });
  if (!parts.length) throw new Error(`fake page: empty selector "${text}"`);
  return parts;
}
function compound(text) {
  const tests = [];
  for (let rest = text; rest;) {
    const m = SIMPLE.exec(rest);
    if (!m || !m[0]) throw new Error(`fake page: unsupported selector "${text}"`);
    tests.push(simple(m)); rest = rest.slice(m[0].length);
  }
  return (el, scope) => tests.every(test => test(el, scope));
}
function nth(el, arg) {
  const at = (el.parentNode ? el.parentNode.children : [el]).indexOf(el) + 1, text = String(arg).replace(/\s+/g, '');
  if (text === 'odd') return at % 2 === 1;
  if (text === 'even') return at % 2 === 0;
  const m = /^([+-]?\d*)n([+-]\d+)?$/.exec(text);
  if (!m) return at === Number(text);
  const step = m[1] === '' || m[1] === '+' ? 1 : m[1] === '-' ? -1 : Number(m[1]), offset = Number(m[2] || 0);
  return step === 0 ? at === offset : (at - offset) / step >= 0 && (at - offset) % step === 0;
}
function simple(m) {
  const [, tag, id, cls, attr, op, dq, sq, bare, pseudo, arg] = m;
  if (tag) return tag === '*' ? () => true : el => el.localName === tag.toLowerCase();
  if (id) { const want = unescapeCss(id); return el => el.getAttribute('id') === want; }
  if (cls) { const want = unescapeCss(cls); return el => el.classList.contains(want); }
  if (attr) {
    const want = dq ?? sq ?? bare ?? '';
    return el => {
      const value = el.getAttribute(attr);
      if (value === null) return false;
      switch (op) {
        case undefined: return true;
        case '=': return value === want;
        case '~=': return value.split(/\s+/).includes(want);
        case '^=': return Boolean(want) && value.startsWith(want);
        case '$=': return Boolean(want) && value.endsWith(want);
        case '*=': return Boolean(want) && value.includes(want);
        default: return value === want || value.startsWith(`${want}-`);
      }
    };
  }
  switch (pseudo) {
    case 'not': return (el, scope) => !matchesList(el, parseList(arg), scope);
    case 'is': case 'where': case 'matches': return (el, scope) => matchesList(el, parseList(arg), scope);
    case 'has': return el => Boolean(el.querySelector(/^\s*[>+~]/.test(arg) ? `:scope ${arg}` : arg));
    case 'scope': return (el, scope) => el === scope || (Boolean(scope) && scope.nodeType === DOCUMENT && el === scope.documentElement);
    case 'root': return el => Boolean(el.parentNode) && el.parentNode.nodeType === DOCUMENT;
    case 'focus': case 'focus-visible': return el => rootOf(el)._focus === el;
    case 'focus-within': return el => { const focus = rootOf(el)._focus; return Boolean(focus) && el.contains(focus); };
    case 'checked': return el => Boolean(el.checked) && /^(input|option)$/.test(el.localName);
    case 'disabled': return el => el.disabled;
    case 'enabled': return el => !el.disabled;
    case 'empty': return el => !el.childNodes.length;
    case 'first-child': return el => !el.previousElementSibling;
    case 'last-child': return el => !el.nextElementSibling;
    case 'only-child': return el => !el.previousElementSibling && !el.nextElementSibling;
    case 'nth-child': return el => nth(el, arg);
    case 'hover': case 'active': case 'visited': case 'link': return () => false;
    default: throw new Error(`fake page: unsupported selector :${pseudo}`);
  }
}
function matchParts(el, parts, i, scope) {
  if (!parts[i].test(el, scope)) return false;
  if (i === 0) return true;
  const combinator = parts[i].combinator;
  if (combinator === '>') { const up = el.parentElement; return Boolean(up) && matchParts(up, parts, i - 1, scope); }
  if (combinator === '+') { const before = el.previousElementSibling; return Boolean(before) && matchParts(before, parts, i - 1, scope); }
  if (combinator === '~') {
    for (let before = el.previousElementSibling; before; before = before.previousElementSibling) if (matchParts(before, parts, i - 1, scope)) return true;
    return false;
  }
  for (let up = el.parentElement; up; up = up.parentElement) if (matchParts(up, parts, i - 1, scope)) return true;
  return false;
}
const matchesList = (el, list, scope) => list.some(parts => matchParts(el, parts, parts.length - 1, scope));

// ---- The window app.js runs in: fake timers on a fake clock, and a fetch whose answers the scenario gives ----
const BASE = Date.UTC(2026, 9, 14, 12);
let clock = 0, sequence = 0, timers = new Map(), requests = [], server = null, holdJobs = false, gone = false;
let doc = null, win = null, ctx = null;
const realm = {};
const quiet = { log() {}, info() {}, warn() {}, error() {}, debug() {}, trace() {}, group() {}, groupEnd() {}, table() {}, time() {}, timeEnd() {} };
function storage() {
  const map = new Map();
  return { getItem: key => (map.has(String(key)) ? map.get(String(key)) : null), setItem: (key, value) => { map.set(String(key), String(value)); },
    removeItem: key => { map.delete(String(key)); }, clear: () => map.clear(), key: i => [...map.keys()][i] ?? null, get length() { return map.size; } };
}
function reply(status, data) {  // no data: an error page from a proxy, which is not JSON
  const json = data !== undefined, text = json ? JSON.stringify(data) : '<!doctype html><title>Bad gateway</title>';
  return {
    ok: status >= 200 && status < 300, status, statusText: String(status), redirected: false, type: 'basic', url: '', bodyUsed: false,
    headers: { get: name => (String(name).toLowerCase() === 'content-type' ? (json ? 'application/json' : 'text/html') : null),
      has: name => String(name).toLowerCase() === 'content-type' },
    json: () => new realm.Promise((resolve, reject) => { try { resolve(realm.JSON.parse(text)); } catch (error) { reject(error); } }),
    text: () => realm.Promise.resolve(text),
    blob: () => realm.Promise.resolve(new Blob([text])),
    clone() { return reply(status, data); },
  };
}
function serve(entry) {
  const { method, path } = entry;
  if (method === 'POST' && /^\/api\/jobs\/[^/]+\/(changes|edit|dismiss)$/.test(path)) return;  // answered by the scenario
  if (method === 'GET' && path === '/api/jobs/talk1') {
    if (holdJobs) return;
    return gone ? entry.answer(404, { error: 'Not found.' }) : entry.answer(200, server);
  }
  if (path === '/api/history') {
    return entry.answer(200, gone ? [] : [{ id: 'talk1', name: server.name, status: 'complete', duration: server.duration,
      started: server.started, gujlish: { status: 'complete', progress: 100 } }]);
  }
  if (path === '/api/dictionary') return entry.answer(200, { corrections: [], gujlish: {} });
  if (path === '/api/capabilities') return entry.answer(200, { gemini: false });
  if (path === '/api/usage') return entry.answer(200, { gpu: false });
  if (path === '/api/transliterate') return entry.answer(200, { options: [] });
  entry.answer(404, { error: 'Not found.' });
}
function fakeFetch(url, options = {}) {
  url = String(url && typeof url === 'object' && 'url' in url ? url.url : url);
  const method = String((options && options.method) || 'GET').toUpperCase();
  let body = options && options.body != null ? options.body : null;
  if (typeof body === 'string') { try { body = JSON.parse(body); } catch { /* sent as text */ } }
  const entry = { method, url, path: url.split('?')[0], body, done: false };
  requests.push(entry);
  return new realm.Promise((resolve, reject) => {
    entry.answer = (status, data) => { if (entry.done) throw new Error(`answered twice: ${method} ${url}`); entry.done = true; resolve(reply(status, data)); };
    entry.fail = () => { if (entry.done) throw new Error(`answered twice: ${method} ${url}`); entry.done = true; reject(new realm.TypeError('Failed to fetch')); };
    serve(entry);
  });
}
async function open(job, script = 'gu') {
  errors = []; clock = 0; timers = new Map(); requests = []; server = job; holdJobs = false; gone = false;
  doc = new D(); parseInto(doc, input.html);
  const frames = new Map();
  const later = (fn, ms, args, every) => { const id = ++sequence, wait = Math.max(0, Number(ms) || 0); timers.set(id, { fn, args, ms: wait, due: clock + wait, every }); return id; };
  const frame = fn => {
    const id = ++sequence; frames.set(id, fn);
    setImmediate(() => { const callback = frames.get(id); if (callback) { frames.delete(id); guard('animation frame', () => callback(clock)); } });
    return id;
  };
  const Observer = class { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } };
  const Target = class {}; Object.assign(Target.prototype, Events);
  win = {
    document: doc, console: quiet,
    navigator: { userAgent: 'fake page', language: 'en-GB', languages: ['en-GB'], onLine: true, sendBeacon: () => true,
      clipboard: { writeText: () => Promise.reject(new Error('no clipboard')) } },
    location: { hash: '', pathname: '/', search: '', href: 'http://localhost/', origin: 'http://localhost', host: 'localhost',
      hostname: 'localhost', protocol: 'http:', port: '', reload() {}, assign() {}, replace() {} },
    history: { state: null, length: 1, pushState(state) { this.state = state; }, replaceState(state) { this.state = state; }, back() {}, forward() {}, go() {} },
    sessionStorage: storage(), localStorage: storage(),
    setTimeout: (fn, ms, ...args) => later(fn, ms, args, false), setInterval: (fn, ms, ...args) => later(fn, ms, args, true),
    clearTimeout: id => { timers.delete(id); }, clearInterval: id => { timers.delete(id); },
    requestAnimationFrame: frame, cancelAnimationFrame: id => { frames.delete(id); },
    requestIdleCallback: frame, cancelIdleCallback: id => { frames.delete(id); },
    queueMicrotask: fn => { Promise.resolve().then(() => guard('microtask', fn)); },
    fetch: (url, options) => fakeFetch(url, options),
    getSelection: () => selection,
    matchMedia: media => ({ matches: false, media, onchange: null, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
    getComputedStyle: () => new Proxy({}, { get: (_, key) => (key === 'getPropertyValue' ? () => '' : '') }),
    scrollTo() {}, scrollBy() {}, scroll() {}, scrollX: 0, scrollY: 0, pageXOffset: 0, pageYOffset: 0,
    innerWidth: 1280, innerHeight: 800, outerWidth: 1280, outerHeight: 800, devicePixelRatio: 1, isSecureContext: true,
    alert() {}, confirm: () => true, prompt: () => null, print() {}, focus() {}, blur() {}, open: () => null, close() {}, postMessage() {},
    CSS: { escape: value => String(value).replace(/[^\w-]/g, c => `\\${c}`), supports: () => false },
    Event: Ev, CustomEvent: Ev, UIEvent: Ev, KeyboardEvent: Ev, MouseEvent: Ev, PointerEvent: Ev, FocusEvent: Ev, InputEvent: Ev,
    SubmitEvent: Ev, PopStateEvent: Ev, HashChangeEvent: Ev, BeforeUnloadEvent: Ev, EventTarget: Target,
    Node: N, Element: E, HTMLElement: E, SVGElement: E, HTMLInputElement: E, HTMLButtonElement: E, HTMLFormElement: E,
    HTMLDialogElement: E, HTMLAnchorElement: E, HTMLSelectElement: E, Text: T, Document: D, DocumentFragment: F,
    MutationObserver: Observer, ResizeObserver: Observer, IntersectionObserver: Observer,
    URL, URLSearchParams, TextEncoder, TextDecoder, AbortController, AbortSignal, Blob, FormData, Headers,
    Audio: class { constructor(src) { this.src = src || ''; this.paused = true; this.currentTime = 0; } play() { return Promise.resolve(); } pause() {} load() {} addEventListener() {} removeEventListener() {} },
    crypto: globalThis.crypto, performance: { now: () => clock, mark() {}, measure() {}, getEntriesByName: () => [] },
    structuredClone: value => (value === undefined ? undefined : realm.JSON.parse(JSON.stringify(value))),
    __now: () => BASE + clock,
  };
  for (const name of ['addEventListener', 'removeEventListener', 'dispatchEvent']) win[name] = Events[name].bind(win);
  doc.defaultView = win;
  win.sessionStorage.setItem('asr-job', 'talk1');  // the talk open before a reload comes back
  ctx = vm.createContext(win);
  Object.assign(realm, { JSON: vm.runInContext('JSON', ctx), Promise: vm.runInContext('Promise', ctx), TypeError: vm.runInContext('TypeError', ctx) });
  vm.runInContext('var window = globalThis, self = globalThis, top = globalThis, parent = globalThis, frames = globalThis; Date.now = () => __now();', ctx);
  vm.runInContext(input.app, ctx, { filename: 'app.js' });
  await settle();
  if (script !== 'gu') { doc.querySelector(`.seg button[data-script="${script}"]`).click(); await settle(); }
}
const settle = async (rounds = 40) => { for (let k = 0; k < rounds; k++) await new Promise(resolve => setImmediate(resolve)); };
async function tick() {  // the next timer due fires, the clock moving to it
  let next = null;
  for (const [id, timer] of timers) if (!next || timer.due < next[1].due) next = [id, timer];
  if (!next) return null;
  const [id, timer] = next;
  clock = Math.max(clock, timer.due);
  if (timer.every) timer.due = clock + Math.max(1, timer.ms); else timers.delete(id);
  guard('timer', () => (typeof timer.fn === 'function' ? timer.fn(...timer.args) : undefined));
  await settle();
  return timer;
}
async function drain(limit = 400) { for (let k = 0; k < limit && timers.size; k++) await tick(); }
const posts = () => requests.filter(r => r.method === 'POST' && r.path === '/api/jobs/talk1/changes');
const oldPosts = () => requests.filter(r => r.method === 'POST' && /^\/api\/jobs\/[^/]+\/(edit|dismiss)$/.test(r.path));
const gets = () => requests.filter(r => r.method === 'GET' && r.path === '/api/jobs/talk1');
const dictionaryReads = () => requests.filter(r => r.path === '/api/dictionary').length;
const items = () => posts().map(post => (post.body && Array.isArray(post.body.changes) ? post.body.changes : post.body));
async function nextSend() {  // fires timers until the page sends its changes again: the wait of the timer that sent them
  const before = posts().length;
  for (let k = 0; k < 200; k++) { const timer = await tick(); if (!timer) return null; if (posts().length > before) return timer.ms; }
  return null;
}
const evaluate = expression => vm.runInContext(expression, ctx);
function read(expression) {
  try { const value = evaluate(`(${expression})`); return value === undefined ? null : JSON.parse(JSON.stringify(value)); }
  catch (error) { return `unreadable: ${error}`; }
}
const CURRENT = 'current && { rev: current.rev, texts: current.segments.map(s => s.text), suggestions: current.segments.map(s => s.suggestions || []), gujlish: current.gujlish_tokens, english_stale: current.english_stale, text: current.text, gujlish_text: current.gujlish_text }';
const $ = id => doc.getElementById(id);
const lineNodes = () => $('sheet').querySelectorAll('p.words[data-seg]');
const wordsIn = (line, part) => line.querySelectorAll('.w').map(w => { const node = w.querySelector(part); return node ? node.textContent : part === '.main' ? w.textContent : null; });
const rows = () => lineNodes().map(line => wordsIn(line, '.main'));
const latin = () => lineNodes().map(line => wordsIn(line, '.sub'));
const marked = name => lineNodes().map(line => line.querySelectorAll('.w').filter(w => w.classList.contains(name)).map(w => Number(w.dataset.i)));
const wordAt = (seg, i) => $('sheet').querySelector(`.words[data-seg="${seg}"] .w[data-i="${i}"]`);
function focused() {
  const node = doc.activeElement;
  if (!node || node === doc.body) return null;
  if (node.id) return `#${node.id}`;
  const word = node.closest('.w'), line = node.closest('.words');
  return word && line ? { seg: Number(line.dataset.seg), i: Number(word.dataset.i) } : node.localName;
}
function fixerAt() {  // the line the fixer sits under, or null when it is put away
  const editor = $('editor');
  if (!editor || !editor.isConnected || editor.closest('#editor-home')) return null;
  const row = editor.closest('.line'), line = row && row.querySelector('.words');
  return line ? Number(line.dataset.seg) : 'elsewhere';
}
async function pick(seg, start, end = start + 1) {  // double-click a word; shift + double-click to take in more
  const fire = (i, shiftKey) => {
    const node = wordAt(seg, i);
    if (!node) throw new Error(`no word ${seg}:${i} on the page`);
    node.dispatchEvent(new Ev('dblclick', { bubbles: true, cancelable: true, detail: 2, shiftKey }));
  };
  fire(start, false);
  if (end - start > 1) fire(end - 1, true);
  await settle();
}
function type(id, value) { const box = $(id); box.value = value; box.dispatchEvent(new Ev('input', { bubbles: true })); }
function setBox(id, on) { const box = $(id); if (box.checked !== on) box.click(); }
async function save({ gu, latin: lat, everywhere, remember, always } = {}) {
  if (gu != null) type('ed-gu', gu);
  if (lat != null) type('ed-latin', lat);
  if (everywhere != null) setBox('ed-all', everywhere);
  if (remember != null) setBox('ed-remember', remember);
  if (always != null) setBox('ed-always', always);
  $('ed-save').click();
  await settle();
}
async function dismiss() { $('ed-dismiss').click(); await settle(); }
async function comeBack() { clock += 2500; doc.dispatchEvent(new Ev('visibilitychange', { bubbles: true })); await settle(); }
async function answer(post, status, data) { post.answer(status, data); await settle(); }
const ok = (remembered = true) => ({ ok: true, replaced: 1, remembered });
const said = () => `${$('edit-note').textContent} | ${$('run-notice').textContent}`;
const view = () => ({ rows: rows(), latin: latin(), suggested: marked('suggested'), sel: read('sel'), focus: focused(), fixer: fixerAt(),
  note: $('edit-note').textContent, notice: $('run-notice').textContent, pending: read('pendingChanges()'), gets: gets().length });

// ---- Scenarios ----
const SCENARIOS = {
  async fixShows() {
    await open(DATA.job, 'both');
    await pick(0, 0);
    const picked = read('sel');
    await save({ gu: 'સુરેશ', latin: 'Suresh' });  // all three, as the fixer offers
    return { picked, ...view(), current: read(CURRENT), items: items(), oldPosts: oldPosts().length };
  },
  async otherCounts() {
    await open(DATA.job, 'both');
    await pick(2, 0);
    await save({ gu: 'આજ સવારે', latin: 'aaj' });
    return { ...view(), current: read(CURRENT), items: items() };
  },
  async accept() {
    await open(DATA.job, 'both');
    await pick(2, 1);
    const offered = { gu: $('ed-gu').value, latin: $('ed-latin').value };
    await save();
    return { offered, ...view(), current: read(CURRENT), items: items() };
  },
  async dismissShows() {
    await open(DATA.job, 'both');
    await pick(2, 1);
    await dismiss();
    return { ...view(), current: read(CURRENT), items: items(), oldPosts: oldPosts().length };
  },
  async alike() {
    await open(DATA.job);
    const applyChange = evaluate('applyChange'), matchPlaces = evaluate('matchPlaces');
    const inPage = value => realm.JSON.parse(JSON.stringify(value));
    const changes = {}, places = {};
    for (const [name, [talk, change]] of Object.entries(DATA.alike)) {
      const copy = inPage(talk);
      try { const result = applyChange(copy, inPage(change)); changes[name] = { result, talk: JSON.parse(JSON.stringify(copy)) }; }
      catch (error) { changes[name] = { threw: String((error && error.stack) || error) }; }
    }
    for (const [name, [segments, heard]] of Object.entries(DATA.places)) {
      try { places[name] = JSON.parse(JSON.stringify(matchPlaces(inPage(segments), heard))); }
      catch (error) { places[name] = { threw: String((error && error.stack) || error) }; }
    }
    return { changes, places };
  },
  async keepsFixer() {
    await open(DATA.job);
    await pick(0, 0);
    await save({ gu: 'સુરેશ', latin: 'Suresh', everywhere: false });
    await pick(1, 0);
    type('ed-gu', 'હાં');  // typed, not saved yet
    await settle();
    const before = { ...view(), typed: $('ed-gu').value };
    server = DATA.afterFirst;
    const post = posts()[0];
    if (post) await answer(post, 200, { results: [ok()], lines: [DATA.firstLine], rev: 'r2' });
    const afterAnswer = { ...view(), typed: $('ed-gu').value };
    await comeBack();  // the page polls when you come back to it
    const afterPoll = { ...view(), typed: $('ed-gu').value };
    return { before, afterAnswer, afterPoll };
  },
  async closesFixer() {
    await open(DATA.job);
    await pick(3, 0);
    const before = view();
    server = DATA.thirdChanged;  // fixed meanwhile in another tab
    await comeBack();
    return { before, after: view() };
  },
  async leaving() {
    await open(DATA.job);
    const ask = () => {
      const result = {};
      const ways = [
        ['window', event => win.dispatchEvent(event)],
        ['listener', event => evaluate('warnBeforeLeaving')(event)],
      ];
      for (const [how, send] of ways) {
        const event = new Ev('beforeunload', { cancelable: true });
        let set = false, value = '';
        Object.defineProperty(event, 'returnValue', { get: () => value, set: next => { set = true; value = next; }, configurable: true });
        try { send(event); result[how] = { prevented: event.defaultPrevented, returnValueSet: set }; }
        catch (error) { result[how] = { threw: String(error) }; }
      }
      result.pending = read('pendingChanges()');
      return result;
    };
    const idle = ask();
    await pick(1, 1);
    await save({ gu: 'સુરેશ', latin: 'Suresh', everywhere: false });
    const waiting = ask();
    server = DATA.afterSecond;
    const post = posts()[0];
    if (post) await answer(post, 200, { results: [ok()], lines: [DATA.secondLine], rev: 'r2' });
    const saved = ask();
    return { idle, waiting, saved };
  },
};

(async () => {
  const out = {};
  for (const name of input.run) {
    try { out[name] = await SCENARIOS[name](); }
    catch (error) { out[name] = { crashed: String((error && error.stack) || error) }; }
    out[name].errors = errors.slice(0, 20);
    await settle();
  }
  process.stdout.write(JSON.stringify(out));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""

SUGGESTION = {"start": 1, "end": 2, "correct": "વાર્તા", "correct_gujlish": "vaarta", "rule": "r1"}
TEXTS = ["સુરેસ આવ્યો, સુરેસ!", "હા સુરેસ", "આજે વાત છે", "બીજી વાત"]
TOKENS = [["sures", "aavyo,", "sures!"], ["ha", "sures"], ["aaje", "vaat", "che"], ["biji", "vaat"]]
ROWS = [text.split() for text in TEXTS]


def job(changes=None, rev="r1"):
    """The talk as GET /api/jobs/talk1 shows it, with `changes` {line: (text, Gujlish words)} made."""
    texts, tokens = list(TEXTS), [list(words) for words in TOKENS]
    for number, (text, words) in (changes or {}).items():
        texts[number], tokens[number] = text, list(words)
    segments = [
        {"start": 2.0 * k, "end": 2.0 * k + 2, "text": text, "fixes": [],
         "suggestions": [dict(SUGGESTION)] if k == 2 and text == TEXTS[2] else []}
        for k, text in enumerate(texts)
    ]  # fmt: skip
    return {
        "id": "talk1", "name": "talk.mp3", "status": "complete", "message": "Done", "model": "flex", "mode": "mixed",
        "duration": 8.0, "started": "2026-10-14T12:00:00", "rev": rev, "segments": segments, "gujlish_tokens": tokens,
        "text": " ".join(texts) + "\n", "gujlish_text": " ".join(" ".join(words) for words in tokens) + "\n",
        "gujlish": {"status": "complete", "progress": 100}, "translation": {"status": "idle"},
        "captions": {"status": "idle"}, "summary": {"status": "idle"},
    }  # fmt: skip


def line(number, text, words):
    return {"segment": number, "text": text, "fixes": [], "suggestions": [], "gujlish": list(words)}


def seg(text, fixes=(), suggestions=()):
    return {"start": 0.0, "end": 1.0, "text": text, "fixes": list(fixes), "suggestions": list(suggestions)}


def fix(segment, start, end, heard, correct, latin=None, everywhere=False):
    change = {"kind": "fix", "segment": segment, "start": start, "end": end, "heard": heard, "correct": correct,
              "everywhere": everywhere, "remember": False, "always": False}  # fmt: skip
    if latin is not None:
        change["correct_gujlish"] = latin
    return change


TODAY = {
    "segments": [seg("આજે વાત છે", fixes=[{"start": 2, "end": 3, "heard": "છ", "rule": "r9"}], suggestions=[SUGGESTION])],
    "gujlish_tokens": [["aaje", "vaat", "che"]],
}
ALIKE = {
    "edges kept": (
        {"segments": [seg("સુરેસ આવ્યો, સુરેસ!")], "gujlish_tokens": [["sures", "aavyo,", "sures!"]]},
        fix(0, 2, 3, "સુરેસ!", "સુરેશ", "Suresh"),
    ),
    "everywhere in any case": (
        {
            "segments": [seg("Hello world"), seg("hello! HELLO there")],
            "gujlish_tokens": [["Hello", "world"], ["hello!", "HELLO", "there"]],
        },
        fix(0, 0, 1, "Hello", "Hi", "Hi", everywhere=True),
    ),  # fmt: skip
    "everywhere for a phrase": (
        {"segments": [seg("a b c a b"), seg("x a b")], "gujlish_tokens": [["a", "b", "c", "a", "b"], ["x", "a", "b"]]},
        fix(0, 0, 2, "a b", "z", "z", everywhere=True),
    ),
    "everywhere with a danda": (
        {"segments": [seg("આવો। આવો")], "gujlish_tokens": [["aavo।", "aavo"]]},
        fix(0, 1, 2, "આવો", "પધારો", "padhaaro", everywhere=True),
    ),
    "curly quotes are part of a word": (
        {"segments": [seg("કહ્યું “હા” અને હા")], "gujlish_tokens": [["kahyu", "“ha”", "ane", "ha"]]},
        fix(0, 3, 4, "હા", "ના", "na", everywhere=True),
    ),
    "marks shift": (TODAY, fix(0, 0, 1, "આજે", "આજ સવારે", "aaj savaare")),
    "marks under the words go": (TODAY, fix(0, 1, 2, "વાત", "વાર્તા", "vaarta")),
    "dots for other counts": (TODAY, fix(0, 0, 1, "આજે", "આજ સવારે", "aaj")),
    "no Gujlish typed": (TODAY, fix(0, 0, 1, "આજે", "આજ")),
    "no Gujlish": ({"segments": [seg("આજે વાત છે")], "gujlish_tokens": None}, fix(0, 0, 1, "આજે", "આજ", "aaj")),
    "words moved": (TODAY, fix(0, 0, 1, "કાલે", "આજ", "aaj")),
    "no such line": (TODAY, fix(5, 0, 1, "આજે", "આજ", "aaj")),
    "past the line's end": (TODAY, fix(0, 2, 4, "છે", "છ", "ch")),
    "dismissed": (TODAY, {"kind": "dismiss", "segment": 0, "start": 1, "end": 2, "rule": "r1"}),
    "no such suggestion": (TODAY, {"kind": "dismiss", "segment": 0, "start": 1, "end": 2, "rule": "r2"}),
}
PLACES = {
    "punctuation and case": ([seg("Hello, world"), seg("say HELLO!")], "hello"),
    "composed and decomposed letters": ([seg("café ok"), seg("café x")], "café"),
    "no overlaps": ([seg("a a a")], "a a"),
    "nothing heard": ([seg("a b")], ""),
    "a danda": ([seg("આવો। આવો")], "આવો"),
}
FIRST = (0, "સુરેસ આવ્યો, સુરેશ!".replace("સુરેસ આવ્યો, સુરેશ!", "સુરેશ આવ્યો, સુરેસ!"), ["Suresh", "aavyo,", "sures!"])
SECOND = (1, "હા સુરેશ", ["ha", "Suresh"])
DATA = {
    "job": job(),
    "afterFirst": job({0: FIRST[1:]}, rev="r2"),
    "firstLine": line(*FIRST),
    "afterSecond": job({1: SECOND[1:]}, rev="r2"),
    "secondLine": line(*SECOND),
    "thirdChanged": job({3: ("બીજો વાત", ["bijo", "vaat"])}, rev="r9"),
    "alike": {name: [talk, change] for name, (talk, change) in ALIKE.items()},
    "places": {name: [segments, heard] for name, (segments, heard) in PLACES.items()},
}


def server_apply(talk, change):
    """What the server does with `change`: (whether it applies, the talk after it), Gujlish of other word counts
    shown as "…" per word, as the page shows it until the server answers."""
    segments, gujlish = copy.deepcopy(talk["segments"]), copy.deepcopy(talk["gujlish_tokens"])
    number = change["segment"]
    if change["kind"] == "dismiss":
        hints = segments[number].get("suggestions", []) if 0 <= number < len(segments) else []
        wanted = (change["start"], change["end"], change["rule"])
        found = next((hint for hint in hints if (hint["start"], hint["end"], hint.get("rule")) == wanted), None)
        if found is None:
            return False, talk
        hints.remove(found)
        return True, {"segments": segments, "gujlish_tokens": gujlish}
    start, end, heard = change["start"], change["end"], change["heard"]
    tokens = segments[number]["text"].split() if 0 <= number < len(segments) else []
    if not 0 <= start < end <= len(tokens) or " ".join(tokens[start:end]) != heard:
        return False, talk
    places = [(number, start)]
    if change.get("everywhere"):
        size = end - start
        places += [(n, s) for n, s in matches(segments, heard) if n != number or s + size <= start or s >= end]
    correct = " ".join(change["correct"].split())
    typed = (change.get("correct_gujlish") or "").split()
    latin = " ".join(typed) if len(typed) == len(correct.split()) else " ".join("…" for _ in correct.split())
    replace_words(segments, gujlish, places, end - start, correct, latin)
    return True, {"segments": segments, "gujlish_tokens": gujlish}


def dots(tokens):
    """Gujlish words with any word holding "…" read as just "…" (with or without the punctuation around it)."""
    return None if tokens is None else [["…" if "…" in word else word for word in words] for words in tokens]


def shape(talk):
    lines = [(s.get("text"), s.get("fixes") or [], s.get("suggestions") or []) for s in talk["segments"]]
    return {"lines": lines, "gujlish": dots(talk.get("gujlish_tokens"))}


def page_html():
    """index.html as the local site serves it."""
    template = Environment(autoescape=True).from_string(INDEX.read_text(encoding="utf-8"))
    return template.render(
        hosted=False, has_password=False, models=["flex"], max_upload_mb=4096, upload_limit="4 GB", max_minutes=0,
        retention_hours=0, chunk_bytes=8 * 1024 * 1024, url_for=lambda *args, **kwargs: "/static/app.js",
    )  # fmt: skip


def run_page(scenarios):
    payload = {"app": APP_JS.read_text(encoding="utf-8"), "html": page_html(), "data": DATA, "run": scenarios}
    result = subprocess.run(
        ["node", "-e", HARNESS], input=json.dumps(payload, ensure_ascii=False), capture_output=True,
        encoding="utf-8", timeout=180,
    )  # fmt: skip
    if result.returncode:
        raise AssertionError(result.stderr[-4000:])
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PageShowsChangesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = run_page(
            ["fixShows", "otherCounts", "accept", "dismissShows", "alike", "keepsFixer", "closesFixer", "leaving"]
        )

    def result(self, name):
        result = self.results[name]
        self.assertNotIn("crashed", result, result.get("crashed"))
        return result

    def assert_items(self, sent, expected):
        """`sent`: the changes of each POST to /changes; `expected`: the fields each change must carry."""
        self.assertEqual(len(sent), len(expected), sent)
        for changes, wanted in zip(sent, expected):
            self.assertEqual(len(changes), len(wanted), changes)
            for change, fields in zip(changes, wanted):
                self.assertEqual({key: change.get(key) for key in fields}, fields)

    def test_a_fix_shows_before_the_answer(self):
        # nicodeen-req: REQ-007
        result = self.result("fixShows")
        self.assertEqual(result["picked"]["seg"], 0)
        fixed = [["સુરેશ", "આવ્યો,", "સુરેશ!"], ["હા", "સુરેશ"], ROWS[2], ROWS[3]]
        self.assertEqual(result["rows"], fixed, result["errors"])
        self.assertEqual(result["latin"], [["Suresh", "aavyo,", "Suresh!"], ["ha", "Suresh"], TOKENS[2], TOKENS[3]])
        self.assertEqual(result["current"]["texts"], [" ".join(words) for words in fixed])
        self.assertIsNone(result["sel"])
        self.assertEqual(result["focus"], {"seg": 0, "i": 0})
        self.assertEqual(result["oldPosts"], 0)
        self.assert_items(result["items"], [[{
            "kind": "fix", "segment": 0, "start": 0, "end": 1, "heard": "સુરેસ", "correct": "સુરેશ",
            "correct_gujlish": "Suresh", "everywhere": True, "remember": True, "always": False,
            "line": "સુરેસ આવ્યો, સુરેસ!",
        }]])  # fmt: skip

    def test_a_dismiss_shows_before_the_answer(self):
        # nicodeen-req: REQ-007
        result = self.result("dismissShows")
        self.assertEqual(result["suggested"], [[], [], [], []], result["errors"])
        self.assertEqual(result["rows"], ROWS)
        self.assertEqual(result["current"]["suggestions"][2], [])
        self.assertIsNone(result["sel"])
        self.assertEqual(result["oldPosts"], 0)
        self.assert_items(result["items"], [[{"kind": "dismiss", "segment": 2, "start": 1, "end": 2, "rule": "r1"}]])

    def test_marks_and_gujlish_follow_a_fix(self):
        # nicodeen-req: REQ-007
        result = self.result("otherCounts")  # two words for one, one Gujlish word typed for them
        self.assertEqual(result["rows"], [ROWS[0], ROWS[1], ["આજ", "સવારે", "વાત", "છે"], ROWS[3]], result["errors"])
        self.assertEqual(dots(result["latin"])[2], ["…", "…", "vaat", "che"])
        self.assertEqual(result["suggested"][2], [2])
        self.assertEqual(result["current"]["suggestions"][2], [{**SUGGESTION, "start": 2, "end": 3}])
        self.assert_items(result["items"], [[{
            "kind": "fix", "segment": 2, "start": 0, "end": 1, "heard": "આજે", "correct": "આજ સવારે",
            "correct_gujlish": "aaj", "everywhere": False, "line": "આજે વાત છે",
        }]])  # fmt: skip
        result = self.result("accept")  # a suggestion accepted: its words go in and its mark goes
        self.assertEqual(result["offered"], {"gu": "વાર્તા", "latin": "vaarta"})
        self.assertEqual(result["rows"], [ROWS[0], ROWS[1], ["આજે", "વાર્તા", "છે"], ROWS[3]], result["errors"])
        self.assertEqual(result["latin"][2], ["aaje", "vaarta", "che"])
        self.assertEqual(result["suggested"][2], [])
        self.assertEqual(result["current"]["suggestions"][2], [])
        self.assert_items(result["items"], [[{
            "kind": "fix", "segment": 2, "start": 1, "end": 2, "heard": "વાત", "correct": "વાર્તા",
            "correct_gujlish": "vaarta", "everywhere": False, "line": "આજે વાત છે",
        }]])  # fmt: skip

    def test_page_and_server_place_fixes_alike(self):
        # nicodeen-req: REQ-007
        result = self.result("alike")
        for name, (talk, change) in ALIKE.items():
            with self.subTest(name):
                page = result["changes"][name]
                self.assertNotIn("threw", page, page.get("threw"))
                applies, expected = server_apply(talk, change)
                self.assertIs(page["result"], applies)
                self.assertEqual(shape(page["talk"]), shape(expected))
        for name, (segments, heard) in PLACES.items():
            with self.subTest(name):
                self.assertEqual(result["places"][name], [list(place) for place in matches(segments, heard)])

    def test_an_answer_leaves_the_open_fixer(self):
        # nicodeen-req: REQ-009
        result = self.result("keepsFixer")
        self.assertEqual(result["before"]["fixer"], 1)
        for moment in ("afterAnswer", "afterPoll"):
            with self.subTest(moment):
                shown = result[moment]
                sel = shown["sel"] if isinstance(shown["sel"], dict) else {}
                self.assertEqual(
                    {key: sel.get(key) for key in ("seg", "start", "end")}, {"seg": 1, "start": 0, "end": 1}
                )
                self.assertEqual(shown["typed"], "હાં")
                self.assertEqual(shown["fixer"], 1)
                self.assertEqual(shown["focus"], "#ed-gu")
                self.assertEqual(shown["rows"][:2], [["સુરેશ", "આવ્યો,", "સુરેસ!"], ROWS[1]], result["errors"])
        self.assertGreater(result["afterPoll"]["gets"], result["afterAnswer"]["gets"])  # it did poll

    def test_a_changed_line_closes_its_fixer_with_a_note(self):
        # nicodeen-req: REQ-009
        result = self.result("closesFixer")
        self.assertEqual(result["before"]["fixer"], 3)
        after = result["after"]
        self.assertIsNone(after["sel"], result["errors"])
        self.assertIsNone(after["fixer"])
        self.assertIn(LINE_CHANGED, f"{after['note']} {after['notice']}")
        self.assertEqual(after["rows"][3], ["બીજો", "વાત"])

    def test_leaving_with_unsaved_fixes_asks_first(self):
        # nicodeen-req: REQ-012
        result = self.result("leaving")
        quiet, asks = {"prevented": False, "returnValueSet": False}, {"prevented": True, "returnValueSet": True}
        for moment, pending, expected in (("idle", 0, quiet), ("waiting", 1, asks), ("saved", 0, quiet)):
            with self.subTest(moment):
                shown = result[moment]
                self.assertEqual(shown["pending"], pending, result["errors"])
                self.assertEqual(shown["window"], expected)
                self.assertEqual(shown["listener"], expected)


if __name__ == "__main__":
    unittest.main()
# nicodeen-sealed: nicodeen-canary-9c05c786c389bb8dcdc79000884d47de
