// OSYR private calls: video frames, 1:1 and group (docs/VIDEO-CALLS-PLAN.md 5.1-5.4, piece V1).
//
// The Python reference osyr/call/videocrypto.py and the helper's C++ (osyr-call-rtc, videocrypt.cpp) give the
// same bytes; tests/video_vectors.json is made by the Python and replayed here and in the C++. Voice frames are
// unchanged (callcrypto.js, groupcrypto.js): a video track only ADDS keys derived from the same ones, so a join, a
// removal or a host change rotates video keys with the voice, and no new key exchange or control message exists.
//
//   tracks    t = 1 camera, t = 2 screen (t = 0 is the voice, whose bytes do not change)
//   1:1 keys  base_t = HKDF(k_dir, salt empty, "osyr-call track key v1" || u8(t), 32)
//             salt_t = HKDF(k_dir, salt empty, "osyr-call track salt v1" || u8(t), 12)
//             k_dir = the direction's voice key (k_ab or k_ba); ratchet as voice ("osyr-call ratchet v1")
//             KID = t * 2^32 + step, step = floor(ctr / 2^20); 0 <= ctr < 2^48
//   group     base = HKDF(K, salt empty, "osyr-group track key v1" || u8(t) || u16(slot) || u16(E), 32)
//             salt = HKDF(K, salt empty, "osyr-group track salt v1" || u8(t) || u16(slot) || u16(E), 12)
//             K = the sender key of epoch E; ratchet as voice ("osyr-group ratchet v1")
//             KID = t * 2^48 + slot * 2^32 + E * 2^16 + step (< 2^50, exact in JS numbers); 0 <= ctr < 2^36
//   counters  one per sender, track (and epoch): separate keys and salts per track, so no nonce is ever shared
//             between the voice and a video track, and the worker keeps its sealers across reconnect legs
//   frame     prefix || header || AES-256-GCM(key_step, nonce = salt XOR u96(ctr), aad = prefix || header, padded)
//             header = RFC 9605 4.3 (frameHeader of callcrypto.js), the KID up to 5 (1:1) or 7 (group) bytes
//             padded = u32(len frame) || frame || zeros up to the smallest bucket that holds it; buckets are
//             256, 288, 336, 368, 416, 464 and each of them times 2, 4, 8, ... up to 4 MiB (12 % steps):
//             only the size class leaks. Non-canonical padding is refused; frames above MAX_FRAME are dropped.
//   prefix    the synthetic VP8 start in the clear (a browser's depacketizer reads it BEFORE the receive
//             transform, to find key frames): key frame 10 bytes 10 00 00 9d 01 2a 80 02 68 01 (frame tag:
//             key, version 0, show_frame, first_part_size 0; start code; 640x360 always, never the real size),
//             delta frame 3 bytes 11 00 00. It leaks "key frame or not" only, which a forwarder needs anyway.
//             The real frame (its own tag included) is inside the ciphertext; the opener checks that the prefix
//             says the same frame type as the frame it opened.

import { REPLAY_WINDOW, concat, utf8, hkdf, frameHeader } from './callcrypto.js';

export const CAMERA = 1, SCREEN = 2;
export const TRACKS = [CAMERA, SCREEN];
export const STEP = 2 ** 20;
export const CTR_MAX_1TO1 = 2 ** 48;
export const CTR_MAX_GROUP = 2 ** 36;
export const MAX_FRAME = 4 * 2 ** 20 - 4;
export const BUCKET_BASE = [256, 288, 336, 368, 416, 464];
export const NOMINAL = [640, 360];

const EMPTY = new Uint8Array(0);
const u16 = (n) => new Uint8Array([(n >>> 8) & 255, n & 255]);
const subtle = () => globalThis.crypto.subtle;
const aesKey = (raw, use) => subtle().importKey('raw', raw, { name: 'AES-GCM' }, false, use);
const isTrack = (t) => t === CAMERA || t === SCREEN;
const is16 = (s) => Number.isInteger(s) && s >= 0 && s < 65536;
const ratchet1 = (key) => hkdf(key, EMPTY, utf8('osyr-call ratchet v1'), 32);
const ratchetG = (key) => hkdf(key, EMPTY, utf8('osyr-group ratchet v1'), 32);

