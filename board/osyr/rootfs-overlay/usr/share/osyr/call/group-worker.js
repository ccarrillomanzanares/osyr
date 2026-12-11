/* Frame encryption for GROUP calls (docs/GROUP-CALLS-PLAN.md 5.2 step 5 and 5.3), a module worker for every
 * connection of one member: ONE GroupSealer (one counter) for all outgoing transforms of the mesh and ONE GroupOpener
 * that picks the sender key from the frame's KID. The page (group.js) feeds it the keys GroupMember holds:
 *   {op:'send-key', epoch, K}        the epoch now being sent; older receive keys die KEEP_OLD_MS later
 *   {op:'open-key', slot, epoch, K}  a member's sender key of an epoch
 *   {op:'forget', slot}              a member left or was removed: its keys go at once
 *   {op:'hold'}                      a member left or was removed: send NOTHING until the next send-key (the old
 *                                    key never seals again, review G4.2); frames dropped meanwhile count in `held`
 *   {op:'streams', dir, conn, readable, writable}   createEncodedStreams (older Chrome)
 * RTCRtpScriptTransform options: {dir:'send'|'recv', conn}. conn is the page's id of the connection (per-connection
 * guard: frames seen per connection). Before the first send key a frame is dropped (never sent in the clear); a frame
 * that does not open is dropped (silence, never noise). stats.sizes lists the distinct sealed sizes without the
 * header (one value: the padding to 64 hides frame sizes). A frame that would not fit one pad unit (an encoder that
 * ignored CBR) is dropped and counted in `oversize`, never sent bigger (review G4.10). */
import { GroupSealer, GroupOpener, KEEP_OLD_MS, GROUP_PAD } from './groupcrypto.js';
import { parseFrameHeader } from './callcrypto.js';

export const state = { sealer: null, opener: new GroupOpener(), slot: null, held: false };
const stats = { sent: 0, opened: 0, dropped: 0, errors: 0, held: 0, oversize: 0, sizes: [], conns: {}, slots: {} };
let dirty = false, keyChain = Promise.resolve();

function ab(u8) { return u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength); }
const conn = (id) => (stats.conns[id] = stats.conns[id] || { sent: 0, seen: 0 });

function pipe(readable, writable, dir, id) {
  if (dir !== 'send' && dir !== 'recv') return;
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

self.onrtctransform = (event) => {
  const t = event.transformer;
  pipe(t.readable, t.writable, t.options.dir, t.options.conn);
};
self.onmessage = (event) => {
  const m = event.data;
  if (!m || typeof m !== 'object') return;
  if (m.op === 'streams') return pipe(m.readable, m.writable, m.dir, m.conn);
  keyChain = keyChain.then(async () => {        // key changes in order, before the frames that follow them
    if (m.op === 'hold') {
      state.held = true;
    } else if (m.op === 'send-key') {
      if (!state.sealer) state.sealer = new GroupSealer(m.slot);
      if (state.sealer.epoch !== null && m.epoch <= state.sealer.epoch) return;
      await state.sealer.setKey(m.epoch, m.K);
      state.held = false;
      state.opener.retire(m.epoch, performance.now() + KEEP_OLD_MS);
    } else if (m.op === 'open-key') {
      await state.opener.addKey(m.slot, m.epoch, m.K);
    } else if (m.op === 'forget') {
      state.opener.forget(m.slot);
    }
  }).catch(() => { stats.errors++; });
};
setInterval(() => {
  if (dirty) { dirty = false; self.postMessage({ op: 'stats', stats: Object.assign({}, stats, { dropBy: state.opener.dropped }) }); }
}, 250);
