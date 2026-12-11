/* OSYR private call page (plan sections 5 and 6). One page for the guest's browser and the Android WebView
 * (OSYR's own window uses it for the screen only: WPE has no working Encoded Transform, plan 4.3.1).
 * No external resources; the link secret is read from the URL fragment only.
 *
 * Link:  #v1.<s>        guest (side b)        #v1.<s>.a   caller (side a, makes the room)
 *        #g1.<s>        group guest           #g1.<s>.h   group host: both handed to group.js (GROUP-CALLS-PLAN)
 *        #r2.<L>.<C>    a person's personal call link (plan 5.7): this page is the caller (side a); it opens the
 *                       sealed link card (link.get), makes a fresh room and rings the person's OSYR (link.ring)
 * Audio level: the a=extmap lines of the RTP audio-level header extensions (ssrc-/csrc-audio-level) travel outside
 * the encryption and tell who talks when; they are removed from every local and remote SDP.
 *
 * Crypto: callcrypto.js (P1), whose header is the byte-exact definition. Caller/Guest.create(s, caps);
 * receive(msg) -> messages to send; ready -> sasIndexes (4 indexes into SAS_EMOJI, same order as
 * i18n.json "emoji"), sealSignal/openSignalJSON, mediaKeys() -> {send:{key,salt}, recv:{key,salt}} for the worker.
 * Server (P2, scripts/call-server.py): POST api/v1 {"op", ...} -> {"r": "ok"|"exists"|"gone"|"limit", ...}.
 * Blob framing, base64 inside room.send (added by this page):
 *   0x01 || UTF-8 JSON of a handshake message (commit, hello, reveal, confirm)
 *   0x02 || u32 n (big-endian) || sealed box bytes      = {"t":"sealed","n":n,"box":b64url(box)}
 * Guard (plan 4.3.1): the API existing is not enough (WebKit's GStreamer backend has a stub transform). The mic
 * track stays disabled (silent frames) until the worker has sealed some frames and seen the other side's frames
 * arrive; if that has not happened about 3 s after "connected", the call stops with "cannot make a private call".
 * Review fixes (plan 7.3): caps carry the codec only; one offer and one answer per call (the worker also keeps one
 * sealer per direction); Opus asked to be CBR without DTX (frames are padded anyway); any failure after the reveal
 * says "possible interference, do not retry this link"; the proof of work answers a server challenge. */
import * as C from './callcrypto.js';
import { sha256 as nobleSha256 } from './vendor/noble/hashes/sha2.js';

const $ = (id) => document.getElementById(id);
const ICE_DEFAULT = [{ urls: 'stun:stun.cloudflare.com:3478' }];
const TTL = 3600;
const RING_MS = 60000, PERSONAL_TTL = 120;     // a personal-link ring lives 60 s (plan 5.7)
const enc = new TextEncoder(), dec = new TextDecoder();

// ---------- small helpers ----------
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
  $('t-title').textContent = personal ? (personal.name ? t('call_who', { name: personal.name }) : t('call_plain')) : t('title');
  $('t-language').textContent = t('language');
  $('t-intro').textContent = personal ? t('mylink_intro') : t('intro');
  $('btn-start').textContent = personal ? t('call_btn') : t('start');
  $('t-hours').hidden = !(personal && personal.hours);
  if (personal && personal.hours) $('t-hours').textContent = t('mylink_hours', { from: String(personal.hours[0]).padStart(2, '0') + ':00', to: String(personal.hours[1] % 24).padStart(2, '0') + ':00' });
  $('t-mic').textContent = t('mic_note');
  $('t-code-title').textContent = t('code_title');
  $('t-code-help').textContent = t('code_help');
  $('btn-differ').textContent = t('differ');
  $('btn-hangup').textContent = t('hangup');
  $('t-footer').textContent = t('footer');
  $('t-details').textContent = t('details');
  $('btn-group').textContent = t('g_new');
  setMuteLabel();
  renderStatus(); renderCode(); renderFrames(); renderErrors();
  if (group) group.applyLang();
}