export async function trackKeys(kDir, t) {
  if (!isTrack(t) || !(kDir instanceof Uint8Array) || kDir.length !== 32) throw new Error('bad track');
  return [await hkdf(kDir, EMPTY, concat(utf8('osyr-call track key v1'), new Uint8Array([t])), 32),
    await hkdf(kDir, EMPTY, concat(utf8('osyr-call track salt v1'), new Uint8Array([t])), 12)];
}

export async function groupTrackKeys(K, t, slot, epoch) {
  if (!isTrack(t) || !is16(slot) || !is16(epoch)) throw new Error('bad track');
  const tail = concat(new Uint8Array([t]), u16(slot), u16(epoch));
  return [await hkdf(K, EMPTY, concat(utf8('osyr-group track key v1'), tail), 32),
    await hkdf(K, EMPTY, concat(utf8('osyr-group track salt v1'), tail), 12)];
}

export function kid1to1(t, step) {
  if (!isTrack(t) || !Number.isInteger(step) || step < 0 || step >= 2 ** 32) throw new Error('KID out of range');
  return t * 2 ** 32 + step;
}

export function kidGroup(t, slot, epoch, step) {
  if (!isTrack(t) || !is16(slot) || !is16(epoch) || !is16(step)) throw new Error('KID out of range');
  return t * 2 ** 48 + slot * 2 ** 32 + epoch * 2 ** 16 + step;
}

export function splitKidGroup(kid) {
  return [Math.floor(kid / 2 ** 48), Math.floor(kid / 2 ** 32) % 65536, Math.floor(kid / 2 ** 16) % 65536, kid % 65536];
}

export function bucketSize(n) {  // the smallest bucket that holds n bytes, or null above 4 MiB
  for (let i = 0; ; i++) {
    const b = BUCKET_BASE[i % 6] * 2 ** Math.floor(i / 6);
    if (b >= n) return b <= 4 * 2 ** 20 ? b : null;
  }
}

export function padVideo(frame) {
  if (frame.length > MAX_FRAME) throw new Error('frame too large');
  const out = new Uint8Array(bucketSize(frame.length + 4));
  const n = frame.length;
  out[0] = (n >>> 24) & 255; out[1] = (n >>> 16) & 255; out[2] = (n >>> 8) & 255; out[3] = n & 255;
  out.set(frame, 4);
  return out;
}

export function unpadVideo(p) {  // null unless canonical
  if (p.length < 4) return null;
  const n = ((p[0] << 24) >>> 0) + (p[1] << 16) + (p[2] << 8) + p[3];
  if (n > MAX_FRAME || bucketSize(n + 4) !== p.length) return null;
  let z = 0;
  for (let i = n + 4; i < p.length; i++) z |= p[i];
  return z ? null : p.slice(4, n + 4);
}

export function vp8Prefix(key) {
  return key ? new Uint8Array([0x10, 0, 0, 0x9d, 0x01, 0x2a, NOMINAL[0] & 255, NOMINAL[0] >> 8, NOMINAL[1] & 255, NOMINAL[1] >> 8])
    : new Uint8Array([0x11, 0, 0]);
}

export function splitPrefix(buf) {  // -> {key, len} for a canonical synthetic prefix, else null
  if (!buf.length) return null;
  const key = !(buf[0] & 1), p = vp8Prefix(key);
  if (buf.length < p.length) return null;
  for (let i = 0; i < p.length; i++) if (buf[i] !== p[i]) return null;
  return { key, len: p.length };
}

export const isKeyFrame = (frame) => frame.length > 0 && !(frame[0] & 1);

export function parseHeaderVideo(buf, maxKidLen) {  // RFC 9605 4.3, KID up to maxKidLen bytes -> {kid, ctr, len} | null
  if (buf.length < 1) return null;
  const first = buf[0];
  let o = 1;
  const read = (n) => {
    if (o + n > buf.length) return null;
    let v = 0;
    for (let i = 0; i < n; i++) v = v * 256 + buf[o + i];
    o += n;
    return v;
  };
  let kid = (first >> 4) & 7, ctr = first & 7;
  if (first & 0x80) { if (kid + 1 > maxKidLen) return null; kid = read(kid + 1); if (kid === null) return null; }
  if (first & 0x08) { if (ctr + 1 > 6) return null; ctr = read(ctr + 1); if (ctr === null) return null; }
  return { kid, ctr, len: o };
}

function nonce(salt, ctr) {
  const n = salt.slice();
  let x = ctr;
  for (let i = 11; i >= 4; i--) { n[i] ^= x % 256; x = Math.floor(x / 256); }
  return n;
}

