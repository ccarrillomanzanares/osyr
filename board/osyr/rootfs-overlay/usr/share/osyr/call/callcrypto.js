// OSYR private calls: the crypto core (docs/CALLS-PLAN.md, sections 5.1, 5.3 and 5.4).
//
// Runs as an ES module in browsers (page and worker) and in node (19 or later). X-Wing comes from the
// vendored @noble/post-quantum (vendor/noble, pinned, hashes in vendor/HASHES); everything else is
// WebCrypto (SHA-256, HMAC, HKDF, AES-256-GCM). Nothing is fetched at run time.
//
// Byte-exact definitions (the Python reference osyr/call/callcrypto.py gives the same bytes; the
// shared vectors are tests/call_vectors.json):
//
//   link      "v1." || base64url(s), s = 32 random bytes, no padding. The page URL carries it after '#'.
//   HKDF      RFC 5869 with SHA-256; "salt empty" equals 32 zero bytes.
//   room      HKDF(s, salt empty, "osyr-call room v1", 16)
//   join      HKDF(s, salt empty, "osyr-call join v1", 32);  join_hash = SHA-256(join)
//   psk       HKDF(s, salt empty, "osyr-call psk v1", 32)
//   commit    c = SHA-256("osyr-call commit v1" || nB), nB = 32 random bytes (guest B)
//   caps      an ASCII string (printable, at most 256 bytes) such as "codec=opus", hashed exactly as
//             sent (the page sends only the codec: nothing that tells which browser or API it is)
//   th        SHA-256("osyr-call v1" || room || c || pkA || nB || ct || u16(len capsA) || capsA
//                     || u16(len capsB) || capsB)          u16 = 2 bytes big-endian
//   keys      HKDF(ikm = X-Wing ss, salt = psk, info = "osyr-call <label> v1" || th, length), labels:
//             "sig" 32, "ab" 32, "ba" 32, "salt ab" 12, "salt ba" 12, "conf" 32
//             (HKDF-Extract(salt = psk, ss) then Expand, as section 5.3 step 4)
//   confirm   HMAC-SHA256(k_conf, side || th), side = "a" (caller) or "b" (guest)
//   sealed    AES-256-GCM with k_sig; nonce = side || 00 00 00 || u64(n); aad = side || u64(n);
//             n counts from 0 for each side; the confirm is n = 0. A receiver takes only n = next.
//   SAS       h = SHA-256("osyr-call sas v1" || room || pkA || nB); the first 24 bits, 6 at a time,
//             index SAS_EMOJI (most significant first)
//   frame     header || AES-256-GCM(key_e, nonce = salt XOR u96(ctr), aad = header, padded) (tag 16)
//             padded = u16(len frame) || frame || zero bytes, to the next multiple of FRAME_PAD (128):
//             every voice frame (Opus up to 126 bytes) is the same size on the wire, so its size does
//             not tell what was said (VBR leak). The opener refuses any other padding. The header
//             length depends only on the counter (1-7 bytes), never on the content.
//             header = RFC 9605 section 4.3: |X|K K K|Y|C C C| then KID and CTR bytes, shortest form;
//             KID = e = floor(ctr / 2^20); key_0 = k_ab or k_ba, key_(e+1) = HKDF(key_e, salt empty,
//             "osyr-call ratchet v1", 32). The salt stays. 0 <= ctr < 2^48.
//
//   personal link (5.7)  "r2." || base64url(L) || "." || base64url(C), L = 32 random bytes,
//             C = SHA-256(pk)[0:16] with pk the link's OWN X-Wing public key (not the call card's)
//             lid = HKDF(L || C, salt empty, "osyr-call link id v2", 16)   (the server's id of the link)
//             lkey = HKDF(L || C, salt empty, "osyr-call link key v2", 32)
//             link card = nonce(12) || AES-256-GCM(lkey, nonce, aad = "osyr-call link card v2" || lid,
//                         JSON {"pk": b64url(X-Wing pk), "name", "hours"}), base64url; refused unless
//                         SHA-256(pk)[0:16] = C (whoever takes a link id over cannot swap the key)
//             ring = 0x03 || ct(1120) || nonce(12) || AES-256-GCM(HKDF(ss, salt empty,
//                    "osyr-call ring v1" || ct, 32), nonce, aad = 0x03 || ct, JSON {"s","t"})
//                    with (ct, ss) = X-Wing encapsulation to pk, s = "v1." link of the new room,
//                    t = unix seconds; base64 (standard) for link.ring
//
// Handshake messages are JSON objects with base64url fields:
//   B -> A  {"t":"commit","c":..}                     A -> B  {"t":"hello","pk":..,"caps":".."}
//   B -> A  {"t":"reveal","n":..,"ct":..,"caps":".."}  both   {"t":"confirm","n":0,"box":..}
//   after both confirms, sealed signalling:           {"t":"sealed","n":1,2,..,"box":..}
// Any check that fails throws NotSecure and the handshake object refuses everything afterwards.