// ---------- state shown on screen ----------
let statusKey = null, callStatusKey = null, errKind = null, warnOn = false, endedKey = null, codeVals = null;
let wstats = { sent: 0, opened: 0, dropped: 0 };
const VIEWS = ['start', 'wait', 'code', 'call', 'group', 'globby', 'gcall'];
function show(view) { for (const v of VIEWS) $('view-' + v).hidden = (v !== view); }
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
function renderFrames() { $('frames').textContent = t('frames', wstats); $('frames').dataset.slots = JSON.stringify(wstats.slots || {}); $('frames').dataset.sizes = (wstats.sizes || []).join(','); }
function setMuteLabel() { $('btn-mute').textContent = muted ? t('unmute') : t('mute'); $('btn-mute').setAttribute('aria-pressed', String(muted)); }

// ---------- capability check ----------
function transformMode() {
  if ('RTCRtpScriptTransform' in self && typeof self.Worker === 'function') return 'script';
  if (self.RTCRtpSender && RTCRtpSender.prototype.createEncodedStreams && RTCRtpReceiver.prototype.createEncodedStreams) return 'streams';
  return null;
}

// ---------- signalling ----------
const API = (document.querySelector('meta[name=osyr-call-api]') || {}).content || 'api/v1';   // relative to the page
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
// D3a: SHA-256("osyr-call pow v1" + challenge + room + nonce) with `bits` leading zero bits. The challenge comes
// from the server (HMAC'd, expires in 2 minutes), so the work cannot be done ahead; synchronous noble SHA-256
// (one WebCrypto await per try was ~10x slower).
function leadingZeros(h, bits) {
  for (let i = 0; i < bits; i++) if (h[i >> 3] & (0x80 >> (i & 7))) return false;
  return true;
}
async function pow(room) {
  const c = await api('pow.challenge', {});
  if (c.r !== 'ok' || typeof c.challenge !== 'string' || !(c.bits >= 0 && c.bits <= 24)) throw new Fail('network');
  const pre = 'osyr-call pow v1' + c.challenge + room;
  for (let i = 0; i < 2e7; i++) {
    const nonce = i.toString(36);
    if (leadingZeros(nobleSha256(enc.encode(pre + nonce)), c.bits)) return { challenge: c.challenge, pow: nonce };
    if (i % 20000 === 19999) await sleep(0);     // let the page breathe
  }
  throw new Fail('network');
}

// ---------- main flow ----------
let side, other, roomHex, cap, sendSeq = 0, after = 0, hs = null, secret = null, link = null, pc = null, worker = null, stream = null;
let mode = null, muted = false, finished = false, connected = false, iceQueue = [], remoteSet = false, started = false;
let sealedReady = false, unreadableTimer = null, guardOk = false, guardTimer = null, sendChain = Promise.resolve();
let revealed = false, sdpDone = false, sendAttached = false;
let personal = null, ringTimer = null, heard = false;   // personal link: {lid, pk, name, hours}; heard = the other side answered
const GUARD_SENT = 5, GUARD_MS = 3000;

// Every send goes through one chain: sealed messages must reach the other side in the order of their counter.
function queue(fn) { const p = sendChain.then(fn); sendChain = p.catch(() => {}); return p; }
async function post(b) {
  const r = await api('room.send', { room: roomHex, side, cap, seq: ++sendSeq, blob: b64.enc(b) });
  if (r.r !== 'ok') throw new Fail('gone');
}
function frameHandshake(msg) { const j = enc.encode(JSON.stringify(msg)); const b = new Uint8Array(j.length + 1); b[0] = 1; b.set(j, 1); return b; }
function frameSealed(msg) {
  const box = C.fromB64url(msg.box), b = new Uint8Array(5 + box.length);
  b[0] = 2; new DataView(b.buffer).setUint32(1, msg.n); b.set(box, 5); return b;
}
const sendHandshake = (msg) => queue(() => post(frameHandshake(msg)));
const sendSignal = (obj) => queue(async () => post(frameSealed(await hs.sealSignal(obj))));