// Steps of one sending track: one derivation per step, shared by parallel seals; keeps two.
class Steps {
  static async create(base, ratchet, ctr) {   // ratcheted up to the step of ctr (tests start at a far counter)
    const st = new Steps();
    let raw = base;
    const s0 = Math.floor(ctr / STEP);
    for (let s = 0; s < s0; s++) raw = await ratchet(raw);
    st.ratchet = ratchet; st.low = s0;
    st.map = new Map([[s0, Promise.resolve({ raw, key: await aesKey(raw, ['encrypt']) })]]);
    return st;
  }
  get(s) {
    let p = this.map.get(s);
    if (!p) {
      if (s < this.low) throw new Error('step gone');
      p = this.get(s - 1).then(async ({ raw }) => { const next = await this.ratchet(raw); return { raw: next, key: await aesKey(next, ['encrypt']) }; });
      this.map.set(s, p);
      for (const k of this.map.keys()) if (k < s - 1) this.map.delete(k);
      this.low = s - 1;
    }
    return p;
  }
}

async function sealWith(key, salt, kid, ctr, frame) {
  const aad = concat(vp8Prefix(isKeyFrame(frame)), frameHeader(kid, ctr));
  const ct = await subtle().encrypt({ name: 'AES-GCM', iv: nonce(salt, ctr), additionalData: aad, tagLength: 128 }, key, padVideo(frame));
  return concat(aad, new Uint8Array(ct));
}

// The receive state of one stream (a track of a sender in an epoch): steps and the replay window.
class Stream {
  static async create(base, salt, ratchet) {
    const s = new Stream();
    s.salt = salt; s.ratchet = ratchet; s.top = 0; s.highest = -1; s.seen = new Set(); s.expires = null;
    s.keys = new Map([[0, { raw: base, key: await aesKey(base, ['decrypt']) }]]);
    return s;
  }

  async open(buf, plen, hl, step, ctr, dropped) {
    if (ctr <= this.highest - REPLAY_WINDOW) { dropped.old++; return null; }
    if (this.seen.has(ctr)) { dropped.replay++; return null; }
    let k, pending = null;
    if (this.keys.has(step)) k = this.keys.get(step).key;
    else if (step === this.top + 1) {
      const raw = await this.ratchet(this.keys.get(this.top).raw);
      pending = { raw, key: await aesKey(raw, ['decrypt']) };
      k = pending.key;
    } else { dropped.nokey++; return null; }
    const aad = buf.subarray(0, plen + hl);
    let pt = null;
    try {
      pt = new Uint8Array(await subtle().decrypt({ name: 'AES-GCM', iv: nonce(this.salt, ctr), additionalData: aad, tagLength: 128 }, k, buf.subarray(plen + hl)));
    } catch (e) { pt = null; }
    pt = pt === null ? null : unpadVideo(pt);
    if (pt === null || isKeyFrame(pt) !== !(buf[0] & 1)) { dropped.bad++; return null; }
    if (this.seen.has(ctr)) { dropped.replay++; return null; }   // a twin finished first
    if (pending && step === this.top + 1) {     // only an authentic frame moves the ratchet
      this.keys.set(step, pending); this.top = step;
      for (const s of this.keys.keys()) if (s < step - 1) this.keys.delete(s);
    }
    this.seen.add(ctr);
    if (ctr > this.highest) {
      this.highest = ctr;
      for (const c of this.seen) if (c <= ctr - REPLAY_WINDOW) this.seen.delete(c);
    }
    return pt;
  }
}

const newDropped = () => ({ bad: 0, replay: 0, old: 0, nokey: 0, big: 0 });

// 1:1: one per direction and track; seal() takes its counter before any await (parallel seals never share one).
export class VideoSealer {
  static async create(kDir, t, opts = {}) {
    const v = new VideoSealer();
    const [base, salt] = await trackKeys(kDir, t);
    v.t = t; v.salt = salt; v.ctr = opts.startCounter ?? 0; v.steps = await Steps.create(base, ratchet1, v.ctr);
    return v;
  }

  async seal(frame) {
    if (frame.length > MAX_FRAME) throw new Error('frame too large');
    const ctr = this.ctr;
    if (ctr >= CTR_MAX_1TO1) throw new Error('frame counter exhausted');
    this.ctr = ctr + 1;
    const step = Math.floor(ctr / STEP);
    const { key } = await this.steps.get(step);
    return sealWith(key, this.salt, kid1to1(this.t, step), ctr, frame);
  }
}

