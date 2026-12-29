// The other browser's Falken extension: its background (docs/OTHER-BROWSER-PHASE-B.md, sections 1.1, 1.2, 2.1,
// 2.3 and 8). It keeps one native port to falken-browser-host (Firefox starts the host; the host connects to the
// browser's link) and one runtime.Port per document of a web page (the content script, reader.js, connects).
//
// What it trusts: the host's requests (checked again here: rules.js checkHostMessage, http(s) only for create and
// go); the browser's own view of a tab (tabs.get: its id, the parent process's URL). What it does not trust:
// anything a content script sends (rules.js contentAnswer: only the one answer to a request it sent on that port,
// within the time, bounded); it sends the host nothing on a content script's initiative but the "docs" event,
// filled from its own view. No other extension can reach it: there is no runtime.onMessageExternal and no
// externally_connectable in the manifest, and runtime.onConnect takes only our own content scripts' ports
// (sender.id). It keeps nothing in storage. It is not allowed in private windows (manifest "incognito").
// No page has a content script of ours until the browser's link says so (docs/FIREFOX-MAIN-PLAN.md, rulings 3 and 4):
// {"grant": {tab, origin, fill}} injects the reader into that tab's top document (again after each load of the same
// origin); {"revoke": {tab}}, a load of another origin (said to the link as a "nav" event), or for a fill the end of
// the fill, retire it: its ports are told "bye" and dropped, and nothing of the tab is listened to any more.
// The vault's fill (login, autofill; section 11): sent to a document only when its tab is, in the parent's view, the
// active tab of the last focused normal window and shows the origin the vault names (rules.js fillCheck); the password
// is dropped from the request object once posted or refused, and never kept for the answer (rules.js kept).
//
// The logic is in rules.js (tested on the build machine); this file only wires it to the browser's API.
'use strict';
const R = globalThis.FalkenRules;
const HOST = 'org.osyr.falken_browser';
const RETRY_FIRST = 500, RETRY_MAX = 2000;
const HISTORY_WAIT = 1500;   // ms a page is given to say its history before the browser is asked to go all the same
const READER_WAIT = 4000;    // ms from a grant's start the reader is waited for (the link gives a grant 5 s)

let native = null;
let retry = RETRY_FIRST;
const hostRate = R.rateGate(R.RATE_MAX);
// tab id -> Map(doc id -> {port, pending: Map(local id -> {hostId, op, req, before, timer}), bad})
const tabsDocs = new Map();
const grants = new Map();   // tab id -> {origin}: the link's grants
const fills = new Map();    // tab id -> {origin, until}: injected only for the vault's fill
const loads = new Map();    // tab id -> top documents committed in it since this background started
const lastDoc = new Map();  // tab id -> {doc, load}: the reader of the document it was let go of with (retire)
let localNext = 1;

const sleep = ms => new Promise(done => setTimeout(done, ms));
const wanted = tabId => R.wantedOrigin(grants, fills, tabId, Date.now());

// The reader into the tab's top document: once (a document already injected only links again)
async function inject(tabId) {
  const [there] = await browser.tabs.executeScript(tabId, {
    code: "typeof globalThis.__falkenContent === 'function' && (globalThis.__falkenContent(), true)",
    runAt: 'document_idle'});
  if (there === true) return;
  for (const file of R.INJECT) await browser.tabs.executeScript(tabId, {file, runAt: 'document_idle'});
}