async function recvLoop() {
  let fails = 0;
  while (!finished) {
    let r;
    try { r = await api('room.recv', { room: roomHex, side, cap, after }); fails = 0; }
    catch (e) { if (e.kind === 'aborted' || finished) return; if (++fails > 4) throw e; await sleep(1000 * fails); continue; }
    if (r.r !== 'ok') { if (connected) { return end('ended_other'); } throw new Fail(personal && !heard ? 'no_answer' : 'gone'); }
    for (const m of r.msgs || []) {
      after = Math.max(after, m.n);
      if (!heard) { heard = true; clearTimeout(ringTimer); }
      await onBlob(b64.dec(m.blob)); if (finished) return;
    }
    if (r.ended && !(r.msgs && r.msgs.length)) return end(personal && !heard ? 'declined' : 'ended_other');
  }
}

async function onBlob(b) {
  if (!b.length) throw new Fail('not_secure');
  const kind = b[0];
  if (kind === 1) {
    if (sealedReady) throw new Fail('not_secure');
    let out;
    try {
      const msg = JSON.parse(dec.decode(b.subarray(1)));
      if (msg && msg.t === 'reveal') revealed = true;          // caller: keys are being made from now on
      out = await hs.receive(msg);
    } catch (e) { throw new Fail('not_secure'); }
    if (hs.state === 'keyed' || hs.ready) revealed = true;    // guest: the reveal goes out now
    for (const o of out) await sendHandshake(o);
    if (hs.ready) await onHandshakeDone();
  } else if (kind === 2 && b.length > 5) {
    if (!sealedReady) throw new Fail('not_secure');
    let msg;
    try {
      const n = new DataView(b.buffer, b.byteOffset).getUint32(1);
      msg = await hs.openSignalJSON({ t: 'sealed', n, box: C.b64url(b.subarray(5)) });
    } catch (e) { throw new Fail('not_secure'); }
    await onSignal(msg);
  } else throw new Fail('not_secure');
}

async function onHandshakeDone() {
  sealedReady = true;
  codeVals = hs.sasIndexes;
  renderCode(); show('call'); $('view-code').hidden = false;
  callStatusKey = 'connecting'; renderStatus();
  await startMedia();
}

function transformFor(dir, keyInfo) {
  return { dir, key: keyInfo };
}
function attachTransform(rtp, dir, keyInfo) {
  if (dir === 'send') {      // one sealer per direction per call: a second one would restart the counter
    if (sendAttached) throw new Fail('not_secure');
    sendAttached = true;
  }
  if (mode === 'script') rtp.transform = new RTCRtpScriptTransform(worker, transformFor(dir, keyInfo));
  else {
    const s = rtp.createEncodedStreams();
    worker.postMessage({ op: 'streams', dir, key: keyInfo, readable: s.readable, writable: s.writable }, [s.readable, s.writable]);
  }
}

async function startMedia() {
  const keys = hs.mediaKeys();
  const cfg = { iceServers: iceServers().concat(await turnServers()), bundlePolicy: 'max-bundle' };
  if (mode === 'streams') cfg.encodedInsertableStreams = true;
  pc = new RTCPeerConnection(cfg);
  pc.onicecandidate = (e) => { if (e.candidate) sendSignal({ t: 'ice', c: e.candidate.toJSON() }).catch(fail); };
  pc.onconnectionstatechange = () => {
    const s = pc.connectionState;
    if (s === 'connected' && !connected) {
      connected = true; callStatusKey = 'connected'; renderStatus();
      guardTimer = setTimeout(() => { if (!guardOk && !finished) fail(new Fail('unsupported')); }, GUARD_MS);
    } else if (s === 'failed' && !finished) fail(new Fail('ice_failed'));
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
    await pc.setLocalDescription(noAudioLevel(opusCbr(await pc.createOffer())));
    await sendSignal({ t: 'sdp', d: { type: 'offer', sdp: pc.localDescription.sdp } });
  }
  pc._keys = keys;
}

