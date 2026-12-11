// Tests of usr/share/osyr/call/videocrypto.js against tests/video_vectors.json (made by the Python reference over
// OpenSSL) and on their own: run(vectors) -> {total, failed: [..]}. Run by tests/videocrypto_cases.py in a browser.
import * as v from '../board/osyr/rootfs-overlay/usr/share/osyr/call/videocrypto.js';
import { fromHex as H, toHex as hex } from '../board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js';

export async function run(V) {
  const failed = [];
  let total = 0;
  const check = (name, ok, detail = '') => { total++; if (!ok) failed.push(`${name} ${detail}`.trim()); };

  for (const [n, b] of V.buckets) check(`bucket ${n}`, v.bucketSize(n) === b, String(v.bucketSize(n)));
  check('prefix key', hex(v.vp8Prefix(true)) === V.prefix.key);
  check('prefix delta', hex(v.vp8Prefix(false)) === V.prefix.delta);

  // --- 1:1
  const kd = H(V.one.k_dir);
  for (const tk of V.one.tracks) {
    const [k, s] = await v.trackKeys(kd, tk.t);
    check(`1:1 track ${tk.t} key`, hex(k) === tk.key && hex(s) === tk.salt);
  }
  for (const f of V.one.frames) {
    const sl = await v.VideoSealer.create(kd, f.t, { startCounter: f.ctr });
    const sealed = await sl.seal(H(f.frame));
    check(`1:1 seal t${f.t} ctr ${f.ctr}`, hex(sealed) === f.sealed);
    const op = await v.VideoOpener.create(kd);
    // a far counter needs its step reached: the opener derives one step ahead at most
    if (Math.floor(f.ctr / v.STEP) <= 1) {
      const o = await op.open(H(f.sealed));
      check(`1:1 open t${f.t} ctr ${f.ctr}`, o && o.t === f.t && hex(o.frame) === f.frame);
    } else check(`1:1 far step refused t${f.t}`, (await op.open(H(f.sealed))) === null && op.dropped.nokey === 1);
  }
  // behaviour: tamper, replay, wrong track key, wrong prefix, non-canonical padding, the voice key does not open video
  {
    const s1 = await v.VideoSealer.create(kd, v.CAMERA), op = await v.VideoOpener.create(kd);
    const key = new Uint8Array(500); key[0] = 0x10;
    const a = await s1.seal(key), b = await s1.seal(new Uint8Array([1, 2, 3]));
    check('open key frame', (await op.open(a)) !== null);
    check('replay dropped', (await op.open(a)) === null && op.dropped.replay === 1);
    const t = a.slice(); t[t.length - 1] ^= 1;
    check('tamper dropped', (await op.open(t)) === null);
    const p = b.slice(); p[0] = 0x10;
    check('changed prefix dropped', (await op.open(p)) === null);
    check('delta opens', (await op.open(b)) !== null);
    const other = await v.VideoOpener.create(new Uint8Array(32).fill(9));
    check('wrong key dropped', (await other.open(await s1.seal(new Uint8Array(20)))) === null);
    // a camera frame relabelled as screen (KID changed) does not open: per-track keys
    const s2 = await v.VideoSealer.create(kd, v.CAMERA, { startCounter: 50 });
    const c = await s2.seal(new Uint8Array([1, 9, 9]));
    const r = c.slice(); r[4] = 2;   // header after the 3-byte prefix: first byte then KID; KID's top byte = t
    check('relabelled track dropped', (await op.open(r)) === null);
    check('non-canonical pad refused', v.unpadVideo(Uint8Array.from([0, 0, 0, 1, 7, ...new Array(251).fill(0), 1])) === null);
    check('wrong bucket refused', v.unpadVideo(new Uint8Array(300)) === null);
    check('canonical pad', hex(v.unpadVideo(v.padVideo(new Uint8Array([5, 6])))) === '0506');
    // separate counters: the same counter on camera and screen gives different nonces (different salts)
    const [, sc] = await v.trackKeys(kd, 1), [, ss] = await v.trackKeys(kd, 2);
    check('track salts differ', hex(sc) !== hex(ss));
  }

  // --- group
  const K = H(V.group.K);
  for (const tk of V.group.tracks) {
    const [k, s] = await v.groupTrackKeys(K, tk.t, V.group.slot, V.group.epoch);
    check(`group track ${tk.t} key`, hex(k) === tk.key && hex(s) === tk.salt);
  }
  for (const f of V.group.frames) {
    const sl = new v.GroupVideoSealer(V.group.slot, f.t);
    await sl.setKey(V.group.epoch, K, f.ctr);
    check(`group seal t${f.t} ctr ${f.ctr}`, hex(await sl.seal(H(f.frame))) === f.sealed);
    if (Math.floor(f.ctr / v.STEP) <= 1) {
      const op = new v.GroupVideoOpener();
      await op.addKey(V.group.slot, V.group.epoch, K);
      const o = await op.open(H(f.sealed));
      check(`group open t${f.t} ctr ${f.ctr}`, o && o.t === f.t && o.slot === V.group.slot && hex(o.frame) === f.frame);
    }
  }
  {
    const op = new v.GroupVideoOpener();
    await op.addKey(5, 3, K);
    const sl = new v.GroupVideoSealer(6, v.CAMERA); await sl.setKey(3, K);
    check('group: unknown sender dropped', (await op.open(await sl.seal(new Uint8Array(10)))) === null && op.dropped.nokey === 1);
    const mine = new v.GroupVideoSealer(5, v.SCREEN); await mine.setKey(3, K);
    const x = await mine.seal(new Uint8Array([0x10, 1, 2]));
    check('group: screen opens', (await op.open(x)) !== null);
    op.forget(5);
    check('group: forgotten sender dropped', (await op.open(await mine.seal(new Uint8Array([1])))) === null);
    check('group: KID max', v.kidGroup(2, 65535, 65535, 65535) < 2 ** 53 && v.splitKidGroup(v.kidGroup(2, 7, 8, 9)).join() === '2,7,8,9');
  }
  return { total, failed };
}
