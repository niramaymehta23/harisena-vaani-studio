const $ = id => document.getElementById(id);
// runs: the talk list. jobId: the talk on screen. current: its finished transcript. uploads: the recordings being sent or
// waiting to be, in the order they were added, and those that failed until you dismiss them (see sendRecording).
let runs = [], jobId = null, shown = null, current = null;
const uploads = [];
let pollTimer = null, runsTimer = null, pollFailures = 0, noticeTimer = null;
// Live updates cost server time (on a hosted site, a server kept awake), so they run only while you are here: they
// pause when the tab is hidden, after IDLE_MS without a click or key press, and after MAX_POLL_FAILURES failed tries
// in a row. Coming back, clicking or typing picks them up again.
const IDLE_MS = 30 * 60 * 1000, MAX_POLL_FAILURES = 6;
let lastActivity = Date.now(), napping = false, wasBusy = false, runsFailures = 0;
// page: 'home', 'dict' or 'run'. view: the talk's step on screen. script: how its words are shown.
let page = 'home', view = 'fix', script = 'gu';
let renderedFor = null, sheetKey = null, summaryShown = null, caps = null, stageNotice = '', gujlishNotice = '', dockAction = null, dockAltAction = null;
// The bottom pill (islandOpen: expanded; islandParts: its drawn rings and texts), the summary's Source note (shown in
// Details), and the activity log.
let islandOpen = false, islandKey = '', islandParts = null, sourceLine = '', logReady = false;
// Keyed `${id}:${stage}`: each step's last seen phase, steps just started here (shown before the server says so), and
// steps you asked to stop. Keyed by talk: names sent to the server and not yet answered, shown over what it last said.
const seen = new Map(), starting = new Map(), stopAsked = new Set(), renaming = new Map();
let sel = null, touched = { gu: false, latin: false }, suggestTimer = null, noteTimer = null;
// Word fixes and dismissed suggestions show at once and are saved in the background, in order, one request per talk
// at a time. outbox: by talk, its changes not yet acknowledged (see queueChange).
// serverTalk: the talk on screen as the server last gave it; `current` is that with its waiting changes on top.
// changesEpoch moves whenever a save is sent or answered, so a poll answer older than a save is not shown.
const outbox = new Map();
let serverTalk = null, changesEpoch = 0, pollAfterSave = false;
const CHANGES_LIMIT = 50, EDIT_LIMIT = 1000, RULE_LIMIT = 200;  // web/fixes.py
const HELD_BACK = "An earlier fix in this line wasn't saved.";  // web/fixes.py
const LINE_CHANGED = 'This line just changed. Pick the words again.';
// moment: a line of a talk opened from search or a link ({ id, t, summary, seg }), highlighted with a ▶. routing: a
// link in the address bar (#search, #talk=…&t=…) is being followed, so the address stays. back: the page Search
// was opened from, for the browser's Back button.
let moment = null, routing = false, back = null, searchScroll = 0;
const STAGE_KEYS = ['gujlish', 'translation', 'captions', 'summary'];
const ACTIVE = ['queued', 'loading', 'transcribing'];
const STOPPED = 'Stopped. Start it again to continue where it left off.';  // web/steps.py
const HOSTED = document.body.dataset.hosted === '1';
const CHUNK_BYTES = Number(document.body.dataset.chunkBytes) || 8 * 1024 * 1024;
const MAX_UPLOAD_MB = Number(document.body.dataset.maxUploadMb) || 4096;
const SERVER = HOSTED ? 'the server' : 'the local server';
const EDGE = /^[.,!?;:"'()[\]{}…।॥]+|[.,!?;:"'()[\]{}…।॥]+$/g;  // transcriber.speech.postprocess.EDGE_PUNCTUATION
const STEPS = [['input', 'Input'], ['transcribe', 'Transcribe'], ['fix', 'Fix'], ['translate', 'Translate'], ['summary', 'Summary']];
const DOWNLOADS = {
  transcript: [['txt', 'TXT'], ['docx', 'DOCX'], ['srt', 'SRT']],
  gujlish: [['gujlish-txt', 'TXT'], ['gujlish-docx', 'DOCX'], ['gujlish-srt', 'SRT']],
  translation: [['en-txt', 'TXT'], ['en-docx', 'DOCX'], ['en-srt', 'SRT']],
  summary: [['summary-md', 'MD'], ['summary-docx', 'DOCX']],
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
// A 401 means the site's password session ended: go back to the sign-in page.
// What this tab keeps of the session (the talk open, the activity log, the last search) goes when it is signed out, and
// nothing more is kept until the page is opened again.
let keeping = true;
const keep = (key, value) => { try { if (keeping) sessionStorage.setItem(key, value); } catch { /* storage is off: only a convenience */ } };
const forgetSession = () => { keeping = false; try { sessionStorage.clear(); } catch { /* nothing was kept */ } };
const signedOut = response => { if (response.status === 401) { forgetSession(); location.href = '/login'; return true; } return false; };
// For an upload: the page asks before it is left while files are being sent, so you may stay on it signed out.
const needSignIn = response => {
  if (signedOut(response)) throw Object.assign(new Error('Your session has ended. Sign in again in another tab, then try again.'), { signedOut: true });
};
const time = seconds => `${Math.floor((seconds || 0) / 60)}:${String(Math.floor((seconds || 0) % 60)).padStart(2, '0')}`;
const minutes = seconds => !seconds ? '' : seconds < 60 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`;
const when = iso => iso ? new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '';
const mb = bytes => `${(bytes / 1024 / 1024).toFixed(1)} MB`;
const running = state => Boolean(state) && (state.status === 'queued' || state.status === 'running');
const busyRun = run => ACTIVE.includes(run.status) || STAGE_KEYS.some(key => running(run[key]));
const words = text => (text || '').split(/\s+/).filter(Boolean);
const bare = text => words(text).map(word => word.replace(EDGE, '')).filter(Boolean).join(' ');
const wordKey = word => word.normalize('NFC').toLowerCase().replace(EDGE, '');
const postJson = (url, body) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text != null) node.textContent = text; return node; };
// A talk's name: the one given to it on any device, else its summary's title, else its file name.
const displayName = run => (run && (run.title || run.name)) || '';

// ---- What each step is called, and its icon in the bottom pill ----
const svg = body => `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const ICONS = {
  upload: svg('<path d="M8 10V2.6M4.9 5.6 8 2.6l3.1 3M2.5 9.5v3.8h11V9.5"/>'),
  transcribe: svg('<path d="M2 7v2M5 4.5v7M8 2.5v11M11 5v6M14 7v2"/>'),
  gujlish: svg('<path d="M1.6 12.8 4.6 3.4h.8l3 9.4M2.7 9.6h4.6M14 7.6v5.2M11.7 7.6a2.3 2.6 0 1 0 0 5.2 2.3 2.6 0 1 0 0-5.2"/>'),
  translate: svg('<path d="M1.6 3.6h6.8M5 2v1.6M7 3.6c-.5 2.8-2.4 5-5 6.2M3.4 6c.8 1.7 2.2 3 3.9 3.7M8.6 14l2.7-6.4h.5L14.5 14M9.7 11.8h3.7"/>'),
  captions: svg('<rect x="1.6" y="3" width="12.8" height="10" rx="2.2"/><path d="M4.2 7.8h4.2M10.4 7.8h1.4M4.2 10.4h2M8.2 10.4h3.6"/>'),
  summary: svg('<path d="M4 1.8h5.3l2.9 2.9v9.5H4z"/><path d="M9.2 1.8v3h3M6.2 7.6h4M6.2 9.9h4M6.2 12.2h2.4"/>'),
};
const LEGEND = [
  ['upload', 'Uploading a recording'], ['transcribe', 'Transcribing the speech'], ['gujlish', 'Writing Gujlish (Gujarati in Latin letters)'],
  ['translate', 'Translating into English'], ['captions', 'Timing the English subtitles'], ['summary', 'Writing the summary and YouTube details'],
];
const STAGE_INFO = { gujlish: ['gujlish', 'Writing Gujlish', 'Gujlish'], translation: ['translate', 'Translating', 'English'], captions: ['captions', 'Timing subtitles', 'Subtitles'], summary: ['summary', 'Summarising', 'Summary'] };
const STEP_NAMES = { asr: 'Transcription', gujlish: 'Gujlish', translation: 'English translation', captions: 'Subtitle timing', summary: 'Summary and YouTube details' };
const STAGES_OF = { english: ['translation', 'captions', 'summary'], translate: ['translation', 'captions'], captions: ['captions'], summarize: ['summary'], gujlish: ['gujlish'] };
const UPLOAD_PHASES = {
  waiting: ['Waiting', file => `${mb(file.size)} · sent when its turn comes`],
  reading: ['Reading the file', file => `${mb(file.size)} · reading it on this device`],
  checking: ['Checking for a copy', () => 'Seeing whether you already have this recording'],
  uploading: ['Uploading', file => HOSTED ? `${mb(file.size)} · sending your recording to the server` : `${mb(file.size)} · saving to the local workspace`],
  starting: ['Starting', () => 'Handing it to the transcriber'],
};
// An icon in a ring: the ring fills with `percent`, spins while there is no measure yet, and is dotted while waiting.
function ring(icon, percent = null, waiting = false) {
  const box = el('span', 'ring');
  box.innerHTML = `<svg viewBox="0 0 36 36" aria-hidden="true"><circle class="track" cx="18" cy="18" r="16" pathLength="100"/><circle class="arc" cx="18" cy="18" r="16" pathLength="100"/></svg>${ICONS[icon]}`;
  return setRing(box, percent, waiting);
}
function setRing(box, percent, waiting) {
  const cls = `ring${waiting ? ' waiting' : percent == null ? ' spinning' : ''}`;
  const arc = waiting ? 100 : percent == null ? 28 : Math.max(2, Math.min(100, Number(percent) || 0));
  const circle = box.querySelector('.arc'), dash = `${arc} 100`;
  if (box.className !== cls) box.className = cls;
  if (circle.getAttribute('stroke-dasharray') !== dash) circle.setAttribute('stroke-dasharray', dash);
  return box;
}
const put = (node, text) => { if (node.textContent !== text) node.textContent = text; };

// Whether live updates may ask the server again: the tab is on screen and you were active recently.
function awake() {
  if (napping || document.hidden) return false;
  if (Date.now() - lastActivity < IDLE_MS) return true;
  napping = true; $('run-notice').textContent = $('home-notice').textContent = 'Live updates paused while you were away. Click anywhere to refresh.';
  return false;
}
function later(fn, ms) { return awake() ? setTimeout(fn, ms) : null; }
// After repeated failed tries: stop asking until you click, press a key or come back to the tab (welcomeBack).
function lostConnection() {
  $('run-notice').textContent = $('home-notice').textContent = `Lost the connection to ${SERVER}. Click anywhere or come back to this tab to try again.`;
  napping = true;
}
async function loadUsage() {
  const box = $('gpu-usage');
  if (!box) return;
  try {
    const response = await fetch('/api/usage');
    if (!response.ok) return;
    const data = await response.json();
    if (!data.gpu) return;
    const used = data.seconds < 3600 ? `${Math.round(data.seconds / 60)} min` : `${(data.seconds / 3600).toFixed(1)} h`;
    box.textContent = `GPU this month: ${used}${data.cap_hours ? ` of ${data.cap_hours} h` : ''} · ≈ £${data.cost.toFixed(2)}`;
    box.classList.toggle('over', data.over_cap);
    box.hidden = false;
    $('info-dot').hidden = !data.over_cap;
  } catch { /* the line is only informative */ }
}
function note(text) {
  clearTimeout(noteTimer); $('edit-note').textContent = text;
  noteTimer = setTimeout(() => { $('edit-note').textContent = ''; }, 6000);
}
function notice(text) {
  clearTimeout(noticeTimer); $('run-notice').textContent = text;
  if (text) noticeTimer = setTimeout(() => { $('run-notice').textContent = ''; }, 8000);
}
// A small popup with a few choices; resolves to the chosen value, or null if closed. The browser says that it closed a
// moment after it did, so the answer waits for that: told earlier, the next question would be taken for closed too.
let question = null;
function ask(title, text, actions) {
  question = new Promise(resolve => {
    const modal = $('modal');
    let choice = null;
    $('modal-title').textContent = title; $('modal-text').textContent = text;
    $('modal-actions').replaceChildren(...actions.map(({ label, value, kind }) => {
      const button = el('button', `btn ${kind || 'btn-outline'}`, label); button.type = 'button';
      button.onclick = () => { choice = value; modal.close(); };
      return button;
    }));
    modal.onclose = () => { question = null; resolve(choice); };
    modal.showModal();
    // Enter should never delete: focus the safe choice when the first one is destructive.
    const buttons = [...$('modal-actions').children];
    (buttons.find(button => !button.classList.contains('danger')) || buttons[0]).focus();
  });
  return question;
}
// Waits until no popup question is open, so a second question never replaces one still waiting for an answer.
async function modalClosed() {
  while (question) await question;
}
async function copyText(button, text, label) {
  try { await navigator.clipboard.writeText(text || ''); button.textContent = 'Copied ✓'; }
  catch { button.textContent = 'Copy failed'; }
  setTimeout(() => { button.textContent = label; }, 2000);
}

// Summary text comes from a model, so it is rendered with DOM nodes (never innerHTML). A bold time such as **[04:44]**
// becomes a chip that opens that moment of the talk.
const seconds = stamp => stamp.split(':').reduce((total, part) => total * 60 + Number(part), 0);
function inline(parent, text) {
  for (const part of text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/)) {
    if (!part) continue;
    let node;
    const stamp = part.match(/^\*\*\[(\d{1,2}(?::\d{2}){1,2})\]\*\*$/);
    if (stamp) { node = el('button', 'time-chip', stamp[1]); node.type = 'button'; node.dataset.t = seconds(stamp[1]); node.title = 'Show this moment in the talk'; }
    else if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) node = el('strong', '', part.slice(2, -2));
    else if (part.length > 2 && part.startsWith('*') && part.endsWith('*')) node = el('em', '', part.slice(1, -1));
    else node = document.createTextNode(part);
    parent.append(node);
  }
}
function renderMarkdown(element, markdown) {
  element.replaceChildren();
  let list = null;
  for (const raw of markdown.split('\n')) {
    const line = raw.trimEnd();
    if (line.startsWith('- ')) {
      if (!list) { list = el('ul'); element.append(list); }
      const item = el('li'), text = el('span'); inline(text, line.slice(2).trim());
      item.append(...text.querySelectorAll('.time-chip'), text); list.append(item); continue;
    }
    list = null;
    const heading = line.match(/^(#{1,3}) (.*)$/);
    if (heading) { const h = el(`h${heading[1].length + 2}`); inline(h, heading[2]); element.append(h); }
    else if (line.startsWith('> ')) { const q = el('blockquote'); inline(q, line.slice(2)); element.append(q); }
    else if (/^\*[^*]+\*$/.test(line) && !element.querySelector('p')) element.append(el('p', 'oneline', line.slice(1, -1)));  // the one-line summary
    else if (line.trim()) { const p = el('p'); inline(p, line); element.append(p); }
  }
}

// A waveform drawn as bars, filled up to `percent`; null means waiting with no measure yet.
function drawWave(box, percent, stopped) {
  const count = 96;
  if (box.children.length !== count) {
    box.replaceChildren(...Array.from({ length: count }, (_, i) => {
      const bar = el('i'); bar.style.height = `${Math.round(10 + 36 * Math.abs(Math.sin(i * 0.41) * 0.75 + Math.sin(i * 1.9) * 0.25))}px`;
      return bar;
    }));
  }
  const done = percent == null ? 0 : Math.round(count * percent / 100);
  [...box.children].forEach((bar, i) => { bar.className = i < done ? 'done' : i === done && percent != null && !stopped && percent < 100 ? 'head' : ''; });
  box.classList.toggle('scanning', percent == null && !stopped);
  box.classList.toggle('stopped', Boolean(stopped));
}

// ---- Pages: home (drop area and talks), the dictionary, and one talk ----
function showPage(name) {
  if (page === 'search') {
    searchScroll = window.scrollY;
    if (name !== 'search') abortSearch();  // nothing more is fetched (or paid for) for a page you left
  }
  page = name;
  $('home').hidden = name !== 'home'; $('dict-view').hidden = name !== 'dict'; $('run-view').hidden = name !== 'run';
  $('search-view').hidden = name !== 'search';
  $('all-talks').hidden = name === 'home';
  if (name === 'search') $('search-btn').setAttribute('aria-current', 'page'); else $('search-btn').removeAttribute('aria-current');
  // Leaving a search or a moment by a button, not a link: a new entry without the link, so Back returns to it.
  if (!routing && name !== 'search' && location.hash) history.pushState({ page: name, id: jobId }, '', location.pathname + location.search);
  stopMoment(); closePops(); islandOpen = false;
  if (name !== 'run') $('export-btn').hidden = true;
  updateDock();
  window.scrollTo(0, 0);
}
// A talk that is gone: the link to it is dropped from this entry, so Back never lands on it again.
function dropLink() {
  if (location.hash.startsWith('#talk=')) history.replaceState(null, '', location.pathname + location.search);
}
function openDictionary() {
  clearTimeout(pollTimer); closeEditor(); jobId = null; current = null; serverTalk = null; sessionStorage.removeItem('asr-job');
  showPage('dict'); loadDictionary();
}
$('open-dict').addEventListener('click', openDictionary);
$('all-talks').addEventListener('click', () => select(null));
$('home-link').addEventListener('click', e => { e.preventDefault(); select(null); });

// ---- Home: the talks with what each is doing now, and a card for what is being uploaded or transcribed ----
function runBadge(run) {
  const percent = run.progress != null ? ` ${run.progress}%` : '';
  if (run.status === 'queued') return ['Waiting', 'busy'];
  if (run.status === 'loading') return ['Starting', 'busy'];
  if (run.status === 'transcribing') return [`Transcribing${percent}`, 'busy'];
  if (run.status === 'paused') return ['Paused', 'paused'];
  if (run.status === 'error') return ['Stopped', 'error'];
  for (const [key, verb] of [['translation', 'Translating'], ['captions', 'Timing captions'], ['summary', 'Writing summary'], ['gujlish', 'Gujlish']]) {
    const state = run[key];
    if (running(state)) return [state.status === 'queued' ? `${verb} soon` : `${verb}${state.progress != null ? ` ${state.progress}%` : ''}`, 'busy'];
  }
  return null;
}
function runPill(run) {
  const badge = runBadge(run);
  if (badge) return badge;
  if (run.status !== 'complete') return [run.status, 'busy'];
  if (run.summary && run.summary.status === 'complete') return ['Summary ready', 'ready'];
  if (run.translation && run.translation.status === 'complete') return ['English ready', 'english'];
  return ['Ready to fix', 'fix'];
}
function talkRow(run) {
  const row = el('button', 'talk-row'); row.type = 'button';
  const text = el('span'); text.style.minWidth = '0';
  const name = el('span', 'name', displayName(run)); name.title = displayName(run);
  // Named talks keep their file name in view, after the length and date.
  text.append(name, el('span', 'sub', [minutes(run.duration), when(run.started), run.title ? run.name : ''].filter(Boolean).join(' · ')));
  const [label, kind] = runPill(run);
  row.append(text, el('span', `status-pill ${kind}`, label));
  row.onclick = () => select(run.id);
  return row;
}
function renderRuns() {
  for (const id of [...renaming.keys()]) { const naming = namingOf(id); if (naming) Object.assign(runs.find(run => run.id === id) || {}, naming); }
  for (const [key, state] of starting) {  // a step started here shows as starting until the server says it is queued
    const [id, stage] = key.split(':'), run = runs.find(item => item.id === id);
    if (run && !running(run[stage])) run[stage] = { ...state };
  }
  watchRuns();
  const rows = runs.map(talkRow);
  if (!rows.length) rows.push(el('p', 'muted', 'No talks yet. Drop one above.'));
  $('history').replaceChildren(...rows);
  $('runs-count').textContent = runs.length || '';
  renderBusy(); updateDock();
}
// The card on the home page: the uploads, or else the talks being transcribed now. One of them fills the card; several
// have a row each.
const shownUploads = () => uploads.filter(item => !item.asking);  // one whose question is on screen waits for its answer
const sendingNow = () => shownUploads().filter(item => !item.error);
const failedLabel = item => item.refused ? 'Not transcribed' : 'Upload failed';
const RUN_LABELS = { queued: 'Waiting', loading: 'Starting', transcribing: 'Transcribing' };
const runPercent = run => run.status === 'transcribing' && run.progress != null ? run.progress : null;
function renderBusy() {
  const card = $('busy'), action = $('busy-action');
  const sent = shownUploads(), active = runs.filter(run => ACTIVE.includes(run.status)).reverse();  // the first added on top
  const several = sent.length ? sent.length > 1 : active.length > 1;
  card.hidden = !sent.length && !active.length;
  renderPhases(sent.length === 1 ? sent[0] : null);
  $('busy-wave').hidden = several; $('busy-list').hidden = !several; $('busy-retry').hidden = true; card.dataset.id = '';
  if (card.hidden) return;
  if (several) return sent.length ? renderUploads(sent) : renderTalks(active);
  if (sent.length) {
    const [item] = sent, [label, detail] = UPLOAD_PHASES[item.phase];
    $('busy-label').textContent = item.error ? failedLabel(item) : label;
    $('busy-name').textContent = item.name;
    $('busy-detail').textContent = item.error || detail(item);
    $('busy-percent').textContent = !item.error && item.phase === 'uploading' ? `${item.percent}%` : '';
    action.textContent = item.error ? 'Dismiss' : 'Cancel upload'; action.hidden = false; $('busy-retry').hidden = !item.error;
    drawWave($('busy-wave'), item.phase === 'uploading' ? item.percent : null, Boolean(item.error));
    return;
  }
  const [run] = active;
  $('busy-label').textContent = RUN_LABELS[run.status]; $('busy-name').textContent = displayName(run);
  $('busy-detail').textContent = 'You can open other talks while this runs.';
  $('busy-percent').textContent = runPercent(run) != null ? `${run.progress}%` : '';
  action.textContent = 'Pause'; action.hidden = false; card.dataset.id = run.id;
  drawWave($('busy-wave'), runPercent(run), false);
}
function renderUploads(sent) {
  const sending = sendingNow().length, failed = sent.length - sending;
  $('busy-label').textContent = sending ? 'Uploading' : sent.every(item => item.refused) ? 'Not transcribed' : 'Upload failed';
  $('busy-name').textContent = `${sending || failed} recording${(sending || failed) === 1 ? '' : 's'}`;
  $('busy-detail').textContent = sending ? 'Keep this page open until they are all sent. You can look at other talks meanwhile.' : '';
  $('busy-percent').textContent = '';
  $('busy-action').textContent = sending ? 'Cancel all' : 'Dismiss all'; $('busy-action').hidden = false;
  drawRows(sent.map(item => ({
    key: item.key, name: item.name, failed: Boolean(item.error),
    detail: item.error ? `${failedLabel(item)} · ${item.error}` : `${UPLOAD_PHASES[item.phase][0]} · ${mb(item.size)}`,
    percent: !item.error && item.phase === 'uploading' ? item.percent : null, waiting: item.phase === 'waiting',
    buttons: item.error ? [['Try again', () => retryUpload(item)], ['Dismiss', () => cancelUpload(item)]] : [['Cancel', () => cancelUpload(item)]],
  })));
}
function renderTalks(active) {
  const going = active.some(run => run.status === 'transcribing');
  $('busy-label').textContent = going ? 'Transcribing' : 'Starting';
  $('busy-name').textContent = `${active.length} recordings`;
  $('busy-detail').textContent = 'You can open other talks, or close this page, while these run.';
  $('busy-percent').textContent = '';
  $('busy-action').hidden = true;
  drawRows(active.map(run => ({
    key: run.id, id: run.id, name: displayName(run), detail: RUN_LABELS[run.status], percent: runPercent(run),
    waiting: run.status === 'queued', buttons: [['Pause', button => act('pause', null, run.id, button)]],
  })));
}
// The card's rows are redrawn only when what they are or their buttons change: progress only moves them, so a button
// you are on or pressing stays where it is.
let busyRows = { key: '', parts: [] };
function drawRows(rows) {
  const key = JSON.stringify(rows.map(row => [row.key, row.buttons.map(([label]) => label)]));
  if (key !== busyRows.key || !$('busy-list').children.length) {
    busyRows = { key, parts: rows.map(busyRow) };
    $('busy-list').replaceChildren(...busyRows.parts.map(part => part.node));
  }
  rows.forEach((row, index) => {
    const part = busyRows.parts[index], percent = row.percent != null ? `${row.percent}%` : '';
    setRing(part.box, row.percent, row.waiting || row.failed);
    put(part.name, row.name); put(part.detail, row.detail); put(part.percent, percent);
    part.buttons.forEach((button, at) => button.setAttribute('aria-label', `${row.buttons[at][0]} · ${row.name}`));
  });
}
function busyRow(row) {
  const node = el('li', `busy-row${row.failed ? ' failed' : ''}`), text = el('span', 'busy-row-text');
  const part = { node, box: ring(row.id ? 'transcribe' : 'upload'), name: el('span', 'busy-row-name'), detail: el('span', 'busy-row-detail'),
    percent: el('span', 'busy-row-percent mono'), buttons: [] };
  if (row.id) node.dataset.id = row.id;
  text.append(part.name, part.detail);
  part.buttons = row.buttons.map(([label, run]) => {
    const button = el('button', 'btn btn-outline btn-sm', label); button.type = 'button'; button.onclick = () => run(button);
    return button;
  });
  node.append(part.box, text, part.percent, ...part.buttons);
  return part;
}
// Reading · Checking · Uploading N% · Starting, under the card of a single upload.
function renderPhases(item) {
  const box = $('busy-phases');
  box.hidden = !item;
  if (!item) return;
  const order = Object.keys(UPLOAD_PHASES).filter(phase => phase !== 'waiting'), at = order.indexOf(item.phase);
  box.replaceChildren(...order.map((phase, i) => {
    const skipped = phase === 'uploading' && item.stored;
    const label = skipped ? 'Already uploaded' : phase === 'uploading' && i === at ? `Uploading ${item.percent}%` : phase[0].toUpperCase() + phase.slice(1);
    const state = i < at || skipped ? 'done' : i === at ? (item.error ? 'failed' : 'current') : '';
    const mark = el('li', state, state === 'done' ? `✓ ${label}` : label);
    if (i === at) mark.setAttribute('aria-current', 'step');
    return mark;
  }));
}
$('busy').addEventListener('click', e => {
  const id = e.target.closest('button') ? '' : (e.target.closest('.busy-row') || $('busy')).dataset.id;
  if (id) select(id);
});
$('busy-action').addEventListener('click', () => {
  const sent = shownUploads();
  if (!sent.length) { const id = $('busy').dataset.id; if (id) act('pause', null, id, $('busy-action')); return; }
  if (sent.length === 1) cancelUpload(sent[0]); else cancelUploads();
});
$('busy-retry').addEventListener('click', () => { const [item] = shownUploads(); if (item && item.error) retryUpload(item); });
async function loadRuns() {
  clearTimeout(runsTimer);
  let failed = true;
  try {
    const response = await fetch('/api/history');
    if (signedOut(response)) return;
    if (response.ok) { runs = await response.json(); renderRuns(); failed = false; }
  } catch { /* the server may be restarting: try again shortly */ }
  runsFailures = failed ? runsFailures + 1 : 0;
  // Ask again only while something is in progress and you are here. When idle the list refreshes when you come back
  // to the page, so an open tab never keeps the hosted server awake. A failed upload waits for you, not the server.
  const isBusy = sendingNow().length > 0 || runs.some(busyRun);
  if (wasBusy && !isBusy) loadUsage();  // a run just finished: its GPU time is counted now
  wasBusy = isBusy;
  if (!isBusy) return;
  if (runsFailures >= MAX_POLL_FAILURES) { lostConnection(); return; }
  runsTimer = later(loadRuns, failed ? Math.min(30000, 3000 * 2 ** runsFailures) : 3000);
}
function mergeRun(job) {
  const run = runs.find(item => item.id === job.id);
  if (!run) return;
  for (const key of ['status', 'progress', 'message', 'duration', 'title', 'title_from', ...STAGE_KEYS]) run[key] = job[key];
  renderRuns();
}

// ---- The activity log: uploads and steps started, finished, failed or stopped, kept in this tab ----
const KINDS = ['start', 'done', 'fail', 'info'];
const EVENT_KINDS = { started: 'start', resumed: 'start', finished: 'done', failed: 'fail', stopped: 'info', paused: 'info' };
const feed = loadFeed();
function loadFeed() {
  try {
    const saved = JSON.parse(sessionStorage.getItem('vaani-activity'));
    if (saved && Array.isArray(saved.items) && Number.isInteger(saved.unread)) {
      const items = saved.items.filter(item => item && KINDS.includes(item.kind) && typeof item.text === 'string'
        && Number.isFinite(item.at) && (item.id == null || typeof item.id === 'string')
        && (item.detail == null || typeof item.detail === 'string')).slice(0, 50);
      return { items, unread: Math.max(0, Math.min(saved.unread, items.length)) };
    }
  } catch { /* nothing saved, or storage is off */ }
  return { items: [], unread: 0 };
}
function saveFeed() { keep('vaani-activity', JSON.stringify(feed)); }
// `detail`, when given, is the reason under the entry, such as why the server turned a talk down.
function logActivity(kind, text, id = null, detail = '') {
  feed.items.unshift({ kind, text, id, at: Date.now(), ...(detail ? { detail } : {}) });
  feed.items.length = Math.min(feed.items.length, 50);
  if ($('activity').hidden) feed.unread++;
  saveFeed(); renderActivity();
}
function renderActivity(read) {
  if (read && feed.unread) { feed.unread = 0; saveFeed(); }
  $('bell-dot').hidden = !feed.unread;
  $('bell-btn').setAttribute('aria-label', feed.unread ? `Activity, ${feed.unread} new` : 'Activity');
  const rows = feed.items.map(item => {
    const row = el('li', `activity-item ${item.kind}`), body = el(item.id ? 'button' : 'div', 'activity-row');
    if (item.id) { body.type = 'button'; body.title = 'Open this talk'; body.onclick = () => { closePop('activity'); select(item.id); }; }
    const at = new Date(item.at), stamp = el('time', '', at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
    stamp.dateTime = at.toISOString();
    const dot = el('i', 'kind-dot'); dot.setAttribute('aria-hidden', 'true');
    const text = el('span', 'activity-text', item.text);
    if (item.detail) text.append(el('span', 'activity-why', item.detail));
    body.append(dot, text, stamp);
    row.append(body);
    return row;
  });
  if (!rows.length) rows.push(el('li', 'activity-empty', 'Nothing yet. Uploads and steps you start show up here.'));
  $('activity-list').replaceChildren(...rows);
}
$('activity-clear').addEventListener('click', () => { feed.items = []; feed.unread = 0; saveFeed(); renderActivity(); });
// Each talk's transcription and steps, as phases; a change between two looks at the list is logged.
function asrPhase(run, before) {
  const phase = { queued: 'wait', loading: 'wait', transcribing: 'run', paused: 'pause', error: 'fail', complete: 'done' }[run.status] || 'rest';
  return phase === 'wait' && (before === 'pause' || before === 'resume') ? 'resume' : phase;
}
function asrEvent(before, now) {
  if (now === 'run') return before === 'pause' ? 'resumed' : before === 'resume' || before === 'run' ? '' : 'started';
  if (now === 'resume') return before === 'pause' ? 'resumed' : '';
  if (now === 'done') return ['wait', 'run', 'resume'].includes(before) ? 'finished' : '';
  if (now === 'fail' && before !== 'fail') return 'failed';
  if (now === 'pause' && before !== 'pause') return 'paused';
  return '';
}
function stagePhase(state) {
  if (!state) return 'rest';
  if (state.status === 'running') return 'run';
  if (state.status === 'queued') return 'wait';
  if (state.status === 'error') return 'fail';
  if (state.message === STOPPED) return 'stop';
  return state.status === 'complete' ? 'done' : 'rest';  // the talk list leaves out most finished steps: also 'rest'
}
function stageEvent(before, now, asked) {
  if (now === 'run') return before === 'run' ? '' : 'started';
  if (before !== 'run' && before !== 'wait') return now === 'fail' && before !== 'fail' ? 'failed' : '';
  if (now === 'wait') return '';
  if (now === 'fail') return 'failed';
  if (now === 'stop' || asked) return before === 'run' ? 'stopped' : '';  // steps that were only queued just drop away
  return now === 'done' || before === 'run' ? 'finished' : '';
}
function watchRuns() {
  const present = new Set();
  const track = (run, step, now, event) => {
    const key = `${run.id}:${step}`;
    present.add(key);
    if (starting.has(key)) return;
    const before = seen.get(key);
    seen.set(key, now);
    const what = logReady && before !== undefined ? event(before, now, key) : '';
    if (what) logActivity(EVENT_KINDS[what], `${STEP_NAMES[step]} ${what} · “${displayName(run)}”`, run.id);
  };
  for (const run of runs) {
    track(run, 'asr', asrPhase(run, seen.get(`${run.id}:asr`)), asrEvent);
    for (const step of STAGE_KEYS) {
      track(run, step, stagePhase(run[step]), (before, now, key) => {
        const asked = stopAsked.has(key);
        if (asked && now !== 'run' && now !== 'wait') stopAsked.delete(key);
        return stageEvent(before, now, asked);
      });
    }
  }
  for (const key of [...seen.keys()]) if (!present.has(key)) seen.delete(key);
}

// ---- One talk ----
function select(id) {
  clearTimeout(pollTimer); closeEditor(); closeRename(false); notice('');
  jobId = id; shown = null; current = null; serverTalk = null; renderedFor = null; sheetKey = null; summaryShown = null; stageNotice = ''; gujlishNotice = ''; sourceLine = '';
  clearTimeout(noteTimer); $('edit-note').textContent = '';  // the saving mark is the talk's; its own shows when it opens
  moment = null;
  if (id) keep('asr-job', id); else sessionStorage.removeItem('asr-job');
  if (!id) { showPage('home'); renderRuns(); return; }
  showPage('run');
  const run = runs.find(item => item.id === id);
  renderHead(run || { name: 'Opening…', status: 'loading' });
  part('status'); $('status-label').textContent = 'Opening…'; $('status-detail').textContent = '';
  $('progress-description').textContent = ''; $('progress-percent').textContent = ''; $('spinner').hidden = false;
  drawWave($('progress-wave'), null, false);
  pollFailures = 0; poll();
}
function part(name) {  // 'status' while transcribing, 'result' once there is a transcript
  $('processing').hidden = name !== 'status';
  $('result').hidden = name !== 'result';
  if (name !== 'result') $('export-btn').hidden = true;
  updateDock();
}
function renderHead(job) {
  const name = displayName(job);
  $('run-title').textContent = name;
  $('run-title').classList.toggle('long', name.length > 48); $('run-title').classList.toggle('longer', name.length > 80);
  $('rename-btn').hidden = !job.id;
  $('run-meta').textContent = [minutes(job.duration), when(job.started)].filter(Boolean).join(' · ');
  const [label, kind] = job.status === 'complete' && !runBadge(job) ? ['', ''] : runPill(job);
  $('run-state').textContent = label; $('run-state').className = `status-pill ${kind}`;
  const active = ACTIVE.includes(job.status), stopped = job.status === 'paused' || job.status === 'error';
  $('pause-button').hidden = !active;
  $('resume-button').hidden = !stopped;
  $('delete-label').textContent = job.status === 'complete' ? 'Delete' : 'Cancel';
  $('delete-button').title = job.status === 'complete' ? 'Delete this talk' : 'Cancel this recording';
  renderSteps(job);
  renderInfo();
}
function renderSteps(job) {
  const complete = job.status === 'complete';
  const english = Boolean(current && current.translation_text), summary = Boolean(current && current.summary_markdown);
  const at = complete ? view : 'transcribe';
  const done = { input: true, transcribe: complete, fix: english, translate: english && at !== 'translate', summary: summary && at !== 'summary' };
  const open = { fix: complete, translate: english, summary };
  const nav = $('steps'); nav.replaceChildren();
  STEPS.forEach(([id, label], i) => {
    if (i) { const thread = el('span', `thread${done[id] || id === at ? ' on' : ''}`); thread.setAttribute('aria-hidden', 'true'); nav.append(thread); }
    const step = el('button', `step${id === at ? ' current' : done[id] ? ' done' : ''}`); step.type = 'button';
    step.disabled = id === at || !open[id];
    if (id === at) step.setAttribute('aria-current', 'step');
    step.append(el('span', 'dot', id !== at && done[id] ? '✓' : String(i + 1)), label);
    step.onclick = () => setView(id);
    nav.append(step);
  });
}
function renderStatus(job) {
  part('status');
  const active = ACTIVE.includes(job.status);
  $('spinner').hidden = !active;
  $('status-label').textContent = {
    queued: job.ahead ? `Waiting · ${job.ahead} recording${job.ahead === 1 ? '' : 's'} ahead` : 'Waiting to start…',
    loading: 'Preparing transcription…', transcribing: 'Transcribing…', paused: 'Paused', error: 'Stopped',
  }[job.status] || job.message;
  $('status-detail').textContent = job.message + (active && job.device ? ` · ${job.device.toUpperCase()}` : '');
  const processed = job.processed ? `${time(job.processed)}${job.duration ? ` / ${time(job.duration)}` : ''} audio done` : '';
  const measured = job.status === 'transcribing' || !active;
  $('progress-description').textContent = measured ? processed : 'Progress begins when the model is ready';
  const percent = measured ? (job.progress ?? (active ? null : 0)) : null;
  $('progress-percent').textContent = percent == null ? '' : `${percent}%`;
  drawWave($('progress-wave'), percent, !active);
}
async function poll() {
  clearTimeout(pollTimer);
  const id = jobId;
  if (!id) return;
  const epoch = changesEpoch;
  try {
    const response = await fetch(`/api/jobs/${id}`);
    if (signedOut(response) || jobId !== id) return;
    if (response.status === 404) {
      runs = runs.filter(run => run.id !== id); dropLink(); select(null); loadRuns(); return;
    }
    if (!response.ok) throw new Error('Could not read progress.');
    const job = await response.json();
    if (jobId !== id) return;
    // Read before a save was sent or answered, or while one may have been saved unanswered, it may not have the
    // saved words (or have them twice, with the changes on their way on top): asked again once the save is in. A talk
    // just opened is shown meanwhile, rather than "Opening…", and corrected then.
    if (job.status === 'complete' && (changesEpoch !== epoch || unsureFor(id))) {
      if (!unsureFor(id)) { poll(); return; }
      pollAfterSave = true;
      if (renderedFor === id) return;
    }
    const naming = namingOf(id); if (naming) Object.assign(job, naming);
    for (const key of STAGE_KEYS) if (starting.has(`${id}:${key}`) && !running(job[key])) job[key] = { ...starting.get(`${id}:${key}`) };
    pollFailures = 0; shown = job;
    mergeRun(job);
    if (job.status === 'complete') {
      renderResult(job); renderHead(job);
      if (STAGE_KEYS.some(key => running(job[key]))) pollTimer = later(poll, 1500);
      return;
    }
    current = null; renderHead(job); renderStatus(job);
    if (ACTIVE.includes(job.status)) pollTimer = later(poll, 1500);
  } catch {
    if (jobId !== id) return;
    // Cloud Run sometimes swaps the server's machine; the new one picks the run up again within seconds.
    pollFailures++;
    if (pollFailures >= MAX_POLL_FAILURES) { lostConnection(); return; }
    if (pollFailures > 2) notice(`Reconnecting to ${SERVER}…`);
    pollTimer = later(poll, Math.min(10000, 1000 * pollFailures));
  }
}
function renderResult(job) {
  const first = renderedFor !== job.id;
  const said = takeServer(job); part('result');
  if (said.length) notice(said.join(' '));
  if (first && pendingFor(job.id)) saveMark('Saving…');
  if (pollFailures === 0 && $('run-notice').textContent.startsWith('Reconnecting')) notice('');
  if (first) { renderedFor = job.id; view = job.translation_text ? 'translate' : 'fix'; loadCaps(); }
  if (view === 'translate' && !job.translation_text) view = 'fix';
  if (view === 'summary' && !job.summary_markdown) view = job.translation_text ? 'translate' : 'fix';
  renderView();
  if (moment && moment.id === job.id && !moment.shown) showMoment();
}
function setView(name) {
  if (!current) return;
  view = name; closeEditor(); stageNotice = '';
  renderView(); renderSteps(shown || current);
}
// Everything below the title for a finished transcript: the text (or summary), the export menu and the dock.
function renderView() {
  $('text-view').hidden = view === 'summary';
  $('summary-view').hidden = view !== 'summary';
  $('export-btn').hidden = false;
  for (const button of document.querySelectorAll('.seg button[data-script]')) button.setAttribute('aria-checked', String(button.dataset.script === script));
  $('hint').textContent = view === 'translate' ? 'English under every line. Double-click a word to keep fixing.' : 'Double-click any word to fix it.';
  if (view !== 'summary') renderSheet();
  if (current.summary_markdown !== summaryShown) {
    summaryShown = current.summary_markdown; sourceLine = '';
    if (summaryShown) {
      renderMarkdown($('summary'), summaryShown);
      // The "Source: … machine-generated" note moves to Details, beside the models that made the summary.
      const source = [...$('summary').querySelectorAll('blockquote')].find(quote => quote.textContent.trim().startsWith('Source:'));
      if (source) { sourceLine = source.textContent.trim(); source.remove(); }
    } else $('summary').replaceChildren();
    renderInfo();
  }
  $('youtube').hidden = !current.youtube;
  if (current.youtube) { $('yt-title').textContent = current.youtube.title; $('yt-description').textContent = current.youtube.description; }
  updateExports(); updateGujlishBar(); updateDock(); updateUndo();
}

// ---- The sheet: one line per segment, each word its own element, so word N of a line is the same word in every
// script. A double-click picks a word for the fixer, which opens under its line.
function segmentWords(index, latin) {
  return latin ? ((current.gujlish_tokens || [])[index] || []) : words(current.segments[index].text);
}
let rowKeys = [];  // what each line of the sheet was drawn from, so a redraw replaces only the lines that changed
function renderSheet() {
  const latin = Boolean(current.gujlish_tokens), english = view === 'translate';
  const fallback = english && !current.english_segments ? current.translation_text || '' : '';
  const key = [current.id, script, english, Boolean(current.english_segments), script !== 'gu' && latin, current.segments.length, fallback].join('|');
  if (key === sheetKey) { patchSheet(); return; }
  sheetKey = key;
  $('editor-home').append($('editor'));  // keep the fixer while the lines are replaced
  const sheet = $('sheet');
  rowKeys = current.segments.map((_, index) => rowKey(index));
  if (script !== 'gu' && !latin) { sheet.replaceChildren(el('p', 'muted', 'No Gujlish for this talk yet.')); closeEditor(); return; }
  const rows = [];
  current.segments.forEach((segment, index) => {
    const line = lineWords(index);
    if (!line) return;
    const row = el('div', 'line'), body = el('div'); body.style.minWidth = '0';
    body.append(line);
    const en = lineEnglish(index); if (en) body.append(en);
    row.append(el('span', 'stamp', time(segment.start)), body); rows.push(row);
  });
  if (fallback) {  // an older run without per-line English
    const row = el('div', 'line'); row.append(el('span', 'stamp', 'EN'), el('p', 'en', fallback)); rows.push(row);
  }
  sheet.replaceChildren(...rows);
  const first = sheet.querySelector('.w'); if (first) first.tabIndex = 0;  // one Tab stop; arrow keys move between words
  placeEditor(); markSelection(); markMoment();
}
function rowKey(index) {
  const segment = current.segments[index], english = view === 'translate' && current.english_segments;
  return JSON.stringify([segment.start, segment.text, segment.fixes, segment.suggestions,
    current.gujlish_tokens ? current.gujlish_tokens[index] : null, english ? english[index] : null]);
}
// The words of a line, one element each, with their fixed and suggested marks; null for a line without words.
function lineWords(index) {
  const gu = segmentWords(index, false);
  if (!gu.length) return null;
  const segment = current.segments[index], lat = current.gujlish_tokens ? segmentWords(index, true) : [];
  const fixed = new Map(), suggested = new Map();
  for (const fix of segment.fixes || []) for (let i = fix.start; i < fix.end; i++) fixed.set(i, fix.heard);
  for (const hint of segment.suggestions || []) for (let i = hint.start; i < hint.end; i++) suggested.set(i, hint);
  const line = el('p', 'words'); line.dataset.seg = index;
  gu.forEach((word, i) => {
    if (i) line.append(' ');  // so selected or copied text keeps its spaces
    const span = el('span', 'w'); span.dataset.i = i; span.tabIndex = -1; span.setAttribute('role', 'button');
    const main = script === 'lat' ? (lat[i] || '') : word;
    const mainNode = el('span', 'main', main);
    if (script === 'lat' || /^[\x00-\x7f]+$/.test(main)) mainNode.classList.add('latin'); else mainNode.lang = 'gu';
    span.append(mainNode);
    if (script === 'both') span.append(el('span', 'sub', lat[i] || ''));
    if (fixed.has(i)) { span.classList.add('fixed'); span.title = `Fixed · heard “${fixed.get(i)}”`; }
    if (suggested.has(i)) { span.classList.add('suggested'); span.title = `Your dictionary suggests “${suggested.get(i).correct}” · double-click to accept or reject`; }
    line.append(span);
  });
  return line;
}
function lineEnglish(index) {
  const text = view === 'translate' && current.english_segments ? current.english_segments[index] : null;
  return text ? el('p', 'en', text) : null;
}
// Redraw only the lines whose words, marks or English changed. Each line's words are replaced inside its row, so the
// fixer open under a line (and the typing in it) stays, and a focused word is focused again.
function patchSheet() {
  current.segments.forEach((_, index) => {
    const key = rowKey(index);
    if (key === rowKeys[index]) return;
    rowKeys[index] = key;
    const old = $('sheet').querySelector(`.words[data-seg="${index}"]`), line = lineWords(index);
    if (!old || !line) { sheetKey = null; return; }  // a line that gained or lost all its words: drawn whole below
    const focused = old.contains(document.activeElement) ? Number(document.activeElement.dataset.i) : null;
    const stop = old.querySelector('.w[tabindex="0"]');
    old.parentElement.querySelector(':scope > p.en')?.remove();
    old.replaceWith(line);
    const en = lineEnglish(index); if (en) line.after(en);
    const spans = line.querySelectorAll('.w'), at = i => spans[Math.min(i, spans.length - 1)];
    if (stop) at(Number(stop.dataset.i)).tabIndex = 0;
    if (focused != null) focusWord(at(focused), { preventScroll: true });  // where you are reading stays
  });
  if (sheetKey === null) { renderSheet(); return; }
  placeEditor(); markSelection(); markMoment();
}
for (const button of document.querySelectorAll('.seg button[data-script]')) {
  button.addEventListener('click', () => { script = button.dataset.script; closeEditor(); renderView(); });
}
function markSelection() {
  for (const span of document.querySelectorAll('.w.selected')) span.classList.remove('selected');
  if (!sel) return;
  for (const span of $('sheet').querySelectorAll(`.words[data-seg="${sel.seg}"] .w`)) {
    const i = Number(span.dataset.i);
    if (i >= sel.start && i < sel.end) span.classList.add('selected');
  }
}
function wordAt(target) {
  const word = target.closest('.w');
  return word && current ? { seg: Number(word.parentElement.dataset.seg), i: Number(word.dataset.i) } : null;
}
function pickWord(at, extend) {
  const hint = suggestionAt(at.seg, at.i);
  if (extend && sel && sel.seg === at.seg) pick(at.seg, Math.min(sel.start, at.i), Math.max(sel.end, at.i + 1));
  else if (hint) pick(at.seg, hint.start, hint.end, hint);
  else pick(at.seg, at.i, at.i + 1);
}
$('sheet').addEventListener('dblclick', e => {
  const at = wordAt(e.target);
  if (!at) return;
  window.getSelection().removeAllRanges();
  pickWord(at, e.shiftKey);
});
$('sheet').addEventListener('keydown', e => {
  if (!e.target.classList.contains('w')) return;
  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickWord(wordAt(e.target), e.shiftKey); return; }
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1, Home: -Infinity, End: Infinity }[e.key];
  if (!step) return;
  e.preventDefault();
  const words = [...$('sheet').querySelectorAll('.w')], at = words.indexOf(e.target);
  focusWord(words[Math.max(0, Math.min(words.length - 1, Number.isFinite(step) ? at + step : step < 0 ? 0 : words.length - 1))]);
});
function focusWord(word, options) {
  if (!word) return;
  for (const other of $('sheet').querySelectorAll('.w[tabindex="0"]')) other.tabIndex = -1;
  word.tabIndex = 0; word.focus(options);
}
$('sheet').addEventListener('mouseup', e => {
  if (e.detail > 1) return;  // a double-click is handled above
  const selection = window.getSelection();
  if (selection.isCollapsed || !selection.rangeCount || e.target.closest('#editor')) return;
  const range = selection.getRangeAt(0), node = range.commonAncestorContainer;
  const line = (node.nodeType === 1 ? node : node.parentElement).closest('.words');
  if (!line) return;  // across lines: left as an ordinary text selection
  const hit = [...line.querySelectorAll('.w')].filter(span => range.intersectsNode(span)).map(span => Number(span.dataset.i));
  if (!hit.length) return;
  selection.removeAllRanges();
  pick(Number(line.dataset.seg), Math.min(...hit), Math.max(...hit) + 1);
});

// ---- Gujlish: written after transcription; can be written again, or redone with Gemini ----
async function loadCaps() {
  try { const response = await fetch('/api/capabilities'); caps = response.ok ? await response.json() : null; }
  catch { caps = null; }
  if (current) { updateGujlishBar(); updateDock(); }
}
function stageState(key) { return (current && current[key]) || { status: 'idle' }; }
function updateGujlishBar() {
  const bar = $('gujlish-bar'), state = stageState('gujlish'), busy = running(state);
  const stale = state.status === 'complete' && !current.gujlish_tokens;
  const label = ['idle', 'error'].includes(state.status) || stale || !current.gujlish_tokens ? 'Write Gujlish' : null;
  const alt = Boolean(caps && caps.gemini) && !busy;
  bar.hidden = (script === 'gu' && !busy) || view === 'summary' || (!label && !busy && !alt && !gujlishNotice);
  if (bar.hidden) return;
  $('gujlish-explain').textContent = stale ? 'The Gujlish no longer lines up with the Gujarati. Write it again.'
    : current.gujlish_tokens ? 'Gujarati in Latin letters, word for word. Fix a word in either script: the Gujlish spellings you type are remembered too.'
    : 'Gujarati in Latin letters, word for word, written after transcribing.';
  $('gujlish-button').hidden = !label || busy; $('gujlish-button').textContent = label || '';
  // No Stop until the server has the step you just clicked, so a double-click can't stop it again.
  $('gujlish-alt').hidden = !alt; $('gujlish-stop').hidden = !busy || starting.has(`${current.id}:gujlish`);
  $('gujlish-status').textContent = gujlishNotice || (busy || state.status === 'error' || state.message === STOPPED ? state.message || '' : '');
}
$('gujlish-button').addEventListener('click', () => startStage('gujlish'));
$('gujlish-alt').addEventListener('click', () => startStage('gujlish', { engine: 'gemini' }));
$('gujlish-stop').addEventListener('click', () => act('stop', { stage: 'gujlish' }, jobId, $('gujlish-stop')));

// ---- The bottom pill (an island): the main thing running, or the talk's next step; other running steps sit beside
// it as circles; tap it to see everything running, stop a step, or read what the icons mean ----
// Everything in progress: the uploads, transcriptions, and each talk's queued or running steps.
function activities() {
  const list = [];
  const sending = sendingNow(), later = sending.filter(item => item.phase === 'waiting');
  for (const item of sending) {
    if (item.phase === 'waiting') continue;
    list.push({ id: null, key: item.key, group: 'upload', icon: 'upload', label: UPLOAD_PHASES[item.phase][0], sub: item.name,
      percent: item.phase === 'uploading' ? item.percent : null, waiting: false, stop: ['Cancel', () => cancelUpload(item)] });
  }
  if (later.length) {
    list.push({ id: null, key: 'later', group: 'upload', icon: 'upload', label: 'Waiting to upload',
      sub: later.length === 1 ? later[0].name : `${later.length} recordings`, percent: null, waiting: true });
  }
  // Talks waiting for their turn come after the others, so the pill leads with one that is under way.
  for (const run of [...runs].sort((a, b) => (a.status === 'queued') - (b.status === 'queued'))) {
    if (ACTIVE.includes(run.status)) {
      list.push({ id: run.id, group: 'asr', icon: 'transcribe', label: { queued: 'Waiting', loading: 'Starting', transcribing: 'Transcribing' }[run.status],
        sub: displayName(run), percent: run.status === 'transcribing' ? run.progress ?? null : null, waiting: run.status === 'queued',
        stop: ['Pause', () => act('pause', null, run.id)] });
    }
    let englishStop = false;
    STAGE_KEYS.forEach((key, index) => {
      const state = run[key];
      if (!running(state)) return;
      const [icon, verb, noun] = STAGE_INFO[key], group = key === 'gujlish' ? 'gujlish' : 'english';
      const queued = state.status === 'queued';
      const behind = group === 'english' && STAGE_KEYS.slice(1, index).some(other => running(run[other]));  // the English steps run in turn
      const item = { id: run.id, group, icon, label: queued ? `${noun} · ${behind ? 'next' : 'starting'}` : verb, sub: displayName(run),
        percent: queued ? null : state.progress ?? null, waiting: queued && behind };
      if (starting.has(`${run.id}:${key}`)) { /* just clicked: no Stop until the server has it, so a double-click can't stop it */ }
      else if (group === 'gujlish') item.stop = ['Stop', () => act('stop', { stage: 'gujlish' }, run.id)];
      else if (!englishStop) { englishStop = true; item.stop = ['Stop', () => act('stop', { stage: 'english' }, run.id)]; }
      list.push(item);
    });
  }
  return list;
}
// The talk's next step when nothing of its English is running: a note and up to two buttons.
function nextStep() {
  const gemini = Boolean(caps && caps.gemini);
  const translation = stageState('translation'), captions = stageState('captions'), summary = stageState('summary');
  const failed = [translation, captions, summary].find(s => s.status === 'error' || s.message === STOPPED);
  const english = translation.status === 'complete', summarised = summary.status === 'complete';
  const stale = Boolean(current.english_stale || current.summary_stale);
  const captionsOnly = !stale && english && summarised && Boolean(current.captions_stale);
  const fixes = current.segments.reduce((total, segment) => total + (segment.fixes || []).length, 0);
  const fixed = fixes ? `${fixes} word${fixes === 1 ? '' : 's'} fixed` : 'Fix any misheard words first';
  const translate = (label, path = 'english') => gemini ? [label, () => startStage(path)] : null;
  let kind = 'ok', text, go = null, alt = null;
  if (english && current.youtube_missing && !current.english_stale) {
    kind = 'stale'; text = 'This summary was made before YouTube titles and descriptions'; go = translate('Update English & summary');
  } else if (english && stale) {
    kind = 'stale'; text = 'You fixed words since the English was made'; go = translate('Update English & summary');
  } else if (captionsOnly) {
    kind = 'stale'; text = 'The English subtitles aren’t timed to the speech yet'; go = gemini ? ['Time the subtitles', () => startStage('captions')] : null;
  } else if (english && view === 'fix') {
    text = fixes ? `${fixed} · English matches` : 'English matches your fixes'; go = ['See English →', () => setView('translate')];
  } else if (english && view === 'translate') {
    text = 'English matches your fixes';
    go = summarised ? ['See summary →', () => setView('summary')] : translate('Write the summary', 'summarize');
  } else if (english) {
    text = 'All done'; go = ['Export', openExport]; alt = translate('Run again');
  } else {
    kind = ''; text = fixed; go = translate('Translate & summarise →');
  }
  if (failed && failed.message) { kind = 'stale'; text = failed.message; }
  if (stageNotice) { kind = 'stale'; text = stageNotice; }
  if (caps && !gemini && !english) text = HOSTED ? 'Translation and summaries are not enabled on this site.' : 'To translate, set GEMINI_API_KEY and restart the app (see the README).';
  return { kind, text, go, alt, gemini };
}
function updateDock() {
  const wrap = $('dock-wrap'), dock = $('dock'), list = activities();
  const idle = page === 'run' && Boolean(current);  // a finished transcript on screen: its English, or else its next step
  const live = idle ? list.find(item => item.id === jobId && item.group === 'english') : list.find(item => item.id === jobId) || list[0];
  const step = !live && idle ? nextStep() : null;
  wrap.hidden = !live && !step;
  if (wrap.hidden) { islandOpen = false; islandKey = ''; islandParts = null; return; }
  const groups = new Set(live ? [`${live.id}:${live.group}`] : []);
  const others = list.filter(item => { const group = `${item.id}:${item.group}`; if (groups.has(group)) return false; groups.add(group); return true; });
  const dots = others.length > 2 ? others.slice(0, 1) : others;  // circles for the other things running: two, or one and a count
  const mine = item => live && item.id === live.id && item.group === live.group;  // expanded, the pill's own steps come first
  const rows = islandOpen ? [...list.filter(mine), ...list.filter(item => !mine(item))] : [];
  dock.className = `dock${live ? ' live' : step.kind ? ` ${step.kind}` : ''}${islandOpen ? ' expanded' : ''}`;
  const go = step && step.go, alt = step && step.alt;
  dockAction = go && go[1]; dockAltAction = alt && alt[1];
  $('dock-go').hidden = !go; put($('dock-go'), go ? go[0] : '');
  $('dock-alt').hidden = !alt; put($('dock-alt'), alt ? alt[0] : '');
  // Say where the text goes whenever a button here would start Gemini.
  $('llm-note').hidden = !step || !step.gemini || ![go, alt].some(button => button && /Translate|Update|Run again|summary$|subtitles/.test(button[0]));
  $('island-tap').setAttribute('aria-expanded', String(islandOpen));
  // Redraw rings, circles and rows only when what is running changes. Progress only moves them, so a button you are
  // on or pressing stays where it is.
  const ident = item => [item.id, item.group, item.icon, item.key];
  const key = JSON.stringify([islandOpen, live && ident(live), Boolean(step), dots.map(ident), others.length, rows.map(item => [...ident(item), item.stop && item.stop[0]])]);
  if (key !== islandKey) { islandKey = key; drawIsland(live, step, dots, others.length, rows); }
  const parts = islandParts;
  if (live) setRing(parts.icon, live.percent, live.waiting);
  put($('dock-note'), live ? live.label : step.text);
  put($('island-pct'), live && live.percent != null ? `${live.percent}%` : '');
  $('island-tap').title = live ? `${live.label} · ${live.sub}` : step.text;
  dots.forEach((item, index) => {
    const { dot, box } = parts.dots[index], here = item.id === jobId && page === (item.id ? 'run' : 'home');
    setRing(box, item.percent, item.waiting);
    dot.title = `${item.label}${item.percent != null ? ` ${item.percent}%` : ''} · ${item.sub}`;
    dot.setAttribute('aria-label', `${dot.title}${here ? '' : ' · open'}`);
  });
  if (parts.text) put(parts.text, step.text);
  rows.forEach((item, index) => {
    const row = parts.rows[index];
    setRing(row.box, item.percent, item.waiting);
    put(row.label, item.label); put(row.sub, item.sub); put(row.pct, item.percent != null ? `${item.percent}%` : '');
    if (row.button) row.button.setAttribute('aria-label', `${item.stop[0]} · ${item.label} · ${item.sub}`);
  });
}
// Builds the pill's rings, circles and (expanded) rows; updateDock fills in their progress and text.
function drawIsland(live, step, dots, count, rows) {
  const parts = islandParts = { icon: live ? ring(live.icon) : null, dots: [], rows: [], text: null };
  $('island-icon').hidden = !live;
  $('island-icon').replaceChildren(...(live ? [parts.icon] : []));
  $('island-dots').hidden = islandOpen || !count;
  $('island-dots').replaceChildren(...dots.map(item => {
    const dot = el('button', 'island-dot'), box = ring(item.icon); dot.type = 'button';
    dot.append(box);
    dot.onclick = () => { if (item.id === jobId && page === (item.id ? 'run' : 'home')) setIsland(true); else select(item.id); };
    parts.dots.push({ dot, box });
    return dot;
  }), ...(count > 2 ? [moreDot(count - 1)] : []));
  // Expanded: what is running (or the next step in full), each with its own Stop, and a "?" for the icons.
  const more = $('island-more');
  more.hidden = !islandOpen;
  if (!islandOpen) { more.replaceChildren(); return; }
  const head = el('div', 'island-head'), help = el('button', 'island-help', '?');
  help.type = 'button'; help.title = 'What the icons mean'; help.setAttribute('aria-label', 'What the icons mean');
  help.onclick = () => { setIsland(false); openPop('info', 'legend'); };
  head.append(el('p', 'island-title', live ? 'Running now' : 'Next step'), help);
  const nodes = [head];
  if (step) nodes.push(parts.text = el('p', 'island-text'));
  if (step && rows.length) nodes.push(el('p', 'island-title', 'Running now'));
  for (const item of rows) { const row = islandRow(item); parts.rows.push(row); nodes.push(row.node); }
  more.replaceChildren(...nodes);
}
function moreDot(count) {
  const dot = el('button', 'island-dot more', `+${count}`); dot.type = 'button';
  dot.title = `${count} more running`; dot.setAttribute('aria-label', `${count} more running · show all`);
  dot.onclick = () => setIsland(true);
  return dot;
}
function islandRow(item) {
  const node = el('div', 'island-item'), text = el('span', 'island-row-text');
  const row = { node, box: ring(item.icon), label: el('span', 'island-label'), sub: el('span', 'island-sub'), pct: el('span', 'island-pct'), button: null };
  text.append(row.label, row.sub);
  node.append(row.box, text, row.pct);
  if (item.stop) {
    const button = row.button = el('button', 'btn btn-ghost btn-sm', item.stop[0]); button.type = 'button';
    button.onclick = () => { button.disabled = true; Promise.resolve(item.stop[1]()).finally(() => { button.disabled = false; }); };
    node.append(button);
  }
  return row;
}
function setIsland(open) {
  if (islandOpen === open) return;
  islandOpen = open; updateDock();
}
$('island-tap').addEventListener('click', () => setIsland(!islandOpen));
$('dock-go').addEventListener('click', () => { if (dockAction) dockAction(); });
$('dock-alt').addEventListener('click', () => { if (dockAltAction) dockAltAction(); });
// A step shows as starting the moment you click; if the server says no, it goes back to how it was.
async function startStage(path, body) {
  if (!current) return;
  const id = jobId, job = current, gujlish = path === 'gujlish', keys = STAGES_OF[path];
  const run = runs.find(item => item.id === id), buttons = ['dock-go', 'dock-alt', 'gujlish-button', 'gujlish-alt'];
  if (gujlish) gujlishNotice = ''; else stageNotice = '';
  const before = keys.map(key => [key, job[key], run && run[key]]);
  for (const key of keys) {
    const state = { status: 'queued', progress: null, message: 'Starting…' };
    job[key] = { ...state }; if (run) run[key] = { ...state };
    starting.set(`${id}:${key}`, state);
  }
  for (const button of buttons) $(button).disabled = true;
  renderRuns(); updateGujlishBar(); updateDock();
  let failure = '';
  try {
    const response = await postJson(`/api/jobs/${id}/${path}`, body);
    if (signedOut(response)) return;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) failure = data.error || 'Could not start this step.';
    else { pollFailures = 0; await Promise.all([poll(), loadRuns()]); }
  } catch { failure = `Could not reach ${SERVER}.`; }
  finally {
    for (const key of keys) starting.delete(`${id}:${key}`);
    for (const button of buttons) $(button).disabled = false;
    if (current) updateGujlishBar();
    updateDock();  // Stop can show now
  }
  if (!failure) return;
  // Put back how it was, on these objects and on any newer copies a poll or list refresh brought in meanwhile.
  const now = runs.find(item => item.id === id), shownNow = current && current.id === id ? current : null;
  for (const [key, jobState, runState] of before) {
    job[key] = jobState; if (run) run[key] = runState;
    if (shownNow && shownNow !== job) shownNow[key] = jobState;
    if (now && now !== run) now[key] = runState;
  }
  if (gujlish) gujlishNotice = failure; else stageNotice = failure;
  logActivity('fail', `Couldn’t start ${STEP_NAMES[keys[0]]} · “${displayName(job) || displayName(run) || 'this talk'}”`, id);
  renderRuns();
  if (current) updateGujlishBar();
}