// The tab's reader is let go of: every port told and dropped, its requests answered, its documents said gone
function retire(tabId) {
  grants.delete(tabId);
  fills.delete(tabId);
  const docs = tabsDocs.get(tabId);
  if (!docs) return;
  tabsDocs.delete(tabId);
  // (the same document, injected again, keeps its id, so that the numbers of a read of it still name it: a grant that
  // ran out between a read and a follow said "the page changed" of a page that had not, VM, 29 Dec 2026. Only with no
  // other document committed in the tab meanwhile: the browser's own count, nothing a page says)
  if (docs.size === 1) {
    const [[doc, entry]] = docs;
    lastDoc.set(tabId, {doc, load: entry.load});
  }
  for (const entry of docs.values()) {
    for (const p of entry.pending.values()) {
      clearTimeout(p.timer);
      toHost(R.refusal(p.hostId, p.op === 'autofill' ? 'FILL_UNKNOWN' : 'PAGE_GONE'));
    }
    entry.pending.clear();
    try { entry.port.postMessage({bye: true}); } catch (e) { /* (gone already) */ }
    try { entry.port.disconnect(); } catch (e) { /* (gone already) */ }
  }
  sendDocs(tabId);
}

async function grantRequest(m) {
  const until = Date.now() + READER_WAIT;
  let tab;
  try { tab = await normalTab(m.tab); } catch (e) { return {ok: false, code: 'PAGE_GONE'}; }
  if (R.originOf(tab.url) !== m.origin) return {ok: false, code: 'ORIGIN_CHANGED'};
  if (m.fill) fills.set(m.tab, {origin: m.origin, until: Date.now() + R.FILL_MS});
  else grants.set(m.tab, {origin: m.origin});
  try {
    await inject(m.tab);
  } catch (e) {
    // (the PDF viewer, an error page, a page Firefox keeps from extensions)
    retire(m.tab);
    return {ok: false, code: 'PAGE_NOT_READABLE'};
  }
  // (a slow machine takes its time to link the new content script: the grant's answer is what the first read waits
  // for; counted from the grant's start, so that a slow injection never pushes it past the link's wait)
  while (!tabsDocs.has(m.tab) && Date.now() < until) await sleep(50);
  const docs = tabsDocs.get(m.tab);
  return {ok: true, docs: docs ? Array.from(docs.keys()) : []};
}

function newDoc() {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  return R.docId(b);
}

function toHost(msg) {
  if (!native) return;
  try { native.postMessage(msg); } catch (e) { /* (the port went: onDisconnect connects again) */ }
}

async function parentOrigin(tabId) {
  try {
    const t = await browser.tabs.get(tabId);
    if (!t || t.incognito !== false) return '';
    return R.originOf(t.url);
  } catch (e) {
    return '';
  }
}

async function sendDocs(tabId) {
  const docs = tabsDocs.get(tabId);
  let url = '';
  try { url = (await browser.tabs.get(tabId)).url; } catch (e) { url = ''; }
  toHost(R.docsEvent(tabId, url, docs ? docs.keys() : []));
}

// --- the content scripts' ports ---------------------------------------------------------------------------------

browser.runtime.onConnect.addListener(port => {
  if (!R.contentSenderOk(port.sender, browser.runtime.id, port.name)) {
    port.disconnect();
    return;
  }
  const tabId = port.sender.tab.id;
  if (!wanted(tabId) || R.originOf(port.sender.url) !== wanted(tabId)) {
    try { port.postMessage({bye: true}); } catch (e) { /* (gone already) */ }
    port.disconnect();
    return;
  }
  let docs = tabsDocs.get(tabId);
  if (!docs) {
    docs = new Map();
    tabsDocs.set(tabId, docs);
  }
  if (docs.size >= R.DOCS_MAX) {
    port.disconnect();
    return;
  }
  const load = loads.get(tabId) || 0;
  const last = lastDoc.get(tabId);
  lastDoc.delete(tabId);
  const doc = last && !docs.size && last.load === load ? last.doc : newDoc();
  const entry = {port, pending: new Map(), bad: 0, load};
  docs.set(doc, entry);
  port.onMessage.addListener(msg => onContent(tabId, doc, entry, msg));
  port.onDisconnect.addListener(() => {
    for (const p of entry.pending.values()) {
      clearTimeout(p.timer);
      // (an autofill already posted to the document: it may have been filled before it went, section 11.2 step 6)
      toHost(R.refusal(p.hostId, p.op === 'autofill' ? 'FILL_UNKNOWN' : 'PAGE_GONE'));
    }
    entry.pending.clear();
    const d = tabsDocs.get(tabId);
    if (d && d.get(doc) === entry) {
      d.delete(doc);
      if (!d.size) tabsDocs.delete(tabId);
    }
    sendDocs(tabId);
  });
  sendDocs(tabId);
});

