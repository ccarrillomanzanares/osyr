// Tests of usr/share/osyr/call/callcrypto.js against tests/call_vectors.json (made by the Python
// reference over OpenSSL) and on their own: run(vectors) -> {total, failed: [..]}. Runtime-agnostic
// (browser page tests/callcrypto_test.html; node would only need to read the JSON).
import * as cc from '../board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js';
import { ml_kem768 } from '../board/osyr/rootfs-overlay/usr/share/osyr/call/vendor/noble/post-quantum/ml-kem.js';

const H = cc.fromHex;
const hex = cc.toHex;

export async function run(V) {
  const failed = [];
  let total = 0;
  const check = (name, ok, detail = '') => { total++; if (!ok) failed.push(`${name} ${detail}`.trim()); };
  const throws = async (name, fn, cls) => {
    try { await fn(); check(name, false, 'did not throw'); } catch (e) { check(name, !cls || e instanceof cls, String(e)); }
  };
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  // --- emoji list
  check('sas list: 64 distinct', cc.SAS_EMOJI.length === 64 && new Set(cc.SAS_EMOJI.map((e) => e[0])).size === 64);
  check('sas list: same as Python', same(cc.SAS_EMOJI.map((e) => e[0]), V.sas_emoji));
  check('sas list: one code point each', cc.SAS_EMOJI.every(([e]) => [...e].length === 1));

  // --- X-Wing official vectors (draft 11)
  V.xwing.forEach((v, i) => {
    const kp = cc.xwing.keygen(H(v.seed));
    check(`xwing ${i} pk`, hex(kp.publicKey) === v.pk);
    const enc = cc.xwing.encapsulate(H(v.pk), H(v.eseed));
    check(`xwing ${i} ct`, hex(enc.cipherText) === v.ct);
    check(`xwing ${i} ss`, hex(enc.sharedSecret) === v.ss);
    check(`xwing ${i} decaps`, hex(cc.xwing.decapsulate(H(v.ct), H(v.seed))) === v.ss);
  });

  // --- ML-KEM-768 (NIST ACVP subset), the vendored noble directly
  for (const t of V.mlkem768.keygen) {
    const kp = ml_kem768.keygen(H(t.d + t.z));
    check(`mlkem keygen ${t.tcId}`, hex(kp.publicKey) === t.ek && hex(kp.secretKey) === t.dk);
  }
  for (const t of V.mlkem768.encaps) {
    const e = ml_kem768.encapsulate(H(t.ek), H(t.m));
    check(`mlkem encaps ${t.tcId}`, hex(e.cipherText) === t.c && hex(e.sharedSecret) === t.k);
  }
  for (const t of V.mlkem768.decaps) {
    check(`mlkem decaps ${t.tcId} (${t.reason})`, hex(ml_kem768.decapsulate(H(t.c), H(t.dk))) === t.k);
  }
  for (const t of V.mlkem768.ekcheck) {
    let ok = true;
    try { ml_kem768.encapsulate(H(t.ek), new Uint8Array(32)); } catch (e) { ok = false; }
    check(`mlkem ek check ${t.tcId} (${t.reason})`, ok === t.testPassed);
  }

  // --- link
  for (const hc of V.handshake) {
    const s = H(hc.s);
    check('link string', cc.linkString(s) === hc.link);
    check('link parse url', hex(cc.parseLink('https://ccmai.org/call/#' + hc.link)) === hc.s);
    const d = await cc.deriveLink(s);
    check('link room', hex(d.room) === hc.room);
    check('link join', hex(d.join) === hc.join && hex(d.joinHash) === hc.join_hash);
    check('link psk', hex(d.psk) === hc.psk);
  }
  for (const bad of ['', 'v2.' + 'A'.repeat(43), 'v1.' + 'A'.repeat(42), 'v1.' + 'A'.repeat(44), 'v1.' + 'A'.repeat(42) + '=',
    'v1.' + 'A'.repeat(42) + 'B', 'https://x/#v1.' + '+'.repeat(43)]) {
    await throws(`link refuses ${JSON.stringify(bad).slice(0, 20)}`, () => cc.parseLink(bad));
  }

  // --- handshake: the same bytes as Python
  for (const hc of V.handshake) {
    const s = H(hc.s);
    const a = await cc.Caller.create(s, hc.capsA, { seed: H(hc.seed) });
    const b = await cc.Guest.create(s, hc.capsB, { nonce: H(hc.nB), eseed: H(hc.eseed) });
    const M = hc.messages;
    const commit = b.commitMessage();
    check(`${hc.name} commit`, same(commit, M.commit));
    const [hello] = await a.receive(M.commit);
    check(`${hc.name} hello`, same(hello, M.hello));
    const [reveal, confirmB] = await b.receive(M.hello);
    check(`${hc.name} reveal`, same(reveal, M.reveal));
    check(`${hc.name} confirm B`, same(confirmB, M.confirmB));
    const [confirmA] = await a.receive(M.reveal);
    check(`${hc.name} confirm A`, same(confirmA, M.confirmA));
    await a.receive(M.confirmB);
    await b.receive(M.confirmA);
    check(`${hc.name} ready`, a.ready && b.ready);
    check(`${hc.name} th`, hex(a.th) === hc.th && hex(b.th) === hc.th);
    const k = a.keys;
    check(`${hc.name} keys`, hex(k.sig) === hc.keys.sig && hex(k.ab) === hc.keys.ab && hex(k.ba) === hc.keys.ba
      && hex(k.saltAb) === hc.keys.salt_ab && hex(k.saltBa) === hc.keys.salt_ba && hex(k.conf) === hc.keys.conf);
    check(`${hc.name} sas`, same(a.sasIndexes, hc.sas) && same(b.sasIndexes, hc.sas));
    check(`${hc.name} sealed A`, same(await a.sealSignal(hc.payload), hc.sealedA));
    check(`${hc.name} sealed B`, same(await b.sealSignal(hc.payload), hc.sealedB));
    check(`${hc.name} opens Python's`, same(await b.openSignalJSON(hc.sealedA), hc.payload)
      && same(await a.openSignalJSON(hc.sealedB), hc.payload));
    const mk = a.mediaKeys(), mkb = b.mediaKeys();
    check(`${hc.name} media keys cross`, hex(mk.send.key) === hex(mkb.recv.key) && hex(mk.recv.salt) === hex(mkb.send.salt)
      && hex(mk.send.key) === hc.keys.ab);
  }
  for (const t of V.sas) check('sas vector', same(await cc.sasOf(H(t.room), H(t.pkA), H(t.nB)), t.sas));

  // --- handshake: random keys, failures
  const pair = async (opts = {}) => {
    const s = opts.s ?? cc.newLinkSecret();
    const a = await cc.Caller.create(s, 'codec=opus;transform=script');
    const b = await cc.Guest.create(opts.sB ?? s, 'codec=opus;transform=streams');
    if (opts.pskB) b.link.psk = opts.pskB;
    return { a, b };
  };
  const full = async (a, b, tamper = {}) => {
    const commit = b.commitMessage();
    const [hello] = await a.receive(tamper.commit ? tamper.commit(commit) : commit);
    const [reveal, confirmB] = await b.receive(tamper.hello ? tamper.hello(hello) : hello);
    const [confirmA] = await a.receive(tamper.reveal ? tamper.reveal(reveal) : reveal);
    await a.receive(confirmB);
    await b.receive(confirmA);
  };
  const flip = (field, at = 0) => (m) => {
    const b = cc.fromB64url(m[field]);
    b[at] ^= 1;
    return { ...m, [field]: cc.b64url(b) };
  };
  {
    const { a, b } = await pair();
    await full(a, b);
    check('random: ready and same check code', a.ready && b.ready && same(a.sasIndexes, b.sasIndexes));
    const m1 = await a.sealSignal({ x: 1 }), m2 = await a.sealSignal({ x: 2 });
    await throws('sealed: out of order refused', () => b.openSignal(m2), cc.NotSecure);
    await throws('sealed: after a failure everything is refused', () => b.openSignal(m1), cc.NotSecure);
  }
  {
    const { a, b } = await pair();
    await full(a, b);
    const m1 = await b.sealSignal({ x: 1 });
    await a.openSignal(m1);
    await throws('sealed: replay refused', () => a.openSignal(m1), cc.NotSecure);
  }
  {
    const { a, b } = await pair();
    await full(a, b);
    const m = await b.sealSignal(new Uint8Array([1, 2, 3]));
    await throws('sealed: changed box refused', () => a.openSignal(flip('box', 5)(m)), cc.NotSecure);
  }
  {  // a guest whose psk differs (wrong link secret) never gets the keys
    const { a, b } = await pair({ pskB: cc.randomBytes(32) });
    await throws('wrong link secret -> not secure', () => full(a, b), cc.NotSecure);
    check('wrong link secret: no check code', !a.ready && !b.ready);
    await throws('wrong link secret: no check code shown', async () => a.sasIndexes);
  }
  {
    const { a, b } = await pair();
    await throws('changed commit -> not secure', () => full(a, b, { commit: flip('c') }), cc.NotSecure);
  }
  {
    const { a, b } = await pair();
    await throws('changed nonce in reveal -> not secure', () => full(a, b, { reveal: flip('n') }), cc.NotSecure);
  }
  for (const at of [0, 600, 1087, 1088, 1119]) {
    const { a, b } = await pair();
    await throws(`changed ciphertext byte ${at} -> not secure`, () => full(a, b, { reveal: flip('ct', at) }), cc.NotSecure);
  }
  for (const at of [0, 1183, 1184, 1215]) {
    const { a, b } = await pair();
    await throws(`changed public key byte ${at} -> not secure`, () => full(a, b, { hello: flip('pk', at) }), cc.NotSecure);
  }
  {
    const { a, b } = await pair();
    await throws('changed caps -> not secure', () => full(a, b, { hello: (m) => ({ ...m, caps: m.caps + 'x' }) }), cc.NotSecure);
  }
  {
    const { a, b } = await pair();
    await throws('caps with a control character refused', () => full(a, b, { hello: (m) => ({ ...m, caps: 'a\nb' }) }), cc.NotSecure);
  }
  {
    const { a, b } = await pair();
    const commit = b.commitMessage();
    await a.receive(commit);
    await throws('second commit refused', () => a.receive(commit), cc.NotSecure);
    await throws('refused after failing', () => a.receive({ t: 'confirm', n: 0, box: '' }), cc.NotSecure);
  }
  {
    const { a } = await pair();
    await throws('reveal before commit refused', () => a.receive({ t: 'reveal', n: '', ct: '', caps: '' }), cc.NotSecure);
  }
  {  // a middle-man that holds the link (say, the mail provider) runs two handshakes: codes differ
    const s = cc.newLinkSecret();
    const a = await cc.Caller.create(s, 'x');
    const b = await cc.Guest.create(s, 'x');
    const mToA = await cc.Guest.create(s, 'x');
    const mToB = await cc.Caller.create(s, 'x');
    const [helloA] = await a.receive(mToA.commitMessage());
    const [revealM, confirmMa] = await mToA.receive(helloA);
    const [confirmA] = await a.receive(revealM);
    await a.receive(confirmMa); await mToA.receive(confirmA);
    const [helloM] = await mToB.receive(b.commitMessage());
    const [revealB, confirmB] = await b.receive(helloM);
    const [confirmMb] = await mToB.receive(revealB);
    await mToB.receive(confirmB); await b.receive(confirmMb);
    check('middle-man: both sides ready', a.ready && b.ready);
    check('middle-man: check codes differ', !same(a.sasIndexes, b.sasIndexes));
  }

  // --- frames: Python's bytes
  const F = V.frames;
  for (const h of F.headers) {
    check(`header ${h.kid}/${h.ctr}`, hex(cc.frameHeader(h.kid, h.ctr)) === h.header);
    const p = cc.parseFrameHeader(H(h.header));
    check(`header parse ${h.kid}/${h.ctr}`, p && p.kid === h.kid && p.ctr === h.ctr && p.len === h.header.length / 2);
  }
  let r = H(F.key);
  for (let e = 0; e < F.ratchet.length; e++) {
    check(`ratchet ${e}`, hex(r) === F.ratchet[e]);
    r = await cc.ratchetKey(r);
  }
  for (const f of F.frames) {
    const s = await cc.FrameSealer.create(H(F.key), H(F.salt), { startCounter: f.ctr });
    check(`frame seal ${f.ctr}`, hex(await s.seal(H(f.pt))) === f.frame);
  }
  {  // one opener reads Python's frames in order (it crosses epochs one at a time)
    const o = await cc.FrameOpener.create(H(F.key), H(F.salt));
    const sorted = F.frames.filter((f) => f.ctr < 2 * cc.FRAME_RATCHET);
    let ok = true;
    for (const f of sorted) { const pt = await o.open(H(f.frame)); ok = ok && pt && hex(pt) === f.pt; }
    check('frame open Python frames', ok);
    const far = F.frames.find((f) => f.ctr === 9 * cc.FRAME_RATCHET + 3);
    check('frame two epochs ahead dropped', (await o.open(H(far.frame))) === null && o.dropped.epoch === 1);
  }

  // --- frames: padding (no size leak)
  check('FRAME_PAD same as Python', cc.FRAME_PAD === F.pad);
  for (const p of F.pads) check(`pad ${p.len} -> ${p.padded}`, cc.padFrame(new Uint8Array(p.len)).length === p.padded);
  {
    const key = cc.randomBytes(32), salt = cc.randomBytes(12);
    const s = await cc.FrameSealer.create(key, salt, { startCounter: 1000 });
    const sizes = new Set();
    for (let n = 0; n <= 126; n++) sizes.add((await s.seal(cc.randomBytes(n))).length);
    check('wire size constant for every voice frame of 0..126 bytes', sizes.size === 1 && [...sizes][0] === 3 + 128 + 16);
    // a frame that opens but whose padding is not canonical is dropped
    const raw = await crypto.subtle.importKey('raw', key, { name: 'AES-GCM' }, false, ['encrypt']);
    const o = await cc.FrameOpener.create(key, salt);
    const bad = [];
    const p1 = cc.padFrame(new Uint8Array([1, 2, 3])); p1[100] = 1; bad.push(['nonzero padding', p1]);
    const p2 = cc.padFrame(new Uint8Array([1, 2, 3])); p2[1] = 200; bad.push(['length past the end', p2]);
    bad.push(['padding not minimal', cc.concat(new Uint8Array([0, 3, 1, 2, 3]), new Uint8Array(251))]);
    bad.push(['not a multiple of the pad', new Uint8Array([0, 3, 1, 2, 3])]);
    for (const [name, pt] of bad) {
      const h = cc.frameHeader(0, 0);
      const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: salt, additionalData: h, tagLength: 128 }, raw, pt));
      check('frame with ' + name + ' dropped', (await o.open(cc.concat(h, ct))) === null);
    }
  }

  // --- frames: round trip, tamper, replay, window, nonces
  {
    const key = cc.randomBytes(32), salt = cc.randomBytes(12);
    const s = await cc.FrameSealer.create(key, salt);
    const o = await cc.FrameOpener.create(key, salt);
    const frames = [];
    for (let i = 0; i < 300; i++) frames.push(await s.seal(cc.randomBytes(1 + (i % 160))));
    let ok = true;
    for (let i = 0; i < 10; i++) ok = ok && (await o.open(frames[i])) !== null;
    check('frames round trip', ok);
    check('frame replay dropped', (await o.open(frames[3])) === null && o.dropped.replay === 1);
    for (const at of [0, 1, 2, 5, frames[20].length - 1, frames[20].length - 17]) {
      const t = frames[20].slice(); t[at] ^= 0x40;
      check(`frame tamper byte ${at} dropped`, (await o.open(t)) === null);
    }
    check('frame truncated dropped', (await o.open(frames[21].subarray(0, 10))) === null);
    check('frame empty dropped', (await o.open(new Uint8Array(0))) === null);
    check('untampered frame still opens', (await o.open(frames[20])) !== null);
    check('reordered within window opens', (await o.open(frames[200])) !== null && (await o.open(frames[150])) !== null);
    check('older than window dropped', (await o.open(frames[50])) === null && o.dropped.old === 1);
    const other = await cc.FrameOpener.create(cc.randomBytes(32), salt);
    check('wrong key: silence', (await other.open(frames[0])) === null && other.dropped.bad === 1);
    const otherSalt = await cc.FrameOpener.create(key, cc.randomBytes(12));
    check('wrong salt: silence', (await otherSalt.open(frames[0])) === null);
    // nonce uniqueness: many seals at once never share a counter
    const s2 = await cc.FrameSealer.create(key, salt);
    const many = await Promise.all(Array.from({ length: 2000 }, () => s2.seal(new Uint8Array(4))));
    const ctrs = new Set(many.map((f) => cc.parseFrameHeader(f).ctr));
    check('nonce uniqueness: 2000 parallel seals, 2000 counters', ctrs.size === 2000 && Math.max(...ctrs) === 1999);
    const s4 = await cc.FrameSealer.create(key, salt, { startCounter: cc.FRAME_RATCHET - 50 });
    const o4 = await cc.FrameOpener.create(key, salt);
    const cross = await Promise.all(Array.from({ length: 100 }, (_, i) => s4.seal(new Uint8Array([i]))));
    let ok4 = true;
    for (const f of cross) ok4 = ok4 && (await o4.open(f)) !== null;
    check('parallel seals across an epoch boundary all open', ok4);
    const s3 = await cc.FrameSealer.create(key, salt, { startCounter: cc.FRAME_CTR_MAX - 1, keyIsEpochKey: true });
    const last = await s3.seal(new Uint8Array(2));
    check('last counter seals', cc.parseFrameHeader(last).ctr === cc.FRAME_CTR_MAX - 1);
    await throws('counter exhausted refuses', () => s3.seal(new Uint8Array(2)));
  }
  {  // crossing an epoch with a real sealer (ratchet), and the old epoch's keys still open late frames
    const key = cc.randomBytes(32), salt = cc.randomBytes(12);
    const s = await cc.FrameSealer.create(key, salt, { startCounter: cc.FRAME_RATCHET - 3 });
    const o = await cc.FrameOpener.create(key, salt);
    const fr = [];
    for (let i = 0; i < 6; i++) fr.push(await s.seal(new Uint8Array([i])));
    check('epoch crossing: header kid 1', cc.parseFrameHeader(fr[3]).kid === 1);
    let ok = (await o.open(fr[0])) !== null && (await o.open(fr[4])) !== null && (await o.open(fr[1])) !== null;
    ok = ok && (await o.open(fr[5])) !== null && (await o.open(fr[3])) !== null;
    check('epoch crossing: opens in and out of order', ok);
    const fake = fr[2].slice(); fake[0] = (fake[0] & 0x8f) | (1 << 4);  // claims epoch 1
    check('kid not matching the counter dropped', (await o.open(fake)) === null);
  }
  return { total, failed };
}