// ---- Copying and the export menu ----
function shownText() {
  if (!current) return '';
  if (view === 'translate') return current.translation_text;
  return script === 'lat' ? current.gujlish_text : current.text;
}
$('copy-button').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(shownText() || ''); $('copy-button').textContent = 'Copied ✓'; }
  catch {  // no clipboard access: select the text so it can be copied by hand
    const range = document.createRange(); range.selectNodeContents($('sheet'));
    window.getSelection().removeAllRanges(); window.getSelection().addRange(range); $('copy-button').textContent = 'Select & copy';
  }
  setTimeout(() => { $('copy-button').textContent = 'Copy'; }, 2000);
});
$('copy-summary').addEventListener('click', () => copyText($('copy-summary'), current && current.summary_markdown, 'Copy'));
$('copy-title').addEventListener('click', () => copyText($('copy-title'), current && current.youtube && current.youtube.title, 'Copy'));
$('copy-description').addEventListener('click', () => copyText($('copy-description'), current && current.youtube && current.youtube.description, 'Copy'));
function updateExports() {
  const has = { transcript: true, gujlish: Boolean(current.gujlish_tokens), translation: Boolean(current.translation_text), summary: Boolean(current.summary_markdown) };
  for (const files of document.querySelectorAll('#export .files')) {
    const row = files.dataset.row;
    files.replaceChildren(...DOWNLOADS[row].map(([kind, label]) => {
      const link = el('a', `file${has[row] ? '' : ' off'}`, `↓ ${label}`);
      if (has[row]) { link.href = `/api/jobs/${jobId}/download/${kind}`; link.download = ''; }  // a download: the page stays
      else link.setAttribute('aria-disabled', 'true');
      return link;
    }));
  }
}

