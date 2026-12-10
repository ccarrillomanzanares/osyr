// Test only: the page's group-worker.js plus two probes for tests/call_page/group.js. It runs the real worker
// unchanged and (1) keeps a copy of the last sealed frames this member sent ({op:'tap', n} -> {op:'tap', frames}),
// (2) tries frames given to it with the member's real GroupOpener ({op:'probe', frames} -> {op:'probe', opened,
// dropped: the opener's drop counts by reason, before and after}). A late joiner's opener must say "nokey".
// (3) logs, in order, the epoch of every sealed frame and the page's 'hold' and 'send-key' messages
// ({op:'events'} -> {op:'events', events: [['frame', epoch] | ['hold'] | ['key', epoch]]}).
import { state } from './group-worker.js';
import { parseFrameHeader } from './callcrypto.js';
import { splitKid } from './groupcrypto.js';

const pageTransform = self.onrtctransform, pageMessage = self.onmessage;
const taps = [], events = [];
const log = (ev) => { events.push(ev); if (events.length > 20000) events.shift(); };
self.onrtctransform = (e) => {
  const t = e.transformer;
  if (t.options.dir !== 'send') return pageTransform(e);
  const ts = new TransformStream({ transform(f, c) { const u = new Uint8Array(f.data).slice(); taps.push(u); if (taps.length > 400) taps.shift(); log(['frame', splitKid(parseFrameHeader(u).kid)[1]]); c.enqueue(f); } });
  ts.readable.pipeTo(t.writable).catch(() => {});
  return pageTransform({ transformer: { readable: t.readable, writable: ts.writable, options: t.options } });
};
self.onmessage = async (e) => {
  const m = e.data;
  if (m && m.op === 'tap') return self.postMessage({ op: 'tap', frames: taps.slice(-m.n) });
  if (m && m.op === 'events') return self.postMessage({ op: 'events', events: events.slice() });
  if (m && m.op === 'hold') log(['hold']);
  if (m && m.op === 'send-key') log(['key', m.epoch]);
  if (m && m.op === 'probe') {
    const before = Object.assign({}, state.opener.dropped);
    let opened = 0;
    for (const f of m.frames) if (await state.opener.open(new Uint8Array(f))) opened++;
    return self.postMessage({ op: 'probe', opened, before, after: Object.assign({}, state.opener.dropped) });
  }
  return pageMessage(e);
};
