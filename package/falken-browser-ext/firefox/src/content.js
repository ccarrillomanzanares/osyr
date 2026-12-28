// The other browser's Falken extension: the content script's link to the background (docs/OTHER-BROWSER-PHASE-B.md
// section 1.1). Firefox runs policy.js, then reader.js (the same file as the Falken browser's, package
// falken-browser-ext/src/reader.js, copied in when the extension is packed), then this, in the main frame of http(s)
// pages only, in a tab the background injected (docs/FIREFOX-MAIN-PLAN.md, ruling 3). The page's own scripts see none of it (Xray
// wrappers). It listens to nothing of the page: it answers only the lines its port brings, with reader.js's
// handleLine, as the Falken browser's web extension does (extension.c answer()). It also follows the browser's own
// pagehide and pageshow (trusted only) for a page kept for "back": in the VM (21 Dec 2026, ESR 153) such a page kept
// its port open while frozen, so the tab had two documents, one silent, and every tool on it was refused (NO_HELLO);
// now it lets go of its port while kept, and links again when shown.
(function () {
  'use strict';
  if (window.top !== window) return;
  if (typeof globalThis.__falkenContent === 'function') return;   // (injected twice: the first stays)
  const reader = globalThis.__falken;
  if (!reader || typeof reader.handleLine !== 'function') return;
  const NAME = 'falken-reader';
  let wait = 500;

  // The next animation frame, or 100 ms when none comes (a tab behind draws none), then the next task: after the
  // page's own handlers of the fill's input and change events have run
  function settled() {
    return new Promise(done => {
      let once = false;
      const go = () => { if (!once) { once = true; setTimeout(done, 0); } };
      if (typeof requestAnimationFrame === 'function') {
        try { requestAnimationFrame(go); } catch (e) { /* (none: the timer below) */ }
      }
      setTimeout(go, 100);
    });
  }

  async function onMessage(port, msg) {
    if (!msg || typeof msg !== 'object' || !Number.isInteger(msg.id) || !msg.req || typeof msg.req !== 'object') return;
    let answer;
    try {
      answer = JSON.parse(reader.handleLine(JSON.stringify(msg.req)));
    } catch (e) {
      answer = {ok: false, code: 'PAGE_ERROR', hint: 'The page could not be read.'};
    }
    const fill = msg.req.op === 'autofill';
    // (the vault's password, in an autofill, is not kept in the message once the reader has it: docs section 11.4)
    for (const k of ['password', 'user', 'ticket']) delete msg.req[k];
    if (fill && answer && answer.ok === true) {
      // Did the page keep what was written? Some pages throw a value away that was not typed (docs section 11.2)
      await settled();
      let k = null;
      try { k = JSON.parse(reader.handleLine('{"op":"kept"}')); } catch (e) { k = null; }
      if (!k || k.ok !== true) {
        answer = {ok: false, code: 'NOT_KEPT', hint: 'The page did not keep what was written.',
                  origin: (k && typeof k.origin === 'string') ? k.origin : answer.origin};
      }
    }
    try { port.postMessage({id: msg.id, answer}); } catch (e) { /* (the port went) */ }
  }

  let current = null;   // this document's port, while it has one
  let kept = false;     // kept for "back" (pagehide, persisted): no port then
  let retired = false;  // the background said "bye" (no grant for this tab): no port until it injects again

  function again() {
    if (kept || retired) return;
    setTimeout(link, wait);
    wait = Math.min(wait * 2, 2000);
  }

  function link() {
    if (kept || retired || current) return;
    let port;
    try {
      port = browser.runtime.connect({name: NAME});
    } catch (e) {
      again();
      return;
    }
    current = port;
    port.onMessage.addListener(msg => {
      if (msg && msg.bye === true) {
        retired = true;
        if (current === port) current = null;
        try { port.disconnect(); } catch (e) { /* (gone already) */ }
        return;
      }
      onMessage(port, msg);
    });
    port.onDisconnect.addListener(() => {
      if (current === port) current = null;
      again();
    });
  }

  window.addEventListener('pagehide', e => {
    if (!e.isTrusted || !e.persisted) return;
    kept = true;
    const port = current;
    current = null;
    if (port) { try { port.disconnect(); } catch (e2) { /* (gone already) */ } }
  });
  window.addEventListener('pageshow', e => {
    if (!e.isTrusted || !e.persisted) return;
    kept = false;
    wait = 500;
    link();
  });

  globalThis.__falkenContent = () => {
    retired = false;
    wait = 500;
    link();
  };

  link();
})();