// ---- Popovers from the top bar: Export, Details (with the icon legend) and Activity; one open at a time ----
const POPS = { export: 'export-btn', activity: 'bell-btn', info: 'info-btn' };
function openPop(name, scrollTo) {
  for (const other of Object.keys(POPS)) if (other !== name) closePop(other);
  if (name === 'info') renderInfo();
  if (name === 'activity') renderActivity(true);
  $(name).hidden = false; $(POPS[name]).setAttribute('aria-expanded', 'true');
  if (scrollTo) $(scrollTo).scrollIntoView({ block: 'nearest' });
  $(name).querySelector('.pop-close').focus({ preventScroll: Boolean(scrollTo) });
}
function closePop(name) { $(name).hidden = true; $(POPS[name]).setAttribute('aria-expanded', 'false'); }
function closePops() { for (const name of Object.keys(POPS)) closePop(name); }
function togglePop(name) { if ($(name).hidden) openPop(name); else closePop(name); }
function openExport() { openPop('export'); }
for (const [name, button] of Object.entries(POPS)) $(button).addEventListener('click', () => togglePop(name));
for (const button of document.querySelectorAll('.pop-close')) {
  button.addEventListener('click', () => { const pop = button.closest('.pop'); closePop(pop.id); $(POPS[pop.id]).focus(); });
}
// A click elsewhere closes an open popover and folds the pill back. The click's path is read as it was when clicked,
// since the pill may redraw what was clicked.
document.addEventListener('click', e => {
  const path = e.composedPath();
  for (const [name, button] of Object.entries(POPS)) {
    if (!$(name).hidden && !path.includes($(name)) && !path.includes($(button)) && !path.includes($('island'))) closePop(name);
  }
  if (islandOpen && !path.includes($('island'))) setIsland(false);
});
// Details: this talk's name, file and models and the summary's Source note, the workspace (and signing out), and what
// the pill's icons mean.
function renderInfo() {
  const job = jobId && (shown || runs.find(run => run.id === jobId));
  $('info-talk').hidden = !job;
  if (!job) return;
  const rows = [];
  if (job.title) rows.push(['Name', job.title_from === 'summary' ? `${job.title} (from the summary)` : job.title]);
  if (job.name) rows.push(['File', job.name]);
  if (job.model) rows.push(['Transcribed with', job.model[0].toUpperCase() + job.model.slice(1)]);
  const script = job.mode === 'native' ? 'Everything in Gujarati script' : job.mode === 'mixed' ? 'English words in English letters' : '';
  if (script) rows.push(['Script', script]);
  const made = sourceLine.match(/English translation by (.+?); summary by (.+?)\.(\s|$)/);
  if (made) rows.push(['English by', made[1]], ['Summary by', made[2]]);
  $('info-list').replaceChildren(...rows.flatMap(([term, value]) => [el('dt', '', term), el('dd', '', value)]));
  $('info-source').textContent = sourceLine; $('info-source').hidden = !sourceLine;
}
// A time in the summary opens that line of the talk, as a moment.
$('summary').addEventListener('click', e => {
  const chip = e.target.closest('.time-chip');
  if (!chip || !current) return;
  moment = { id: current.id, t: Number(chip.dataset.t), summary: false };
  showMoment();
});
// The line a moment at `t` seconds opens: the last line with words starting by then.
function lineAt(t) {
  let index = 0;
  current.segments.forEach((segment, i) => { if (segment.start <= t + 0.5 && words(segment.text).length) index = i; });
  return index;
}
// Shows the moment on screen: its line, highlighted with a ▶, or the summary for a point without a time.
function showMoment() {
  moment.shown = true;
  if (moment.summary) { if (current.summary_markdown) setView('summary'); return; }
  if (moment.t == null) return;
  if (script !== 'gu' && !current.gujlish_tokens) script = 'gu';  // this talk has no Gujlish lines to show it in
  moment.seg = lineAt(moment.t);
  setView(current.translation_text ? 'translate' : 'fix');
  const line = $('sheet').querySelector(`.words[data-seg="${moment.seg}"]`);
  if (line) { line.closest('.line').scrollIntoView({ behavior: 'smooth', block: 'center' }); line.querySelector('.w')?.focus({ preventScroll: true }); }
}
function markMoment() {
  const line = moment && current && moment.id === current.id && moment.seg != null ? $('sheet').querySelector(`.words[data-seg="${moment.seg}"]`) : null;
  const row = line && line.closest('.line');
  for (const other of $('sheet').querySelectorAll('.line.moment')) {
    if (other === row) continue;
    other.classList.remove('moment');
    const play = other.querySelector('.moment-play');
    if (play && play === momentButton) stopMoment();  // the moment moved on: its clip stops with its ▶
    play?.remove();
  }
  if (!row || row.classList.contains('moment')) return;
  row.classList.add('moment');
  const button = playButton(current.id, current.segments[moment.seg].start, 'Play this moment', notice);
  button.classList.add('moment-play');
  // The lines were redrawn while the moment played: the new ▶ shows it playing.
  if (momentButton && !momentButton.isConnected && momentButton.dataset.key === button.dataset.key) { button.className = momentButton.className; momentButton = button; }
  row.querySelector('.stamp').append(button);
}