import { ml_kem768_x25519 as XWing } from './vendor/noble/post-quantum/hybrid.js';

export const VERSION = 'v1';
export const XWING_PK = 1216;
export const XWING_CT = 1120;
export const FRAME_RATCHET = 2 ** 20;   // frames per key epoch
export const FRAME_CTR_MAX = 2 ** 48;   // a sealer refuses this counter and beyond
export const REPLAY_WINDOW = 128;       // frames behind the highest one that may still arrive
export const FRAME_PAD = 128;           // sealed frame plaintext is u16 length || frame || zeros, a multiple of this

export function padFrame(frame) {
  if (frame.length > 65535) throw new Error('frame too large');
  const out = new Uint8Array(Math.ceil((frame.length + 2) / FRAME_PAD) * FRAME_PAD);
  out[0] = frame.length >> 8; out[1] = frame.length & 255;
  out.set(frame, 2);
  return out;
}

export function unpadFrame(p) {  // null unless canonical: length multiple of FRAME_PAD, minimal, zeros after
  if (p.length < FRAME_PAD || p.length % FRAME_PAD) return null;
  const n = (p[0] << 8) | p[1];
  if (n + 2 > p.length || Math.ceil((n + 2) / FRAME_PAD) * FRAME_PAD !== p.length) return null;
  let z = 0;
  for (let i = n + 2; i < p.length; i++) z |= p[i];
  return z ? null : p.slice(2, n + 2);
}

// 64 check-code emoji, each one code point with emoji presentation; English names for the code.
// The page translates the names (i18n.json); the order here is part of the protocol.
export const SAS_EMOJI = [
  ['🐶', 'dog'], ['🐱', 'cat'], ['🦁', 'lion'], ['🐴', 'horse'], ['🦄', 'unicorn'], ['🐷', 'pig'],
  ['🐘', 'elephant'], ['🐰', 'rabbit'], ['🐼', 'panda'], ['🐓', 'rooster'], ['🐧', 'penguin'],
  ['🐢', 'turtle'], ['🐟', 'fish'], ['🐙', 'octopus'], ['🦋', 'butterfly'], ['🌷', 'tulip'],
  ['🌳', 'tree'], ['🌵', 'cactus'], ['🍄', 'mushroom'], ['🌍', 'globe'], ['🌙', 'moon'],
  ['🔥', 'fire'], ['🌈', 'rainbow'], ['🍎', 'apple'], ['🍌', 'banana'], ['🍇', 'grapes'],
  ['🍓', 'strawberry'], ['🍒', 'cherries'], ['🍋', 'lemon'], ['🥕', 'carrot'], ['🌽', 'corn'],
  ['🍕', 'pizza'], ['🍔', 'burger'], ['🎂', 'cake'], ['🍪', 'cookie'], ['🍩', 'doughnut'],
  ['🧀', 'cheese'], ['🏀', 'basketball'], ['🎸', 'guitar'], ['🎺', 'trumpet'], ['🥁', 'drum'],
  ['🎈', 'balloon'], ['🎁', 'gift'], ['🔑', 'key'], ['🔨', 'hammer'], ['💡', 'light bulb'],
  ['📚', 'books'], ['🔔', 'bell'], ['🚲', 'bicycle'], ['🚗', 'car'], ['🚀', 'rocket'],
  ['🚂', 'train'], ['🚁', 'helicopter'], ['🏠', 'house'], ['👑', 'crown'], ['💎', 'diamond'],
  ['🎩', 'top hat'], ['👓', 'glasses'], ['🧦', 'socks'], ['🌂', 'umbrella'], ['🐝', 'bee'],
  ['🦀', 'crab'], ['🐸', 'frog'], ['🦉', 'owl'],
];

