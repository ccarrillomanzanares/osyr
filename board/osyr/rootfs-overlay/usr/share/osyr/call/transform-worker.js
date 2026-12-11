/* Frame encryption glue (plan 5.4; video: VIDEO-CALLS-PLAN 5), a module worker for both transform APIs:
 *  - RTCRtpScriptTransform: onrtctransform, options = {dir: 'send'|'recv', key: {key, salt}, track: 0|1|2}
 *  - createEncodedStreams (older Chrome): the page posts {op:'streams', dir, key, track, readable, writable}.
 * track: 0 the voice (absent = 0, as before), 1 the camera, 2 the screen.
 * Voice frames are sealed and opened by callcrypto.js (FrameSealer / FrameOpener), video frames by videocrypto.js
 * (VideoSealer per track, one VideoOpener for both tracks; its keys derive from the same direction key, so no new key
 * reaches this worker). Nothing leaves in the clear: a frame that cannot be sealed is dropped, one that does not open
 * is dropped (silence or a frozen picture, never noise). The counters go back to the page, which keeps the mic (and
 * a camera) off until frames really pass through here (plan 4.3.1: a browser may expose the API with a transform
 * that never calls the worker).
 * One worker per call, and in it ONE sealer per direction and track, and one opener per direction (voice) and one for
 * video, made from the first keys it gets: a second transform for the same direction and track (a reconnect leg)
 * shares them, so a frame counter never restarts under the same key, and the voice and each video track have their
 * own keys and salts: no nonce is ever shared between them.
 * stats.sizes lists the distinct sealed voice sizes without the header (one value: the padding hides frame sizes);
 * stats.video[t] counts each video track: sent, opened, dropped, keys (key frames), sizes (the distinct padded sizes:
 * every one a bucket of videocrypto.js) and buckets (how many). */
import { FrameSealer, FrameOpener, parseFrameHeader } from './callcrypto.js';
import { VideoSealer, VideoOpener, parseHeaderVideo } from './videocrypto.js';

const stats = { sent: 0, opened: 0, dropped: 0, errors: 0, sizes: [], video: { 1: vstat(), 2: vstat() } };
const boxes = {};                // 'send0' | 'recv0' | 'send1' | 'send2' | 'recvV' -> Promise of the sealer / opener
let dirty = false;

function vstat() { return { sent: 0, opened: 0, dropped: 0, keys: 0, buckets: 0, sizes: [] }; }
function ab(u8) { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); }

function boxFor(dir, t, keyInfo) {
  const id = t ? (dir === 'send' ? 'send' + t : 'recvV') : dir + '0';
  if (!boxes[id]) {
    boxes[id] = !t ? (dir === 'send' ? FrameSealer.create(keyInfo.key, keyInfo.salt) : FrameOpener.create(keyInfo.key, keyInfo.salt))
      : (dir === 'send' ? VideoSealer.create(keyInfo.key, t) : VideoOpener.create(keyInfo.key));
  }
  return boxes[id];
}

function pipe(readable, writable, dir, keyInfo, track) {
  if (dir !== 'send' && dir !== 'recv') return;
  const t = track === 1 || track === 2 ? track : 0;
  const ready = boxFor(dir, t, keyInfo);
  const vs = t ? stats.video[t] : null;
  const ts = new TransformStream({
    async transform(frame, controller) {
      try {
        const box = await ready;
        const data = new Uint8Array(frame.data);
        if (!t) {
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
        } else if (dir === 'send') {
          if (!data.length) { dirty = true; return; }          // an empty frame: nothing to send
          const sealed = await box.seal(data);
          frame.data = ab(sealed);
          vs.sent++; if (!(data[0] & 1)) vs.keys++;
          const plen = data[0] & 1 ? 3 : 10, body = sealed.length - plen - parseHeaderVideo(sealed.subarray(plen), 5).len - 16;
          if (!vs.sizes.includes(body) && vs.sizes.length < 64) { vs.sizes.push(body); vs.buckets = vs.sizes.length; }
          controller.enqueue(frame);
        } else {
          const out = await box.open(data);
          if (out && out.t === t) { frame.data = ab(out.frame); vs.opened++; controller.enqueue(frame); } else vs.dropped++;   // (a frame of the other track on this one: dropped)
        }
      } catch (e) { stats.errors++; if (dir !== 'send') { if (vs) vs.dropped++; else stats.dropped++; } }
      dirty = true;
    },
  });
  readable.pipeThrough(ts).pipeTo(writable).catch(() => {});
}

self.onrtctransform = (event) => {
  const t = event.transformer;
  pipe(t.readable, t.writable, t.options.dir, t.options.key, t.options.track);
};
self.onmessage = (event) => {
  const m = event.data;
  if (m && m.op === 'streams') pipe(m.readable, m.writable, m.dir, m.key, m.track);
};
setInterval(() => { if (dirty) { dirty = false; self.postMessage({ op: 'stats', stats }); } }, 250);