// ---- Pause, resume, cancel and delete ----
async function act(path, body, id = jobId, button = null) {
  if (button) button.disabled = true;
  if (id === jobId && (path === 'pause' || path === 'resume')) {
    $('run-state').textContent = path === 'pause' ? 'Pausing…' : 'Resuming…'; $('run-state').className = 'status-pill busy';
  }
  // Note a stop before asking for it, so a step that ends while the request is out is logged as stopped, not finished.
  const asked = path !== 'stop' ? [] : (body.stage === 'gujlish' ? ['gujlish'] : STAGES_OF.english)
    .map(key => `${id}:${key}`).filter(key => !stopAsked.has(key));
  for (const key of asked) stopAsked.add(key);
  const failed = message => {
    for (const key of asked) stopAsked.delete(key);
    if (!message) return false;
    notice(message);
    // The notice shows only on that talk's page; anywhere else, the activity log keeps it.
    if (page !== 'run' || id !== jobId) logActivity('fail', `Couldn’t ${path} “${displayName(runs.find(run => run.id === id)) || 'a talk'}” · ${message}`, id);
    return false;
  };
  try {
    const response = await postJson(`/api/jobs/${id}/${path}`, body);
    if (signedOut(response)) return failed('');
    const data = await response.json().catch(() => ({}));
    if (!response.ok) return failed(data.error || 'That did not work. Try again.');
    return true;
  } catch { return failed(`Could not reach ${SERVER}.`); }
  finally {
    if (button) button.disabled = false;
    if (jobId === id && path !== 'delete') { pollFailures = 0; poll(); }
    loadRuns();
  }
}
$('pause-button').addEventListener('click', () => act('pause', null, jobId, $('pause-button')));
$('resume-button').addEventListener('click', () => act('resume', null, jobId, $('resume-button')));
$('delete-button').addEventListener('click', async () => {
  const job = shown || runs.find(run => run.id === jobId);
  if (!job) return;
  const finished = job.status === 'complete';
  const yes = await ask(finished ? 'Delete this recording?' : 'Cancel this recording?',
    finished ? `“${displayName(job)}” and its transcript, Gujlish, English and summary are deleted. Fixes already in your dictionary stay.`
      : `“${displayName(job)}” stops, and the recording and the progress so far are deleted.`,
    [{ label: finished ? 'Delete' : 'Cancel recording', value: true, kind: 'btn-accent danger' }, { label: 'Keep it', value: false }]);
  if (!yes) return;
  const id = job.id;  // the talk the question named, even if another one is open by now
  if (await act('delete', null, id, $('delete-button'))) {
    logActivity('info', `${finished ? 'Deleted' : 'Cancelled'} “${displayName(job)}”`);
    runs = runs.filter(run => run.id !== id); if (jobId === id) { dropLink(); select(null); }
  }
});

