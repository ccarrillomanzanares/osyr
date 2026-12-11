// Tests of usr/share/osyr/call/groupcrypto.js against tests/group_vectors.json (made by the Python reference)
// and on their own: run(vectors) -> {total, failed: [..]}. Loaded by tests/groupcrypto_test.html.
import * as cc from '../board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js';
import * as g from '../board/osyr/rootfs-overlay/usr/share/osyr/call/groupcrypto.js';
import { shake256 } from '../board/osyr/rootfs-overlay/usr/share/osyr/call/vendor/noble/hashes/sha3.js';

const H = cc.fromHex;
const hex = cc.toHex;
const te = new TextEncoder();
const det = (label, n) => shake256(te.encode('osyr-group test ' + label), { dkLen: n });
const memberRng = (slot) => (label, n) => det(`member ${slot} ${label}`, n);

// The in-order network of group_vectors_make.py: FIFO, every reply queued after what is already waiting.
function network(mem) {
  const queue = [];
  const log = [];
  return {
    log,
    push(frm, outs) { for (const [to, b] of outs) queue.push([frm, to, JSON.stringify(b)]); },
    async flush() {
      while (queue.length) {
        const [frm, to, blob] = queue.shift();
        log.push([frm, to, blob]);
        if (!mem[to]) continue;
        this.push(to, await mem[to].receive(frm, JSON.parse(blob)));
      }
    },
  };
}

