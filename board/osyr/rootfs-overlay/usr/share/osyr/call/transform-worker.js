/* Frame encryption glue (plan 5.4), a module worker for both transform APIs:
 *  - RTCRtpScriptTransform: onrtctransform, options = {dir: 'send'|'recv', key: {key, salt}}
 *  - createEncodedStreams (older Chrome): the page posts {op:'streams', dir, key, readable, writable}.
 * Frames are sealed and opened by callcrypto.js (FrameSealer / FrameOpener, the byte formats are defined there).
 * Nothing leaves in the clear: a frame that cannot be sealed is dropped, one that does not open is dropped
 * (silence, never noise). The counters go back to the page, which keeps the mic off until frames really pass
 * through here (plan 4.3.1: a browser may expose the API with a transform that never calls the worker).
 * One worker per call, and in it ONE sealer and ONE opener per direction, made from the first keys it gets: a
 * second transform for the same direction shares them, so a frame counter never restarts under the same key.
 * stats.sizes lists the distinct sealed sizes without the header (one value: the padding hides frame sizes). */
import { FrameSealer, FrameOpener, parseFrameHeader } from './callcrypto.js';

const stats = { sent: 0, opened: 0, dropped: 0, errors: 0, sizes: [] };
const boxes = {};                // dir -> Promise of the one FrameSealer / FrameOpener of this call
let dirty = false;

function ab(u8) { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); }

function pipe(readable, writable, dir, keyInfo) {
  if (dir !== 'send' && dir !== 'recv') return;
  if (!boxes[dir]) boxes[dir] = dir === 'send' ? FrameSealer.create(keyInfo.key, keyInfo.salt) : FrameOpener.create(keyInfo.key, keyInfo.salt);
  const ready = boxes[dir];
  const ts = new TransformStream({
    async transform(frame, controller) {
      try {
        const box = await ready;
        const data = new Uint8Array(frame.data);
        if (dir === 'send') {
          const sealed = await box.seal(data);
          frame.data = ab(sealed);
          stats.sent++;
          const body = sealed.length - parseFrameHeader(sealed).len;
          if (!stats.sizes.includes(body) && stats.sizes.length < 8) stats.sizes.push(body);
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