// ---- Naming a talk: saved on the server, so every device shows it. Empty gives back the automatic name ----
function openRename() {
  const job = shown || runs.find(run => run.id === jobId);
  if (!job) return;
  $('rename-input').value = displayName(job);
  $('title-row').hidden = true; $('rename-form').hidden = false; $('rename-btn').setAttribute('aria-expanded', 'true');
  $('rename-input').focus(); $('rename-input').select();
}
function closeRename(refocus = true) {
  if ($('rename-form').hidden) return;
  $('rename-form').hidden = true; $('title-row').hidden = false; $('rename-btn').setAttribute('aria-expanded', 'false');
  if (refocus) $('rename-btn').focus();
}
// A name typed here shows while it saves, then holds a few seconds longer over answers asked for before it was saved
// (a progress check or the list, still on their way), so they don't bring the old name back.
const NAME_SETTLES_MS = 10000;
function namingOf(id) {
  const naming = renaming.get(id);
  if (naming && naming.until && Date.now() > naming.until) { renaming.delete(id); return null; }
  return naming ? { title: naming.title ?? null, title_from: naming.title_from ?? null } : null;
}
// Every copy of the talk on this page takes the name: the list, the talk on screen and its header.
function showName(id, naming) {
  const fields = { title: naming.title ?? null, title_from: naming.title_from ?? null };
  for (const job of [shown, current, runs.find(run => run.id === id)]) if (job && job.id === id) Object.assign(job, fields);
  renderRuns();
  if (jobId === id && shown) renderHead(shown);
}
async function saveRename() {
  const id = jobId, job = shown || runs.find(run => run.id === id);
  const typed = $('rename-input').value.replace(/\s+/g, ' ').trim();
  closeRename();
  if (!job || typed === displayName(job)) return;
  const before = { title: job.title ?? null, title_from: job.title_from ?? null };
  // Shown at once; after clearing, the file name shows until the server answers with the automatic name.
  const naming = typed ? { title: typed, title_from: 'user' } : { title: null, title_from: null };
  renaming.set(id, naming); showName(id, naming);
  let failure = '';
  try {
    const response = await postJson(`/api/jobs/${id}/rename`, { title: typed });
    if (signedOut(response)) return;
    const data = await response.json().catch(() => ({}));
    if (renaming.get(id) !== naming) return;  // named again meanwhile: the later name wins
    if (response.ok) { renaming.set(id, { ...data, until: Date.now() + NAME_SETTLES_MS }); showName(id, data); return; }
    failure = data.error || 'That did not work. Try again.';
  } catch { failure = `Could not reach ${SERVER}.`; }
  if (renaming.get(id) !== naming) return;
  renaming.delete(id); showName(id, before);
  if (page === 'run' && jobId === id) notice(`The name was not changed. ${failure}`);
  else logActivity('fail', `Couldn’t rename “${displayName(job)}” · ${failure}`, id);
}
$('rename-btn').addEventListener('click', openRename);
$('rename-cancel').addEventListener('click', () => closeRename());
$('rename-form').addEventListener('submit', e => { e.preventDefault(); saveRename(); });
$('sign-out')?.form.addEventListener('submit', forgetSession);
$('rename-input').addEventListener('keydown', e => {  // Escape leaves the name as it was, and nothing else
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeRename(); }
});

// ---- Adding a recording: it uploads as soon as it is dropped or chosen, and carries on while you look at others ----
function describeOptions() {
  const model = $('model').hidden ? '' : `${$('model').selectedOptions[0].textContent.split(' · ')[0]} · `;
  $('options-text').textContent = model + ($('mode').hidden ? 'Gujarati script.' : $('mode').value === 'native' ? 'Everything comes out in Gujarati script.' : 'English words come out in English letters.');
}
$('model').addEventListener('change', describeOptions);
$('mode').addEventListener('change', describeOptions);
$('upload-form').addEventListener('submit', e => e.preventDefault());
$('audio-input').addEventListener('change', () => { const files = [...$('audio-input').files]; $('audio-input').value = ''; addRecordings(files); });
let dragDepth = 0;
function dragging(on) { $('well').classList.toggle('drag', on && page === 'home'); $('drop-overlay').hidden = !on || page === 'home'; }
window.addEventListener('dragenter', e => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); dragDepth++; dragging(true); } });
window.addEventListener('dragover', e => { if (e.dataTransfer.types.includes('Files')) e.preventDefault(); });
window.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; dragging(false); } });
window.addEventListener('drop', e => { if (!e.dataTransfer.files.length) return; e.preventDefault(); dragDepth = 0; dragging(false); addRecordings([...e.dataTransfer.files]); });

const uploadChanged = () => { renderBusy(); updateDock(); watchLeaving(); };
// Lets `places` of the jobs given to it run at once; the others wait their turn, in order.
function line(places) {
  const waiting = [];
  const next = () => { if (places && waiting.length) { places--; waiting.shift()(); } };
  return async job => {
    await new Promise(resolve => { waiting.push(resolve); next(); });
    try { return await job(); } finally { places++; next(); }
  };
}
// Reading a file for its fingerprint holds all of it in memory, so one at a time. Three are sent at once; those that go
// through the site, one at a time, as they wait in its memory. And one question is on screen at a time.
const reading = line(1), sending = line(3), throughSite = line(1), asking = line(1);
let uploadCount = 0;
function dropUpload(item) { const at = uploads.indexOf(item); if (at >= 0) uploads.splice(at, 1); }
// Stop an upload, and have the server forget what it has of it. One the site is making a talk of is deleted once the
// answer says which talk that is (startTalk), and until then the page asks before it is left.
const takingBack = new Set();
function stopUpload(item) {
  item.controller.abort(); dropUpload(item);
  if (item.talk) act('delete', null, item.talk);  // it became one while you were asked
  else if (item.phase === 'starting') takingBack.add(item);
  else forgetUpload(item);
}
function forgetUpload(item) {
  if (item.id) fetch(`/api/uploads/${item.id}`, { method: 'DELETE' }).catch(() => { /* it goes by itself after a while */ });
  item.id = null;
}
async function cancelUpload(item) {
  if (!item.error && !await ask('Cancel this upload?', `“${item.name}” stops uploading and is not transcribed.`,
    [{ label: 'Cancel upload', value: true, kind: 'btn-accent danger' }, { label: 'Keep uploading', value: false }])) return;
  if (!uploads.includes(item) && !item.talk) return;  // it was not to be sent after all
  if (!item.error) logActivity('info', `Upload cancelled · “${item.name}”`);
  stopUpload(item); uploadChanged();
}
// The card's button when it shows several: cancels those still going, or clears those that failed.
async function cancelUploads() {
  const asked = sendingNow(), count = asked.length;
  if (!count) { for (const item of shownUploads()) dropUpload(item); uploadChanged(); return; }
  if (!await ask('Cancel all uploads?', `${count} recording${count === 1 ? ' stops' : 's stop'} uploading and ${count === 1 ? 'is' : 'are'} not transcribed.`,
    [{ label: 'Cancel uploads', value: true, kind: 'btn-accent danger' }, { label: 'Keep uploading', value: false }])) return;
  const stopped = [...asked.filter(item => item.talk), ...sendingNow()];
  for (const item of stopped) stopUpload(item);
  if (stopped.length) logActivity('info', stopped.length === 1 ? `Upload cancelled · “${stopped[0].name}”` : `${stopped.length} uploads cancelled`);
  uploadChanged();
}
function retryUpload(item) {
  Object.assign(item, { error: '', refused: false, stored: false, phase: 'waiting', percent: 0, controller: new AbortController() });
  logActivity('start', `Upload started · “${item.name}”`);
  uploadChanged(); loadRuns(); sendRecording(item);
}
async function fingerprintOf(file) {  // SHA-256 of the file, as web/recordings.py computes it; null if unavailable
  try {
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
    return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
  } catch { return null; }
}
// Open an upload: { id, url }, `url` being the bucket's address to send the file to when there is one.
async function openUpload(item, details) {
  const response = await fetch('/api/uploads', { method: 'POST', signal: item.controller.signal,
    ...(details ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(details) } : {}) });
  needSignIn(response);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw refusal(response, data, 'Could not start the upload.');
  item.id = data.id;
  return data;
}
// The server's answer as an error: its reason when it gave one, which shows the recording as turned down.
const refusal = (response, data, otherwise) => Object.assign(new Error(data.error || otherwise), { refused: Boolean(data.error) });
// Send a file, straight to the storage when the site gives an address there, else through the site. Returns the upload's
// id once all of it has arrived.
async function sendFile(item) {
  for (let tries = 0; ; tries++) {
    const opened = await openUpload(item, { size: item.size, type: item.file.type });
    if (!opened.url) break;
    const sent = await sendToBucket(item, opened);
    if (sent === 'arrived') return opened.id;
    forgetUpload(item);
    if (sent === 'forgotten' && !tries) continue;  // once more, from the start
    await openUpload(item);  // this browser can't reach the storage
    break;
  }
  return throughSite(() => uploadInPieces(item.file, item));
}
const STALLED_MS = 60000;  // a connection that moves nothing for this long is taken for lost
// One request with the file from byte `from` on. True once the storage has all of it, false when it was cut off.
function putInBucket(item, url, from) {
  const { signal } = item.controller;
  return new Promise(resolve => {
    const xhr = new XMLHttpRequest();  // fetch can't say how much it has sent
    let stalled = null;
    const end = arrived => { clearTimeout(stalled); signal.removeEventListener('abort', stop); resolve(arrived); };
    const stop = () => { xhr.abort(); end(false); };
    const moving = () => { clearTimeout(stalled); stalled = setTimeout(stop, STALLED_MS); };
    xhr.open('PUT', url);
    if (from) xhr.setRequestHeader('Content-Range', `bytes ${from}-${item.size - 1}/${item.size}`);
    xhr.upload.onprogress = event => { moving(); item.percent = Math.round((from + event.loaded) / item.size * 100); uploadChanged(); };
    xhr.onload = () => end(xhr.status === 200 || xhr.status === 201);
    xhr.onerror = () => end(false);
    signal.addEventListener('abort', stop);
    moving(); xhr.send(from ? item.file.slice(from) : item.file);
  });
}
// After a lost connection the site is asked how much arrived, and only the rest is sent. 'arrived' once all of it has,
// 'forgotten' when the site restarted meanwhile and no longer knows of the upload, 'unreachable' when nothing gets there.
async function sendToBucket(item, { id, url }) {
  const { signal } = item.controller;
  for (let received = 0, tries = 0; ;) {
    if (await putInBucket(item, url, received)) return 'arrived';
    signal.throwIfAborted();
    await sleep(1500 * ++tries);
    let state = null;
    try {
      const response = await fetch(`/api/uploads/${id}`, { signal });
      needSignIn(response);
      if (response.ok) state = await response.json();
      else if (response.status === 404) return 'forgotten';
    } catch (error) { if (signal.aborted || error.signedOut) throw error; }
    if (state && state.complete) return 'arrived';
    if (state && state.received > received) { received = state.received; tries = 0; }
    else if (!received && tries >= 3) return 'unreachable';
    else if (tries >= 6) throw new Error(`Lost the connection to ${SERVER} during upload.`);
  }
}
async function uploadInPieces(file, item) {
  // Sent in pieces because hosting platforms cap the size of one request; offsets make a resent piece harmless.
  const signal = item.controller.signal, id = item.id;
  let offset = 0;
  while (offset < file.size) {
    let response = null;
    for (let attempt = 0; ; attempt++) {
      try { response = await fetch(`/api/uploads/${id}?offset=${offset}`, { method: 'PUT', body: file.slice(offset, offset + CHUNK_BYTES), signal }); break; }
      catch (error) { if (signal.aborted) throw error; if (attempt >= 5) throw new Error(`Lost the connection to ${SERVER} during upload.`); await sleep(1500 * (attempt + 1)); }
    }
    needSignIn(response);
    const data = await response.json().catch(() => ({}));
    if (response.status === 409 && Number.isInteger(data.received)) { offset = data.received; continue; }
    if (!response.ok) throw new Error(data.error || 'Upload failed. Please try again.');
    offset = data.received;
    item.percent = Math.round(offset / file.size * 100);
    uploadChanged();
  }
  return id;
}
async function addRecordings(files) {
  if (!files.length) return;
  const large = files.filter(file => file.size > MAX_UPLOAD_MB * 1024 * 1024), fit = files.filter(file => !large.includes(file));
  const chosen = { model: $('model').value, mode: $('mode').value };  // a later change is for the files added after it
  const added = fit.map(file => ({ key: ++uploadCount, file, name: file.name, size: file.size, ...chosen, phase: 'waiting', percent: 0, error: '', controller: new AbortController() }));
  if (added.length) {
    if (page !== 'home') select(null);
    // The card shows from the moment of the drop: Reading → Checking → Uploading % → Starting.
    uploads.push(...added);
    logActivity('start', added.length === 1 ? `Upload started · “${added[0].name}”` : `Upload started · ${added.length} recordings`);
    uploadChanged(); loadRuns();
  }
  if (large.length) {
    const left = files.length === 1 ? '' : ` Left out: ${large.map(file => `“${file.name}”`).join(', ')}.`;
    asking(async () => {
      await modalClosed();
      await ask(large.length === 1 ? 'This file is too large' : 'These files are too large', `Files up to ${MAX_UPLOAD_MB} MB can be added here.${left}`, [{ label: 'OK', value: true, kind: 'btn-accent' }]);
    });
  }
  await Promise.all(added.map(sendRecording));
}
// One recording from the drop to its talk. Its place in each line is its own, so a failed one holds up no other.
async function sendRecording(item) {
  const { signal } = item.controller;
  const step = phase => { item.phase = phase; uploadChanged(); };
  try {
    const known = await reading(async () => {
      if (signal.aborted) return null;
      // The server knows recordings by a fingerprint of their audio, so a renamed copy is recognised too, and audio it
      // already has is never uploaded again.
      if (!item.print) { step('reading'); item.print = await fingerprintOf(item.file); }
      if (signal.aborted) return null;
      const twin = item.print && uploads.find(other => other !== item && other.print === item.print && !other.error);
      if (twin) {
        dropUpload(item); uploadChanged();
        logActivity('info', `Not uploaded twice · “${item.name}” is the same recording as “${twin.name}”`);
        return null;
      }
      step('checking');
      const found = await checkCopy(item);
      step('waiting');  // for its turn to be sent
      return found;
    });
    if (!known || signal.aborted) return;
    if (known.runs[0] && !item.again && !await asking(() => askAgain(item, known.runs))) return;
    await sending(async () => {
      if (!signal.aborted) await startTalk(item, known.stored, step);
    });
  } catch (error) {
    if (signal.aborted) return;
    item.error = error.message || `Could not connect to ${SERVER}.`;
    item.refused = Boolean(error.refused);
    forgetUpload(item);
    // Signed out, this browser keeps nothing about the talks (forgetSession).
    if (!error.signedOut) logActivity('fail', `${failedLabel(item)} · “${item.name}”`, null, item.error);
    uploadChanged();
  } finally { if (takingBack.delete(item)) watchLeaving(); }
}
async function checkCopy(item) {
  try {
    const response = item.print ? await fetch(`/api/recordings/${item.print}`, { signal: item.controller.signal }) : null;
    if (response) needSignIn(response);
    if (response && response.ok) return await response.json();
  } catch (error) { if (error.signedOut) throw error; /* otherwise optional: upload as usual */ }
  return { stored: false, runs: [] };
}
// The recording is there already. True to transcribe it again; otherwise it is dropped.
async function askAgain(item, known) {
  const same = known[0], { signal } = item.controller;
  await modalClosed();  // "Cancel this upload?" may still be open
  if (signal.aborted) return false;
  item.asking = true; uploadChanged();  // nothing of it runs while you decide
  const others = known.length > 1 ? ` (and ${known.length - 1} more)` : '';
  const choice = await ask('You already have this recording',
    `“${displayName(same)}”${same.started ? `, added ${when(same.started)},` : ''}${others} has exactly the same audio.`,
    [{ label: 'Open it', value: 'open', kind: 'btn-accent' }, { label: 'Transcribe again', value: 'again' }, { label: 'Cancel', value: null }]);
  item.asking = false;
  if (choice === 'again') { item.again = true; uploadChanged(); loadRuns(); return true; }
  dropUpload(item); uploadChanged();
  logActivity('info', `Not uploaded · you already have “${displayName(same)}”`, same.id);
  if (choice === 'open') select(same.id);
  return false;
}
// Send the file, unless the server has its audio already, and have the server make a talk of it.
async function startTalk(item, stored, step) {
  const form = new FormData(); form.append('model', item.model); form.append('mode', item.mode); form.append('name', item.name);
  // Not stopped by a cancel: the site may be making the talk already, and only its answer says which one to delete.
  const start = () => { step('starting'); return fetch('/api/jobs', { method: 'POST', body: form }); };
  let response = null;
  if (stored) {
    form.append('fingerprint', item.print); item.stored = true;
    response = await start();
    if (response.status === 409) { form.delete('fingerprint'); item.stored = false; response = null; }  // gone since
  }
  if (!response) {
    item.controller.signal.throwIfAborted();
    item.percent = 0; step('uploading');
    form.append('upload_id', await sendFile(item));
    response = await start();
  }
  needSignIn(response);
  const data = await response.json().catch(() => ({}));
  // The server's reason for not transcribing the talk (too long, the month's limit) is shown with it.
  if (response.status !== 202) throw refusal(response, data, `The server could not start it (error ${response.status}). Please try again.`);
  if (item.controller.signal.aborted) { await act('delete', null, data.id); return; }
  item.talk = data.id; dropUpload(item);
  logActivity('done', `Upload finished · “${item.name}”`, data.id || null);
  uploadChanged(); loadRuns();
}

