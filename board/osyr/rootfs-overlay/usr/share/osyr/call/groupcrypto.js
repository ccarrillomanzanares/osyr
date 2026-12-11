// OSYR private group calls: the crypto core (docs/GROUP-CALLS-PLAN.md, sections 5 and 6; formats in 5.3).
//
// Built on callcrypto.js (the 1:1 handshake runs unchanged on every pair). The Python reference
// osyr/call/groupcrypto.py gives the same bytes; tests/group_vectors.json is made there and replayed here.
//
//   groupLinkString / parseGroupLink / deriveGroupLink    the g1 link
//   kidOf / splitKid                                     KID = slot*2^32 + epoch*2^16 + step (48 bits)
//   GroupSealer / GroupOpener                            voice frames with sender keys, padded to 64
//   GroupMember                                          pairs, epochs, sender keys, group check code
//
// GroupMember is transport-free: receive(from, blob) and the actions resolve to [[to, blob], ..] to send with
// group.send. Calls are queued, so a page may call them without awaiting the previous one. Randomness comes
// from opts.rng(label, n) (crypto.getRandomValues by default; tests pass a fixed one).

import {
  NotSecure, Caller, Guest, REPLAY_WINDOW, b64url, fromB64url, concat, utf8, hkdf, sha256, equalBytes,
  frameHeader, parseFrameHeader, randomBytes,
} from './callcrypto.js';

export const MAX_MEMBERS = 32;
export const MAX_PEERS = 2 * MAX_MEMBERS;
export const GROUP_PAD = 64;
export const STEP = 2 ** 20;
export const GCTR_MAX = 2 ** 36;
export const KEEP_OLD_MS = 2000;
const EARLY_EPOCHS = 4;
const EARLY_MAX = 8 * MAX_MEMBERS;
const EMPTY = new Uint8Array(0);