export class NotSecure extends Error {
  constructor(why) { super('not secure: ' + why); this.name = 'NotSecure'; this.why = why; }
}

// ---------- bytes ----------

const te = new TextEncoder();
const subtle = () => {
  const s = globalThis.crypto && globalThis.crypto.subtle;
  if (!s) throw new Error('WebCrypto is not available (the page needs a secure origin)');
  return s;
};

export const utf8 = (str) => te.encode(str);

export function concat(...parts) {
  let n = 0;
  for (const p of parts) n += p.length;
  const out = new Uint8Array(n);
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out;
}

export function randomBytes(n) {
  const b = new Uint8Array(n);
  globalThis.crypto.getRandomValues(b);
  return b;
}

const u16 = (n) => new Uint8Array([(n >>> 8) & 255, n & 255]);

function u64(n) {  // 0 <= n < 2^53
  const b = new Uint8Array(8);
  let x = n;
  for (let i = 7; i >= 0; i--) { b[i] = x % 256; x = Math.floor(x / 256); }
  return b;
}

export function equalBytes(a, b) {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a[i] ^ b[i];
  return d === 0;
}

export function toHex(b) { return Array.from(b, (x) => x.toString(16).padStart(2, '0')).join(''); }

export function fromHex(h) {
  if (typeof h !== 'string' || h.length % 2 || /[^0-9a-f]/i.test(h)) throw new Error('bad hex');
  const b = new Uint8Array(h.length / 2);
  for (let i = 0; i < b.length; i++) b[i] = parseInt(h.substr(2 * i, 2), 16);
  return b;
}

const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';

export function b64url(b) {
  let s = '';
  for (let i = 0; i < b.length; i += 3) {
    const n = (b[i] << 16) | ((b[i + 1] ?? 0) << 8) | (b[i + 2] ?? 0);
    s += B64[n >> 18] + B64[(n >> 12) & 63];
    if (i + 1 < b.length) s += B64[(n >> 6) & 63];
    if (i + 2 < b.length) s += B64[n & 63];
  }
  return s;
}

// Strict: only the url alphabet, no padding, and the canonical form (unused bits zero).
export function fromB64url(s, len) {
  if (typeof s !== 'string' || /[^A-Za-z0-9_-]/.test(s) || s.length % 4 === 1) throw new Error('bad base64url');
  const out = new Uint8Array(Math.floor(s.length * 3 / 4));
  let o = 0;
  for (let i = 0; i < s.length; i += 4) {
    const c = [0, 1, 2, 3].map((k) => (i + k < s.length ? B64.indexOf(s[i + k]) : 0));
    const n = (c[0] << 18) | (c[1] << 12) | (c[2] << 6) | c[3];
    out[o++] = n >> 16;
    if (i + 2 < s.length) out[o++] = (n >> 8) & 255;
    if (i + 3 < s.length) out[o++] = n & 255;
  }
  if (b64url(out) !== s) throw new Error('bad base64url');
  if (len !== undefined && out.length !== len) throw new Error('bad length');
  return out;
}

// ---------- WebCrypto primitives ----------

export async function sha256(...parts) {
  return new Uint8Array(await subtle().digest('SHA-256', concat(...parts)));
}

export async function hmac(key, ...parts) {
  const k = await subtle().importKey('raw', key, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await subtle().sign('HMAC', k, concat(...parts)));
}

export async function hkdf(ikm, salt, info, length) {
  const k = await subtle().importKey('raw', ikm, 'HKDF', false, ['deriveBits']);
  const bits = await subtle().deriveBits({ name: 'HKDF', hash: 'SHA-256', salt, info }, k, length * 8);
  return new Uint8Array(bits);
}

const EMPTY = new Uint8Array(0);
const aesKey = (raw, use) => subtle().importKey('raw', raw, { name: 'AES-GCM' }, false, use);

async function gcmSeal(key, nonce, aad, pt) {
  return new Uint8Array(await subtle().encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, key, pt));
}