// ---- The fixer: pick words in any script, type the right word, and save. The main box edits the script on screen;
// the other script sits beside it, filled in as you type (Gujlish suggests Gujarati, Gujarati suggests Gujlish).
function selectedText(latin) { return segmentWords(sel.seg, latin).slice(sel.start, sel.end).join(' '); }
function countMatches(heard) { return matchPlaces(current.segments, heard).length; }
// A box you typed in is `touched`. `filledFor`: what the other box said when each was last filled in or left as it was for
// want of an answer. One filled for other words than the ones being saved is out of date.
let filledFor = { gu: '', latin: '' };
function fillEditor(keepTyped) {
  const heard = selectedText(false), heardLatin = current.gujlish_tokens ? selectedText(true) : '';
  $('ed-heard').textContent = heard; $('ed-heard-latin').textContent = heardLatin;
  if (!keepTyped || !(touched.gu || touched.latin)) {
    $('ed-gu').value = bare(heard); $('ed-latin').value = bare(heardLatin);
    filledFor = { gu: bare(heardLatin), latin: bare(heard) };
  }
  const total = countMatches(heard);
  $('ed-all-row').hidden = total < 2; $('ed-count').textContent = total;
  $('ed-left').disabled = sel.start === 0;
  $('ed-right').disabled = sel.end >= segmentWords(sel.seg, false).length;
  stopWords(); $('ed-play-note').textContent = '';
  describeEdit(); markSelection(); placeEditor(); prepareSound();
}
function openEditor() {
  clearTimeout(suggestTimer);  // asked for the word open before
  touched = { gu: false, latin: false }; $('ed-suggest').replaceChildren(); $('ed-error').textContent = '';
  const latinFirst = script === 'lat' && Boolean(current.gujlish_tokens);
  const main = latinFirst ? $('ed-latin') : $('ed-gu'), other = latinFirst ? $('ed-gu') : $('ed-latin');
  $('ed-main').append(main); $('ed-other').append(other);
  main.placeholder = latinFirst ? 'Type in English letters' : 'Type in Gujarati or English letters';
  other.placeholder = latinFirst ? 'Gujarati' : 'Gujlish';
  $('ed-other-label').textContent = latinFirst ? 'ગુજરાતી' : 'Gujlish'; $('ed-other-label').htmlFor = other.id;
  $('ed-more').hidden = true; $('ed-more-toggle').setAttribute('aria-expanded', 'false');
  const hint = sel.suggestion;
  $('ed-all').checked = !hint; $('ed-remember').checked = true; $('ed-always').checked = false; $('ed-always-row').hidden = false;
  $('ed-suggestion').hidden = !hint;
  $('ed-save').textContent = hint ? 'Accept ↵' : 'Save ↵';
  if (hint) {
    $('ed-suggested').textContent = hint.correct; $('ed-gu').value = hint.correct; $('ed-latin').value = hint.correct_gujlish || '';
    touched.gu = true; filledFor = { gu: hint.correct_gujlish || '', latin: hint.correct };
  }
  fillEditor(Boolean(hint));
  if (hint && !hint.correct_gujlish) suggest('latin');
  main.focus({ preventScroll: true }); main.select();
}
function closeEditor(refocus = false) {
  const was = sel, hadFocus = $('editor').contains(document.activeElement);
  if (saveWaits()) { heldSave.lost = !refocus; heldSave = null; }  // not by Cancel or Escape: you still meant to save
  stopWords(); dropSound(); sel = null;
  if ($('editor').parentElement !== $('editor-home')) $('editor-home').append($('editor'));
  markSelection();
  if (was && (refocus || hadFocus)) focusWord($('sheet').querySelector(`.words[data-seg="${was.seg}"] .w[data-i="${was.start}"]`));
}
// The fixer opens under the line it is fixing.
function placeEditor() {
  if (!sel) return;
  const line = $('sheet').querySelector(`.words[data-seg="${sel.seg}"]`);
  if (!line) return closeEditor();
  if ($('editor').parentElement !== line.parentElement) line.parentElement.append($('editor'));
}
function pick(seg, start, end, suggestion = null) {
  if (saveWaits()) { heldSave.next = { seg, start, end, suggestion, line: words(current.segments[seg].text) }; return; }
  sel = { seg, start, end, suggestion }; openEditor();
  $('editor').scrollIntoView({ block: 'nearest' });  // clear of the dock (scroll-margin in the CSS)
}
function suggestionAt(seg, i) { return (current.segments[seg].suggestions || []).find(hint => i >= hint.start && i < hint.end) || null; }
function leaveSuggestion() {  // the words were changed by hand: an ordinary fix from here on
  if (!sel.suggestion) return;
  clearTimeout(suggestTimer);
  sel.suggestion = null; touched = { gu: false, latin: false };  // start from the words as heard, not the suggested ones
  $('ed-suggestion').hidden = true; $('ed-save').textContent = 'Save ↵';
}
$('ed-more-toggle').addEventListener('click', () => {
  const open = $('ed-more').hidden; $('ed-more').hidden = !open; $('ed-more-toggle').setAttribute('aria-expanded', String(open));
});
function widen(before, after) {
  leaveSuggestion(); heldSave = null;
  const asHeard = !touched.gu && $('ed-gu').value === bare(selectedText(false));
  sel.start -= before; sel.end += after;
  if (asHeard) $('ed-gu').value = bare(selectedText(false));  // only the Gujlish was typed: the added word stays too
  fillEditor(true);
}
$('ed-left').addEventListener('click', () => widen(1, 0));
$('ed-right').addEventListener('click', () => widen(0, 1));
$('ed-remember').addEventListener('change', () => { $('ed-always-row').hidden = !$('ed-remember').checked; });
$('ed-dismiss').addEventListener('click', () => {
  const hint = sel && sel.suggestion;
  if (!hint) return;
  makeChange({ kind: 'dismiss', segment: sel.seg, start: hint.start, end: hint.end, rule: hint.rule });
});
// ▶ in the fixer: hear just the chosen words, cut from the recording where they are said. Their sound is asked for a
// moment after they are chosen (ahead), so it is usually there by the time you press ▶. A talk from before the GPU job
// timed the words has none ready: its sound is only found when you press ▶.
const SOUND_WAIT_MS = 250, SOUND_AGAIN_MS = 1000;
let soundTimer = null, wordSound = null;  // { key, stop, sound }: for which words, how to stop it, and its promise
function askSound(ahead = false) {
  // A fix on its way is in the key: until it is saved, the server may cut the words that were there before it.
  const { seg, start, end } = sel, key = JSON.stringify([jobId, seg, start, end, current.segments[seg].text, pendingFor(jobId)]);
  if (wordSound && wordSound.key === key) return ahead ? wordSound.sound : wordSound.sound.then(sound => sound.later ? askSound() : sound);
  dropSound();
  const stop = new AbortController(), asked = { key, stop, sound: null };
  asked.sound = (async () => {
    const response = await fetch(`/api/jobs/${jobId}/word-audio?${new URLSearchParams({ segment: seg, start, end, ...(ahead && { ahead: 1 }) })}`, { signal: stop.signal });
    if (signedOut(response)) return { error: '' };
    if (response.status === 204) return { later: true };
    if (!response.ok) return { error: (await response.json().catch(() => ({}))).error || 'Could not play this part.' };
    return { rough: response.headers.get('X-Word-Timing') === 'estimated', blob: await response.blob() };
  })().catch(() => ({ error: 'Could not play this part.' })).then(sound => {
    if (!sound.blob && wordSound === asked) wordSound = null;  // asked again when you press ▶
    return sound;
  });
  wordSound = asked;
  return asked.sound;
}
function dropSound() {
  clearTimeout(soundTimer);
  if (wordSound) wordSound.stop.abort();
  wordSound = null;
}
function prepareSound(wait = SOUND_WAIT_MS) {
  clearTimeout(soundTimer);
  soundTimer = setTimeout(() => {
    if (!sel) return;
    // The server finds the words by their place in its own line, which reads as here once the fixes are saved.
    if (pendingFor(jobId)) prepareSound(SOUND_AGAIN_MS); else askSound(true);
  }, wait);
}
let wordAudio = null, wordTicket = 0;
function stopWords() {
  wordTicket++;
  if (wordAudio) { wordAudio.pause(); URL.revokeObjectURL(wordAudio.src); wordAudio = null; }
  $('ed-play').classList.remove('busy', 'on');
}
$('ed-play').addEventListener('click', async () => {
  if (!sel || !jobId) return;
  const playingNow = Boolean(wordAudio);
  stopWords();
  if (playingNow) return;  // a second click stops it
  const ticket = wordTicket, button = $('ed-play');
  button.classList.add('busy'); $('ed-play-note').textContent = 'Finding the words in the recording…';
  try {
    const { error, rough, blob } = await askSound();
    if (ticket !== wordTicket) return;
    if (!blob) { $('ed-play-note').textContent = error; return; }
    wordAudio = new Audio(URL.createObjectURL(blob));
    wordAudio.addEventListener('ended', () => { if (ticket === wordTicket) stopWords(); });
    $('ed-play-note').textContent = rough ? 'Couldn’t pin these words down exactly, so you’ll hear a little around them.' : '';
    button.classList.add('on');
    await wordAudio.play();
  } catch { if (ticket === wordTicket) { stopWords(); $('ed-play-note').textContent = 'Could not play this part.'; } }
  finally { button.classList.remove('busy'); }
});
$('ed-cancel').addEventListener('click', closeEditor);
function chips(options) {
  $('ed-suggest').replaceChildren(...options.map(option => {
    const chip = el('button', 'chip', option); chip.type = 'button'; chip.lang = 'gu';
    chip.classList.toggle('chosen', option === $('ed-gu').value);
    chip.onclick = () => {
      clearTimeout(suggestTimer); lookup = heldSave = null;  // your choice stands over an answer still to come
      $('ed-gu').value = option; touched.gu = false; filledFor.gu = $('ed-latin').value.trim();
      describeEdit(); for (const c of $('ed-suggest').children) c.classList.toggle('chosen', c === chip);
    };
    return chip;
  }));
}
function suggest(to) {
  clearTimeout(suggestTimer);
  suggestTimer = setTimeout(() => fillFrom(to), 200);
}
// Ask what the box `to` ("gu" or "latin") should say for what the other one says now, and fill it in unless you typed in
// it. Answers whether anything was found. An answer for text no longer there is dropped, and one on its way is shared.
let lookup = null;  // { to, text, picked, answer }
function fillFrom(to) {
  clearTimeout(suggestTimer);
  if (!sel) return null;
  const source = $(to === 'gu' ? 'ed-latin' : 'ed-gu'), text = source.value.trim(), picked = sel;
  if (!text) { if (to === 'gu') $('ed-suggest').replaceChildren(); return null; }
  if (lookup && lookup.to === to && lookup.text === text && lookup.picked === picked) return lookup.answer;
  const mine = lookup = { to, text, picked, answer: null };
  mine.answer = (async () => {
    try {
      let options = [];
      if (text.length <= RULE_LIMIT) {  // the server reads no further, and would answer for a part
        const response = await fetch(`/api/transliterate?to=${to}&text=${encodeURIComponent(text)}`);
        if (signedOut(response) || !response.ok) return false;
        ({ options } = await response.json());
      }
      if (lookup !== mine || sel !== picked || source.value.trim() !== text) return false;
      if (to === 'gu') {
        // A respelled Gujlish word usually still means the same Gujarati: keep it when the engine agrees, or has no guess.
        const heard = bare(selectedText(false));
        if (!touched.gu) $('ed-gu').value = options.includes(heard) || !options[0] ? heard : options[0];
        chips(options);
        if (options[0]) $('ed-error').textContent = '';  // found after all
      } else if (!touched.latin && options[0]) $('ed-latin').value = options[0];
      if (to === 'gu' || options[0]) filledFor[to] = text;
      describeEdit();
      return Boolean(options[0]);
    } catch { return false; /* suggestions are optional */ }
    finally { if (lookup === mine) lookup = null; }
  })();
  return mine.answer;
}
function describeEdit() {
  const heard = bare(selectedText(false)), correct = $('ed-gu').value.trim(), latin = $('ed-latin').value.trim();
  const heardLatin = current.gujlish_tokens ? bare(selectedText(true)) : '';
  $('ed-effect').textContent = correct && correct !== heard ? `Replaces “${heard}” with “${correct}”`
    : latin && latin !== heardLatin ? `Keeps the Gujarati and changes only the Gujlish spelling to “${latin}”` : '';
}
$('ed-latin').addEventListener('input', () => { heldSave = null; touched.latin = true; describeEdit(); suggest('gu'); });
$('ed-gu').addEventListener('input', () => { heldSave = null; touched.gu = true; $('ed-suggest').replaceChildren(); describeEdit(); suggest('latin'); });
$('editor').addEventListener('submit', e => { e.preventDefault(); saveEdit(); });
// Escape closes an open popover, else folds the pill, else closes the fixer. An open dialog handles its own.
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || $('modal').open) return;
  const open = Object.keys(POPS).find(name => !$(name).hidden);
  if (open) { closePop(open); $(POPS[open]).focus(); }
  else if (islandOpen) { setIsland(false); $('island-tap').focus(); }
  else if (sel) closeEditor(true);
});
// Gujlish saved before the Gujarati for it came waits for that, unless you press Cancel or change something. A word
// picked meanwhile opens once the save is made.
const LOOKUP_MS = 15000;  // as long as a sleeping site takes to answer
let heldSave = null;  // { picked, next, lost }
const saveWaits = () => Boolean(heldSave) && heldSave.picked === sel;
async function saveEdit() {
  const typed = $('ed-latin').value.trim();
  if (touched.gu || !typed || filledFor.gu === typed) { makeEdit(); return; }
  const talk = jobId, mine = heldSave = { picked: sel, next: null, lost: false };
  $('ed-error').textContent = ''; $('ed-effect').textContent = `Finding the Gujarati for “${typed}”…`; watchLeaving();
  const found = await Promise.race([fillFrom('gu'), sleep(LOOKUP_MS)]);
  const stands = heldSave === mine;
  if (stands) heldSave = null;
  watchLeaving();
  if (mine.lost) {
    const reason = `“${typed}” wasn’t saved: the fixer closed before its Gujarati was found.`;
    if (page === 'run' && jobId === talk) notice(reason);
    else logActivity('fail', `Couldn’t save a fix in “${talkName(talk)}”`, talk, reason);
  }
  if (!stands) return;
  if (!found) {
    filledFor.gu = typed; describeEdit();  // saving again saves what the boxes show
    $('ed-error').textContent = 'Couldn’t find the Gujarati for this. Check it, then save again.'; return;
  }
  makeEdit();
  if (!mine.next || sel) return;
  const { seg, start, end, suggestion, line } = mine.next, now = words(current.segments[seg].text);
  const same = now.length === line.length && now.slice(start, end).join(' ') === line.slice(start, end).join(' ');
  if (same) pick(seg, start, end, suggestion);  // else the save moved or changed those words: pick them again
}
function makeEdit() {
  const correct = $('ed-gu').value.trim(), typed = $('ed-latin').value.trim(), heard = selectedText(false);
  // Gujlish filled in for other words isn't sent: the server spells these, and the page shows "…" until then.
  const latin = touched.latin || filledFor.latin === correct ? typed : '';
  if (!correct) { $('ed-error').textContent = 'Type the correct word.'; return; }
  const heardLatin = current.gujlish_tokens ? bare(selectedText(true)) : '';
  if (correct === bare(heard) && (!latin || latin === heardLatin)) { closeEditor(); return; }
  const remember = $('ed-remember').checked, length = text => [...words(text).join(' ')].length;  // as the server counts
  if (Math.max(length(correct), length(latin)) > EDIT_LIMIT) { $('ed-error').textContent = `Keep a fix to ${EDIT_LIMIT} characters.`; return; }
  if (remember && Math.max([...heard].length, length(correct), length(latin)) > RULE_LIMIT) {
    $('ed-error').textContent = `Fixes of up to ${RULE_LIMIT} characters are remembered. Untick Remember to fix a longer passage.`; return;
  }
  makeChange({
    kind: 'fix', segment: sel.seg, start: sel.start, end: sel.end, heard, correct, correct_gujlish: latin,
    everywhere: !$('ed-all-row').hidden && $('ed-all').checked, remember, always: remember && $('ed-always').checked,
    accepted: Boolean(sel.suggestion),
  });
}

