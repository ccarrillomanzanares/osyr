'use strict';
/* OSYR private call page (plan sections 5 and 6). One page for the guest's browser, OSYR's window and the
 * Android WebView. No external resources; the link secret is read from the URL fragment only.
 *
 * Link:  #v1.<s>        guest (side b)        #v1.<s>.a   caller (side a, makes the room)
 *
 * Contract with callcrypto.js (P1), self.OsyrCallCrypto. All Uint8Array, all Promises:
 *   linkKeys(s)  -> {room(16), join(32), joinHash(32 = SHA-256(join)), psk(32)}      (plan 5.1)
 *   new Handshake({role:'a'|'b', room, psk, caps:{transform:'script'|'streams', codec:'opus'}})
 *     .step(msg|null) -> {out: Uint8Array[], done: bool}  first step(null): b returns [commit], a returns [].
 *                      Throws Error with .code ('commit'|'confirm'|'decode'|...) when the handshake must stop.
 *                      done = key confirmation (plan 5.3 step 5) passed on this side.
 *     after done: .checkCode -> int[4] (each 0..63, index into i18n.json "emoji")
 *                 .mediaKeys() -> {send: keyInfo, recv: keyInfo}  (keyInfo is structured-cloneable)
 *                 .seal(u8) -> Promise<u8>, .open(u8) -> Promise<u8>  (signalling sealed with k_sig; open throws)
 *   FrameCrypto.sender(keyInfo).seal(u8) / .receiver(keyInfo).open(u8) -> u8 | null   (used in the worker)
 * Server contract (P2, scripts/call-server.py): POST api/v1 {"op", ...} -> {"r": "ok"|"exists"|"gone"|"limit", ...}.
 * Wire framing inside blobs, added by this page: byte 1 = handshake message, byte 2 = sealed signalling JSON. */