async function gcmOpen(key, nonce, aad, ct) {  // null when it does not open
  try {
    return new Uint8Array(await subtle().decrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, key, ct));
  } catch (e) {
    return null;
  }
}

// ---------- X-Wing (draft-connolly-cfrg-xwing-kem-11) ----------

export const xwing = {
  keygen(seed = randomBytes(32)) {  // -> {secretKey (32-byte seed), publicKey (1216)}
    return XWing.keygen(seed);
  },
  encapsulate(pk, eseed = randomBytes(64)) {  // -> {cipherText (1120), sharedSecret (32)}
    return XWing.encapsulate(pk, eseed);
  },
  decapsulate(ct, sk) { return XWing.decapsulate(ct, sk); },
};

// ---------- the link (5.1) ----------

export function newLinkSecret() { return randomBytes(32); }

export function linkString(s) {
  if (!(s instanceof Uint8Array) || s.length !== 32) throw new Error('the link secret must be 32 bytes');
  return 'v1.' + b64url(s);
}

// Accepts "v1.<s>", "#v1.<s>" or a whole URL with that fragment. Throws on anything else.
export function parseLink(text) {
  if (typeof text !== 'string') throw new Error('not a call link');
  const i = text.indexOf('#');
  const frag = i >= 0 ? text.slice(i + 1) : text;
  if (!frag.startsWith('v1.')) throw new Error('not a call link (or a newer version)');
  try { return fromB64url(frag.slice(3), 32); } catch (e) { throw new Error('not a call link'); }
}

export const LINK_COMMIT = 16;

export function parseMyLink(text) {  // "r2.<L>.<C>" (or a URL/fragment with it) -> {L (32 bytes), C (16)}; throws
  if (typeof text !== 'string') throw new Error('not a call link');
  const i = text.indexOf('#');
  const frag = i >= 0 ? text.slice(i + 1) : text;
  const m = /^r2\.([A-Za-z0-9_-]{43})\.([A-Za-z0-9_-]{22})$/.exec(frag);
  if (!m) throw new Error('not a personal call link');
  return { L: fromB64url(m[1], 32), C: fromB64url(m[2], LINK_COMMIT) };
}

export async function deriveMyLink(L, C) {  // -> {lid (16 bytes), lkey (32 bytes), commit}
  if (!(L instanceof Uint8Array) || L.length !== 32) throw new Error('the link secret must be 32 bytes');
  if (!(C instanceof Uint8Array) || C.length !== LINK_COMMIT) throw new Error('the link commitment must be 16 bytes');
  const ikm = concat(L, C);
  return { lid: await hkdf(ikm, EMPTY, utf8('osyr-call link id v2'), 16),
           lkey: await hkdf(ikm, EMPTY, utf8('osyr-call link key v2'), 32), commit: C };
}

export async function openLinkCard(lkey, lid, blob, commit) {  // -> {pk, name, hours} or null (also: a key not committed to)
  let raw;
  try { raw = fromB64url(blob); } catch (e) { return null; }
  if (raw.length < 12 + 16) return null;
  if (!(commit instanceof Uint8Array) || commit.length !== LINK_COMMIT) return null;
  const pt = await gcmOpen(await aesKey(lkey, ['decrypt']), raw.subarray(0, 12), concat(utf8('osyr-call link card v2'), lid), raw.subarray(12));
  if (!pt) return null;
  try {
    const d = JSON.parse(new TextDecoder().decode(pt));
    const pk = fromB64url(d.pk, XWING_PK);
    const h0 = (await sha256(pk)).subarray(0, LINK_COMMIT);
    let diff = 0;
    for (let k = 0; k < LINK_COMMIT; k++) diff |= h0[k] ^ commit[k];
    if (diff) return null;
    const h = Array.isArray(d.hours) && d.hours.length === 2 && d.hours.every((x) => Number.isInteger(x) && x >= 0 && x <= 24) ? d.hours : null;
    return { pk, name: typeof d.name === 'string' ? d.name.slice(0, 40) : '', hours: h };
  } catch (e) { return null; }
}