// ---- Instant fixes: the page makes each change as the server will (web/fixes.py, make_fix and make_dismissal), shows
// it, and saves it in the background. A change the server refuses goes back, with its reason.
function makeChange(change) {
  const { seg, start } = sel;
  change.id = newId();  // the change's name: what undoes it, and how the server knows it when sent twice
  change.line = current.segments[change.segment].text;  // the line as seen: the server refuses it if its line differs
  if (!changeTalk(current, change)) { closeEditor(); notice(LINE_CHANGED); return; }
  refreshTexts(current);
  closeEditor(); renderView();
  focusWord($('sheet').querySelector(`.words[data-seg="${seg}"] .w[data-i="${start}"]`));
  queueChange(change);
}
// Undo takes back the talk's latest change, then the one before it, however long ago it was made. `undo` in a talk holds
// its latest changes, the last one first in line: what each was, and its lines before it (web/undo.py).
const newId = () => [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, '0')).join('');  // randomUUID needs https
const lastChange = () => (current && current.segments && view !== 'summary' && (current.undo || []).at(-1)) || null;
const changeName = change => change.was === 'dismiss' || change.kind === 'dismiss' ? `“${change.heard}” kept as heard` : `“${change.heard}” → “${change.correct}”`;
function undoLast() {
  const last = lastChange();
  if (!last) return;
  const change = { kind: 'undo', id: last.id, segment: last.segment, was: last.kind, heard: last.heard, correct: last.correct };
  changeTalk(current, change);
  refreshTexts(current);
  if (sel && change.lines.includes(sel.seg)) closeEditor();
  renderView();
  if (!sel) focusWord($('sheet').querySelector(`.words[data-seg="${last.segment}"] .w[data-i="${last.start}"]`));
  queueChange(change);
}
function updateUndo() {
  const last = lastChange();
  $('undo-button').hidden = !last;
  if (last) $('undo-button').title = `Undo ${changeName(last)}`;
}
$('undo-button').addEventListener('click', undoLast);
// Cmd+Z or Ctrl+Z, except where you type: there the browser takes back the typing.
document.addEventListener('keydown', e => {
  if (e.key.toLowerCase() !== 'z' || !(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || e.repeat) return;
  if (page !== 'run' || $('modal').open || !lastChange() || document.activeElement?.closest('input, textarea, select')) return;
  e.preventDefault(); undoLast();
});
function matchPlaces(segments, heard) {  // transcriber.speech.edits.matches: [segment, start] of each, not overlapping
  const key = words(heard).map(wordKey), found = [];
  segments.forEach((segment, number) => {
    const keys = words(segment.text).map(wordKey);
    for (let i = 0; key.length && i + key.length <= keys.length;) {
      if (key.every((part, j) => keys[i + j] === part)) { found.push([number, i]); i += key.length; } else i++;
    }
  });
  return found;
}
function splitEdges(token) {  // transcriber.speech.dictionary.split_edges: [leading punctuation, word, trailing]
  const core = token.replace(EDGE, '');
  if (!core) return ['', token, ''];
  const at = token.indexOf(core);
  return [token.slice(0, at), core, token.slice(at + core.length)];
}
function withEdges(old, now) {  // dictionary.with_edges: new words keep the punctuation around the words they replace
  if (!old.length || !now.length) return [...now];
  const out = [...now];
  out[0] = splitEdges(old[0])[0] + out[0];
  out[out.length - 1] += splitEdges(old[old.length - 1])[2];
  return out;
}
function shiftMarks(segment, start, end, added) {  // dictionary.shift_fixes: marks over the replaced words go
  const moved = added - (end - start);
  for (const field of ['fixes', 'suggestions']) {
    segment[field] = (segment[field] || []).flatMap(item => item.end <= start ? [item]
      : item.start >= end ? [{ ...item, start: item.start + moved, end: item.end + moved }] : []);
  }
}
// Make `change` to `talk` ({ segments, gujlish_tokens }) as the server will, noting the lines it changed in
// change.lines. False when its words (or suggestion) are no longer there. A fix's Gujlish is the typed spelling when it
// has a word for each word, else "…" for each until the server's arrives.
function applyChange(talk, change) {
  const segment = talk.segments[change.segment];
  if (!segment) return false;
  if (change.kind === 'dismiss') {
    const hints = segment.suggestions || [];
    const at = hints.findIndex(hint => hint.start === change.start && hint.end === change.end && hint.rule === change.rule);
    if (at < 0) return false;
    segment.suggestions = hints.filter((_, i) => i !== at);
    change.lines = [change.segment];
    return true;
  }
  const { start, end, heard } = change, tokens = words(segment.text);
  if (!(start >= 0 && start < end && end <= tokens.length) || tokens.slice(start, end).join(' ') !== heard) return false;
  const places = [[change.segment, start]];
  if (change.everywhere) {
    places.push(...matchPlaces(talk.segments, heard).filter(([n, s]) => n !== change.segment || s + end - start <= start || s >= end));
  }
  const now = words(change.correct), typed = words(change.correct_gujlish);
  const latin = typed.length === now.length ? typed : now.map(() => '…');
  places.sort((a, b) => b[0] - a[0] || b[1] - a[1]);  // right to left, so the places before stay where they are
  for (const [number, at] of places) {
    const line = talk.segments[number], old = words(line.text), stop = at + end - start;
    const gujlish = talk.gujlish_tokens && talk.gujlish_tokens[number];
    if (gujlish) gujlish.splice(at, stop - at, ...withEdges(gujlish.slice(at, stop), latin));
    const replacement = withEdges(old.slice(at, stop), now);
    old.splice(at, stop - at, ...replacement);
    line.text = old.join(' ');
    shiftMarks(line, at, stop, replacement.length);
  }
  change.lines = [...new Set(places.map(([number]) => number))]; change.places = places.length;
  return true;
}
// Make `change` to `talk`, a fix, a dismissal or an undo, and keep what it replaced for undo. False when it can't be made.
function changeTalk(talk, change) {
  if (change.kind === 'undo') return takeBack(talk, change);
  const was = copyTalk(talk);
  if (!applyChange(talk, change)) return false;
  const { id, kind, segment, start, end } = change, line = was.segments[segment];
  const hint = kind === 'dismiss' && line.suggestions.find(item => item.start === start && item.end === end && item.rule === change.rule);
  const lines = change.lines.map(number => {
    const { text, fixes, suggestions } = was.segments[number];
    return { segment: number, text, fixes, suggestions, gujlish: was.gujlish_tokens && was.gujlish_tokens[number] };
  });
  talk.undo = [...was.undo, { id, kind, segment, start, heard: words(line.text).slice(start, end).join(' '), correct: hint ? hint.correct : change.correct, lines }];
  return true;
}
// Make an undo: the latest change's lines as they were. False when that change is not the latest here.
function takeBack(talk, change) {
  const last = (talk.undo || []).at(-1);
  if (!last || last.id !== change.id) return false;
  talk.undo = talk.undo.slice(0, -1);
  for (const { segment, text, fixes, suggestions, gujlish } of last.lines) {
    Object.assign(talk.segments[segment], { text, fixes, suggestions });
    if (talk.gujlish_tokens) talk.gujlish_tokens[segment] = gujlish ? [...gujlish] : words(text).map(() => '…');
  }
  change.lines = last.lines.map(line => line.segment);
  return true;
}
// The transcript and Gujlish as one text each (copy and export), as the server writes them, after changes.
function refreshTexts(talk) {
  talk.text = talk.segments.map(segment => (segment.text || '').trim()).filter(Boolean).join(' ') + '\n';
  if (talk.gujlish_tokens) talk.gujlish_text = talk.gujlish_tokens.map(tokens => tokens.join(' ')).filter(Boolean).join(' ') + '\n';
}
function copyTalk(talk) {
  return {
    ...talk, segments: talk.segments.map(segment => ({ ...segment, fixes: segment.fixes || [], suggestions: segment.suggestions || [] })),
    gujlish_tokens: talk.gujlish_tokens && talk.gujlish_tokens.map(tokens => [...tokens]),
    undo: talk.undo || [],
  };
}
const describeChange = (change, reason) => change.kind === 'undo' ? `Couldn’t undo ${changeName(change)}: ${reason}`
  : change.kind === 'dismiss' ? `Couldn’t dismiss the suggestion: ${reason}`
  : `Couldn’t save “${change.heard}” → “${change.correct}”: ${reason}`;
// `talk` as the server gave it becomes the one on screen, with the changes not yet saved on top. A change that no
// longer applies goes, named, unless the server may have it already (sent and not yet answered). An open fixer stays
// unless the words under it changed. Returns what to tell you.
function takeServer(talk) {
  const picked = sel && current ? words(current.segments[sel.seg].text).slice(sel.start, sel.end).join(' ') : null;
  serverTalk = talk;
  if (!talk.segments) { current = talk; return []; }
  current = copyTalk(talk);
  for (const key of STAGE_KEYS) if (starting.has(`${talk.id}:${key}`) && !running(current[key])) current[key] = { ...starting.get(`${talk.id}:${key}`) };
  const box = outbox.get(talk.id), said = [];
  if (box) box.server = talk;
  if (box && box.waiting.length) {
    const unsure = Math.max(box.sending, box.lost), kept = [];
    box.waiting.forEach((change, i) => {
      if (changeTalk(current, change) || i < unsure) kept.push(change);
      else said.push(describeChange(change, 'Its words changed before it was saved.'));
    });
    box.waiting = kept;
    refreshTexts(current); watchLeaving();
  }
  if (picked != null) {
    const line = current.segments[sel.seg];
    if (!line || words(line.text).slice(sel.start, sel.end).join(' ') !== picked) { closeEditor(); said.push(LINE_CHANGED); }
  }
  return said;
}
function pendingChanges() { let count = saveWaits() ? 1 : 0; for (const box of outbox.values()) count += box.waiting.length; return count; }
const pendingFor = id => Boolean(outbox.get(id) && outbox.get(id).waiting.length);
// Changes on their way, or sent with no answer (the server may have saved them): the server's talk can't be shown yet.
const unsureFor = id => Boolean(outbox.get(id) && (outbox.get(id).sending || outbox.get(id).lost));
function saveMark(text) { clearTimeout(noteTimer); $('edit-note').textContent = text; }  // stays until replaced
// A talk's box: `waiting`, its changes not yet acknowledged, oldest first; the first `sending` of them are in the
// request on its way, and the first `lost` were sent with no answer back (the server may have saved them); `server`,
// the server's copy of the talk as last known, shown or not; `timer`, a retry after `wait` ms; `note`, what the last
// saved change says when all are in.
function queueChange(change) {
  const id = jobId;
  if (!outbox.has(id)) outbox.set(id, { id, waiting: [], sending: 0, lost: 0, server: serverTalk, timer: null, wait: 0, note: '' });
  const box = outbox.get(id);
  box.waiting.push(change);
  saveMark('Saving…'); watchLeaving();
  if (!box.sending && !box.timer) sendChanges(box);
}
const SENT = {
  fix: ['kind', 'segment', 'start', 'end', 'heard', 'correct', 'correct_gujlish', 'everywhere', 'remember', 'always', 'line'],
  dismiss: ['kind', 'segment', 'start', 'end', 'rule', 'line'],
  undo: ['kind', 'id'],
};
// Send the talk's oldest waiting changes (at most CHANGES_LIMIT) and take in the answer. A lost answer or a busy
// server keeps them and tries again after 1 s, then 2, 4 and 8, then every 10 s, pausing while you are away.
async function sendChanges(box) {
  box.timer = null;
  // After a lost answer exactly those changes go again, and the server may have saved them already: its lines then
  // read as they will once these are in (the server copy with them made), whether or not the talk is still shown.
  const batch = box.waiting.slice(0, box.lost || CHANGES_LIMIT);
  if (!batch.length) return;
  const expected = box.lost && box.server ? copyTalk(box.server) : null;
  if (expected) for (const change of batch) changeTalk(expected, change);
  box.sending = batch.length; changesEpoch++;
  let response = null, data = {};
  try {
    response = await postJson(`/api/jobs/${box.id}/changes`, {
      changes: batch.map(change => Object.fromEntries(SENT[change.kind].map(key => [key, change[key]]))), ids: batch.map(change => change.id),
    });
    if (response.status === 401) { box.sending = 0; changesEpoch++; }  // kept, and sent with the next change made here
    if (signedOut(response)) return;
    data = await response.json().catch(() => ({}));
  } catch { response = null; }
  box.sending = 0; changesEpoch++;
  const shownTalk = box.id === jobId && serverTalk && serverTalk.id === box.id;
  if (!response || [429, 502, 503, 504].includes(response.status)) {
    // Turned away (429, or the site's own 503 while the Gujlish is written, which says so): nothing saved. No answer,
    // or the gateway's (502, 504, a 503 without the site's message): the server may have saved them.
    if (!response || response.status === 502 || response.status === 504 || (response.status === 503 && !data.error)) box.lost = batch.length;
    box.wait = Math.min(10000, box.wait ? box.wait * 2 : 1000);
    if (shownTalk) saveMark(response && response.status === 503 && data.error ? data.error : 'Not saved yet · trying again');
    box.timer = later(() => sendChanges(box), box.wait);  // while you are away it waits for you (welcomeBack)
    if (!box.lost && pollAfterSave && box.id === jobId) { pollAfterSave = false; pollFailures = 0; poll(); }  // a step running
    return;
  }
  box.wait = 0; box.lost = 0;
  if (expected) pollAfterSave = true;  // what the lost answer would have said: the talk is read again
  const refused = [], saved = new Set(), undone = [];  // [change, reason]; lines read as made by a change found saved
  if (response.ok) {
    const results = data.results || [], lines = new Map((data.lines || []).map(line => [line.segment, line]));
    const same = n => ['text', 'fixes', 'suggestions'].every(key => JSON.stringify(lines.get(n)[key]) === JSON.stringify(expected.segments[n][key]));
    batch.forEach((change, i) => {
      const result = results[i] || { ok: false, error: 'Not saved.' };
      if (result.ok) {
        box.note = savedNote(change, result);
        if (change.kind === 'undo') undone.push(change);
        // The server no longer knows what it undid then, so the answer lacks its lines: the talk is read again.
        if (change.kind === 'undo' && !(change.lines || []).some(n => lines.has(n))) pollAfterSave = true;
      }
      // Its line reads as it would with the change made: saved before. (The answer may leave out its other lines.)
      else if (expected && change.kind !== 'undo' && lines.has(change.segment) && change.lines.every(n => !lines.has(n) || same(n))) {
        box.note = savedNote(change, null);
        for (const n of change.lines) if (!lines.has(n)) saved.add(n);
      } else refused.push([change, result.error]);
    });
    loadDictionary();
  } else if (response.status === 404) {
    outbox.delete(box.id); watchLeaving();
    if (box.id === jobId) { runs = runs.filter(run => run.id !== box.id); dropLink(); select(null); loadRuns(); }
    return;
  } else if (response.status >= 500) {
    box.waiting.splice(0, batch.length);
    const what = `Couldn’t save ${batch.length} ${batch.length === 1 ? 'fix' : 'fixes'}.`;
    if (shownTalk) {  // a failed write may be partial: the talk is read again
      const said = takeServer(serverTalk); renderView();
      notice([`${what} The talk was reloaded.`, ...said].join(' '));
      pollAfterSave = false; pollFailures = 0; poll();
    } else logActivity('fail', `${what.slice(0, -1)} in “${talkName(box.id)}”`, box.id, 'Open the talk to see what was saved.');
    return nextChanges(box, shownTalk);
  } else for (const change of batch) refused.push([change, data.error || 'Could not save this fix.']);
  box.waiting.splice(0, batch.length);
  // Later changes picked in a refused change's lines were made on top of it: they go back with it, and so do the ones
  // after those, picked in their lines (web/fixes.py, apply_change, holds them back so within a batch).
  const held = new Set(refused.flatMap(([change]) => change.lines || [change.segment])), kept = [];
  const gone = new Set(refused.map(([change]) => change.id));
  for (const change of box.waiting) {
    if (change.kind === 'undo' && gone.has(change.id)) continue;  // what it was to undo was never made
    if (change.kind === 'undo' || !held.has(change.segment)) { kept.push(change); continue; }
    gone.add(change.id);
    refused.push([change, HELD_BACK]);
    for (const n of change.lines || [change.segment]) held.add(n);
  }
  box.waiting = kept;
  const told = refused.map(([change, reason]) => describeChange(change, reason));
  if (response.ok && box.server) {  // the server's copy with the answer's lines in, and those found saved
    const talk = copyTalk(box.server);
    for (const change of undone) takeBack(talk, change);
    for (const line of data.lines || []) {
      if (!talk.segments[line.segment]) continue;
      Object.assign(talk.segments[line.segment], { text: line.text, fixes: line.fixes, suggestions: line.suggestions });
      if (talk.gujlish_tokens && line.gujlish) talk.gujlish_tokens[line.segment] = line.gujlish;
    }
    for (const n of saved) {
      talk.segments[n] = { ...expected.segments[n] };
      if (talk.gujlish_tokens) talk.gujlish_tokens[n] = [...expected.gujlish_tokens[n]];
    }
    for (const key of ['undo', 'rev', 'english_stale', 'captions_stale', 'summary_stale']) if (key in data) talk[key] = data[key];
    refreshTexts(talk);
    box.server = talk;
  }
  if (shownTalk) {
    const said = takeServer(box.server || serverTalk);
    renderView();
    if (told.length || said.length) notice([...told, ...said].join(' '));
  } else if (told.length) {  // the notice shows only on the talk's page; anywhere else, the activity log keeps it
    logActivity('fail', `Couldn’t save ${told.length === 1 ? 'a fix' : `${told.length} fixes`} in “${talkName(box.id)}”`, box.id, told.join(' '));
  }
  nextChanges(box, shownTalk);
}
function nextChanges(box, shownTalk) {
  if (box.waiting.length) { if (shownTalk) saveMark('Saving…'); sendChanges(box); }
  else {
    outbox.delete(box.id); watchLeaving();
    if (shownTalk) { if (box.note) note(box.note); else saveMark(''); }
  }
  if (pollAfterSave && box.id === jobId && !unsureFor(box.id)) { pollAfterSave = false; pollFailures = 0; poll(); }
}
const talkName = id => displayName(runs.find(run => run.id === id)) || 'a talk';
function savedNote(change, result) {
  if (change.kind === 'undo') return change.was === 'dismiss' ? 'Undone · the suggestion is back' : `Undone · “${change.heard}” is back`;
  if (change.kind === 'dismiss') return 'Saved · Kept as heard · your dictionary notes this place as one where the fix was wrong';
  const replaced = result ? result.replaced : change.places, remembered = result ? result.remembered : change.remember;
  return `Saved · ${change.accepted ? 'Accepted' : 'Fixed'} ${replaced === 1 ? '1 place' : `${replaced} places`}${remembered ? ' · saved to your dictionary' : ''}`;
}
// Leaving with fixes not yet saved, or recordings not yet sent, asks first. The listener is there only meanwhile (a page
// with one can't be kept for Back in some browsers).
const unfinished = () => pendingChanges() + sendingNow().length + takingBack.size;
function warnBeforeLeaving(event) {
  if (!unfinished()) return;
  event.preventDefault(); event.returnValue = pendingChanges() ? 'Your fixes are still being saved.' : 'Your recordings are still being sent.';
}
function watchLeaving() { window[unfinished() ? 'addEventListener' : 'removeEventListener']('beforeunload', warnBeforeLeaving); }

// ---- The dictionary ----
async function loadDictionary() {
  try {
    const response = await fetch('/api/dictionary');
    if (signedOut(response) || !response.ok) return;
    const data = await response.json();
    const spellings = Object.entries(data.gujlish);
    $('dict-count').textContent = data.corrections.length + spellings.length || '';
    const rows = data.corrections.map(rule => {
      const detail = [rule.heard_gujlish && rule.correct_gujlish ? `${rule.heard_gujlish} → ${rule.correct_gujlish}` : '',
        rule.rejected ? `wrong in ${rule.rejected} place${rule.rejected === 1 ? '' : 's'}` : ''].filter(Boolean).join(' · ');
      return dictionaryRow(`${rule.heard} → ${rule.correct}`, detail, { correction: rule.id }, rule);
    });
    if (!rows.length) rows.push(el('p', 'muted', 'No fixes yet. Double-click a word in a transcript to fix it.'));
    $('dictionary').replaceChildren(...rows);
    $('spellings').hidden = !spellings.length; $('spelling-count').textContent = spellings.length;
    $('spelling-list').replaceChildren(...spellings.map(([gujarati, latin]) => dictionaryRow(`${gujarati} = ${latin}`, '', { gujlish: gujarati })));
  } catch { /* the list refreshes on the next fix */ }
}
function modeButton(rule) {
  const always = rule.mode === 'always';
  const button = el('button', always ? 'mode always' : 'mode', always ? 'Always' : 'Asks'); button.type = 'button';
  button.title = always ? 'Replaced in new transcripts without asking. Click to be asked each time instead.'
    : 'Marked in new transcripts for you to accept or reject. Click to replace it without asking.';
  button.onclick = async () => {
    try { const response = await postJson('/api/dictionary/mode', { correction: rule.id, mode: always ? 'ask' : 'always' }); if (!signedOut(response)) loadDictionary(); } catch { /* retry by clicking again */ }
  };
  return button;
}
function dictionaryRow(text, detail, forget, rule = null) {
  const row = el('div', 'dict-item'), label = el('div');
  const main = el('span', '', text); main.lang = 'gu'; label.append(main);
  if (detail) label.append(el('small', '', detail));
  const remove = el('button', 'forget', '×'); remove.type = 'button';
  remove.title = 'Forget'; remove.setAttribute('aria-label', `Forget ${text}`);
  remove.onclick = async () => {
    if (!await ask(`Forget “${text}”?`, 'Future recordings will no longer get this fix.', [{ label: 'Forget', value: true, kind: 'btn-accent danger' }, { label: 'Keep', value: false }])) return;
    try { const response = await postJson('/api/dictionary/forget', forget); if (!signedOut(response)) loadDictionary(); } catch { /* retry by clicking again */ }
  };
  const actions = el('div', 'dict-actions');
  if (rule) actions.append(modeButton(rule));
  actions.append(remove); row.append(label, actions);
  return row;
}

// ---- A moment's sound: a short clip from where a line starts, cut on the server. One plays at a time ----
let momentAudio = null, momentButton = null, momentTicket = 0;
function stopMoment() {
  momentTicket++;
  if (momentAudio) { momentAudio.pause(); URL.revokeObjectURL(momentAudio.src); momentAudio = null; }
  if (momentButton) { momentButton.classList.remove('busy', 'on'); momentButton = null; }
}
function playButton(id, start, label, report) {
  const button = el('button', 'play', '▶︎'); button.type = 'button';
  button.dataset.key = `${id}@${start}`; button.title = label; button.setAttribute('aria-label', label);
  button.addEventListener('click', e => { e.preventDefault(); playMoment(button, id, start, report); });
  return button;
}
async function playMoment(button, id, start, report) {
  const again = momentButton === button;
  stopMoment();
  if (again) return;  // a second click stops it
  const ticket = momentTicket;
  momentButton = button; button.classList.add('busy');
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(id)}/moment?start=${encodeURIComponent(start)}`);
    if (signedOut(response) || ticket !== momentTicket) return;
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      if (ticket !== momentTicket) return;  // another ▶ was pressed meanwhile
      stopMoment(); report(data.error || 'Could not play this moment.'); return;
    }
    const blob = await response.blob();
    if (ticket !== momentTicket) return;
    momentAudio = new Audio(URL.createObjectURL(blob));
    momentAudio.addEventListener('ended', () => { if (ticket === momentTicket) stopMoment(); });
    momentButton.classList.remove('busy'); momentButton.classList.add('on');
    await momentAudio.play();
  } catch { if (ticket === momentTicket) { stopMoment(); report('Could not play this moment.'); } }
}

// ---- Search: every talk's words (Gujarati, Gujlish, English, summary and name), or a question answered by Gemini from
// the talks. Results are drawn with DOM nodes, never innerHTML: they hold transcripts and a model's answer ----
const search = { mode: 'find', shown: null, loading: false, ticket: 0, abort: null, typing: null, settle: null, retry: null, tries: 0, askTicket: 0, askAbort: null };
const SEARCH_INTRO = {
  find: 'Every talk at once: names, Gujarati, Gujlish, English and summaries. Spelling needn’t be exact: vaat, vat and વાત all find the same word.',
  ask: 'Ask in English, Gujarati or Gujlish. Gemini answers only from the talks, and each point links to its moment.',
};
const ASK_NOTE = 'Sends your question and the passages that best match it (text, not audio) to Google.';
const momentLink = link => typeof link === 'string' && link.startsWith('#talk=') ? link : '#search';
function saveSearch() {
  keep('vaani-search', JSON.stringify({ q: $('search-input').value, mode: search.mode }));
}
function openSearch() {
  if (page !== 'search') {
    back = { id: jobId, page };
    clearTimeout(pollTimer); closeEditor(); jobId = null; current = null; serverTalk = null; sessionStorage.removeItem('asr-job');
    showPage('search');
    if (location.hash !== '#search') history.pushState(null, '', '#search');
    if (search.mode === 'find') runSearch(false);  // the talks may have changed since
  }
  $('search-input').focus(); $('search-input').select();
}
// Back to Search from a moment: the results are as you left them, scrolled where you were.
function returnToSearch() {
  clearTimeout(pollTimer); closeEditor(); jobId = null; current = null; serverTalk = null; sessionStorage.removeItem('asr-job');
  const scroll = searchScroll;
  showPage('search');
  if (search.mode === 'find' && (search.loading || search.shown !== $('search-input').value.trim())) runSearch(false);
  else window.scrollTo(0, scroll);
}
function setMode(mode, run = true) {
  search.mode = mode === 'ask' ? 'ask' : 'find';
  const asking = search.mode === 'ask';
  for (const button of document.querySelectorAll('.seg button[data-mode]')) button.setAttribute('aria-checked', String(button.dataset.mode === search.mode));
  $('search-input').placeholder = asking ? 'Ask about the talks' : 'Words in Gujarati, Gujlish or English';
  $('search-input').enterKeyHint = asking ? 'send' : 'search';
  $('search-input').setAttribute('aria-label', asking ? 'Ask a question about the talks' : 'Search all talks');
  $('search-go').hidden = !asking;
  $('search-results').hidden = asking;
  $('answer').hidden = !asking || !$('answer').childElementCount;
  saveSearch();
  if (asking) { abortSearch(); showAsk(); } else if (run) runSearch(false); else showFound(null);
}
for (const button of document.querySelectorAll('.seg button[data-mode]')) {
  button.addEventListener('click', () => { if (button.dataset.mode !== search.mode) { setMode(button.dataset.mode); $('search-input').focus(); } });
}
function abortSearch() {
  clearTimeout(search.typing); clearTimeout(search.settle); clearTimeout(search.retry);
  if (search.abort) search.abort.abort();
  search.ticket++;
}
// While typing, words only (the last word may be unfinished); once you pause or press Enter, words and meaning.
$('search-input').addEventListener('input', () => {
  saveSearch();
  if (search.mode === 'ask') { showAsk(); return; }
  clearTimeout(search.typing); clearTimeout(search.settle);
  if (!$('search-input').value.trim()) { abortSearch(); showFound(null); return; }
  search.typing = setTimeout(() => runSearch(true), 150);
  search.settle = setTimeout(() => runSearch(false), 800);
});
$('search-form').addEventListener('submit', e => {
  e.preventDefault();
  if (search.mode === 'ask') askTalks(); else runSearch(false);
});
async function runSearch(live, tries = 0) {
  if (!live) { clearTimeout(search.typing); clearTimeout(search.settle); }
  clearTimeout(search.retry);
  const q = $('search-input').value.trim();
  if (search.abort) search.abort.abort();
  if (!q) { search.ticket++; showFound(null); return; }
  const abort = search.abort = new AbortController(), ticket = ++search.ticket;
  const params = new URLSearchParams({ q, live: live ? '1' : '0', meaning: live ? '0' : '1' });
  try {
    const response = await fetch(`/api/search?${params}`, { signal: abort.signal });
    if (signedOut(response) || ticket !== search.ticket) return;
    const data = await response.json().catch(() => ({}));
    if (ticket !== search.ticket) return;
    if (!response.ok) { put($('search-status'), data.error || 'Search did not work. Try again.'); return; }
    showFound(data, q);
    // The index is still being read after the server started: look again, less often as it takes longer, while you
    // are here (leaving the page stops it; coming back to an idle page looks again).
    if (data.state === 'loading') search.retry = later(() => runSearch(live, tries + 1), Math.min(1500 * 2 ** tries, 30000));
  } catch (error) {
    if (error.name !== 'AbortError' && ticket === search.ticket) put($('search-status'), `Could not reach ${SERVER}.`);
  }
}
function showFound(data, q) {
  $('search-foot').textContent = '';
  search.shown = data ? q : null;
  search.loading = Boolean(data && data.state === 'loading');
  if (!data) {
    put($('search-status'), '');
    $('search-results').replaceChildren(el('p', 'search-intro', SEARCH_INTRO.find));
    return;
  }
  const cards = data.talks.map(resultCard);
  if (!cards.length) cards.push(el('p', 'search-intro', data.state === 'loading' ? 'Search is getting ready…' : `Nothing found for “${q}”.`));
  $('search-results').replaceChildren(...cards);
  const total = data.total || data.talks.length, shown = data.talks.length;
  const status = data.state === 'loading' ? 'Getting ready…' : [
    total ? `${total} talk${total === 1 ? '' : 's'}${total > shown ? ` · the best ${shown} shown` : ''}` : '',
    data.meaning === 'on' ? 'words and similar meaning' : data.meaning === 'failed' ? 'words only: meaning search didn’t answer' : '',
    data.indexing ? 'still adding the latest changes' : '',
  ].filter(Boolean).join(' · ');
  put($('search-status'), status);
  if (data.meaning === 'on') $('search-foot').textContent = 'Similar meaning uses Gemini: what you search for is sent to Google.';
}
function resultCard(talk) {
  const card = el('article', 'result');
  const head = el('a', 'result-head'); head.href = `#talk=${encodeURIComponent(talk.id)}`; head.title = 'Open this talk';
  const name = displayName(talk);
  head.append(el('span', 'name', name), el('span', 'sub', [minutes(talk.duration), when(talk.started), talk.title ? talk.name : ''].filter(Boolean).join(' · ')));
  if (talk.name_hit) head.append(el('span', 'hit-label', 'Name matches'));
  card.append(head);
  if (talk.hits.length) {
    const list = el('ul', 'hits');
    list.append(...talk.hits.map(hit => hitRow(talk, hit)));
    card.append(list);
  }
  if (talk.more) card.append(el('p', 'more', `${talk.more} more in this talk`));
  return card;
}
function hitRow(talk, hit) {
  const row = el('li', 'hit'), at = el('div', 'hit-when');
  const chip = el('a', 'time-chip', hit.time || 'Summary'); chip.href = momentLink(hit.link);
  chip.title = hit.time ? 'Open the talk at this line' : 'Open the talk’s summary';
  at.append(chip);
  if (hit.start != null) at.append(playButton(talk.id, hit.start, `Play ${hit.time}`, text => put($('search-status'), text)));
  const body = el('div', 'hit-body');
  const label = hit.kind === 'line' ? '' : hit.label || 'Summary';  // the chip already says Summary for the overview
  const tags = [hit.time || label !== 'Summary' ? label : '', hit.why.length === 1 && hit.why[0] === 'meaning' ? 'Similar meaning' : ''];
  for (const tag of tags.filter(Boolean)) body.append(el('span', 'hit-label', tag));
  const text = el('p', `hit-text ${hit.column}`);
  if (hit.column === 'gu') text.lang = 'gu';
  for (const [piece, marked] of hit.parts) text.append(marked ? el('mark', '', piece) : document.createTextNode(piece));
  body.append(text);
  row.append(at, body);
  return row;
}
// Ask: one question at a time; Enter or the arrow sends it.
function showAsk() {
  if ($('answer').childElementCount) { $('answer').hidden = false; $('search-results').hidden = true; }
  else { $('answer').hidden = true; $('search-results').hidden = false; $('search-results').replaceChildren(el('p', 'search-intro', SEARCH_INTRO.ask)); }
  put($('search-status'), '');
  $('search-foot').textContent = ASK_NOTE;
}
async function askTalks() {
  const question = $('search-input').value.trim();
  if (!question) { $('search-input').focus(); return; }
  if ($('search-go').disabled) return;  // one question at a time: a second Enter would pay for the same answer twice
  if (search.askAbort) search.askAbort.abort();
  const abort = search.askAbort = new AbortController(), ticket = ++search.askTicket, card = $('answer');
  const wait = el('div', 'answer-wait'), spin = el('span', 'spinner'); spin.setAttribute('aria-hidden', 'true');
  wait.append(spin, el('span', '', 'Reading the talks and asking Gemini…'));
  card.replaceChildren(el('p', 'label', question), wait); card.hidden = false; $('search-results').hidden = true;
  $('search-go').disabled = true;
  try {
    const response = await fetch('/api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question }), signal: abort.signal });
    if (signedOut(response) || ticket !== search.askTicket) return;
    const data = await response.json().catch(() => ({}));
    if (ticket !== search.askTicket) return;
    if (!response.ok) { card.replaceChildren(el('p', 'label', question), el('p', 'error', data.error || 'Could not answer just now. Try again.')); return; }
    renderAnswer(question, data);
  } catch (error) {
    if (error.name !== 'AbortError' && ticket === search.askTicket) card.replaceChildren(el('p', 'label', question), el('p', 'error', `Could not reach ${SERVER}.`));
  } finally { if (ticket === search.askTicket) $('search-go').disabled = false; }
}
function citeChip(cite) {
  const chip = el('a', 'cite', String(cite.n)); chip.href = momentLink(cite.link);
  chip.title = [displayName(cite), cite.time].filter(Boolean).join(' · ');
  chip.setAttribute('aria-label', `Source ${cite.n}: ${chip.title}`);
  return chip;
}
function renderAnswer(question, data) {
  const cites = new Map((data.citations || []).map(cite => [cite.n, cite]));
  const text = el('p', 'answer-text');
  if (/[઀-૿]/.test(data.answer || '')) text.lang = 'gu';
  for (const piece of String(data.answer || '').split(/(\[\d+\])/)) {
    const number = piece.match(/^\[(\d+)\]$/);
    if (!number) { if (piece) text.append(piece); continue; }
    const cite = cites.get(Number(number[1]));
    if (cite) text.append(citeChip(cite));
  }
  const parts = [el('p', 'label', question), text];
  if (cites.size) {
    const list = el('ol', 'sources');
    for (const cite of cites.values()) {
      const item = el('li', 'source'), open = el('a', 'source-link'); open.href = momentLink(cite.link);
      open.append(el('span', 'cite', String(cite.n)), el('span', 'source-name', displayName(cite) || 'A talk'));
      item.append(open, el('span', 'source-when', [cite.time, cite.kind === 'line' ? '' : cite.label].filter(Boolean).join(' · ')));
      if (cite.start != null) item.append(playButton(cite.id, cite.start, `Play ${cite.time}`, message => put($('search-status'), message)));
      list.append(item);
    }
    parts.push(list);
  }
  if (data.model) parts.push(el('p', 'small', `Answered by Gemini (${data.model}) from ${data.consulted} passage${data.consulted === 1 ? '' : 's'} of the talks. Open a moment to check before you quote it.`));
  $('answer').replaceChildren(...parts);
}
$('search-btn').addEventListener('click', openSearch);
// "/" opens Search from anywhere, except while typing.
document.addEventListener('keydown', e => {
  if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey || $('modal').open) return;
  const target = e.target;
  if (target.closest && target.closest('input, textarea, select, [contenteditable]')) return;
  e.preventDefault(); openSearch();
});
// Links: #search is the Search page, #talk=…&t=… a moment of a talk (&view=summary its summary). The browser's Back
// button walks back through them.
function openMoment(id, t, summary) {
  if (jobId !== id || page !== 'run') select(id);
  moment = { id, t, summary };
  if (current && current.id === id) showMoment();
}
function route() {
  const hash = location.hash;
  if (hash === '#search') {
    if (page !== 'search') { if (!back) back = { id: null, page: 'home' }; returnToSearch(); }
    return true;
  }
  const args = new URLSearchParams(hash.slice(1)), id = args.get('talk');
  if (!id || !/^[\w-]{1,64}$/.test(id)) return false;
  const t = args.has('t') ? Number(args.get('t')) : null;
  routing = true;
  try { openMoment(id, Number.isFinite(t) && t >= 0 ? t : null, args.get('view') === 'summary'); }
  finally { routing = false; }
  return true;
}
window.addEventListener('hashchange', () => {
  if ($('modal').open) $('modal').close();  // a question about the page you left (Delete this talk?) no longer applies
  if (route() || location.hash) return;
  // No link: a page left by a button (its entry keeps which), or, Back past Search (perhaps several steps at once,
  // from a moment), the page Search was opened from.
  const left = history.state && history.state.page ? history.state : null;
  if (!left && page !== 'search' && !back) return;
  const from = left || back;
  if (!left) back = null;
  if (from && from.id) select(from.id); else if (from && from.page === 'dict') openDictionary(); else select(null);
});
try {
  const saved = JSON.parse(sessionStorage.getItem('vaani-search'));
  if (saved && typeof saved.q === 'string') $('search-input').value = saved.q.slice(0, 500);
  setMode(saved && saved.mode, false);  // searched when the page is opened, not on every visit to the site
} catch { setMode('find', false); }