// 1:1: one per receiving direction, every track: open(buf) -> {t, frame} or null (counted in this.dropped).
export class VideoOpener {
  static async create(kDir) {
    const v = new VideoOpener();
    v.streams = new Map();
    for (const t of TRACKS) { const [b, s] = await trackKeys(kDir, t); v.streams.set(t, await Stream.create(b, s, ratchet1)); }
    v.dropped = newDropped();
    return v;
  }

  async open(buf) {
    const p = splitPrefix(buf);
    if (!p) { this.dropped.bad++; return null; }
    const h = parseHeaderVideo(buf.subarray(p.len), 5);
    if (!h || buf.length < p.len + h.len + 16) { this.dropped.bad++; return null; }
    const t = Math.floor(h.kid / 2 ** 32), step = h.kid % 2 ** 32;
    if (!isTrack(t) || h.ctr >= CTR_MAX_1TO1 || step !== Math.floor(h.ctr / STEP)) { this.dropped.bad++; return null; }
    const frame = await this.streams.get(t).open(buf, p.len, h.len, step, h.ctr, this.dropped);
    return frame ? { t, frame } : null;
  }
}

// Group: one per track of this member; setKey() at each epoch switch (as GroupSealer).
export class GroupVideoSealer {
  constructor(slot, t) { this.slot = slot; this.t = t; this.epoch = null; this.ctr = 0; }

  async setKey(epoch, K, startCounter = 0) {
    const [base, salt] = await groupTrackKeys(K, this.t, this.slot, epoch);
    this.steps = await Steps.create(base, ratchetG, startCounter); this.epoch = epoch; this.ctr = startCounter; this.salt = salt;
  }

  async seal(frame) {
    if (this.epoch === null) throw new Error('no sender key yet');
    if (frame.length > MAX_FRAME) throw new Error('frame too large');
    const ctr = this.ctr, epoch = this.epoch, salt = this.salt, steps = this.steps;
    if (ctr >= CTR_MAX_GROUP) throw new Error('frame counter exhausted');
    this.ctr = ctr + 1;
    const step = Math.floor(ctr / STEP);
    const { key } = await steps.get(step);
    return sealWith(key, salt, kidGroup(this.t, this.slot, epoch, step), ctr, frame);
  }
}

// Group: one per member for every sender, track and epoch: open(buf) -> {slot, t, frame} or null.
export class GroupVideoOpener {
  constructor() { this.streams = new Map(); this.dropped = newDropped(); }

  async addKey(slot, epoch, K) {
    for (const t of TRACKS) {
      const id = `${t}/${slot}/${epoch}`;
      if (this.streams.has(id)) continue;
      this.streams.set(id, null);   // (taken: a second addKey meanwhile does nothing)
      const [b, s] = await groupTrackKeys(K, t, slot, epoch);
      this.streams.set(id, await Stream.create(b, s, ratchetG));
    }
  }

  retire(belowEpoch, atMs) {
    for (const [id, st] of this.streams) {
      if (st && +id.split('/')[2] < belowEpoch && (st.expires === null || st.expires > atMs)) st.expires = atMs;
    }
  }

  forget(slot) { for (const id of [...this.streams.keys()]) if (+id.split('/')[1] === slot) this.streams.delete(id); }

  async open(buf, now = (globalThis.performance ? performance.now() : Date.now())) {
    for (const [id, st] of this.streams) if (st && st.expires !== null && st.expires <= now) this.streams.delete(id);
    const p = splitPrefix(buf);
    if (!p) { this.dropped.bad++; return null; }
    const h = parseHeaderVideo(buf.subarray(p.len), 7);
    if (!h || buf.length < p.len + h.len + 16) { this.dropped.bad++; return null; }
    const [t, slot, epoch, step] = splitKidGroup(h.kid);
    if (!isTrack(t) || h.ctr >= CTR_MAX_GROUP || step !== Math.floor(h.ctr / STEP)) { this.dropped.bad++; return null; }
    const st = this.streams.get(`${t}/${slot}/${epoch}`);
    if (!st) { this.dropped.nokey++; return null; }
    const frame = await st.open(buf, p.len, h.len, step, h.ctr, this.dropped);
    return frame ? { slot, t, frame } : null;
  }
}
