'use strict';
/* TEST STUB of P1's callcrypto.js. Same interface (see the header of call.js); NOT secure: the "key agreement"
 * only mixes random values sent in the clear with the link's psk. Real AES-GCM and HKDF, so frames are really
 * sealed, tamper and wrong keys fail like the real module. */
(function () {
  const subtle = crypto.subtle, enc = new TextEncoder();
  const cat = (...a) => { const n = a.reduce((x, y) => x + y.length, 0), o = new Uint8Array(n); let i = 0; for (const y of a) { o.set(y, i); i += y.length; } return o; };
  const sha = async (u8) => new Uint8Array(await subtle.digest('SHA-256', u8));
  async function hkdf(ikm, salt, info, len) {
    const k = await subtle.importKey('raw', ikm, 'HKDF', false, ['deriveBits']);
    return new Uint8Array(await subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt, info: enc.encode(info) }, k, len * 8));
  }
  async function linkKeys(s) {
    const e = new Uint8Array(0), join = await hkdf(s, e, 'osyr-call join v1', 32);
    return { room: await hkdf(s, e, 'osyr-call room v1', 16), join, joinHash: await sha(join), psk: await hkdf(s, e, 'osyr-call psk v1', 32) };
  }
  const gcm = (k) => subtle.importKey('raw', k, 'AES-GCM', false, ['encrypt', 'decrypt']);
  async function seal(key, nonce, aad, pt) { return new Uint8Array(await subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad }, await gcm(key), pt)); }
  async function open(key, nonce, aad, ct) { return new Uint8Array(await subtle.decrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad }, await gcm(key), ct)); }
  const eq = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

  class Handshake {
    constructor(o) { this.role = o.role; this.room = o.room; this.psk = o.psk; this.ph = 0; this.done = false; this.peerOk = false; this.sendN = 0; }
    async derive() {
      const th = await sha(cat(enc.encode('stub'), this.room, this.c, this.pkA, this.nB));
      const prk = cat(this.psk, this.nB, this.pkA);
      const k = (l) => hkdf(prk, this.psk, 'osyr-call ' + l + ' v1', 32);
      this.k = { sig: await k('sig'), ab: await k('ab'), ba: await k('ba'), conf: await k('conf'), salt: await hkdf(prk, this.psk, 'salts', 24), th };
      const h = await sha(cat(enc.encode('osyr-call sas v1'), this.room, this.pkA, this.nB));
      this.checkCode = [h[0] & 63, ((h[0] >> 6) | (h[1] << 2)) & 63, ((h[1] >> 4) | (h[2] << 4)) & 63, (h[2] >> 2) & 63];
    }
    async confirm(side) { return cat(new Uint8Array([4]), await sha(cat(this.k.conf, enc.encode(side), this.k.th))); }
    async step(m) {
      const out = [];
      if (m === null) {
        if (this.role === 'b') { this.nB = crypto.getRandomValues(new Uint8Array(32)); this.c = await sha(cat(enc.encode('osyr-call commit v1'), this.nB)); out.push(cat(new Uint8Array([1]), this.c)); }
        return { out, done: false };
      }
      const ty = m[0], body = m.subarray(1);
      if (this.role === 'a' && ty === 1 && !this.c) { this.c = body.slice(); this.pkA = crypto.getRandomValues(new Uint8Array(32)); out.push(cat(new Uint8Array([2]), this.pkA)); }
      else if (this.role === 'b' && ty === 2 && !this.pkA) { this.pkA = body.slice(); await this.derive(); out.push(cat(new Uint8Array([3]), this.nB), await this.confirm('b')); }
      else if (this.role === 'a' && ty === 3 && !this.nB) {
        this.nB = body.slice();
        if (!eq(await sha(cat(enc.encode('osyr-call commit v1'), this.nB)), this.c)) throw Object.assign(new Error('commit'), { code: 'commit' });
        await this.derive(); out.push(await this.confirm('a'));
      } else if (ty === 4 && this.k) {
        if (!eq(body, (await this.confirm(this.role === 'a' ? 'b' : 'a')).subarray(1))) throw Object.assign(new Error('confirm'), { code: 'confirm' });
        this.peerOk = true;
      } else throw Object.assign(new Error('decode'), { code: 'decode' });
      this.done = this.peerOk;
      return { out, done: this.done };
    }
    mediaKeys() {
      const ab = { key: this.k.ab, salt: this.k.salt.slice(0, 12), keyId: 0 }, ba = { key: this.k.ba, salt: this.k.salt.slice(12, 24), keyId: 0 };
      return this.role === 'a' ? { send: ab, recv: ba } : { send: ba, recv: ab };
    }
    async seal(u8) { const n = crypto.getRandomValues(new Uint8Array(12)); return cat(n, await seal(this.k.sig, n, new Uint8Array(0), u8)); }
    async open(u8) { return open(this.k.sig, u8.subarray(0, 12), new Uint8Array(0), u8.subarray(12)); }
  }

  const FrameCrypto = {
    sender(ki) { let ctr = 0; return { async seal(u8) {
      const c = ++ctr, hdr = new Uint8Array(9); hdr[0] = ki.keyId; new DataView(hdr.buffer).setBigUint64(1, BigInt(c));
      const nonce = ki.salt.slice(); for (let i = 0; i < 8; i++) nonce[4 + i] ^= hdr[1 + i];
      return cat(hdr, await seal(ki.key, nonce, hdr, u8));
    } }; },
    receiver(ki) { let last = -1n; return { async open(u8) {
      try {
        const hdr = u8.subarray(0, 9), c = new DataView(u8.buffer, u8.byteOffset).getBigUint64(1);
        if (hdr[0] !== ki.keyId || c <= last) return null;
        const nonce = ki.salt.slice(); for (let i = 0; i < 8; i++) nonce[4 + i] ^= hdr[1 + i];
        const pt = await open(ki.key, nonce, hdr, u8.subarray(9)); last = c; return pt;
      } catch (e) { return null; }
    } }; },
  };
  self.OsyrCallCrypto = { linkKeys, Handshake, FrameCrypto, STUB: true };
})();