// Ask the other side's Opus encoder for constant bitrate and no DTX (silence then looks like speech on the wire;
// the frame padding of callcrypto.js already hides sizes, this keeps the packet rate steady too).
function opusCbr(desc) {
  const pt = /a=rtpmap:(\d+) opus\/48000/i.exec(desc.sdp);
  if (!pt) return desc;
  const re = new RegExp('(a=fmtp:' + pt[1] + ' )([^\r\n]*)');
  let sdp = desc.sdp;
  const add = (line) => line.split(';').filter((x) => !/^(cbr|usedtx)=/.test(x.trim())).concat(['cbr=1', 'usedtx=0']).join(';');
  sdp = re.test(sdp) ? sdp.replace(re, (_, a, b) => a + add(b))
    : sdp.replace(new RegExp('(a=rtpmap:' + pt[1] + ' opus/48000[^\r\n]*\r\n)', 'i'), '$1a=fmtp:' + pt[1] + ' cbr=1;usedtx=0\r\n');
  return { type: desc.type, sdp };
}

// The RTP audio-level header extensions (RFC 6464 ssrc-audio-level, RFC 6465 csrc-audio-level) are sent in the
// clear outside SRTP's payload encryption: whoever sees the packets would learn who talks when. Never negotiated.
const AUDIO_LEVEL = /^a=extmap:[^ ]+ urn:ietf:params:rtp-hdrext:(ssrc|csrc)-audio-level\b[^\r\n]*\r?\n/gim;
function noAudioLevel(desc) {
  if (!desc || typeof desc.sdp !== 'string') return desc;
  return { type: desc.type, sdp: desc.sdp.replace(AUDIO_LEVEL, '') };
}

async function onSignal(m) {
  if (m.t === 'bye') return end('ended_other');
  if (!pc) throw new Fail('not_secure');
  if (m.t === 'sdp') {
    if (sdpDone) throw new Fail('not_secure');   // one offer and one answer per call, never a renegotiation
    sdpDone = true;
    if (side === 'b' && m.d.type === 'offer') {
      await pc.setRemoteDescription(noAudioLevel(m.d));
      const track = stream.getAudioTracks()[0];
      const tr = pc.getTransceivers().find((x) => x.receiver && x.receiver.track && x.receiver.track.kind === 'audio');
      tr.direction = 'sendrecv';
      await tr.sender.replaceTrack(track);
      tr.sender.setStreams && tr.sender.setStreams(stream);
      attachTransform(tr.sender, 'send', pc._keys.send);
      remoteSet = true;
      await pc.setLocalDescription(noAudioLevel(opusCbr(await pc.createAnswer())));
      await sendSignal({ t: 'sdp', d: { type: 'answer', sdp: pc.localDescription.sdp } });
    } else if (side === 'a' && m.d.type === 'answer') {
      await pc.setRemoteDescription(noAudioLevel(m.d)); remoteSet = true;
    } else throw new Fail('not_secure');
    for (const c of iceQueue.splice(0)) await pc.addIceCandidate(c).catch(() => {});
  } else if (m.t === 'ice') {
    if (remoteSet) await pc.addIceCandidate(m.c).catch(() => {}); else iceQueue.push(m.c);
  }
}

function iceServers() {
  return new URLSearchParams(location.search).get('ice') === 'none' ? [] : ICE_DEFAULT;
}
// TURN (docs/CALLS-PLAN.md 4.4.1): short-lived credentials from the call server, only for a member of the room
// (side + cap). Any failure (no TURN on this server, a limit, the network) means STUN only: the call goes on.
async function turnServers() {
  if (new URLSearchParams(location.search).get('ice') === 'none') return [];
  try {
    const r = await api('turn.cred', { room: roomHex, side, cap });
    if (r && r.r === 'ok' && typeof r.username === 'string' && typeof r.credential === 'string' && Array.isArray(r.urls)) {
      const urls = r.urls.filter((u) => typeof u === 'string' && /^turns?:[A-Za-z0-9.\-\[\]:]+(\?transport=(udp|tcp))?$/.test(u)).slice(0, 4);
      if (urls.length) return [{ urls, username: r.username, credential: r.credential }];
    }
  } catch (e) { /* STUN only */ }
  return [];
}