export async function sealRing(pk, s, now = Date.now()) {  // the ring of a personal link call -> bytes
  const { cipherText: ct, sharedSecret: ss } = xwing.encapsulate(pk);
  const key = await hkdf(ss, EMPTY, concat(utf8('osyr-call ring v1'), ct), 32);
  const nonce = randomBytes(12);
  const head = concat(new Uint8Array([3]), ct);
  const body = utf8(JSON.stringify({ s: linkString(s), t: Math.floor(now / 1000) }));
  return concat(head, nonce, await gcmSeal(await aesKey(key, ['encrypt']), nonce, head, body));
}

export async function deriveLink(s) {
  if (!(s instanceof Uint8Array) || s.length !== 32) throw new Error('the link secret must be 32 bytes');
  const room = await hkdf(s, EMPTY, utf8('osyr-call room v1'), 16);
  const join = await hkdf(s, EMPTY, utf8('osyr-call join v1'), 32);
  const psk = await hkdf(s, EMPTY, utf8('osyr-call psk v1'), 32);
  return { room, join, joinHash: await sha256(join), psk };
}

// ---------- handshake (5.3) ----------

function checkCaps(caps) {
  if (typeof caps !== 'string' || caps.length > 256 || /[^\x20-\x7e]/.test(caps)) throw new NotSecure('bad capabilities');
  return utf8(caps);
}

export function encodeCaps(obj) {
  return Object.keys(obj).sort().map((k) => `${k}=${obj[k]}`).join(';');
}

export function parseCaps(str) {
  const out = {};
  for (const part of String(str).split(';')) {
    if (!part) continue;
    const j = part.indexOf('=');
    if (j > 0) out[part.slice(0, j)] = part.slice(j + 1);
  }
  return out;
}

export const commitOf = (nB) => sha256(utf8('osyr-call commit v1'), nB);

export async function sasOf(room, pkA, nB) {
  const h = await sha256(utf8('osyr-call sas v1'), room, pkA, nB);
  const v = (h[0] << 16) | (h[1] << 8) | h[2];
  return [18, 12, 6, 0].map((sh) => (v >> sh) & 63);
}

export async function transcript(room, c, pkA, nB, ct, capsA, capsB) {
  const a = utf8(capsA), b = utf8(capsB);
  return sha256(utf8('osyr-call v1'), room, c, pkA, nB, ct, u16(a.length), a, u16(b.length), b);
}

export async function keySchedule(ss, psk, th) {
  const k = (label, n) => hkdf(ss, psk, concat(utf8(`osyr-call ${label} v1`), th), n);
  return {
    sig: await k('sig', 32), ab: await k('ab', 32), ba: await k('ba', 32),
    saltAb: await k('salt ab', 12), saltBa: await k('salt ba', 12), conf: await k('conf', 32),
  };
}

const SIDE = { a: 0x61, b: 0x62 };

function sigNonce(side, n) { return concat(new Uint8Array([SIDE[side], 0, 0, 0]), u64(n)); }
function sigAad(side, n) { return concat(new Uint8Array([SIDE[side]]), u64(n)); }

class Handshake {
  constructor(side, s, caps) {
    this.side = side;            // 'a' caller, 'b' guest
    this.peer = side === 'a' ? 'b' : 'a';
    this.s = s;
    this.caps = caps;
    this.capsBytes = checkCaps(caps);
    this.state = 'start';
    this.failed = null;
    this.sendN = 0;
    this.recvN = 0;
    this.myConfirmSent = false;
    this.peerConfirmed = false;
  }

  get ready() { return this.state === 'ready'; }

  fail(why) {
    this.failed = why;
    this.state = 'failed';
    this.keys = null;
    this.sigKey = null;
    throw new NotSecure(why);
  }

  guard(ok, why) { if (!ok) this.fail(why); }

  async afterSecret(ss, ct) {
    this.ct = ct;
    this.th = await transcript(this.link.room, this.c, this.pkA, this.nB, ct, this.capsA, this.capsB);
    this.keys = await keySchedule(ss, this.link.psk, this.th);
    this.sigKey = await aesKey(this.keys.sig, ['encrypt', 'decrypt']);
    this.sas = await sasOf(this.link.room, this.pkA, this.nB);
  }

