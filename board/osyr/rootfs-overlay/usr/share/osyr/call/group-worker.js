/* Frame encryption for GROUP calls (docs/GROUP-CALLS-PLAN.md 5.2 step 5 and 5.3), a module worker for every
 * connection of one member: ONE GroupSealer (one counter) for all outgoing transforms of the mesh and ONE GroupOpener
 * that picks the sender key from the frame's KID. The page (group.js) feeds it the keys GroupMember holds:
 *   {op:'send-key', epoch, K}        the epoch now being sent; older receive keys die KEEP_OLD_MS later
 *   {op:'open-key', slot, epoch, K}  a member's sender key of an epoch
 *   {op:'forget', slot}              a member left or was removed: its keys go at once
 *   {op:'hold'}                      a member left or was removed: send NOTHING until the next send-key (the old
 *                                    key never seals again, review G4.2); frames dropped meanwhile count in `held`
 *   {op:'streams', dir, conn, readable, writable}   createEncodedStreams (older Chrome)
 * RTCRtpScriptTransform options: {dir:'send'|'recv', conn, track, pos}. conn is the page's id of the connection
 * (per-connection guard: frames seen per connection).
 * Video (docs/VIDEO-CALLS-PLAN.md 5.1-5.4, forwarder only): track 1 = the camera, 2 = the screen (absent = the voice).
 * ONE GroupVideoSealer per track for the whole call (kept across reconnect legs, like the voice's sealer: a counter
 * never restarts under the same key), keyed from the same epoch sender key K as the voice ("osyr-group track key v1",
 * videocrypto.js) at the same send-key; ONE GroupVideoOpener for every sender, track and epoch, fed by the same
 * open-key, retired and forgotten with the voice keys. hold stops video too. A received video frame is opened by its
 * KID alone and must be of the position's track; stats.vpos["conn:pos"] = {slot, n} says whose frames a receive
 * position carries (the page names the tile from it), stats.video[t] counts each track (sent, opened, dropped, held,
 * keys, sizes: every one a bucket of videocrypto.js), stats.vslots[slot] = {1: n, 2: n} the frames opened per sender. Before the first send key a frame is dropped (never sent in the clear); a frame
 * that does not open is dropped (silence, never noise). stats.sizes lists the distinct sealed sizes without the
 * header (one value: the padding to 64 hides frame sizes). A frame that would not fit one pad unit (an encoder that
 * ignored CBR) is dropped and counted in `oversize`, never sent bigger (review G4.10). */
import { GroupSealer, GroupOpener, KEEP_OLD_MS, GROUP_PAD } from './groupcrypto.js';
import { parseFrameHeader } from './callcrypto.js';
import { GroupVideoSealer, GroupVideoOpener, parseHeaderVideo } from './videocrypto.js';

export const state = { sealer: null, opener: new GroupOpener(), slot: null, held: false, vsealers: {}, vopener: new GroupVideoOpener() };
const stats = { sent: 0, opened: 0, dropped: 0, errors: 0, held: 0, oversize: 0, sizes: [], conns: {}, slots: {},
  video: { 1: vstat(), 2: vstat() }, vpos: {}, vslots: {} };
let dirty = false, keyChain = Promise.resolve();

function vstat() { return { sent: 0, opened: 0, dropped: 0, held: 0, keys: 0, buckets: 0, sizes: [] }; }
function ab(u8) { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); }
const conn = (id) => (stats.conns[id] = stats.conns[id] || { sent: 0, seen: 0 });

function pipe(readable, writable, dir, id, track, pos) {
  if (dir !== 'send' && dir !== 'recv') return;
  if (track === 1 || track === 2) return pipeVideo(readable, writable, dir, id, track, pos);
  const ts = new TransformStream({
    async transform(frame, controller) {
      try {
        await keyChain;
        const data = new Uint8Array(frame.data);
        if (dir === 'send') {
          if (!state.sealer || state.sealer.epoch === null) { dirty = true; return; }   // no key yet: nothing leaves
          if (state.held) { stats.held++; dirty = true; return; }
          if (data.length + 2 > GROUP_PAD) { stats.oversize++; dirty = true; return; }
          const sealed = await state.sealer.seal(data);
          frame.data = ab(sealed);
          stats.sent++; conn(id).sent++;
          const body = sealed.length - parseFrameHeader(sealed).len;
          if (!stats.sizes.includes(body) && stats.sizes.length < 8) stats.sizes.push(body);
          controller.enqueue(frame);
        } else {
          conn(id).seen++;
          const out = await state.opener.open(data);
          if (out) {
            frame.data = ab(out.frame); stats.opened++;
            stats.slots[out.slot] = (stats.slots[out.slot] || 0) + 1;
            controller.enqueue(frame);
          } else stats.dropped++;
        }
      } catch (e) { stats.errors++; if (dir !== 'send') stats.dropped++; }
      dirty = true;
    },
  });
  readable.pipeThrough(ts).pipeTo(writable).catch(() => {});
}