// ---------- ending ----------
// The mic goes on only once the worker has sealed our frames and seen the other side's frames (opened or not).
function checkGuard() {
  if (guardOk || finished || !stream) return;
  if (wstats.sent >= GUARD_SENT && wstats.opened + wstats.dropped >= 1) {
    guardOk = true; clearTimeout(guardTimer);
    for (const tr of stream.getAudioTracks()) tr.enabled = !muted;
  }
}

function teardown() {
  finished = true;
  clearTimeout(guardTimer);
  clearTimeout(ringTimer);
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
  for (const v of VIEWS) $('view-' + v).hidden = true;
  renderErrors(); renderCode();
  if (cap) { ctl = new AbortController(); api('room.end', { room: roomHex, cap }).catch(() => {}); }
}
function fail(e) {
  if (finished) return;
  const kind = (e && e.kind && e.kind !== 'aborted') ? e.kind : 'network';
  teardown();
  errKind = kind === 'not_secure' ? 'not_secure' : kind;
  // After the reveal the link has done its work: a failure now may be someone in the middle. Never retry it.
  if (revealed && kind !== 'unsupported') errKind = 'interference';
  for (const v of VIEWS) $('view-' + v).hidden = true;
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
    for (const tr of stream.getAudioTracks()) tr.enabled = false;   // silent frames until the guard passes
    worker = new Worker('transform-worker.js', { type: 'module' });
    worker.onmessage = (e) => { if (e.data && e.data.op === 'stats') { wstats = e.data.stats; renderFrames(); checkGuard(); } };
    const caps = C.encodeCaps({ codec: 'opus' });   // nothing in the clear about the browser or its API
    hs = side === 'a' ? await C.Caller.create(secret, caps) : await C.Guest.create(secret, caps);
    if (side === 'a') {
      const r = await api('room.create', Object.assign({ room: roomHex, join_hash: hex(link.joinHash), ttl: personal ? PERSONAL_TTL : TTL }, await pow(roomHex)));
      if (r.r !== 'ok') throw new Fail(r.r === 'limit' ? 'limit' : 'gone');
      cap = r.cap; setStatus('waiting_caller');
      if (personal) {      // ring the person: the room's secret sealed to the link's own key (the server cannot read it)
        const lidHex = hex(personal.lid);
        const ring = await C.sealRing(personal.pk, secret);
        const rr = await api('link.ring', Object.assign({ link: lidHex, blob: b64.enc(ring) }, await pow(lidHex)));
        if (rr.r !== 'ok') throw new Fail(rr.r === 'limit' ? 'limit' : 'mylink_gone');
        setStatus('ringing');
        ringTimer = setTimeout(() => { if (!heard && !finished) end('no_answer'); }, RING_MS);
      }
    } else {
      const r = await api('room.join', { room: roomHex, join: hex(link.join) });
      if (r.r !== 'ok') throw new Fail('gone');
      cap = r.cap;
    }
    if (side === 'b') await sendHandshake(hs.commitMessage());
    unreadableTimer = setInterval(() => {
      if (connected && wstats.dropped > 3 && wstats.dropped > wstats.opened) { warnOn = true; renderErrors(); }
    }, 2000);
    await recvLoop();
  } catch (e) { fail(e); }
}

// ---------- group calls (group.js) ----------
let group = null;
const groupCtx = {
  $, t, api, pow, Fail, hex, b64, sleep, enc, dec,
  lang: () => lang, i18n: () => I18N, mode: () => mode, show,
  abort() { try { ctl.abort(); } catch (e) { /* ignore */ } ctl = new AbortController(); },
  frames(st) { wstats = st; renderFrames(); },
  error(kind) { errKind = kind; for (const v of VIEWS) $('view-' + v).hidden = true; codeVals = null; renderCode(); renderErrors(); },
  ended(key) { endedKey = key; for (const v of VIEWS) $('view-' + v).hidden = true; renderErrors(); },
  warn(on) { warnOn = on; renderErrors(); },
};
async function startGroup(s, host) {
  mode = transformMode();
  if (!mode || !self.RTCPeerConnection || !navigator.mediaDevices || !self.crypto || !crypto.subtle) { errKind = 'unsupported'; return renderErrors(); }
  try { group = await import('./group.js'); } catch (e) { errKind = 'unsupported'; return renderErrors(); }
  errKind = null; renderErrors();
  group.run(groupCtx, s, host);
}