  async sealRaw(t, pt) {
    const n = this.sendN++;
    const box = await gcmSeal(this.sigKey, sigNonce(this.side, n), sigAad(this.side, n), pt);
    return { t, n, box: b64url(box) };
  }

  async openRaw(msg) {
    this.guard(Number.isSafeInteger(msg.n) && msg.n === this.recvN, 'out of order');
    let box;
    try { box = fromB64url(msg.box); } catch (e) { this.fail('bad message'); }
    const pt = await gcmOpen(this.sigKey, sigNonce(this.peer, msg.n), sigAad(this.peer, msg.n), box);
    this.guard(pt !== null, 'a message did not open');
    this.recvN++;
    return pt;
  }

  async confirmMessage() {
    const mac = await hmac(this.keys.conf, new Uint8Array([SIDE[this.side]]), this.th);
    this.myConfirmSent = true;
    return this.sealRaw('confirm', mac);
  }

  async onConfirm(msg) {
    this.guard(this.keys && !this.peerConfirmed, 'unexpected confirm');
    const pt = await this.openRaw(msg);
    const want = await hmac(this.keys.conf, new Uint8Array([SIDE[this.peer]]), this.th);
    this.guard(equalBytes(pt, want), 'key confirmation failed');
    this.peerConfirmed = true;
    if (this.myConfirmSent) this.state = 'ready';
    return [];
  }

  // Dispatch one message from the other side; returns the messages to send back, in order.
  async receive(msg) {
    if (this.failed) throw new NotSecure(this.failed);
    if (!msg || typeof msg !== 'object') this.fail('bad message');
    try {
      return await this.handle(msg);
    } catch (e) {
      if (e instanceof NotSecure) throw e;
      this.fail('bad message');
    }
  }

  // The check code: 4 indexes into SAS_EMOJI. Only once both confirms matched.
  get sasIndexes() {
    if (!this.ready) throw new Error('the check code exists only after the handshake');
    return this.sas.slice();
  }

  get sasEmoji() { return this.sasIndexes.map((i) => SAS_EMOJI[i]); }

  // Sealed signalling after the handshake: bytes (or a JSON-able value) in, message out.
  async sealSignal(payload) {
    if (!this.ready) throw new Error('not ready');
    const pt = payload instanceof Uint8Array ? payload : utf8(JSON.stringify(payload));
    return this.sealRaw('sealed', pt);
  }

  async openSignal(msg) {
    if (this.failed) throw new NotSecure(this.failed);
    if (!this.ready) throw new Error('not ready');
    this.guard(msg && msg.t === 'sealed', 'bad message');
    return this.openRaw(msg);
  }

  async openSignalJSON(msg) { return JSON.parse(new TextDecoder().decode(await this.openSignal(msg))); }

  // Raw media keys for the frame worker (transfer them, then forget them here).
  mediaKeys() {
    if (!this.ready) throw new Error('not ready');
    const ab = { key: this.keys.ab.slice(), salt: this.keys.saltAb.slice() };
    const ba = { key: this.keys.ba.slice(), salt: this.keys.saltBa.slice() };
    return this.side === 'a' ? { send: ab, recv: ba } : { send: ba, recv: ab };
  }
}

export class Caller extends Handshake {
  // opts.seed: 32-byte X-Wing key seed (tests only). opts.link: a group link's {room, psk} (groupcrypto.js).
  static async create(s, caps, opts = {}) {
    const h = new Caller('a', s, caps);
    h.link = opts.link ?? await deriveLink(s);
    const kp = xwing.keygen(opts.seed ?? randomBytes(32));
    h.sk = kp.secretKey;
    h.pkA = kp.publicKey;
    h.capsA = caps;
    return h;
  }