// A video track (1 camera, 2 screen) of one connection: sealed with this track's sealer, opened by KID.
function pipeVideo(readable, writable, dir, id, t, pos) {
  const vs = stats.video[t], pk = id + ':' + pos;
  const ts = new TransformStream({
    async transform(frame, controller) {
      try {
        await keyChain;
        const data = new Uint8Array(frame.data);
        if (dir === 'send') {
          const sealer = state.vsealers[t];
          if (!data.length || !sealer || sealer.epoch === null) { dirty = true; return; }   // no key yet: nothing leaves
          if (state.held) { vs.held++; dirty = true; return; }
          const sealed = await sealer.seal(data);
          frame.data = ab(sealed);
          vs.sent++; if (!(data[0] & 1)) vs.keys++;   // (not in conns: the voice guard counts voice frames only)
          const plen = data[0] & 1 ? 3 : 10, body = sealed.length - plen - parseHeaderVideo(sealed.subarray(plen), 7).len - 16;
          if (!vs.sizes.includes(body) && vs.sizes.length < 64) { vs.sizes.push(body); vs.buckets = vs.sizes.length; }
          controller.enqueue(frame);
        } else {
          const out = await state.vopener.open(data);
          if (out && out.t === t) {   // (a frame of the other track on this position: dropped)
            frame.data = ab(out.frame); vs.opened++;
            const p = stats.vpos[pk] = stats.vpos[pk] || { slot: out.slot, n: 0 };
            p.slot = out.slot; p.n++;
            const v = stats.vslots[out.slot] = stats.vslots[out.slot] || { 1: 0, 2: 0 };
            v[t]++;
            controller.enqueue(frame);
          } else vs.dropped++;
        }
      } catch (e) { stats.errors++; if (dir !== 'send') vs.dropped++; }
      dirty = true;
    },
  });
  readable.pipeThrough(ts).pipeTo(writable).catch(() => {});
}

self.onrtctransform = (event) => {
  const t = event.transformer;
  pipe(t.readable, t.writable, t.options.dir, t.options.conn, t.options.track, t.options.pos);
};
self.onmessage = (event) => {
  const m = event.data;
  if (!m || typeof m !== 'object') return;
  if (m.op === 'streams') return pipe(m.readable, m.writable, m.dir, m.conn, m.track, m.pos);
  keyChain = keyChain.then(async () => {        // key changes in order, before the frames that follow them
    if (m.op === 'hold') {
      state.held = true;
    } else if (m.op === 'send-key') {
      if (!state.sealer) { state.sealer = new GroupSealer(m.slot); state.vsealers = { 1: new GroupVideoSealer(m.slot, 1), 2: new GroupVideoSealer(m.slot, 2) }; }
      if (state.sealer.epoch !== null && m.epoch <= state.sealer.epoch) return;
      await state.sealer.setKey(m.epoch, m.K);
      for (const t of [1, 2]) await state.vsealers[t].setKey(m.epoch, m.K);   // a new epoch: new track keys, counters from 0
      state.held = false;
      const until = performance.now() + KEEP_OLD_MS;
      state.opener.retire(m.epoch, until); state.vopener.retire(m.epoch, until);
    } else if (m.op === 'open-key') {
      await state.opener.addKey(m.slot, m.epoch, m.K);
      await state.vopener.addKey(m.slot, m.epoch, m.K);
    } else if (m.op === 'forget') {
      state.opener.forget(m.slot); state.vopener.forget(m.slot);
    }
  }).catch(() => { stats.errors++; });
};
setInterval(() => {
  if (dirty) { dirty = false; self.postMessage({ op: 'stats', stats: Object.assign({}, stats, { dropBy: state.opener.dropped, vdropBy: state.vopener.dropped }) }); }
}, 250);