// Coming back to the tab or window: refresh at once, since nothing re-checks while the page is idle or hidden.
let lastReturn = 0;
function welcomeBack() {
  if (document.hidden || Date.now() - lastReturn < 2000) return;  // switching tabs fires both events
  lastReturn = Date.now(); lastActivity = Date.now(); runsFailures = 0;
  if (napping) { napping = false; $('run-notice').textContent = $('home-notice').textContent = ''; }
  loadRuns(); loadUsage();
  if (jobId) { pollFailures = 0; poll(); }
  for (const box of outbox.values()) if (!box.sending && !box.timer && box.waiting.length) sendChanges(box);  // paused
  if (page === 'search' && search.mode === 'find' && search.loading) runSearch(false);  // it stopped looking while idle
}
document.addEventListener('visibilitychange', welcomeBack);
window.addEventListener('focus', welcomeBack);
// A click or key press counts as being here; after a pause it refreshes at once.
for (const type of ['pointerdown', 'keydown']) {
  document.addEventListener(type, () => { lastActivity = Date.now(); if (napping) welcomeBack(); }, { passive: true });
}
$('legend-list').replaceChildren(...LEGEND.map(([icon, text]) => {
  const item = el('li'), mark = el('i'); mark.innerHTML = ICONS[icon];
  item.append(mark, el('span', '', text));
  return item;
}));
renderActivity();
describeOptions();
loadUsage();
loadDictionary();
// Steps already running or finished when the page opens are not news: the log starts with what changes from here.
// A link to Search or to a moment opens it straight away; otherwise the talk open before a reload comes back.
const linked = route();
loadRuns().then(() => { logReady = true; const saved = sessionStorage.getItem('asr-job'); if (!linked && saved && runs.some(run => run.id === saved)) select(saved); });