async function onContent(tabId, doc, entry, msg) {
  const got = R.contentAnswer(msg, entry.pending);
  if (!got.ok) {
    entry.bad += 1;
    if (entry.bad > R.BAD_PER_PORT) entry.port.disconnect();
    return;
  }
  const p = entry.pending.get(got.id);
  entry.pending.delete(got.id);
  clearTimeout(p.timer);
  // (bound to the parent's view twice: the origin the tab showed when the request went, and the one it shows now)
  const after = await parentOrigin(tabId);
  const why = R.answerCheck(p.op, p.req, p.before, after, got.answer);
  // (an autofill the page says it did, refused only because the tab moved meanwhile: filled, but not trusted)
  const filled = p.op === 'autofill' && typeof got.answer === 'object' && got.answer !== null && got.answer.ok === true;
  toHost(why ? R.refusal(p.hostId, filled ? 'FILL_UNKNOWN' : why) : {id: p.hostId, answer: got.answer});
  // (a fill's injection ends with the fill: it grants nothing)
  if (p.op === 'autofill' && !grants.has(tabId)) retire(tabId);
}

// --- the host's requests ------------------------------------------------------------------------------------------

async function onHost(msg) {
  const m = R.checkHostMessage(msg);
  if (m.error) {
    if (typeof m.id === 'number') toHost(R.refusal(m.id, m.error));
    if (msg && typeof msg === 'object') R.dropSecret(msg.req);   // (a refused autofill: its password goes too)
    return;
  }
  if (R.rateCounted(m) && !hostRate(Date.now())) {
    toHost(R.refusal(m.id, 'BUSY'));
    R.dropSecret(m.req);
    return;
  }
  if (m.kind === 'page') return pageRequest(m);
  if (m.kind === 'grant') {
    return grantRequest(m).then(answer => toHost({id: m.id, answer}),
                                () => toHost(R.refusal(m.id, 'TAB_FAILED')));
  }
  if (m.kind === 'revoke') {
    if (m.all) for (const tabId of new Set([...grants.keys(), ...fills.keys(), ...tabsDocs.keys()])) retire(tabId);
    else retire(m.tab);
    return toHost({id: m.id, answer: {ok: true}});
  }
  return tabRequest(m).then(answer => toHost({id: m.id, answer}),
                            () => toHost(R.refusal(m.id, 'TAB_FAILED')));
}

async function pageRequest(m) {
  // (the vault's password, in an autofill, is dropped from the request object whatever happens: dropSecret)
  try {
    await sendToPage(m);
  } finally {
    R.dropSecret(m.req);
  }
}

// The vault's fill (login, autofill): the parent's view of the tab now, section 11.2 check 2 (rules.js fillCheck)
async function fillView(m) {
  if (m.req.op !== 'login' && m.req.op !== 'autofill') return null;
  let tab = null, last = null;
  try { tab = await browser.tabs.get(m.tab); } catch (e) { tab = null; }
  try { last = await browser.windows.getLastFocused({windowTypes: ['normal']}); } catch (e) { last = null; }
  return R.fillCheck(m.req, tab, last);
}

