/* Frame encryption glue (plan 5.4), a module worker for both transform APIs:
 *  - RTCRtpScriptTransform: onrtctransform, options = {dir: 'send'|'recv', key: {key, salt}}
 *  - createEncodedStreams (older Chrome): the page posts {op:'streams', dir, key, readable, writable}.
 * Frames are sealed and opened by callcrypto.js (FrameSealer / FrameOpener, the byte formats are defined there).
 * Nothing leaves in the clear: a frame that cannot be sealed is dropped, one that does not open is dropped
 * (silence, never noise). The counters go back to the page, which keeps the mic off until frames really pass
 * through here (plan 4.3.1: a browser may expose the API with a transform that never calls the worker). */
import { FrameSealer, FrameOpener } from './callcrypto.js';

const stats = { sent: 0, opened: 0, dropped: 0, errors: 0 };
let dirty = false;

function ab(u8) { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); }

function pipe(readable, writable, dir, keyInfo) {
  const ready = dir === 'send' ? FrameSealer.create(keyInfo.key, keyInfo.salt) : FrameOpener.create(keyInfo.key, keyInfo.salt);
  const ts = new TransformStream({
    async transform(frame, controller) {
      try {
        const box = await ready;
        const data = new Uint8Array(frame.data);
        if (dir === 'send') {
          frame.data = ab(await box.seal(data));
          stats.sent++;
          controller.enqueue(frame);
        } else {
          const out = await box.open(data);
          if (out) { frame.data = ab(out); stats.opened++; controller.enqueue(frame); } else stats.dropped++;
        }
      } catch (e) { stats.errors++; if (dir !== 'send') stats.dropped++; }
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
setInterval(() => { if (dirty) { dirty = false; self.postMessage({ op: 'stats', stats }); } }, 250);
