// Test only: the page's group-worker.js plus two probes for tests/call_page/group.js. It runs the real worker
// unchanged and (1) keeps a copy of the last sealed frames this member sent ({op:'tap', n} -> {op:'tap', frames}),
// (2) tries frames given to it with the member's real GroupOpener ({op:'probe', frames} -> {op:'probe', opened,
// dropped: the opener's drop counts by reason, before and after}). A late joiner's opener must say "nokey".
import { state } from './group-worker.js';

const pageTransform = self.onrtctransform, pageMessage = self.onmessage;
const taps = [];
self.onrtctransform = (e) => {
  const t = e.transformer;
  if (t.options.dir !== 'send') return pageTransform(e);
  const ts = new TransformStream({ transform(f, c) { taps.push(new Uint8Array(f.data).slice()); if (taps.length > 400) taps.shift(); c.enqueue(f); } });
  ts.readable.pipeTo(t.writable).catch(() => {});
  return pageTransform({ transformer: { readable: t.readable, writable: ts.writable, options: t.options } });
};
self.onmessage = async (e) => {
  const m = e.data;
  if (m && m.op === 'tap') return self.postMessage({ op: 'tap', frames: taps.slice(-m.n) });
  if (m && m.op === 'probe') {
    const before = Object.assign({}, state.opener.dropped);
    let opened = 0;
    for (const f of m.frames) if (await state.opener.open(new Uint8Array(f))) opened++;
    return self.postMessage({ op: 'probe', opened, before, after: Object.assign({}, state.opener.dropped) });
  }
  return pageMessage(e);
};