async function sendToPage(m) {
  const docs = tabsDocs.get(m.tab);
  const entry = docs && docs.get(m.doc);
  if (!entry) return toHost(R.refusal(m.id, 'PAGE_GONE'));
  if (entry.pending.size >= R.PENDING_PER_PORT) return toHost(R.refusal(m.id, 'BUSY'));
  const before = await parentOrigin(m.tab);
  const why = R.requestCheck(m.req, before) || await fillView(m) ||
    (R.pageAllowed(grants, fills, m.tab, m.req.op, before, Date.now()) ? null : 'NOT_GRANTED');
  if (why) return toHost(R.refusal(m.id, why));
  if (docs.get(m.doc) !== entry) return toHost(R.refusal(m.id, 'PAGE_GONE'));
  const local = localNext++;
  const timer = setTimeout(() => entry.pending.delete(local), m.timeout * 1000 + 500);
  // (kept for the answer: its op and origin only, never the password: rules.js kept)
  entry.pending.set(local, {hostId: m.id, op: m.req.op, req: R.kept(m.req), before, timer});
  try {
    entry.port.postMessage({id: local, req: m.req});
  } catch (e) {
    clearTimeout(timer);
    entry.pending.delete(local);
    toHost(R.refusal(m.id, 'PAGE_GONE'));
  }
}

async function normalTab(tabId) {
  const t = await browser.tabs.get(tabId);
  if (!t || t.incognito !== false) throw new Error('no such tab');
  return t;
}

