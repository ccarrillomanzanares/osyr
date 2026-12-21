// The other browser's Falken extension: the content script's link to the background (docs/OTHER-BROWSER-PHASE-B.md
// section 1.1). Firefox runs policy.js, then reader.js (the same file as the Falken browser's, package
// falken-browser-ext/src/reader.js, copied in when the extension is packed), then this, in the main frame of http(s)
// pages only (manifest: all_frames false, matches http/https). The page's own scripts see none of it (Xray
// wrappers). It listens to nothing of the page: it answers only the lines its port brings, with reader.js's
// handleLine, as the Falken browser's web extension does (extension.c answer()).
(function () {
  'use strict';
  if (window.top !== window) return;
  const reader = globalThis.__falken;
  if (!reader || typeof reader.handleLine !== 'function') return;
  const NAME = 'falken-reader';
  let wait = 500;

  function onMessage(port, msg) {
    if (!msg || typeof msg !== 'object' || !Number.isInteger(msg.id) || !msg.req || typeof msg.req !== 'object') return;
    let answer;
    try {
      answer = JSON.parse(reader.handleLine(JSON.stringify(msg.req)));
    } catch (e) {
      answer = {ok: false, code: 'PAGE_ERROR', hint: 'The page could not be read.'};
    }
    try { port.postMessage({id: msg.id, answer}); } catch (e) { /* (the port went) */ }
  }

  function link() {
    let port;
    try {
      port = browser.runtime.connect({name: NAME});
    } catch (e) {
      setTimeout(link, wait);
      wait = Math.min(wait * 2, 2000);
      return;
    }
    port.onMessage.addListener(msg => onMessage(port, msg));
    port.onDisconnect.addListener(() => {
      setTimeout(link, wait);
      wait = Math.min(wait * 2, 2000);
    });
  }

  link();
})();
