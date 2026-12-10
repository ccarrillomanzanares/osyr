'use strict';
/* Frame encryption glue (plan 5.4). Runs in a worker for both transform APIs:
 *  - RTCRtpScriptTransform: onrtctransform, options = {dir: 'send'|'recv', key: <keyInfo>}
 *  - createEncodedStreams (older Chrome): the page posts {op:'streams', dir, key, readable, writable}.
 * Nothing leaves in the clear: if a frame cannot be sealed it is dropped, if it cannot be opened it is dropped
 * (silence, never noise). Counters go back to the page.
 * Needs self.OsyrCallCrypto.FrameCrypto: sender(keyInfo).seal(u8) -> Promise<u8>;
 *                                         receiver(keyInfo).open(u8) -> Promise<u8|null>. */
importScripts('callcrypto.js');
const stats = { sent: 0, opened: 0, dropped: 0, errors: 0 };
let dirty = false;

function ab(u8) { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); }

function pipe(readable, writable, dir, keyInfo) {
  const FC = self.OsyrCallCrypto.FrameCrypto;
  const sender = dir === 'send' ? FC.sender(keyInfo) : null;
  const receiver = dir === 'recv' ? FC.receiver(keyInfo) : null;
  const ts = new TransformStream({
    async transform(frame, controller) {
      try {
        const data = new Uint8Array(frame.data);
        if (sender) {
          const out = await sender.seal(data);
          frame.data = ab(out);
          stats.sent++;
          controller.enqueue(frame);
        } else {
          const out = await receiver.open(data);
          if (out) { frame.data = ab(out); stats.opened++; controller.enqueue(frame); }
          else { stats.dropped++; }
        }
      } catch (e) { stats.errors++; if (!sender) stats.dropped++; }
      dirty = true;
    },
  });
  readable.pipeThrough(ts).pipeTo(writable).catch(() => {});
}

self.onrtctransform = (event) => {
  const t = event.transformer;
  pipe(t.readable, t.writable, t.options.dir, t.options.key);
};
self.onmessage = (event) => {
  const m = event.data;
  if (m && m.op === 'streams') pipe(m.readable, m.writable, m.dir, m.key);
};
setInterval(() => { if (dirty) { dirty = false; self.postMessage({ op: 'stats', stats }); } }, 500);