  async handle(msg) {
    if (msg.t === 'commit') {
      this.guard(this.state === 'start', 'unexpected commit');
      this.c = fromB64url(msg.c, 32);
      this.state = 'committed';
      return [{ t: 'hello', pk: b64url(this.pkA), caps: this.capsA }];
    }
    if (msg.t === 'reveal') {
      this.guard(this.state === 'committed', 'unexpected reveal');
      const nB = fromB64url(msg.n, 32);
      const ct = fromB64url(msg.ct, XWING_CT);
      checkCaps(msg.caps);
      this.guard(equalBytes(await commitOf(nB), this.c), 'commitment does not match');
      this.nB = nB;
      this.capsB = msg.caps;
      let ss;
      try { ss = xwing.decapsulate(ct, this.sk); } catch (e) { this.fail('bad ciphertext'); }
      await this.afterSecret(ss, ct);
      this.sk = null;
      this.state = 'keyed';
      const out = [await this.confirmMessage()];
      if (this.peerConfirmed) this.state = 'ready';
      return out;
    }
    if (msg.t === 'confirm') return this.onConfirm(msg);
    this.fail('unexpected message');
  }
}

export class Guest extends Handshake {
  // opts.nonce: 32-byte nB, opts.eseed: 64-byte encapsulation randomness (tests only). opts.link: as Caller.
  static async create(s, caps, opts = {}) {
    const h = new Guest('b', s, caps);
    h.link = opts.link ?? await deriveLink(s);
    h.nB = opts.nonce ?? randomBytes(32);
    h.eseed = opts.eseed ?? null;
    h.capsB = caps;
    h.c = await commitOf(h.nB);
    return h;
  }

  commitMessage() {
    this.guard(this.state === 'start', 'commit already sent');
    this.state = 'committed';
    return { t: 'commit', c: b64url(this.c) };
  }

  async handle(msg) {
    if (msg.t === 'hello') {
      this.guard(this.state === 'committed', 'unexpected hello');
      const pk = fromB64url(msg.pk, XWING_PK);
      checkCaps(msg.caps);
      this.pkA = pk;
      this.capsA = msg.caps;
      let enc;
      try { enc = xwing.encapsulate(pk, this.eseed ?? randomBytes(64)); } catch (e) { this.fail('bad public key'); }
      this.eseed = null;
      await this.afterSecret(enc.sharedSecret, enc.cipherText);
      this.state = 'keyed';
      const reveal = { t: 'reveal', n: b64url(this.nB), ct: b64url(enc.cipherText), caps: this.capsB };
      return [reveal, await this.confirmMessage()];
    }
    if (msg.t === 'confirm') return this.onConfirm(msg);
    this.fail('unexpected message');
  }
}

// ---------- voice frames (5.4) ----------

// RFC 9605 section 4.3 header, shortest form.
export function frameHeader(kid, ctr) {
  const enc = (v) => {  // minimal big-endian bytes, at least one
    const out = [];
    let x = v;
    do { out.unshift(x % 256); x = Math.floor(x / 256); } while (x > 0);
    return out;
  };
  let first = 0;
  const tail = [];
  if (kid < 8) first |= kid << 4;
  else { const b = enc(kid); first |= 0x80 | ((b.length - 1) << 4); tail.push(...b); }
  if (ctr < 8) first |= ctr;
  else { const b = enc(ctr); first |= 0x08 | (b.length - 1); tail.push(...b); }
  return new Uint8Array([first, ...tail]);
}

// -> {kid, ctr, len} or null. Accepts any valid RFC 9605 form; refuses ctr >= FRAME_CTR_MAX.
export function parseFrameHeader(buf) {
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
  let kid = (first >> 4) & 7;
  if (first & 0x80) { if (kid + 1 > 6) return null; kid = read(kid + 1); if (kid === null) return null; }
  let ctr = first & 7;
  if (first & 0x08) { if (ctr + 1 > 6) return null; ctr = read(ctr + 1); if (ctr === null) return null; }
  if (ctr >= FRAME_CTR_MAX) return null;
  return { kid, ctr, len: o };
}

function frameNonce(salt, ctr) {
  const n = salt.slice();
  const c = u64(ctr);
  for (let i = 0; i < 8; i++) n[4 + i] ^= c[i];
  return n;
}

export const ratchetKey = (key) => hkdf(key, EMPTY, utf8('osyr-call ratchet v1'), 32);