// Whether the tab has certainly nothing to go back or forward to (rules.js noHistory). Only a tab the reader may be
// in is asked (a grant or a fill of the origin it shows); no answer in time, or none at all, is "cannot tell"
async function nothingThere(tab, op) {
  const origin = wanted(tab.id);
  if (!origin || R.originOf(tab.url) !== origin || tab.discarded === true) return false;
  let timer = null;
  try {
    const got = await Promise.race([
      browser.tabs.executeScript(tab.id, {code: R.HISTORY_CODE, runAt: 'document_start'}),
      new Promise(done => { timer = setTimeout(done, HISTORY_WAIT, null); })]);
    return !!got && R.noHistory(got[0], op);
  } catch (e) {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

async function tabRequest(m) {
  switch (m.op) {
    case 'list': {
      const all = await browser.tabs.query({});
      // (null: getLastFocused rejected, a private window in front; -1: it resolved without a usable id)
      let focused = null;
      try {
        const w = await browser.windows.getLastFocused({windowTypes: ['normal']});
        focused = w && Number.isInteger(w.id) && w.id >= 0 ? w.id : -1;
      } catch (e) { focused = null; }
      return R.tabList(all, focused);
    }
    case 'switch': {
      const t = await normalTab(m.tab);
      await browser.tabs.update(t.id, {active: true});
      try { await browser.windows.update(t.windowId, {focused: true}); } catch (e) { /* (sway may refuse: said by the tab) */ }
      // (Firefox refuses every change of tab while a window-modal dialog of its own is open, without an error: the
      // answer says what Firefox says of the tab afterwards)
      let now = null;
      try { now = await browser.tabs.get(t.id); } catch (e) { /* (gone: not active) */ }
      return {ok: true, active: !!(now && now.active === true)};
    }
    case 'close':
      await normalTab(m.tab);
      await browser.tabs.remove(m.tab);
      return {ok: true};
    case 'create': {
      // (rules.js checked the address again: http(s) only, section 8 rule 1)
      if (!R.webAddress(m.url)) return {ok: false, code: 'BAD_ADDRESS'};
      const t = await browser.tabs.create({url: m.url, active: m.active !== false});
      if (m.active === false) return {ok: true, tab: t.id};
      if (t.active === true) return {ok: true, tab: t.id, active: true};
      // (Firefox refuses every change of tab while a window-modal dialog is open over the window: in the VM, ESR 153,
      // 21 Dec 2026, its "Welcome to Firefox" notice on a new profile, now kept away by the policies; a tab created
      // "active" then stays behind the one on show. Asked once more, and the answer says what Firefox says of it a
      // moment later, so that the application never reads another tab)
      try { await browser.tabs.update(t.id, {active: true}); } catch (e) { /* (said below) */ }
      await new Promise(done => setTimeout(done, 300));
      let now = null;
      try { now = await browser.tabs.get(t.id); } catch (e) { /* (gone: not active) */ }
      return {ok: true, tab: t.id, active: !!(now && now.active === true)};
    }
    case 'go':
      if (!R.webAddress(m.url)) return {ok: false, code: 'BAD_ADDRESS'};
      await normalTab(m.tab);
      await browser.tabs.update(m.tab, {url: m.url});
      return {ok: true};
    case 'back':
    case 'forward':
    case 'reload': {
      const id = m.tab !== undefined ? m.tab : (await browser.tabs.query({active: true, lastFocusedWindow: true}))[0].id;
      const tab = await normalTab(id);
      if (m.op === 'reload') {
        await browser.tabs.reload(id);
        return {ok: true};
      }
      // (nothing to go back or forward to is said as such, so that the application tells it from a failure and does
      // not wait for a page that will never come: goBack and goForward themselves say nothing of it)
      if (await nothingThere(tab, m.op)) return {ok: false, code: 'NO_HISTORY'};
      try {
        if (m.op === 'back') await browser.tabs.goBack(id);
        else await browser.tabs.goForward(id);
      } catch (e) {
        return {ok: false, code: 'NO_HISTORY'};
      }
      return {ok: true};
    }
    case 'discard':
      await normalTab(m.tab);
      await browser.tabs.discard(m.tab);
      return {ok: true};
  }
  return {ok: false, code: 'UNKNOWN_OP'};
}

// --- the native port ---------------------------------------------------------------------------------------------

function connectHost() {
  let port;
  try {
    port = browser.runtime.connectNative(HOST);
  } catch (e) {
    setTimeout(connectHost, retry);
    retry = Math.min(retry * 2, RETRY_MAX);
    return;
  }
  native = port;
  port.onMessage.addListener(msg => { onHost(msg); });
  port.onDisconnect.addListener(() => {
    if (native === port) native = null;
    // (the link's grants went with the host: the pages the reader was put into go too)
    for (const tabId of new Set([...grants.keys(), ...fills.keys(), ...tabsDocs.keys()])) retire(tabId);
    setTimeout(connectHost, retry);
    retry = Math.min(retry * 2, RETRY_MAX);
  });
  toHost({hello: 'falken-browser', proto: R.PROTO, version: browser.runtime.getManifest().version});
  retry = RETRY_FIRST;
  for (const tabId of tabsDocs.keys()) sendDocs(tabId);
}

browser.tabs.onRemoved.addListener(tabId => {
  grants.delete(tabId);
  fills.delete(tabId);
  loads.delete(tabId);
  lastDoc.delete(tabId);
  if (tabsDocs.delete(tabId)) toHost(R.docsEvent(tabId, '', []));
});

// Every load of a tab's top document, as the browser itself sees it (redirects, back and forward, a script's own
// navigation): another origin ends what the tab was injected for, and the link is told; the same origin is injected
// again (a new document has no reader)
browser.webNavigation.onCommitted.addListener(d => {
  if (d.frameId !== 0) return;
  loads.set(d.tabId, (loads.get(d.tabId) || 0) + 1);
  if (!(grants.has(d.tabId) || fills.has(d.tabId))) return;
  const g = grants.get(d.tabId) || fills.get(d.tabId);
  if (R.originOf(d.url) === g.origin) return;
  toHost({event: 'nav', tab: d.tabId, url: R.webAddress(d.url) ? d.url : ''});
  retire(d.tabId);
});
browser.webNavigation.onDOMContentLoaded.addListener(d => {
  if (d.frameId !== 0 || !wanted(d.tabId) || R.originOf(d.url) !== wanted(d.tabId)) return;
  inject(d.tabId).catch(() => { /* (a page Firefox keeps from extensions: asked, it has no document) */ });
});

connectHost();