async function init() {
  const integ = (document.querySelector('meta[name=osyr-i18n-integrity]') || {}).content;
  try { I18N = await (await fetch('i18n.json', Object.assign({ cache: 'no-store' }, integ ? { integrity: integ } : {}))).json(); } catch (e) { I18N = { langs: { en: { name: 'English', s: {} } }, emoji: [] }; }
  lang = pickLang();
  const sel = $('lang');
  for (const l of I18N.order || Object.keys(I18N.langs)) { const o = document.createElement('option'); o.value = l; o.textContent = I18N.langs[l].name; sel.append(o); }
  sel.value = lang;
  sel.addEventListener('change', () => { lang = sel.value; applyLang(); });
  $('btn-start').addEventListener('click', start);
  $('btn-group').addEventListener('click', () => { $('btn-group').hidden = true; startGroup(crypto.getRandomValues(new Uint8Array(32)), true); });
  $('btn-hangup').addEventListener('click', hangup);
  $('btn-differ').addEventListener('click', hangup);
  $('btn-mute').addEventListener('click', () => {
    muted = !muted; if (stream) for (const tr of stream.getAudioTracks()) tr.enabled = !muted && guardOk;
    setMuteLabel(); callStatusKey = muted ? 'muted' : (connected ? 'connected' : 'connecting'); renderStatus();
  });
  applyLang();

  // The secret lives only in the fragment (never sent). Take it, then remove it from the address bar.
  const m = /^#v1\.([A-Za-z0-9_-]{43})(\.a)?$/.exec(location.hash);
  const mp = /^#r2\.([A-Za-z0-9_-]{43})\.([A-Za-z0-9_-]{22})$/.exec(location.hash);
  const g = /^#g1\.([A-Za-z0-9_-]{43})(\.h)?$/.exec(location.hash);
  history.replaceState(null, '', location.pathname + location.search);
  if (g) {
    let s = null;
    try { s = C.fromB64url(g[1], 32); } catch (e) { errKind = 'no_link'; return renderErrors(); }
    return startGroup(s, !!g[2]);
  }
  if (!m && !mp) { errKind = 'no_link'; $('btn-group').hidden = false; return renderErrors(); }
  mode = transformMode();
  if (!mode || !self.RTCPeerConnection || !navigator.mediaDevices || !self.crypto || !crypto.subtle) { errKind = 'unsupported'; return renderErrors(); }
  if (mp) {            // a personal link: open its card; the room is made only when the person presses Call
    let L, d, card = null;
    try { L = C.fromB64url(mp[1], 32); d = await C.deriveMyLink(L, C.fromB64url(mp[2], C.LINK_COMMIT)); } catch (e) { errKind = 'no_link'; return renderErrors(); }
    try {
      const r = await api('link.get', { link: hex(d.lid) });
      if (r.r === 'ok') card = await C.openLinkCard(d.lkey, d.lid, r.blob, d.commit);   // null: a key the link does not commit to
    } catch (e) { errKind = e.kind === 'limit' ? 'limit' : 'network'; return renderErrors(); }
    if (!card) { errKind = 'mylink_gone'; return renderErrors(); }
    personal = Object.assign({ lid: d.lid }, card);
    side = 'a'; other = 'b';
    secret = C.newLinkSecret(); link = await C.deriveLink(secret);
    roomHex = hex(link.room);
    applyLang(); show('start'); $('btn-start').focus();
    return;
  }
  side = m[2] ? 'a' : 'b'; other = side === 'a' ? 'b' : 'a';
  try { secret = C.fromB64url(m[1], 32); link = await C.deriveLink(secret); } catch (e) { errKind = 'no_link'; return renderErrors(); }
  roomHex = hex(link.room);
  show('start');
  $('btn-start').focus();
}
init();
