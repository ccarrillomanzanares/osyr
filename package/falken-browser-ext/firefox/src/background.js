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
// The vault's fill (login, autofill; section 11): sent to a document only when its tab is, in the parent's view, the
// active tab of the last focused normal window and shows the origin the vault names (rules.js fillCheck); the password
// is dropped from the request object once posted or refused, and never kept for the answer (rules.js kept).
//
// The logic is in rules.js (tested on the build machine); this file only wires it to the browser's API.
'use strict';
const R = globalThis.FalkenRules;
const HOST = 'org.osyr.falken_browser';
const RETRY_FIRST = 500, RETRY_MAX = 2000;

let native = null;
let retry = RETRY_FIRST;
const hostRate = R.rateGate(R.RATE_MAX);
// tab id -> Map(doc id -> {port, pending: Map(local id -> {hostId, op, req, before, timer}), bad})
const tabsDocs = new Map();
let localNext = 1;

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
  let docs = tabsDocs.get(tabId);
  if (!docs) {
    docs = new Map();
    tabsDocs.set(tabId, docs);
  }
  if (docs.size >= R.DOCS_MAX) {
    port.disconnect();
    return;
  }
  const doc = newDoc();
  const entry = {port, pending: new Map(), bad: 0};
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
  const why = R.requestCheck(m.req, before) || await fillView(m);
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
      await normalTab(id);
      if (m.op === 'reload') {
        await browser.tabs.reload(id);
        return {ok: true};
      }
      // (the tab is there, a normal window's: a refusal here is nothing to go back or forward to, said as such so
      // that the application tells it from a failure)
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
    setTimeout(connectHost, retry);
    retry = Math.min(retry * 2, RETRY_MAX);
  });
  toHost({hello: 'falken-browser', proto: R.PROTO, version: browser.runtime.getManifest().version});
  retry = RETRY_FIRST;
  for (const tabId of tabsDocs.keys()) sendDocs(tabId);
}

browser.tabs.onRemoved.addListener(tabId => {
  if (tabsDocs.delete(tabId)) toHost(R.docsEvent(tabId, '', []));
});

connectHost();