export async function run(V) {
  const failed = [];
  let total = 0;
  const check = (name, ok, detail = '') => { total++; if (!ok) failed.push(`${name} ${detail}`.trim()); };
  const throws = async (name, fn, cls) => {
    try { await fn(); check(name, false, 'did not throw'); } catch (e) { check(name, !cls || e instanceof cls, String(e)); }
  };
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  // --- link
  for (const L of V.links) {
    const s = H(L.s);
    check('group link string', g.groupLinkString(s) === L.link);
    check('group link parse', hex(g.parseGroupLink('https://call.ccmai.org/#' + L.link)) === L.s);
    const d = await g.deriveGroupLink(s);
    check('group link keys', hex(d.room) === L.room && hex(d.join) === L.join && hex(d.joinHash) === L.join_hash
      && hex(d.psk) === L.psk);
  }
  await throws('a 1:1 link is not a group link', () => g.parseGroupLink('v1.' + 'A'.repeat(43)));
  await throws('a group link is not a 1:1 link', () => cc.parseLink('g1.' + 'A'.repeat(43)));

  // --- frames
  const F = V.frames;
  check('GROUP_PAD as in the vectors', g.GROUP_PAD === F.pad);
  const [base, salt] = await g.frameKeys(H(F.K), F.slot, F.epoch);
  check('frame keys', hex(base) === F.base && hex(salt) === F.salt);
  check('ratchet', hex(await g.ratchet(base)) === F.ratchet1);
  for (const p of F.pads) check(`pad ${p.len}`, g.pad(new Uint8Array(p.len)).length === p.padded);
  for (const k of F.kids) {
    check(`kid ${k.slot}/${k.epoch}/${k.step}`, g.kidOf(k.slot, k.epoch, k.step) === k.kid
      && same(g.splitKid(k.kid), [k.slot, k.epoch, k.step]) && hex(cc.frameHeader(k.kid, k.ctr)) === k.header);
    const ph = cc.parseFrameHeader(H(k.header));
    check(`kid ${k.kid} parses`, ph && ph.kid === k.kid && ph.ctr === k.ctr);
  }
  const sz = new g.GroupSealer(F.slot);
  for (const f of F.frames) {
    await sz.setKey(F.epoch, H(F.K), f.ctr);
    check(`frame seal ${f.ctr}`, hex(await sz.seal(H(f.pt))) === f.frame);
  }
  {
    const op = new g.GroupOpener();
    await op.addKey(F.slot, F.epoch, H(F.K));
    for (const f of F.frames.filter((x) => x.ctr < 2 * g.STEP)) {
      const r = await op.open(H(f.frame));
      check(`frame open ${f.ctr}`, r && r.slot === F.slot && hex(r.frame) === f.pt);
    }
    const far = F.frames[F.frames.length - 1];
    check('frame many steps ahead dropped', (await op.open(H(far.frame))) === null);
  }

  // --- views and code
  {
    const W = V.views;
    const entries = new Map(Object.entries(W.entries).map(([k, [gen, th]]) => [Number(k), [gen, H(th)]]));
    const v = g.encodeView(W.epoch, W.host, W.roster, W.owner, entries);
    check('view bytes', hex(v) === W.view);
    const p = g.parseView(v);
    check('view parse', p.epoch === W.epoch && p.host === W.host && same(p.roster, W.roster) && p.owner === W.owner
      && p.entries.size === 3 && hex(p.entries.get(4)[1]) === W.entries['4'][1]);
    check('view commit', hex(await g.viewCommit(H(W.r), v)) === W.commit);
    const items = new Map(Object.entries(W.items).map(([k, [r, x]]) => [Number(k), [H(r), H(x)]]));
    check('group code', same(await g.groupCode(H(W.room), W.epoch, items), W.code));
    await throws('view: bad size refused', () => g.parseView(v.slice(0, v.length - 1)));
  }

  // --- the whole scenario: every message the same bytes as Python
  {
    const S = V.scenario;
    const s = H(S.s);
    const mem = {};
    for (const i of S.members) mem[i] = await g.GroupMember.create(s, i, { caps: S.caps, rng: memberRng(i) });
    let n = 0;
    for (const rec of S.steps) {
      n++;
      const net = network(mem);
      const st = rec.step;
      if (st.do === 'connect') net.push(st.slot, await mem[st.slot].connect(st.peer));
      else if (st.do === 'epoch') net.push(st.slot, await mem[st.slot].newEpoch(st.roster));
      else for (const t of st.tell) net.push(t, await mem[t].peerGone(st.slot));
      try { await net.flush(); } catch (e) { check(`scenario ${n} ran`, false, String(e)); break; }
      const firstDiff = rec.log.findIndex((x, i) => !same(x, net.log[i]));
      check(`scenario ${n} ${st.do}: same messages`, net.log.length === rec.log.length && firstDiff < 0,
        `(${net.log.length} vs ${rec.log.length}, first difference at ${firstDiff})`);
      if (rec.codes) {
        for (const [i, code] of Object.entries(rec.codes)) {
          check(`scenario ${n} code of ${i}`, same(mem[i].code, code) && mem[i].epoch === rec.epoch);
          const f = await mem[i].sealer.seal(te.encode(`voice of ${i} in ${mem[i].epoch}`));
          check(`scenario ${n} frame of ${i}`, hex(f) === rec.frames[i]);
          for (const j of Object.keys(rec.codes)) {
            if (j === i) continue;
            const r = await mem[j].opener.open(H(rec.frames[i]));
            check(`scenario ${n} ${j} opens ${i}`, r && r.slot === Number(i));
          }
        }
      }
    }
  }

  // --- behaviour (random keys)
  const group = async (slots, opts = {}) => {
    const s = opts.s ?? cc.newLinkSecret();
    const mem = {};
    for (const i of slots) mem[i] = await g.GroupMember.create((opts.sOf && opts.sOf(i)) || s, i, { caps: 'codec=opus' });
    return { s, mem, net: network(mem) };
  };
  const join = async (G, slot, peers) => {
    for (const p of peers) { G.net.push(slot, await G.mem[slot].connect(p)); await G.net.flush(); }
  };
  const epoch = async (G, host, roster) => { G.net.push(host, await G.mem[host].newEpoch(roster)); await G.net.flush(); };
  const frame = (n = 60) => cc.randomBytes(n);

  {  // a call of three, a late joiner, a removal
    const G = await group([0, 1, 2, 3]);
    await join(G, 1, [0]);
    await epoch(G, 0, [0, 1]);
    check('two: same code', same(G.mem[0].code, G.mem[1].code) && G.mem[0].code.length === 4);
    const e1 = await G.mem[1].sealer.seal(frame());
    await join(G, 2, [0, 1]);
    await epoch(G, 0, [0, 1, 2]);
    check('three: same code on all', same(G.mem[0].code, G.mem[1].code) && same(G.mem[1].code, G.mem[2].code));
    check('three: a new code after the join', !same(G.mem[0].code, G.mem[0].codes.get(1)));
    const e2 = await G.mem[0].sealer.seal(frame());
    check('late joiner: cannot open the epoch before it joined', (await G.mem[2].opener.open(e1)) === null
      && G.mem[2].opener.dropped.nokey === 1);
    const now = await G.mem[2].opener.open(e2);
    check('late joiner: opens the new epoch', now && now.slot === 0);
    const sizes = new Set();
    for (let n = 0; n <= 62; n++) {
      const x = await G.mem[1].sealer.seal(frame(n));
      sizes.add(x.length - cc.parseFrameHeader(x).len);
    }
    check('every group frame one size after the header (0..62 bytes)', sizes.size === 1 && sizes.has(80), [...sizes].join());
    const e2x = await G.mem[0].sealer.seal(frame()), e2y = await G.mem[0].sealer.seal(frame());
    // removal of 1
    G.net.push(0, await G.mem[0].peerGone(1));
    G.net.push(2, await G.mem[2].peerGone(1));
    await G.net.flush();
    check('removal: new epoch for the rest', G.mem[0].epoch === 3 && G.mem[2].epoch === 3 && same(G.mem[0].roster, [0, 2]));
    check('removal: same code', same(G.mem[0].code, G.mem[2].code));
    const e3 = await G.mem[0].sealer.seal(frame());
    check('removed member cannot open later epochs', (await G.mem[1].opener.open(e3)) === null);
    check('the others still can', (await G.mem[2].opener.open(e3)) !== null);
    // old epoch: open for 2 s after the switch, then wiped
    const op = G.mem[2].opener;
    const t0 = performance.now();
    check('old epoch: a frame in flight still opens right after the switch', (await op.open(e2x, t0)) !== null);
    check('old epoch: wiped after 2 s', (await op.open(e2y, t0 + 5000)) === null
      && [...op.streams.values()].every((x) => x.epoch === 3));
    // replay and forged KIDs
    const f1 = await G.mem[0].sealer.seal(frame());
    check('frame opens', (await G.mem[2].opener.open(f1)) !== null);
    check('frame replay dropped', (await G.mem[2].opener.open(f1)) === null && G.mem[2].opener.dropped.replay >= 1);
    const f2 = await G.mem[0].sealer.seal(frame());
    const h = cc.parseFrameHeader(f2);
    const [slot, ep] = g.splitKid(h.kid);
    const reheader = (kid, ctr) => cc.concat(cc.frameHeader(kid, ctr), f2.subarray(h.len));
    check('forged KID: another slot dropped', (await G.mem[2].opener.open(reheader(g.kidOf(2, ep, 0), h.ctr))) === null);
    check('forged KID: a slot outside the roster dropped', (await G.mem[2].opener.open(reheader(g.kidOf(9, ep, 0), h.ctr))) === null);
    check('forged KID: another epoch dropped', (await G.mem[2].opener.open(reheader(g.kidOf(slot, ep - 1, 0), h.ctr))) === null);
    check('forged KID: step not matching the counter dropped', (await G.mem[2].opener.open(reheader(g.kidOf(slot, ep, 1), h.ctr))) === null);
    const flipped = f2.slice(); flipped[1] ^= 1;
    check('forged KID: one bit changed dropped', (await G.mem[2].opener.open(flipped)) === null);
    check('the real frame still opens', (await G.mem[2].opener.open(f2)) !== null);
    const kb = new Uint8Array(6);
    for (let i = 5, x = h.kid; i >= 0; i--, x = Math.floor(x / 256)) kb[i] = x % 256;
    const nonmin = cc.concat(new Uint8Array([0x80 | (5 << 4) | h.ctr]), kb, f2.subarray(h.len));
    check('forged KID: same KID, longer form', h.ctr < 8 && cc.parseFrameHeader(nonmin).kid === h.kid);
    check('forged KID: a header that is not the sealed one dropped', (await G.mem[2].opener.open(nonmin)) === null);
  }

  {  // wrong roster
    const G = await group([0, 1, 2]);
    await join(G, 1, [0]); await join(G, 2, [0, 1]);
    await epoch(G, 0, [0, 1]);
    // 2 is paired with 1 but not in the roster: its key ends 1's call
    const [gen, hs] = G.mem[2].readyPair(1);
    const fake = { p: gen, m: await hs.sealSignal({ t: 'key', e: 1, k: cc.b64url(cc.randomBytes(32)) }) };
    await throws('a key from a slot outside the roster -> not secure', () => G.mem[1].receive(2, fake), cc.NotSecure);
    check('after that the member refuses everything', G.mem[1].failed !== null);
  }
  {
    const G = await group([0, 1, 2]);
    await join(G, 1, [0]); await join(G, 2, [0, 1]);
    await epoch(G, 0, [0, 1, 2]);
    const [gen, hs] = G.mem[2].readyPair(1);
    const fake = { p: gen, m: await hs.sealSignal({ t: 'epoch', e: 2, host: 2, roster: [1, 2] }) };
    await throws('an epoch from a member who is not the host -> not secure', () => G.mem[1].receive(2, fake), cc.NotSecure);
  }
  {  // a member that reveals another roster
    const G = await group([0, 1, 2]);
    G.mem[2].makeView = (st) => g.encodeView(st.e, st.host, [0, 1, 7], 2, new Map([[0, st.sentKey.get(0)], [1, st.sentKey.get(1)]]));
    await join(G, 1, [0]); await join(G, 2, [0, 1]);
    await throws('a member that saw another roster -> not secure', () => epoch(G, 0, [0, 1, 2]), cc.NotSecure);
  }
  {  // replay of a sealed control message
    const G = await group([0, 1]);
    await join(G, 1, [0]);
    G.net.push(0, await G.mem[0].newEpoch([0, 1]));
    await G.net.flush();
    const firstSealed = G.net.log.find(([f, , b]) => f === 0 && JSON.parse(b).m.t === 'sealed');
    check('replay: the host\'s first sealed message is the epoch', firstSealed && JSON.parse(firstSealed[2]).m.n === 1);
    await throws('a replayed control message -> not secure', () => G.mem[1].receive(0, JSON.parse(firstSealed[2])), cc.NotSecure);
    check('replay: the call stopped', G.mem[1].failed !== null);
  }
  {  // a stranger with the wrong link: only its pair fails
    const G = await group([0, 1, 5], { sOf: (i) => (i === 5 ? new Uint8Array(32).fill(7) : null) });
    await join(G, 1, [0]);
    await epoch(G, 0, [0, 1]);
    G.net.push(5, await G.mem[5].connect(0));
    await G.net.flush();
    check('wrong link: the stranger\'s pair fails, the call goes on', G.mem[0].failed === null && G.mem[0].warnings.length === 1
      && !G.mem[0].readyPair(5));
  }
  {  // a middle-man on the only pair: the two members' codes differ
    const s = cc.newLinkSecret();
    const A = await g.GroupMember.create(s, 0), Mb = await g.GroupMember.create(s, 1);   // M plays 1 to A
    const Ma = await g.GroupMember.create(s, 0), B = await g.GroupMember.create(s, 1);   // and 0 to B
    const left = network({ 0: A, 1: Mb }), right = network({ 0: Ma, 1: B });
    left.push(1, await Mb.connect(0)); await left.flush();
    right.push(1, await B.connect(0)); await right.flush();
    left.push(0, await A.newEpoch([0, 1])); await left.flush();
    right.push(0, await Ma.newEpoch([0, 1])); await right.flush();
    check('middle-man: each half agrees with the middle-man', same(A.code, Mb.code) && same(B.code, Ma.code));
    check('middle-man: the two members see different codes', !same(A.code, B.code));
  }
  {  // 25 members (the plan's target), the host leaves
    const slots = Array.from({ length: 25 }, (_, i) => i);
    const G = await group(slots);
    const t0 = performance.now();
    for (const i of slots.slice(1)) await join(G, i, slots.filter((x) => x < i));
    await epoch(G, 0, slots);
    const codes = slots.map((i) => JSON.stringify(G.mem[i].code));
    check('25 members: one code on all', new Set(codes).size === 1 && G.mem[7].code !== null, String(Math.round(performance.now() - t0)) + ' ms');
    for (const i of slots.slice(1)) G.net.push(i, await G.mem[i].peerGone(0));
    await G.net.flush();
    check('host left: the lowest slot took over', G.mem[3].host === 1 && G.mem[3].epoch === 2 && same(G.mem[3].roster, slots.slice(1)));
    check('host left: one code on the rest', new Set(slots.slice(1).map((i) => JSON.stringify(G.mem[i].code))).size === 1);
  }

  return { total, failed };
}
