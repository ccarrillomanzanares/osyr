// The rules of the other browser's Falken extension (docs/OTHER-BROWSER-PHASE-B.md, sections 1.2, 2.1 and 8),
// kept as small pure functions with no browser API in them, so that the build machine tests them with a plain
// JavaScript engine (tests/otherbrowser_b_cases.py). background.js does what they decide.
//
// Who is trusted: the native host (it speaks for the browser's link, which the app asks) is the only source of
// requests; every message of a content script is untrusted input (a compromised content process can use the
// content-script API, section 2.1), and so is a page's address as the page says it. The background's own view of a
// tab (the parent process's tab.url, tab.id) is what decides.
(function (root) {
  'use strict';
  const PROTO = 1;
  const PORT_NAME = 'falken-reader';
  const URL_MAX = 8192;
  const ANSWER_MAX = 1000000;   // characters of one content script answer, as JSON
  const PENDING_PER_PORT = 8;   // requests waiting for one document at once
  const RATE_MAX = 50;          // requests of the host in one second
  const BAD_PER_PORT = 20;      // unasked or broken messages of one document before its port is closed
  const DOCS_MAX = 16;          // documents of one tab
  const TITLE_MAX = 200;
  const TABS_LISTED = 500;
  const INT_MAX = 2147483647;
  const ID_MAX = 9007199254740991;
  // The same rule as the host's (falken-browser-host WEB): http or https, no space, no control character, no
  // backslash, no user name
  const WEB = /^[hH][tT][tT][pP][sS]?:\/\/[^\x00-\x20\x7f\\/?#@]+([/?#][^\x00-\x20\x7f\\]*)?$/;
  const DOC = /^[0-9a-f]{32}$/;
  const CODE = /^[A-Z][A-Z_]{0,39}$/;
  const PAGE_OPS = ['hello', 'url', 'title', 'read', 'find', 'item', 'fill', 'press', 'go', 'login', 'autofill',
                    'revealed', 'back', 'forward', 'reload'];
  const TAB_OPS = ['list', 'switch', 'close', 'create', 'go', 'back', 'forward', 'reload', 'discard'];
  const TAB_NEEDS_TAB = ['switch', 'close', 'go', 'discard'];
  const TAB_MAY_TAKE_TAB = ['back', 'forward', 'reload'];
  const TAB_NEEDS_URL = ['create', 'go'];
  // The vault's fill (docs/OTHER-BROWSER-PHASE-B.md section 11): login carries nothing but its op; autofill exactly
  // these keys, all strings (the vault's FIELD_MAX for the user name and the password)
  const FILL_KEYS = ['op', 'ticket', 'origin', 'user', 'password'];
  const FIELD_MAX = 4096;
  // No content script is declared for any page (docs/FIREFOX-MAIN-PLAN.md, ruling 3): the background injects these,
  // in this order, into one tab only, after a grant of the browser's link (tab and origin) or for the vault's fill at
  // the person's own key
  const INJECT = ['policy.js', 'reader.js', 'content.js'];
  const FILL_OPS = ['hello', 'login', 'autofill'];   // what a fill's injection alone allows
  const FILL_MS = 120000;                            // how long it lasts (the vault gives the person 60 s)
  const TICKET = /^[0-9a-f]{32}$/;

  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const isInt = (v, lo, hi) => typeof v === 'number' && Number.isInteger(v) && v >= lo && v <= hi;
  const keysIn = (o, allowed) => Object.keys(o).every(k => allowed.indexOf(k) >= 0);

  // A string with every lone UTF-16 surrogate replaced by U+FFFD (UTF-8, and so the host, cannot carry one)
  function wellFormed(s) {
    let out = '';
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      if (c >= 0xD800 && c <= 0xDBFF && i + 1 < s.length && s.charCodeAt(i + 1) >= 0xDC00
          && s.charCodeAt(i + 1) <= 0xDFFF) {
        out += s[i] + s[i + 1];
        i++;
      } else {
        out += (c >= 0xD800 && c <= 0xDFFF) ? '\uFFFD' : s[i];
      }
    }
    return out;
  }

  // The first n UTF-16 units of a string, one fewer when the cut would split a pair (an emoji): never half of one
  function cut(s, n) {
    if (s.length <= n) return s;
    const c = s.charCodeAt(n - 1);
    return s.slice(0, (c >= 0xD800 && c <= 0xDBFF) ? n - 1 : n);
  }

  // An address the extension may open: section 8 rule 1 (file:, about:, javascript:, data:, moz-extension:,
  // view-source: and every other scheme refused, whatever the link sent)
  function webAddress(url) {
    return typeof url === 'string' && url.length > 0 && url.length <= URL_MAX && WEB.test(url);
  }

  // The origin of an http(s) address as the parent gives it (tab.url, already normalized by the browser):
  // "scheme://host[:port]", the default port left out; '' for anything else (then nothing matches it).
  function originOf(url) {
    if (!webAddress(url)) return '';
    const m = /^([hH][tT][tT][pP][sS]?):\/\/([^/?#]*)/.exec(url);
    if (!m) return '';
    const scheme = m[1].toLowerCase();
    const auth = m[2];
    let host, port = '';
    if (auth.charAt(0) === '[') {
      const end = auth.indexOf(']');
      if (end < 0) return '';
      host = auth.slice(0, end + 1);
      const rest = auth.slice(end + 1);
      if (rest) {
        if (rest.charAt(0) !== ':') return '';
        port = rest.slice(1);
      }
    } else {
      const at = auth.lastIndexOf(':');
      host = at >= 0 ? auth.slice(0, at) : auth;
      port = at >= 0 ? auth.slice(at + 1) : '';
    }
    if (!host || (port && !/^[0-9]{1,5}$/.test(port))) return '';
    host = host.toLowerCase();
    if (port) {
      const n = Number(port);
      if (n > 65535) return '';
      port = String(n);
      if ((scheme === 'http' && n === 80) || (scheme === 'https' && n === 443)) port = '';
    }
    return scheme + '://' + host + (port ? ':' + port : '');
  }

  // A content script's port: ours (sender.id), the main frame of a tab of a normal window, an http(s) document,
  // with our port's name. Nothing in the message is looked at: only what the browser says of the sender.
  function contentSenderOk(sender, myId, name) {
    if (!isObj(sender) || typeof myId !== 'string' || !myId || sender.id !== myId || name !== PORT_NAME) return false;
    const tab = sender.tab;
    if (!isObj(tab) || !isInt(tab.id, 0, INT_MAX) || tab.incognito !== false) return false;
    if (sender.frameId !== 0) return false;
    return webAddress(sender.url);
  }

  // A request of the host: {kind: 'page'|'tabs', ...} rebuilt with what is known, or {error: CODE}
  function checkHostMessage(msg) {
    if (!isObj(msg) || !isInt(msg.id, 0, ID_MAX)) return {error: 'BAD_REQUEST'};
    const id = msg.id;
    if (own(msg, 'grant')) {
      const g = msg.grant;
      if (!keysIn(msg, ['id', 'grant']) || !isObj(g) || !keysIn(g, ['tab', 'origin', 'fill']) ||
          !isInt(g.tab, 0, INT_MAX) || typeof g.origin !== 'string' || !g.origin || originOf(g.origin) !== g.origin ||
          typeof g.fill !== 'boolean') return {id, error: 'BAD_REQUEST'};
      return {kind: 'grant', id, tab: g.tab, origin: g.origin, fill: g.fill};
    }
    if (own(msg, 'revoke')) {
      const g = msg.revoke;
      if (keysIn(msg, ['id', 'revoke']) && isObj(g) && keysIn(g, ['all']) && g.all === true) {
        return {kind: 'revoke', id, all: true};
      }
      if (!keysIn(msg, ['id', 'revoke']) || !isObj(g) || !keysIn(g, ['tab']) || !isInt(g.tab, 0, INT_MAX)) {
        return {id, error: 'BAD_REQUEST'};
      }
      return {kind: 'revoke', id, tab: g.tab};
    }
    if (own(msg, 'to')) {
      if (!keysIn(msg, ['id', 'to', 'req', 'timeout'])) return {id, error: 'BAD_REQUEST'};
      const to = msg.to, req = msg.req;
      if (!isObj(to) || !keysIn(to, ['tab', 'doc']) || !isInt(to.tab, 0, INT_MAX) || typeof to.doc !== 'string' ||
          !DOC.test(to.doc)) return {id, error: 'BAD_REQUEST'};
      if (!isObj(req) || typeof req.op !== 'string' || PAGE_OPS.indexOf(req.op) < 0) return {id, error: 'UNKNOWN_OP'};
      if (req.op === 'go' && !webAddress(req.url)) return {id, error: 'BAD_ADDRESS'};
      if (!fillShapeOk(req)) return {id, error: 'BAD_REQUEST'};
      const timeout = own(msg, 'timeout') ? msg.timeout : 5;
      if (typeof timeout !== 'number' || !(timeout > 0 && timeout <= 30)) return {id, error: 'BAD_REQUEST'};
      return {kind: 'page', id, tab: to.tab, doc: to.doc, req, timeout};
    }
    if (own(msg, 'tabs')) {
      if (!keysIn(msg, ['id', 'tabs', 'tab', 'url', 'active'])) return {id, error: 'BAD_REQUEST'};
      const op = msg.tabs;
      if (typeof op !== 'string' || TAB_OPS.indexOf(op) < 0) return {id, error: 'UNKNOWN_OP'};
      const out = {kind: 'tabs', id, op};
      if (TAB_NEEDS_TAB.indexOf(op) >= 0 || (TAB_MAY_TAKE_TAB.indexOf(op) >= 0 && own(msg, 'tab'))) {
        if (!isInt(msg.tab, 0, INT_MAX)) return {id, error: 'BAD_REQUEST'};
        out.tab = msg.tab;
      } else if (own(msg, 'tab')) return {id, error: 'BAD_REQUEST'};
      if (TAB_NEEDS_URL.indexOf(op) >= 0) {
        if (!webAddress(msg.url)) return {id, error: 'BAD_ADDRESS'};
        out.url = msg.url;
      } else if (own(msg, 'url')) return {id, error: 'BAD_REQUEST'};
      if (own(msg, 'active')) {
        if (op !== 'create' || typeof msg.active !== 'boolean') return {id, error: 'BAD_REQUEST'};
        out.active = msg.active;
      }
      return out;
    }
    return {id, error: 'UNKNOWN_OP'};
  }

  // The shape of the vault's requests (login, autofill); true for every other op
  function fillShapeOk(req) {
    if (req.op === 'login') return keysIn(req, ['op']);
    if (req.op !== 'autofill') return true;
    if (Object.keys(req).length !== FILL_KEYS.length || !keysIn(req, FILL_KEYS)) return false;
    if (!FILL_KEYS.every(k => typeof req[k] === 'string')) return false;
    if (!TICKET.test(req.ticket) || req.user.length > FIELD_MAX || req.password.length > FIELD_MAX) return false;
    return req.origin.length > 0 && req.origin.length <= 300 && originOf(req.origin) === req.origin;
  }

  // The vault's fill, at the moment it is sent to the document (section 11.2, check 2), from the parent's view only:
  // the tab (tabs.get) is in a normal window, is that window's active tab, and that window is the last focused normal
  // window (windows.getLastFocused; null when it rejected); its address's origin is a web origin, and for autofill the
  // one the vault names. Firefox's own "focused" flag is not asked: the vault's window may be in front. null or a code.
  function fillCheck(req, tab, lastFocused) {
    if (!isObj(req) || (req.op !== 'login' && req.op !== 'autofill')) return null;
    if (!isObj(tab) || !isInt(tab.id, 0, INT_MAX)) return 'PAGE_GONE';
    if (tab.incognito !== false) return 'PRIVATE_WINDOW';
    if (!isObj(lastFocused) || lastFocused.incognito !== false) return 'PRIVATE_WINDOW';
    if (tab.active !== true || !isInt(tab.windowId, 0, INT_MAX) || lastFocused.id !== tab.windowId) return 'NOT_ON_SHOW';
    const origin = originOf(tab.url);
    if (!origin) return 'PAGE_NOT_READABLE';
    if (req.op === 'autofill' && req.origin !== origin) return 'ORIGIN_CHANGED';
    return null;
  }

  // What the background keeps of a request while its answer is awaited: the op and, for the vault's fill, the origin;
  // never the password, the user name or the ticket
  function kept(req) {
    const out = {op: isObj(req) ? req.op : undefined};
    if (isObj(req) && typeof req.origin === 'string') out.origin = req.origin;
    return out;
  }

  // Drops the secret parts of a request object once it is posted (or refused): strings cannot be wiped in
  // JavaScript, so the object holds them no longer than the call
  function dropSecret(req) {
    if (!isObj(req)) return;
    for (const k of ['password', 'user', 'ticket']) {
      if (own(req, k)) delete req[k];
    }
  }

  // A message of a content script: accepted only as the one answer to a request the background sent on that port
  // and still waits for (pending: a Map of the background's own request ids). {ok: true, id, answer} or {ok: false,
  // why}. The caller deletes the id at once, so a second answer is "not_asked".
  function contentAnswer(msg, pending) {
    if (!isObj(msg) || !keysIn(msg, ['id', 'answer'])) return {ok: false, why: 'shape'};
    if (!isInt(msg.id, 0, ID_MAX) || !pending || !pending.has(msg.id)) return {ok: false, why: 'not_asked'};
    if (!isObj(msg.answer)) return {ok: false, why: 'shape'};
    let size;
    try { size = JSON.stringify(msg.answer).length; } catch (e) { return {ok: false, why: 'shape'}; }
    if (size > ANSWER_MAX) return {ok: false, why: 'too_big'};
    return {ok: true, id: msg.id, answer: msg.answer};
  }

  // Whether an answer may go to the host, from the parent's view before the request and after the answer (section
  // 2.1 and section 8 rule 3): the tab still shows the origin it showed when the request was sent, and the answer
  // says that same origin. For login and autofill the request must also name it (the vault's origin). Returns
  // null (it may go) or a refusal code.
  function answerCheck(op, req, before, after, answer) {
    if (!before || !after || before !== after) return 'PAGE_CHANGED';
    if (!isObj(answer) || typeof answer.origin !== 'string' || answer.origin !== before) return 'PAGE_CHANGED';
    if (op === 'autofill' && (!isObj(req) || req.origin !== before)) return 'ORIGIN_CHANGED';
    return null;
  }

  // What a tab is injected for now: the origin of its grant (a Map tab -> {origin}) or of its fill (a Map tab ->
  // {origin, until}); '' when neither (then no content script of the tab is listened to)
  function wantedOrigin(grants, fills, tab, now) {
    const g = grants.get(tab);
    if (g) return g.origin;
    const f = fills.get(tab);
    return f && now < f.until ? f.origin : '';
  }

  // Whether an op may go to a tab that shows this origin: a grant of exactly it (every op; the link decides read or
  // act), or a fill of exactly it (the sign-in form only)
  function pageAllowed(grants, fills, tab, op, origin, now) {
    if (!origin) return false;
    const g = grants.get(tab);
    if (g && g.origin === origin) return true;
    const f = fills.get(tab);
    return !!f && now < f.until && f.origin === origin && FILL_OPS.indexOf(op) >= 0;
  }

  // Whether a request may be sent to a document now: login and autofill only when the parent's origin is the one
  // the vault names (autofill) and the port is the main frame (always, see contentSenderOk); every request only to a
  // tab whose parent address is a web page. null or a refusal code.
  function requestCheck(req, parentOrigin) {
    if (!parentOrigin) return 'PAGE_NOT_READABLE';
    if (req.op === 'autofill' && req.origin !== parentOrigin) return 'ORIGIN_CHANGED';
    return null;
  }

  // The "docs" event the host gets: everything from the background's own view (tab id, the parent's URL, the
  // document ids it gave), never from a content script's message
  function docsEvent(tabId, parentUrl, docIds) {
    const docs = Array.from(docIds || []).filter(d => typeof d === 'string' && DOC.test(d)).slice(0, DOCS_MAX);
    return {event: 'docs', tab: tabId, docs, url: webAddress(parentUrl) ? parentUrl : ''};
  }

  // A new document id: 16 random bytes in hex (bytes: a Uint8Array the caller filled with crypto.getRandomValues)
  function docId(bytes) {
    let s = '';
    for (let i = 0; i < 16; i++) s += (bytes[i] & 255).toString(16).padStart(2, '0');
    return s;
  }

  // A reply to the host for a refusal
  function refusal(id, code) {
    return {id, error: CODE.test(code) ? code : 'PAGE_ERROR'};
  }

  // The tab list the host gets: normal windows only, bounded, titles cut
  function tabList(tabs, focusedWindow) {
    const out = [];
    let current = null;
    for (const t of Array.isArray(tabs) ? tabs : []) {
      if (!isObj(t) || t.incognito !== false || !isInt(t.id, 0, INT_MAX)) continue;
      if (out.length >= TABS_LISTED) break;
      const url = typeof t.url === 'string' ? wellFormed(cut(t.url, URL_MAX)) : '';
      out.push({tab: t.id, window: isInt(t.windowId, 0, INT_MAX) ? t.windowId : -1, index: isInt(t.index, 0, INT_MAX) ?
                t.index : 0, title: typeof t.title === 'string' ? wellFormed(cut(t.title, TITLE_MAX)) : '', url,
                active: t.active === true, discarded: t.discarded === true});
      if (t.active === true && t.windowId === focusedWindow) current = t.id;
    }
    // (one normal window only, and the last focused window resolved to an id that is none of the windows listed: its
    // active tab. focusedWindow null means windows.getLastFocused rejected, which is what Firefox does for an
    // extension without private access when a private window is in front (ESR 153, 21 Dec 2026): no current tab then,
    // so the tools never turn to the tab hidden behind it)
    const windows = new Set(out.map(t => t.window));
    const known = new Set((Array.isArray(tabs) ? tabs : []).filter(isObj).map(t => t.windowId));
    if (current === null && isInt(focusedWindow, -1, INT_MAX) && windows.size === 1 && !known.has(focusedWindow)) {
      const front = out.find(t => t.active);
      if (front) current = front.tab;
    }
    out.sort((a, b) => (a.window - b.window) || (a.index - b.index));
    return {ok: true, tabs: out, current};
  }

  // Whether a checked request of the host counts in the rate gate: all but a page's hello and the tab list, which
  // the application asks at the start of every tool (bounded by the host's requests in flight instead)
  function rateCounted(m) {
    return !(m.kind === 'grant' || m.kind === 'revoke' || (m.kind === 'tabs' && m.op === 'list') || (m.kind === 'page' && isObj(m.req) && m.req.op === 'hello'));
  }

  // A rate gate: at most max events in any second
  function rateGate(max) {
    const times = [];
    return function (now) {
      while (times.length && now - times[0] >= 1000) times.shift();
      if (times.length >= max) return false;
      times.push(now);
      return true;
    };
  }

  // Whether "back" or "forward" has nowhere to go, from what the granted page's document says of the tab's history:
  // [history.length, the Navigation API's number of entries, the current one's index] (HISTORY_CODE). Firefox's
  // tabs.goBack and goForward answer nothing and never reject (ESR 153, ext-tabs.js), so it is asked before them.
  // True only when it is certain: one entry in all; or every entry of the tab is one the page can see (the Navigation
  // API lists only the run of entries of the page's own origin) and the current one is the first (back) or the last
  // (forward). Anything else, another origin somewhere in the history included, is false: the browser is asked.
  function noHistory(view, op) {
    if (!Array.isArray(view) || (op !== 'back' && op !== 'forward')) return false;
    const length = view[0], same = view[1], index = view[2];
    if (!isInt(length, 1, INT_MAX)) return false;
    if (length === 1) return true;
    if (same !== length || !isInt(index, 0, same - 1)) return false;
    return op === 'back' ? index === 0 : index === same - 1;
  }

  // What the page is asked for that (run as a content script: its own view, out of the page's scripts' reach)
  const HISTORY_CODE = '(() => { let n = null, i = null; try { n = window.navigation.entries().length; ' +
                       'i = window.navigation.currentEntry.index; } catch (e) { n = i = null; } ' +
                       'return [window.history.length, n, i]; })()';

  root.FalkenRules = Object.freeze({
    PROTO, PORT_NAME, ANSWER_MAX, PENDING_PER_PORT, RATE_MAX, BAD_PER_PORT, DOCS_MAX,
    webAddress, originOf, contentSenderOk, checkHostMessage, contentAnswer, answerCheck, requestCheck, docsEvent,
    docId, refusal, tabList, rateGate, rateCounted, wellFormed, cut, fillShapeOk, fillCheck, kept, dropSecret,
    INJECT, FILL_OPS, FILL_MS, wantedOrigin, pageAllowed, noHistory, HISTORY_CODE,
  });
})(globalThis);