(function () {
  const C = self.OsyrCallCrypto;
  const $ = (id) => document.getElementById(id);
  const ICE_DEFAULT = [{ urls: 'stun:stun.cloudflare.com:3478' }];
  const TTL = 3600;
  const enc = new TextEncoder(), dec = new TextDecoder();

  // ---------- small helpers ----------
  const b64u = {
    enc(u8) { let s = ''; for (const b of u8) s += String.fromCharCode(b); return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); },
    dec(str) { const s = atob(str.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((str.length + 3) % 4)); const u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; },
  };
  const b64 = {
    enc(u8) { let s = ''; for (const b of u8) s += String.fromCharCode(b); return btoa(s); },
    dec(str) { const s = atob(str); const u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; },
  };
  const hex = (u8) => Array.from(u8, (b) => b.toString(16).padStart(2, '0')).join('');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  class Fail extends Error { constructor(kind) { super(kind); this.kind = kind; } }

  // ---------- language ----------
  let I18N = null, lang = 'en';
  function pickLang() {
    const want = (navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || 'en']);
    for (const w of want) { const c = String(w).toLowerCase().split('-')[0]; if (I18N.langs[c]) return c; }
    return 'en';
  }
  function t(key, vars) {
    let s = (I18N.langs[lang].s[key]) || (I18N.langs.en.s[key]) || key;
    if (vars) for (const k in vars) s = s.replace('{' + k + '}', vars[k]);
    return s;
  }
  function applyLang() {
    document.documentElement.lang = lang;
    document.title = t('title');
    $('t-title').textContent = t('title');
    $('t-language').textContent = t('language');
    $('t-intro').textContent = t('intro');
    $('btn-start').textContent = t('start');
    $('t-mic').textContent = t('mic_note');
    $('t-code-title').textContent = t('code_title');
    $('t-code-help').textContent = t('code_help');
    $('btn-differ').textContent = t('differ');
    $('btn-hangup').textContent = t('hangup');
    $('t-footer').textContent = t('footer');
    $('t-details').textContent = t('details');
    setMuteLabel();
    renderStatus(); renderCode(); renderFrames(); renderErrors();
  }

  // ---------- state shown on screen ----------
  let statusKey = null, callStatusKey = null, errKind = null, warnOn = false, endedKey = null, codeVals = null;
  let wstats = { sent: 0, opened: 0, dropped: 0 };
  function show(view) { for (const v of ['start', 'wait', 'code', 'call']) $('view-' + v).hidden = (v !== view); }
  function setStatus(k) { statusKey = k; renderStatus(); }
  function renderStatus() { if (statusKey) $('status').textContent = t(statusKey); if (callStatusKey) $('call-status').textContent = t(callStatusKey); }
  function renderErrors() {
    const e = $('error'); e.hidden = !errKind; if (errKind) e.textContent = t(errKind);
    $('warn').hidden = !warnOn; if (warnOn) $('warn').textContent = t('voice_unreadable');
    $('ended').hidden = !endedKey; if (endedKey) $('ended').textContent = t(endedKey);
  }
  function renderCode() {
    const ul = $('code'); ul.textContent = '';
    if (!codeVals) return;
    for (const v of codeVals) {
      const e = I18N.emoji[v], li = document.createElement('li');
      const g = document.createElement('span'); g.className = 'g'; g.setAttribute('aria-hidden', 'true'); g.textContent = e.g;
      const n = document.createElement('span'); n.className = 'n'; n.textContent = e.n[lang] || e.n.en;
      li.append(g, n); ul.append(li);
    }
  }
  function renderFrames() { $('frames').textContent = t('frames', wstats); }
  function setMuteLabel() { $('btn-mute').textContent = muted ? t('unmute') : t('mute'); $('btn-mute').setAttribute('aria-pressed', String(muted)); }

  // ---------- capability check ----------
  function transformMode() {
    if ('RTCRtpScriptTransform' in self && typeof self.Worker === 'function') return 'script';
    if (self.RTCRtpSender && RTCRtpSender.prototype.createEncodedStreams && RTCRtpReceiver.prototype.createEncodedStreams) return 'streams';
    return null;
  }

  // ---------- signalling ----------
  const API = (document.querySelector('meta[name=osyr-call-api]') || {}).content || '/call/api/v1';
  let ctl = new AbortController();
  async function api(op, body) {
    let r;
    try {
      r = await fetch(API, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(Object.assign({ op }, body)),
        cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer', signal: ctl.signal });
    } catch (e) { if (ctl.signal.aborted) throw new Fail('aborted'); throw new Fail('network'); }
    if (r.status === 429) throw new Fail('limit');
    if (!r.ok) throw new Fail('network');
    return r.json();
  }
  async function pow(room) {  // D3a: SHA-256("osyr-call pow v1" + room + nonce) with `bits` leading zero bits
    const bits = 16, pre = 'osyr-call pow v1' + room;
    for (let i = 0; ; i++) {
      const nonce = i.toString(36), h = new Uint8Array(await crypto.subtle.digest('SHA-256', enc.encode(pre + nonce)));
      if (h[0] === 0 && h[1] === 0) return nonce;
      if (i > 5e6) throw new Fail('network');
    }
  }

  // ---------- main flow ----------
  let side, other, roomHex, cap, sendSeq = 0, after = 0, hs = null, link = null, pc = null, worker = null, stream = null;
  let mode = null, muted = false, finished = false, connected = false, iceQueue = [], remoteSet = false, started = false;
  let sealedReady = false, unreadableTimer = null;

  async function sendBlob(kind, u8) {
    const b = new Uint8Array(u8.length + 1); b[0] = kind; b.set(u8, 1);
    const r = await api('room.send', { room: roomHex, side, cap, seq: ++sendSeq, blob: b64.enc(b) });
    if (r.r !== 'ok') throw new Fail('gone');
  }
  async function sendSignal(obj) { await sendBlob(2, await hs.seal(enc.encode(JSON.stringify(obj)))); }

  async function recvLoop() {
    let fails = 0;
    while (!finished) {
      let r;
      try { r = await api('room.recv', { room: roomHex, side, cap, after }); fails = 0; }
      catch (e) { if (e.kind === 'aborted' || finished) return; if (++fails > 4) throw e; await sleep(1000 * fails); continue; }
      if (r.r !== 'ok') { if (connected) { return end('ended_other'); } throw new Fail('gone'); }
      for (const m of r.msgs || []) { after = Math.max(after, m.n); await onBlob(b64.dec(m.blob)); if (finished) return; }
      if (r.ended && !(r.msgs && r.msgs.length)) return end('ended_other');
    }
  }

  async function onBlob(b) {
    if (!b.length) throw new Fail('not_secure');
    const kind = b[0], body = b.subarray(1);
    if (kind === 1) {
      if (sealedReady) throw new Fail('not_secure');
      let res;
      try { res = await hs.step(body); } catch (e) { throw new Fail('not_secure'); }
      for (const o of res.out) await sendBlob(1, o);
      if (res.done) await onHandshakeDone();
    } else if (kind === 2) {
      if (!sealedReady) throw new Fail('not_secure');
      let msg;
      try { msg = JSON.parse(dec.decode(await hs.open(body))); } catch (e) { throw new Fail('not_secure'); }
      await onSignal(msg);
    } else throw new Fail('not_secure');
  }

  async function onHandshakeDone() {
    sealedReady = true;
    codeVals = hs.checkCode.slice(0, 4);
    renderCode(); show('call'); $('view-code').hidden = false;
    callStatusKey = 'connecting'; renderStatus();
    await startMedia();
  }

  function transformFor(dir, keyInfo) {
    return { dir, key: keyInfo };
  }
  function attachTransform(rtp, dir, keyInfo) {
    if (mode === 'script') rtp.transform = new RTCRtpScriptTransform(worker, transformFor(dir, keyInfo));
    else {
      const s = rtp.createEncodedStreams();
      worker.postMessage({ op: 'streams', dir, key: keyInfo, readable: s.readable, writable: s.writable }, [s.readable, s.writable]);
    }
  }

  async function startMedia() {
    const keys = hs.mediaKeys();
    const cfg = { iceServers: iceServers(), bundlePolicy: 'max-bundle' };
    if (mode === 'streams') cfg.encodedInsertableStreams = true;
    pc = new RTCPeerConnection(cfg);
    pc.onicecandidate = (e) => { if (e.candidate) sendSignal({ t: 'ice', c: e.candidate.toJSON() }).catch(fail); };
    pc.onconnectionstatechange = () => {
      const s = pc.connectionState;
      if (s === 'connected') { connected = true; callStatusKey = 'connected'; renderStatus(); }
      else if (s === 'failed' && !finished) fail(new Fail('ice_failed'));
    };
    pc.ontrack = (e) => {
      attachTransform(e.receiver, 'recv', keys.recv);
      $('remote').srcObject = e.streams[0] || new MediaStream([e.track]);
      const p = $('remote').play(); if (p && p.catch) p.catch(() => {});
    };
    const track = stream.getAudioTracks()[0];
    if (side === 'a') {
      const tr = pc.addTransceiver(track, { direction: 'sendrecv', streams: [stream] });
      attachTransform(tr.sender, 'send', keys.send);
      await pc.setLocalDescription(await pc.createOffer());
      await sendSignal({ t: 'sdp', d: { type: 'offer', sdp: pc.localDescription.sdp } });
    }
    pc._keys = keys;
  }

  async function onSignal(m) {
    if (m.t === 'bye') return end('ended_other');
    if (!pc) throw new Fail('not_secure');
    if (m.t === 'sdp') {
      if (side === 'b' && m.d.type === 'offer') {
        await pc.setRemoteDescription(m.d);
        const track = stream.getAudioTracks()[0];
        const tr = pc.getTransceivers().find((x) => x.receiver && x.receiver.track && x.receiver.track.kind === 'audio');
        tr.direction = 'sendrecv';
        await tr.sender.replaceTrack(track);
        tr.sender.setStreams && tr.sender.setStreams(stream);
        attachTransform(tr.sender, 'send', pc._keys.send);
        remoteSet = true;
        await pc.setLocalDescription(await pc.createAnswer());
        await sendSignal({ t: 'sdp', d: { type: 'answer', sdp: pc.localDescription.sdp } });
      } else if (side === 'a' && m.d.type === 'answer') {
        await pc.setRemoteDescription(m.d); remoteSet = true;
      } else throw new Fail('not_secure');
      for (const c of iceQueue.splice(0)) await pc.addIceCandidate(c).catch(() => {});
    } else if (m.t === 'ice') {
      if (remoteSet) await pc.addIceCandidate(m.c).catch(() => {}); else iceQueue.push(m.c);
    }
  }

  function iceServers() {
    return new URLSearchParams(location.search).get('ice') === 'none' ? [] : ICE_DEFAULT;
  }

  // ---------- ending ----------
  function teardown() {
    finished = true;
    try { ctl.abort(); } catch (e) { /* ignore */ }
    if (pc) { try { pc.close(); } catch (e) { /* ignore */ } }
    if (worker) { try { worker.terminate(); } catch (e) { /* ignore */ } }
    if (stream) for (const tr of stream.getTracks()) tr.stop();
    $('remote').srcObject = null;
    clearInterval(unreadableTimer);
  }
  function end(key) {
    if (finished) return;
    teardown();
    endedKey = key; codeVals = null; callStatusKey = null; statusKey = null;
    for (const v of ['start', 'wait', 'code', 'call']) $('view-' + v).hidden = true;
    renderErrors(); renderCode();
    if (cap) { ctl = new AbortController(); api('room.end', { room: roomHex, cap }).catch(() => {}); }
  }
  function fail(e) {
    if (finished) return;
    const kind = (e && e.kind && e.kind !== 'aborted') ? e.kind : 'network';
    teardown();
    errKind = kind === 'not_secure' ? 'not_secure' : kind;
    for (const v of ['start', 'wait', 'code', 'call']) $('view-' + v).hidden = true;
    codeVals = null; renderCode(); renderErrors();
    if (cap) { ctl = new AbortController(); api('room.end', { room: roomHex, cap }).catch(() => {}); }
  }
  async function hangup() {
    if (finished) return;
    try { if (sealedReady) await Promise.race([sendSignal({ t: 'bye' }), sleep(800)]); } catch (e) { /* ignore */ }
    end('ended');
  }

  // ---------- start ----------
  async function start() {
    if (started) return; started = true;
    $('btn-start').disabled = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false });
    } catch (e) { return fail(new Fail('no_mic')); }
    show('wait'); setStatus('connecting');
    try {
      worker = new Worker('transform-worker.js');
      worker.onmessage = (e) => { if (e.data && e.data.op === 'stats') { wstats = e.data.stats; renderFrames(); } };
      hs = new C.Handshake({ role: side, room: link.room, psk: link.psk, caps: { transform: mode, codec: 'opus' } });
      if (side === 'a') {
        const r = await api('room.create', { room: roomHex, join_hash: hex(link.joinHash), ttl: TTL, pow: await pow(roomHex) });
        if (r.r !== 'ok') throw new Fail(r.r === 'limit' ? 'limit' : 'gone');
        cap = r.cap; setStatus('waiting_caller');
      } else {
        const r = await api('room.join', { room: roomHex, join: hex(link.join) });
        if (r.r !== 'ok') throw new Fail('gone');
        cap = r.cap;
      }
      const first = await hs.step(null);
      for (const o of first.out) await sendBlob(1, o);
      unreadableTimer = setInterval(() => {
        if (connected && wstats.dropped > 3 && wstats.dropped > wstats.opened) { warnOn = true; renderErrors(); }
      }, 2000);
      await recvLoop();
    } catch (e) { fail(e); }
  }

  async function init() {
    try { I18N = await (await fetch('i18n.json', { cache: 'no-store' })).json(); } catch (e) { I18N = { langs: { en: { name: 'English', s: {} } }, emoji: [] }; }
    lang = pickLang();
    const sel = $('lang');
    for (const l of I18N.order || Object.keys(I18N.langs)) { const o = document.createElement('option'); o.value = l; o.textContent = I18N.langs[l].name; sel.append(o); }
    sel.value = lang;
    sel.addEventListener('change', () => { lang = sel.value; applyLang(); });
    $('btn-start').addEventListener('click', start);
    $('btn-hangup').addEventListener('click', hangup);
    $('btn-differ').addEventListener('click', hangup);
    $('btn-mute').addEventListener('click', () => {
      muted = !muted; if (stream) for (const tr of stream.getAudioTracks()) tr.enabled = !muted;
      setMuteLabel(); callStatusKey = muted ? 'muted' : (connected ? 'connected' : 'connecting'); renderStatus();
    });
    applyLang();

    // The secret lives only in the fragment (never sent). Take it, then remove it from the address bar.
    const m = /^#v1\.([A-Za-z0-9_-]{43})(\.a)?$/.exec(location.hash);
    history.replaceState(null, '', location.pathname + location.search);
    if (!m) { errKind = 'no_link'; return renderErrors(); }
    mode = transformMode();
    if (!mode || !self.RTCPeerConnection || !navigator.mediaDevices || !C) { errKind = 'unsupported'; return renderErrors(); }
    side = m[2] ? 'a' : 'b'; other = side === 'a' ? 'b' : 'a';
    try { link = await C.linkKeys(b64u.dec(m[1])); } catch (e) { errKind = 'no_link'; return renderErrors(); }
    roomHex = hex(link.room);
    show('start');
    $('btn-start').focus();
  }
  init();
})();