const u16 = (n) => new Uint8Array([(n >>> 8) & 255, n & 255]);
const u32 = (n) => new Uint8Array([(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255]);
const rd16 = (b, o) => (b[o] << 8) | b[o + 1];
const rd32 = (b, o) => ((b[o] << 24) >>> 0) + (b[o + 1] << 16) + (b[o + 2] << 8) + b[o + 3];
const isSlot = (s) => Number.isInteger(s) && s >= 0 && s < 65536;
const nowMs = () => (globalThis.performance ? performance.now() : Date.now());
const subtle = () => globalThis.crypto.subtle;
const aesKey = (raw, use) => subtle().importKey('raw', raw, { name: 'AES-GCM' }, false, use);

// ---------- link ----------

export function groupLinkString(s) {
  if (!(s instanceof Uint8Array) || s.length !== 32) throw new Error('the link secret must be 32 bytes');
  return 'g1.' + b64url(s);
}

export function parseGroupLink(text) {
  if (typeof text !== 'string') throw new Error('not a group call link');
  const i = text.indexOf('#');
  const frag = i >= 0 ? text.slice(i + 1) : text;
  if (!frag.startsWith('g1.')) throw new Error('not a group call link');
  try { return fromB64url(frag.slice(3), 32); } catch (e) { throw new Error('not a group call link'); }
}

export async function deriveGroupLink(s) {
  if (!(s instanceof Uint8Array) || s.length !== 32) throw new Error('the link secret must be 32 bytes');
  const join = await hkdf(s, EMPTY, utf8('osyr-group join v1'), 32);
  return {
    room: await hkdf(s, EMPTY, utf8('osyr-group room v1'), 16), join, joinHash: await sha256(join),
    psk: await hkdf(s, EMPTY, utf8('osyr-group psk v1'), 32),
  };
}

// ---------- frames ----------

export function kidOf(slot, epoch, step) {
  if (!isSlot(slot) || !isSlot(epoch) || !isSlot(step)) throw new Error('KID out of range');
  return slot * 2 ** 32 + epoch * 2 ** 16 + step;
}

export function splitKid(kid) {
  return [Math.floor(kid / 2 ** 32), Math.floor(kid / 2 ** 16) % 65536, kid % 65536];
}

export async function frameKeys(K, slot, epoch) {
  const tail = concat(u16(slot), u16(epoch));
  return [await hkdf(K, EMPTY, concat(utf8('osyr-group frame key v1'), tail), 32),
    await hkdf(K, EMPTY, concat(utf8('osyr-group frame salt v1'), tail), 12)];
}

export const ratchet = (key) => hkdf(key, EMPTY, utf8('osyr-group ratchet v1'), 32);

export function pad(frame, unit = GROUP_PAD) {
  if (frame.length > 65535) throw new Error('frame too large');
  const out = new Uint8Array(Math.ceil((frame.length + 2) / unit) * unit);
  out[0] = frame.length >> 8; out[1] = frame.length & 255;
  out.set(frame, 2);
  return out;
}

export function unpad(p, unit = GROUP_PAD) {
  if (p.length < unit || p.length % unit) return null;
  const n = (p[0] << 8) | p[1];
  if (n + 2 > p.length || Math.ceil((n + 2) / unit) * unit !== p.length) return null;
  let z = 0;
  for (let i = n + 2; i < p.length; i++) z |= p[i];
  return z ? null : p.slice(2, n + 2);
}

function nonce(salt, ctr) {
  const n = salt.slice();
  let x = ctr;
  for (let i = 11; i >= 4; i--) { n[i] ^= x % 256; x = Math.floor(x / 256); }
  return n;
}

// One per member, for every connection (one counter). setKey() at each epoch switch.
export class GroupSealer {
  constructor(slot, unit = GROUP_PAD) { this.slot = slot; this.unit = unit; this.epoch = null; this.ctr = 0; }

  async setKey(epoch, K, startCounter = 0) {  // startCounter: tests only
    const [base, salt] = await frameKeys(K, this.slot, epoch);
    let raw = base, step = 0;
    for (; step < Math.floor(startCounter / STEP); step++) raw = await ratchet(raw);
    this.steps = new Map([[step, Promise.resolve({ raw, key: await aesKey(raw, ['encrypt']) })]]);
    this.epoch = epoch; this.ctr = startCounter; this.salt = salt;
  }

  stepKey(s) {  // one derivation per step, shared by parallel seals
    let p = this.steps.get(s);
    if (!p) {
      p = this.stepKey(s - 1).then(async ({ raw }) => {
        const next = await ratchet(raw);
        return { raw: next, key: await aesKey(next, ['encrypt']) };
      });
      this.steps.set(s, p);
      for (const k of this.steps.keys()) if (k < s - 1) this.steps.delete(k);
    }
    return p;
  }

  async seal(frame) {
    if (this.epoch === null) throw new Error('no sender key yet');
    const ctr = this.ctr, epoch = this.epoch, salt = this.salt, steps = this.steps;
    if (ctr >= GCTR_MAX) throw new Error('frame counter exhausted');
    this.ctr = ctr + 1;
    const step = Math.floor(ctr / STEP);
    const { key } = await (steps === this.steps ? this.stepKey(step) : steps.get(step));
    const header = frameHeader(kidOf(this.slot, epoch, step), ctr);
    const ct = await subtle().encrypt({ name: 'AES-GCM', iv: nonce(salt, ctr), additionalData: header, tagLength: 128 },
      key, pad(frame, this.unit));
    return concat(header, new Uint8Array(ct));
  }
}

// open(buf) -> {slot, frame} or null (dropped; the reason counted in this.dropped).
export class GroupOpener {
  constructor(unit = GROUP_PAD) {
    this.unit = unit;
    this.streams = new Map();  // "slot/epoch" -> stream
    this.dropped = { bad: 0, replay: 0, old: 0, nokey: 0 };
  }

  async addKey(slot, epoch, K) {
    const id = `${slot}/${epoch}`;
    if (this.streams.has(id)) return;
    const st = { slot, epoch, highest: -1, seen: new Set(), expires: null, top: 0 };
    this.streams.set(id, st);
    const [base, salt] = await frameKeys(K, slot, epoch);
    st.salt = salt;
    st.keys = new Map([[0, { raw: base, key: await aesKey(base, ['decrypt']) }]]);
  }

  retire(belowEpoch, atMs) {
    for (const st of this.streams.values()) {
      if (st.epoch < belowEpoch && (st.expires === null || st.expires > atMs)) st.expires = atMs;
    }
  }

  forget(slot) { for (const [id, st] of this.streams) if (st.slot === slot) this.streams.delete(id); }

  async open(buf, now = nowMs()) {
    for (const [id, st] of this.streams) if (st.expires !== null && st.expires <= now) this.streams.delete(id);
    const h = parseFrameHeader(buf);
    if (!h || buf.length < h.len + 16) { this.dropped.bad++; return null; }
    const { kid, ctr } = h;
    const [slot, epoch, step] = splitKid(kid);
    if (kid >= 2 ** 48 || step !== Math.floor(ctr / STEP) || ctr >= GCTR_MAX) { this.dropped.bad++; return null; }
    const st = this.streams.get(`${slot}/${epoch}`);
    if (!st || !st.keys) { this.dropped.nokey++; return null; }
    if (ctr <= st.highest - REPLAY_WINDOW) { this.dropped.old++; return null; }
    if (st.seen.has(ctr)) { this.dropped.replay++; return null; }
    let k, pending = null;
    if (st.keys.has(step)) k = st.keys.get(step).key;
    else if (step === st.top + 1) {
      const raw = await ratchet(st.keys.get(st.top).raw);
      pending = { raw, key: await aesKey(raw, ['decrypt']) };
      k = pending.key;
    } else { this.dropped.nokey++; return null; }
    const header = buf.subarray(0, h.len);
    let pt = null;
    try {
      pt = new Uint8Array(await subtle().decrypt({ name: 'AES-GCM', iv: nonce(st.salt, ctr), additionalData: header,
        tagLength: 128 }, k, buf.subarray(h.len)));
    } catch (e) { pt = null; }
    pt = pt === null ? null : unpad(pt, this.unit);
    if (pt === null) { this.dropped.bad++; return null; }
    if (st.seen.has(ctr)) { this.dropped.replay++; return null; }  // a twin finished first
    if (pending && step === st.top + 1) {  // only an authentic frame moves the ratchet
      st.keys.set(step, pending);
      st.top = step;
      for (const s of st.keys.keys()) if (s < step - 1) st.keys.delete(s);
    }
    st.seen.add(ctr);
    if (ctr > st.highest) {
      st.highest = ctr;
      for (const c of st.seen) if (c <= ctr - REPLAY_WINDOW) st.seen.delete(c);
    }
    return { slot, frame: pt };
  }
}

// ---------- views and the group code ----------

export function encodeView(epoch, host, roster, owner, entries) {  // entries: Map peer -> [gen, th]
  const parts = [u32(epoch), u16(host), new Uint8Array([roster.length]), ...roster.map(u16), u16(owner)];
  for (const k of [...entries.keys()].sort((a, b) => a - b)) {
    const [gen, th] = entries.get(k);
    parts.push(u16(k), u32(gen), th);
  }
  return concat(...parts);
}

export function parseView(v) {  // -> {epoch, host, roster, owner, entries: Map} or throws
  if (v.length < 7) throw new Error('short view');
  const n = v[6];
  let o = 7 + 2 * n;
  if (n < 2 || v.length !== o + 2 + 38 * (n - 1)) throw new Error('view size');
  const roster = [];
  for (let i = 0; i < n; i++) roster.push(rd16(v, 7 + 2 * i));
  const owner = rd16(v, o);
  const entries = new Map();
  o += 2;
  for (let i = 0; i < n - 1; i++, o += 38) entries.set(rd16(v, o), [rd32(v, o + 2), v.slice(o + 6, o + 38)]);
  return { epoch: rd32(v, 0), host: rd16(v, 4), roster, owner, entries };
}

export const viewCommit = (r, v) => sha256(utf8('osyr-group commit v1'), r, v);

export async function groupCode(room, epoch, items) {  // items: Map slot -> [r, V]
  const parts = [utf8('osyr-group sas v1'), room, u32(epoch)];
  for (const slot of [...items.keys()].sort((a, b) => a - b)) {
    const [r, v] = items.get(slot);
    parts.push(u16(slot), r, u16(v.length), v);
  }
  const h = await sha256(...parts);
  const x = (h[0] << 16) | (h[1] << 8) | h[2];
  return [18, 12, 6, 0].map((sh) => (x >> sh) & 63);
}

// ---------- the member ----------

const validRoster = (r) => Array.isArray(r) && r.length >= 2 && r.length <= MAX_MEMBERS && r.every(isSlot)
  && r.every((s, i) => i === 0 || s > r[i - 1]);
const capsPrefix = (a, b, gen) => `group=${a}.${b}.${gen}`;
const SHAPES = { epoch: ['t', 'e', 'host', 'roster'], key: ['t', 'e', 'k'], commit: ['t', 'e', 'c'], reveal: ['t', 'e', 'r', 'v'] };
const sameKeys = (o, keys) => Object.keys(o).length === keys.length && keys.every((k) => Object.hasOwn(o, k));

export class GroupMember {
  // opts.caps: the app's caps (e.g. "codec=opus"); opts.rng(label, n): randomness (tests only).
  static async create(s, slot, opts = {}) {
    if (!isSlot(slot)) throw new Error('bad slot');
    const caps = opts.caps ?? '';
    if (caps && (caps.length > 200 || /[^\x20-\x7e]/.test(caps))) throw new Error('bad capabilities');
    const m = new GroupMember();
    Object.assign(m, {
      s, slot, host: opts.host ?? 0, caps, link: await deriveGroupLink(s),
      rng: opts.rng ?? ((label, n) => randomBytes(n)),
      pairs: new Map(),     // peer -> Map gen -> handshake
      gone: new Set(), epoch: 0, cur: null, active: 0, early: [], failed: null, warnings: [],
      sealer: new GroupSealer(slot), opener: new GroupOpener(), codes: new Map(), queue: Promise.resolve(),
    });
    return m;
  }

  serial(fn) {  // one action at a time, in call order
    const p = this.queue.then(fn);
    this.queue = p.catch(() => {});
    return p;
  }

  fail(why) {
    if (!this.failed) {
      this.failed = why;
      this.pairs = new Map(); this.cur = null;
      this.sealer = new GroupSealer(this.slot); this.opener = new GroupOpener();
    }
    throw new NotSecure(why);
  }

  guard(ok, why) { if (!ok) this.fail(why); }

  get roster() { return this.cur ? this.cur.roster.slice() : []; }

  get code() { return this.codes.get(this.epoch) ?? null; }

  readyPair(peer) {  // [gen, handshake] of the newest ready generation, or null
    let best = null;
    for (const [g, h] of this.pairs.get(peer) ?? []) if (h.ready && (!best || g > best[0])) best = [g, h];
    return best;
  }

  pairCaps(peer, gen) {
    return capsPrefix(Math.min(this.slot, peer), Math.max(this.slot, peer), gen) + (this.caps ? ';' + this.caps : '');
  }

  checkPeerCaps(peer, gen, hs) {
    const theirs = hs.side === 'a' ? hs.capsB : hs.capsA;
    if (theirs === undefined) return;
    const want = capsPrefix(Math.min(this.slot, peer), Math.max(this.slot, peer), gen);
    if (!(theirs === want || theirs.startsWith(want + ';'))) hs.fail("the pair's slots do not match");
  }

  async seal(peer, msg) {
    const [gen, hs] = this.readyPair(peer);
    return [peer, { p: gen, m: await hs.sealSignal(msg) }];
  }

  // --- pairs

  connect(peer) { return this.serial(() => this.doConnect(peer)); }

  rehandshake(peer) { return this.connect(peer); }

  async doConnect(peer) {
    if (this.failed) throw new NotSecure(this.failed);
    if (!isSlot(peer) || peer === this.slot || this.gone.has(peer)) throw new Error('bad peer');
    if (peer > this.slot) return [];
    if (!this.pairs.has(peer)) this.pairs.set(peer, new Map());
    const gens = this.pairs.get(peer);
    const gen = gens.size ? Math.max(...gens.keys()) + 1 : 0;
    const label = `pair ${peer}.${this.slot}.${gen} `;
    const hs = await Guest.create(this.s, this.pairCaps(peer, gen),
      { nonce: this.rng(label + 'nonce', 32), eseed: this.rng(label + 'eseed', 64), link: this.link });
    gens.set(gen, hs);
    return [[peer, { p: gen, m: hs.commitMessage() }]];
  }

  peerGone(slot) {
    return this.serial(async () => {
      if (this.failed) throw new NotSecure(this.failed);
      this.gone.add(slot);
      this.pairs.delete(slot);
      this.opener.forget(slot);
      if (!this.cur || !this.cur.roster.includes(slot)) return [];
      const rest = this.cur.roster.filter((s) => s !== slot && !this.gone.has(s));
      if (slot === this.host && rest.length) this.host = rest[0];
      if (this.host === this.slot && rest.length >= 2) return this.doNewEpoch(rest);
      return [];
    });
  }

  // --- epochs (host)

  newEpoch(roster) { return this.serial(() => this.doNewEpoch(roster)); }

  async doNewEpoch(roster) {
    if (this.failed) throw new NotSecure(this.failed);
    if (this.host !== this.slot) throw new Error('only the host announces epochs');
    if (!validRoster(roster) || !roster.includes(this.slot) || roster.some((s) => this.gone.has(s))) throw new Error('bad roster');
    for (const k of roster) if (k !== this.slot && !this.readyPair(k)) throw new Error(`no ready pair with slot ${k}`);
    const e = this.epoch + 1;
    if (e >= 65536) throw new Error('epochs exhausted');
    const out = [];
    for (const k of roster) {
      if (k !== this.slot) out.push(await this.seal(k, { t: 'epoch', e, host: this.slot, roster }));
    }
    return out.concat(await this.startEpoch(e, this.slot, roster.slice()));
  }

  async startEpoch(e, host, roster) {
    for (const s of (this.cur ? this.cur.roster : [])) {
      if (!roster.includes(s)) { this.gone.add(s); this.pairs.delete(s); }
    }
    this.epoch = e; this.host = host;
    this.cur = {
      e, host, roster, myKey: this.rng(`key ${e}`, 32), sentKey: new Map(), keys: new Map(), recvKey: new Map(),
      commits: new Map(), reveals: new Map(), r: null, view: null, commitSent: false, revealSent: false, code: null,
    };
    let out = [];
    const early = this.early;
    this.early = [];
    for (const [frm, gen, msg] of early) {
      if (msg.e === e) out = out.concat(await this.control(frm, gen, msg));
      else if (msg.e > e) this.early.push([frm, gen, msg]);
    }
    return out.concat(await this.progress());
  }

  async progress() {
    const st = this.cur, out = [];
    if (!st || this.failed) return out;
    const others = st.roster.filter((k) => k !== this.slot);
    for (const k of others) {
      const rp = this.readyPair(k);
      if (!st.sentKey.has(k) && rp) {
        st.sentKey.set(k, [rp[0], rp[1].th]);
        out.push(await this.seal(k, { t: 'key', e: st.e, k: b64url(st.myKey) }));
      }
    }
    if (!st.commitSent && st.sentKey.size === others.length && st.keys.size === others.length) {
      st.r = this.rng(`r ${st.e}`, 32);
      st.view = this.makeView(st);
      st.commitSent = true;
      const c = b64url(await viewCommit(st.r, st.view));
      for (const k of others) out.push(await this.seal(k, { t: 'commit', e: st.e, c }));
    }
    if (st.commitSent && !st.revealSent && st.commits.size === others.length) {
      st.revealSent = true;
      for (const k of others) out.push(await this.seal(k, { t: 'reveal', e: st.e, r: b64url(st.r), v: b64url(st.view) }));
      await this.activate(st);
    }
    if (st.revealSent && st.code === null && st.reveals.size === others.length) await this.finish(st);
    return out;
  }

  makeView(st) { return encodeView(st.e, st.host, st.roster, this.slot, st.sentKey); }

  async activate(st, now = nowMs()) {  // every member holds every key of st.e: send with it; old keys die in 2 s
    await this.sealer.setKey(st.e, st.myKey);
    this.active = st.e;
    this.opener.retire(st.e, now + KEEP_OLD_MS);
  }

  async finish(st) {
    const views = new Map([[this.slot, [st.r, st.view]]]);
    const parsed = new Map();
    for (const [j, [r, v]] of st.reveals) { views.set(j, [r, v]); parsed.set(j, parseView(v).entries); }
    for (const [j, ej] of parsed) {
      for (const [k, ek] of parsed) {
        if (j < k) {
          const [gj, tj] = ej.get(k), [gk, tk] = ek.get(j);
          this.guard(gj !== gk || equalBytes(tj, tk), 'two members saw different handshakes');
        }
      }
    }
    st.code = await groupCode(this.link.room, st.e, views);
    this.codes.set(st.e, st.code);
  }

  // --- receiving

  receive(frm, blob) { return this.serial(() => this.doReceive(frm, blob)); }

  async doReceive(frm, blob) {
    if (this.failed) throw new NotSecure(this.failed);
    if (!isSlot(frm) || frm === this.slot || this.gone.has(frm)) return [];
    if (!(blob && typeof blob === 'object' && sameKeys(blob, ['p', 'm']) && Number.isInteger(blob.p) && blob.p >= 0
      && blob.p < 2 ** 32 && blob.m && typeof blob.m === 'object')) return this.pairFailed(frm, 'bad message');
    const gen = blob.p, m = blob.m;
    const gens = this.pairs.get(frm);
    let hs;
    if (m.t === 'commit') {
      if (frm < this.slot || (gens && gens.size && gen <= Math.max(...gens.keys()))
        || ((!gens || !gens.size) && this.pairs.size >= MAX_PEERS)) return this.pairFailed(frm, 'unexpected commit');
      const label = `pair ${this.slot}.${frm}.${gen} `;
      hs = await Caller.create(this.s, this.pairCaps(frm, gen), { seed: this.rng(label + 'seed', 32), link: this.link });
      if (!this.pairs.has(frm)) this.pairs.set(frm, new Map());
      this.pairs.get(frm).set(gen, hs);
    } else {
      hs = gens && gens.get(gen);
      if (!hs) return this.pairFailed(frm, 'no such pair');
    }
    const wasReady = hs.ready;
    let pt, replies;
    try {
      if (wasReady) pt = await hs.openSignal(m);
      else {
        replies = await hs.receive(m);
        this.checkPeerCaps(frm, gen, hs);
      }
    } catch (e) {
      if (e instanceof NotSecure) return this.pairFailed(frm, e.why);
      throw e;
    }
    if (wasReady) return this.control(frm, gen, this.parseControl(pt));
    let out = replies.map((r) => [frm, { p: gen, m: r }]);
    if (hs.ready) {
      const g = this.pairs.get(frm);
      for (const old of [...g.keys()]) if (old < gen - 1) g.delete(old);  // keep one older generation in flight
      out = out.concat(await this.progress());
    }
    return out;
  }

  pairFailed(frm, why) {
    const inEarly = this.early.some(([, , m]) => m.t === 'epoch' && m.roster.includes(frm));
    if ((this.cur && this.cur.roster.includes(frm)) || inEarly) this.fail(why);
    this.pairs.delete(frm);
    this.warnings.push([frm, why]);
    return [];
  }

  parseControl(pt) {
    let msg = null;
    try { msg = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(pt)); } catch (e) { msg = null; }
    this.guard(msg && typeof msg === 'object' && !Array.isArray(msg) && Object.hasOwn(SHAPES, msg.t)
      && sameKeys(msg, SHAPES[msg.t]) && Number.isInteger(msg.e) && msg.e >= 1 && msg.e < 65536, 'bad control message');
    return msg;
  }

  async control(frm, gen, msg) {
    const { t, e } = msg;
    if (t === 'epoch') {
      if (!this.epoch) this.host = frm;  // a newcomer learns the host from its first epoch (the code binds it)
      this.guard(frm === this.host && msg.host === frm, 'an epoch from someone who is not the host');
      this.guard(e > this.epoch, 'an old epoch');
      this.guard(validRoster(msg.roster) && msg.roster.includes(this.slot) && msg.roster.includes(frm), 'bad roster');
      return this.startEpoch(e, frm, msg.roster);
    }
    if (e > this.epoch) {
      this.guard(e <= this.epoch + EARLY_EPOCHS && this.early.length < EARLY_MAX, 'too many early messages');
      this.early.push([frm, gen, msg]);
      return [];
    }
    if (e < this.epoch) return [];  // a late message of a finished epoch
    const st = this.cur;
    this.guard(st.roster.includes(frm), 'a message from outside the roster');
    const b64 = (x, n) => { try { return fromB64url(x, n); } catch (err) { this.fail('bad control message'); } };
    if (t === 'key') {
      this.guard(!st.keys.has(frm), 'two keys');
      const K = b64(msg.k, 32);
      st.keys.set(frm, K);
      st.recvKey.set(frm, [gen, this.pairs.get(frm).get(gen).th]);
      await this.opener.addKey(frm, e, K);
    } else if (t === 'commit') {
      this.guard(st.keys.has(frm) && !st.commits.has(frm), 'unexpected commit');
      st.commits.set(frm, b64(msg.c, 32));
    } else {
      this.guard(st.commits.has(frm) && !st.reveals.has(frm) && st.commitSent, 'unexpected reveal');
      const r = b64(msg.r, 32), v = b64(msg.v);
      this.guard(equalBytes(await viewCommit(r, v), st.commits.get(frm)), 'a reveal does not match its commit');
      let pv;
      try { pv = parseView(v); } catch (err) { this.fail('bad view'); }
      this.guard(pv.epoch === e && pv.host === st.host && pv.owner === frm && pv.roster.length === st.roster.length
        && pv.roster.every((x, i) => x === st.roster[i]), 'a member saw another roster');
      const want = st.roster.filter((k) => k !== frm);
      const got = [...pv.entries.keys()].sort((a, b) => a - b);
      this.guard(got.length === want.length && got.every((x, i) => x === want[i]), 'a member saw another roster');
      const [g0, th0] = st.recvKey.get(frm);
      const [g1, th1] = pv.entries.get(this.slot);
      this.guard(g0 === g1 && equalBytes(th0, th1), 'our pair was not the same handshake on both sides');
      st.reveals.set(frm, [r, v]);
    }
    return this.progress();
  }
}