// One per sending direction. seal() never reuses a counter (it is taken before any await, so
// parallel seals get different ones); it throws at FRAME_CTR_MAX.
export class FrameSealer {
  static async create(key, salt, opts = {}) {
    if (key.length !== 32 || salt.length !== 12) throw new Error('bad frame key');
    const f = new FrameSealer();
    f.salt = salt.slice();
    // Tests only: startCounter, and keyIsEpochKey when key is already that counter's epoch key
    // (otherwise the key is ratcheted up to it, one HKDF per epoch).
    f.ctr = opts.startCounter ?? 0;
    const e0 = Math.floor(f.ctr / FRAME_RATCHET);
    let raw = key.slice();
    if (!opts.keyIsEpochKey) for (let e = 0; e < e0; e++) raw = await ratchetKey(raw);
    f.epochs = new Map([[e0, Promise.resolve({ raw, key: await aesKey(raw, ['encrypt']) })]]);
    return f;
  }

  epochKey(e) {  // one derivation per epoch, shared by parallel seals; keeps two epochs
    let p = this.epochs.get(e);
    if (!p) {
      p = this.epochKey(e - 1).then(async ({ raw }) => {
        const next = await ratchetKey(raw);
        return { raw: next, key: await aesKey(next, ['encrypt']) };
      });
      this.epochs.set(e, p);
      for (const k of this.epochs.keys()) if (k < e - 1) this.epochs.delete(k);
    }
    return p;
  }

  async seal(frame) {
    const ctr = this.ctr;
    if (ctr >= FRAME_CTR_MAX) throw new Error('frame counter exhausted');
    this.ctr = ctr + 1;
    const epoch = Math.floor(ctr / FRAME_RATCHET);
    const { key } = await this.epochKey(epoch);
    const header = frameHeader(epoch, ctr);
    return concat(header, await gcmSeal(key, frameNonce(this.salt, ctr), header, padFrame(frame)));
  }
}

// One per receiving direction. open() returns the frame or null (drop: silence, never noise) and
// counts the reason in this.dropped.
export class FrameOpener {
  static async create(key, salt) {
    if (key.length !== 32 || salt.length !== 12) throw new Error('bad frame key');
    const f = new FrameOpener();
    f.salt = salt.slice();
    f.keys = new Map([[0, { raw: key.slice(), key: await aesKey(key, ['decrypt']) }]]);
    f.top = 0;            // highest epoch derived
    f.highest = -1;       // highest counter accepted
    f.seen = new Set();   // accepted counters within the window
    f.dropped = { bad: 0, replay: 0, old: 0, epoch: 0 };
    return f;
  }

  async keyFor(epoch) {  // derive forward at most one epoch past the top; keep two
    if (this.keys.has(epoch)) return this.keys.get(epoch).key;
    if (epoch !== this.top + 1) return null;
    const raw = await ratchetKey(this.keys.get(this.top).raw);
    return { pending: true, raw, key: await aesKey(raw, ['decrypt']) };
  }

  async open(buf) {
    const h = parseFrameHeader(buf);
    if (!h || buf.length < h.len + 16) { this.dropped.bad++; return null; }
    const { kid, ctr } = h;
    if (kid !== Math.floor(ctr / FRAME_RATCHET)) { this.dropped.bad++; return null; }
    if (ctr <= this.highest - REPLAY_WINDOW) { this.dropped.old++; return null; }
    if (this.seen.has(ctr)) { this.dropped.replay++; return null; }
    let k = await this.keyFor(kid);
    if (!k) { this.dropped.epoch++; return null; }
    const pending = k.pending ? k : null;
    if (pending) k = pending.key;
    const header = buf.subarray(0, h.len);
    const padded = await gcmOpen(k, frameNonce(this.salt, ctr), header, buf.subarray(h.len));
    const pt = padded === null ? null : unpadFrame(padded);
    if (pt === null) { this.dropped.bad++; return null; }
    if (this.seen.has(ctr)) { this.dropped.replay++; return null; }  // a twin finished first
    if (pending && kid === this.top + 1) {  // only an authentic frame moves the ratchet
      this.keys.set(kid, { raw: pending.raw, key: pending.key });
      this.top = kid;
      for (const e of this.keys.keys()) if (e < kid - 1) this.keys.delete(e);
    }
    this.seen.add(ctr);
    if (ctr > this.highest) {
      this.highest = ctr;
      for (const c of this.seen) if (c <= ctr - REPLAY_WINDOW) this.seen.delete(c);
    }
    return pt;
  }
}
