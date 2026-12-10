/* OSYR private GROUP call page, mesh up to 4 (docs/GROUP-CALLS-PLAN.md sections 5-9, piece G3). Loaded by call.js
 * for #g1.<s> (guest: knocks and waits in the lobby) and #g1.<s>.h (host: makes the group, admits, denies,
 * removes, locks). Crypto: groupcrypto.js (G1), whose header and plan 5.3 are the byte-exact definition; server ops:
 * scripts/call-server.py group.* (G2).
 *
 * What goes through the server (group.send blob = base64 of UTF-8 JSON, `to` = one slot, never "*"):
 *   {"p":G,"m":{..}}   GroupMember's own messages (pair handshake and sealed control), unchanged
 *   {"p":G,"a":{"t":"sealed","n":N,"box":..}}   this page's messages, sealed with the same pair's k_sig (1:1 sealed
 *        signalling, same counter, in order): {"t":"sdp","d":{type,sdp}}, {"t":"ice","c":{..}}, {"t":"name","n":".."}
 *   knock blob: base64(iv(12) || AES-256-GCM(HKDF(s, "osyr-group knock v1", 32), iv, JSON {"n":name} padded with
 *        spaces to 96 bytes)): only the host, who holds the link, reads the name; the server sees a fixed size.
 * group.recv entries {from, gone:true} (a leave or removal, in order) go to GroupMember.peerGone.
 *
 * Media (G-D4, G-D5): one RTCPeerConnection per other member, the higher slot offers once, no renegotiation;
 * iceTransportPolicy "relay" with turn.cred credentials (link guests never see members' IP addresses, and members
 * never see guests'); no TURN on the server = no call ("no_relay"), never a direct fallback. Opus 24 kbit/s CBR, no
 * DTX; the audio-level header extensions (RFC 6464 ssrc-audio-level, csrc-audio-level), which travel in clear, are
 * refused (setHeaderExtensionsToNegotiate where the browser has it) and removed from every local and remote SDP.
 * Frames: group-worker.js, ONE GroupSealer for every connection; keys mirrored from GroupMember as it makes them.
 * Guard (plan 4.3.1, per connection): the mic stays off until the worker sealed frames and saw frames arrive; a
 * connection whose transforms never see frames ~8 s after it connected with keys stops the call ("unsupported").
 * Not here yet: pair re-handshakes every 30 min (plan 5.2 step 9), verified-contact badges, who-is-talking. */
import * as C from './callcrypto.js';
import * as G from './groupcrypto.js';

const MAX = 4, TTL = 3600, GUARD_SENT = 5, GUARD_MS = 8000, NAME_PAD = 96;
const AUDIO_LEVEL = /^a=extmap:\d+(\/[a-z]+)? urn:ietf:params:rtp-hdrext:(ssrc|csrc)-audio-level/i;

let X = null;                    // helpers from call.js
let s, link, roomHex, isHost, slot = null, cap = null, member = null, worker = null, stream = null;
let finished = false, after = 0, seq = 0, myName = '', muted = false, guardOk = false, started = false;
let turn = null, connN = 0, hostLoopOn = false, statusKey = null, codeNewUntil = 0, lastCodeEpoch = 0;
let present = [], lobby = [], locked = false, wstats = { sent: 0, opened: 0, dropped: 0, conns: {} };
const peers = new Map();         // slot -> {pc, conn, remoteSet, iceQ, sdpDone, state, connectedAt}
const names = new Map();         // slot -> the name that member gave itself (its own words)
const lobbyNames = new Map();    // knock id -> name
const nameSent = new Set();
let work = Promise.resolve();
const t = (k, v) => X.t(k, v);
const $ = (id) => X.$(id);

// Everything that reads or posts goes through one chain: sealed messages reach each peer in counter order.
function enqueue(fn) { const p = work.then(() => (finished ? undefined : fn())); work = p.catch(() => {}); return p; }

// ---------- server ----------
async function post(to, obj) {
  const r = await X.api('group.send', { room: roomHex, slot, cap, to, seq: ++seq, blob: X.b64.enc(X.enc.encode(JSON.stringify(obj))) });
  if (r.r === 'limit') throw new X.Fail('limit');
  return r.r;                    // ok | absent (the peer left meanwhile) | gone (we were removed: recv says so)
}
async function sendOut(list) { for (const [to, b] of list || []) await post(to, b); }

async function knockKey() {
  const raw = await C.hkdf(s, new Uint8Array(0), C.utf8('osyr-group knock v1'), 32);
  return crypto.subtle.importKey('raw', raw, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
}
async function sealName(name) {
  const pt = X.enc.encode(JSON.stringify({ n: name }).padEnd(NAME_PAD, ' '));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await knockKey(), pt));
  const out = new Uint8Array(12 + ct.length); out.set(iv); out.set(ct, 12);
  return X.b64.enc(out);
}
async function openName(b64) {
  try {
    const b = X.b64.dec(b64);
    const pt = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b.subarray(0, 12) }, await knockKey(), b.subarray(12));
    const n = JSON.parse(X.dec.decode(pt)).n;
    return typeof n === 'string' ? cleanName(n) : '';
  } catch (e) { return null; }   // not made with this link: shown as "no name", the host decides
}
const cleanName = (n) => String(n).replace(/[\u0000-\u001f\u007f-\u009f​-‏‪-‮⁦-⁩]/g, '').trim().slice(0, 40);

// ---------- SDP ----------
function stripLevels(sdp) { return sdp.split('\r\n').filter((l) => !AUDIO_LEVEL.test(l)).join('\r\n'); }
function opus24(sdp) {
  const pt = /a=rtpmap:(\d+) opus\/48000/i.exec(sdp);
  if (!pt) return sdp;
  const want = ['maxaveragebitrate=24000', 'cbr=1', 'usedtx=0'];
  const re = new RegExp('(a=fmtp:' + pt[1] + ' )([^\r\n]*)');
  const add = (line) => line.split(';').filter((x) => x && !/^(cbr|usedtx|maxaveragebitrate)=/.test(x.trim())).concat(want).join(';');
  return re.test(sdp) ? sdp.replace(re, (_, a, b) => a + add(b))
    : sdp.replace(new RegExp('(a=rtpmap:' + pt[1] + ' opus/48000[^\r\n]*\r\n)', 'i'), '$1a=fmtp:' + pt[1] + ' ' + want.join(';') + '\r\n');
}
const localDesc = (d) => ({ type: d.type, sdp: opus24(stripLevels(d.sdp)) });
const remoteDesc = (d) => ({ type: d.type, sdp: stripLevels(String(d.sdp)) });
function noLevels(tr) {
  try {
    if (tr.getHeaderExtensionsToNegotiate && tr.setHeaderExtensionsToNegotiate) {
      tr.setHeaderExtensionsToNegotiate(tr.getHeaderExtensionsToNegotiate().map((h) => (/audio-level/.test(h.uri) ? Object.assign({}, h, { direction: 'stopped' }) : h)));
    }
  } catch (e) { /* the SDP filter below still removes them */ }
}

// ---------- the member's keys go to the worker as GroupMember makes them ----------
function mirrorKeys(m) {
  const activate = m.activate.bind(m);
  m.activate = async (st, now) => { await activate(st, now); worker.postMessage({ op: 'send-key', slot, epoch: st.e, K: st.myKey }); };
  const op = m.opener, add = op.addKey.bind(op), forget = op.forget.bind(op);
  op.addKey = async (sl, e, K) => { worker.postMessage({ op: 'open-key', slot: sl, epoch: e, K }); return add(sl, e, K); };
  op.forget = (sl) => { worker.postMessage({ op: 'forget', slot: sl }); return forget(sl); };
}

// ---------- receiving ----------
async function recvLoop() {
  let fails = 0;
  while (!finished) {
    let r;
    try { r = await X.api('group.recv', { room: roomHex, slot, cap, after }); fails = 0; }
    catch (e) { if (e.kind === 'aborted' || finished) return; if (++fails > 4) throw e; await X.sleep(1000 * fails); continue; }
    if (r.r !== 'ok') return end('g_removed');
    for (const m of r.msgs || []) {
      after = Math.max(after, m.n);
      await enqueue(() => onMsg(m));
      if (finished) return;
    }
    if (r.ended) return end('g_ended');
  }
}

async function onMsg(m) {
  if (!Number.isInteger(m.from)) return;
  if (m.gone) return peerGone(m.from);
  let b = null;
  try { b = JSON.parse(X.dec.decode(X.b64.dec(m.blob))); } catch (e) { b = null; }
  if (b && typeof b === 'object' && Object.hasOwn(b, 'a')) await onApp(m.from, b);
  else await sendOut(await member.receive(m.from, b));
  await afterChange();
}

async function onApp(frm, b) {
  const inRoster = () => member.roster.includes(frm) || peers.has(frm);
  const gens = member.pairs.get(frm), hs = gens && Number.isInteger(b.p) ? gens.get(b.p) : null;
  if (!hs || !hs.ready || Object.keys(b).length !== 2) { if (inRoster()) throw new X.Fail('not_secure'); return; }
  let msg;
  try { msg = await member.serial(async () => JSON.parse(X.dec.decode(await hs.openSignal(b.a)))); }
  catch (e) { if (inRoster()) throw new X.Fail('not_secure'); return; }
  if (!msg || typeof msg !== 'object') throw new X.Fail('not_secure');
  if (msg.t === 'name') { if (typeof msg.n === 'string') names.set(frm, cleanName(msg.n)); render(); return; }
  if (msg.t === 'sdp') return onSdp(frm, msg.d);
  if (msg.t === 'ice') {
    const P = peers.get(frm);
    if (!P || !msg.c || typeof msg.c !== 'object') return;
    if (P.remoteSet) await P.pc.addIceCandidate(msg.c).catch(() => {}); else if (P.iceQ.length < 64) P.iceQ.push(msg.c);
    return;
  }
  throw new X.Fail('not_secure');
}

async function sealApp(peer, obj) {
  const out = await member.serial(async () => {
    const rp = member.readyPair(peer);
    return rp ? { p: rp[0], a: await rp[1].sealSignal(obj) } : null;
  });
  if (out) await post(peer, out);
}

async function peerGone(p) {
  closePeer(p); names.delete(p); nameSent.delete(p);
  present = present.filter((x) => x !== p);
  await sendOut(await member.peerGone(p));
}

// After every message or action: what the newest state asks for.
async function afterChange() {
  if (finished) return;
  if (member.failed) throw new X.Fail('not_secure');
  for (const p of member.roster) {                 // a newcomer pairs with everyone the first epoch names
    if (p !== slot && !member.pairs.has(p) && !member.gone.has(p)) await sendOut(await member.connect(p));
  }
  if (member.host === slot) {
    if (!hostLoopOn) hostLoop();
    const ready = present.filter((p) => p !== slot && member.readyPair(p) && !member.gone.has(p));
    const want = [slot, ...ready].sort((a, b) => a - b);
    if (want.length >= 2 && want.some((p) => !member.roster.includes(p))) await sendOut(await member.newEpoch(want));
  }
  for (const [p] of member.pairs) {
    if (member.gone.has(p) || !member.readyPair(p)) continue;
    if (!nameSent.has(p)) { nameSent.add(p); await sealApp(p, { t: 'name', n: myName }); }
    if (!peers.has(p)) await openPeer(p);
  }
  if (member.epoch && member.code && member.epoch !== lastCodeEpoch) {
    if (lastCodeEpoch) codeNewUntil = Date.now() + 30000;
    lastCodeEpoch = member.epoch;
  }
  render();
}

// ---------- media ----------
async function turnEntry() {
  if (turn) return turn;
  const r = await X.api('turn.cred', { room: roomHex, slot, cap });
  if (r && r.r === 'ok' && typeof r.username === 'string' && typeof r.credential === 'string' && Array.isArray(r.urls)) {
    const urls = r.urls.filter((u) => typeof u === 'string' && /^turns?:[A-Za-z0-9.\-\[\]:]+(\?transport=(udp|tcp))?$/.test(u)).slice(0, 4);
    if (urls.length) return (turn = { urls, username: r.username, credential: r.credential });
  }
  throw new X.Fail('no_relay');
}

function attach(rtp, dir, conn) {
  if (X.mode() === 'script') rtp.transform = new RTCRtpScriptTransform(worker, { dir, conn });
  else {
    const st = rtp.createEncodedStreams();
    worker.postMessage({ op: 'streams', dir, conn, readable: st.readable, writable: st.writable }, [st.readable, st.writable]);
  }
}

async function openPeer(p) {
  const cfg = { iceServers: [await turnEntry()], iceTransportPolicy: 'relay', bundlePolicy: 'max-bundle' };
  if (X.mode() === 'streams') cfg.encodedInsertableStreams = true;
  const pc = new RTCPeerConnection(cfg);
  const P = { pc, conn: ++connN, remoteSet: false, iceQ: [], sdpDone: false, state: 'new', connectedAt: 0 };
  peers.set(p, P);
  pc.onicecandidate = (e) => {
    if (e.candidate && e.candidate.candidate && / typ relay/.test(e.candidate.candidate)) enqueue(() => sealApp(p, { t: 'ice', c: e.candidate.toJSON() })).catch(fail);
  };
  pc.onconnectionstatechange = () => {
    if (peers.get(p) !== P) return;
    P.state = pc.connectionState;
    if (P.state === 'connected' && !P.connectedAt) P.connectedAt = Date.now();
    render();
  };
  pc.ontrack = (e) => {
    attach(e.receiver, 'recv', P.conn);
    const a = document.createElement('audio');
    a.autoplay = true; a.setAttribute('playsinline', ''); a.dataset.slot = String(p);
    a.srcObject = e.streams[0] || new MediaStream([e.track]);
    $('g-audio').append(a); P.audio = a;
    const pl = a.play(); if (pl && pl.catch) pl.catch(() => {});
  };
  if (slot > p) {                                  // the higher slot offers, once
    const tr = pc.addTransceiver(stream.getAudioTracks()[0], { direction: 'sendrecv', streams: [stream] });
    noLevels(tr);
    attach(tr.sender, 'send', P.conn);
    await pc.setLocalDescription(localDesc(await pc.createOffer()));
    await sealApp(p, { t: 'sdp', d: { type: 'offer', sdp: pc.localDescription.sdp } });
  }
}

async function onSdp(p, d) {
  if (!d || typeof d.sdp !== 'string' || d.sdp.length > 20000) throw new X.Fail('not_secure');
  if (!peers.has(p)) await openPeer(p);
  const P = peers.get(p);
  if (P.sdpDone) throw new X.Fail('not_secure');   // one offer and one answer per connection, never a renegotiation
  P.sdpDone = true;
  if (slot < p && d.type === 'offer') {
    await P.pc.setRemoteDescription(remoteDesc(d));
    const tr = P.pc.getTransceivers()[0];
    noLevels(tr);
    tr.direction = 'sendrecv';
    await tr.sender.replaceTrack(stream.getAudioTracks()[0]);
    if (tr.sender.setStreams) tr.sender.setStreams(stream);
    attach(tr.sender, 'send', P.conn);
    P.remoteSet = true;
    await P.pc.setLocalDescription(localDesc(await P.pc.createAnswer()));
    await sealApp(p, { t: 'sdp', d: { type: 'answer', sdp: P.pc.localDescription.sdp } });
  } else if (slot > p && d.type === 'answer') {
    await P.pc.setRemoteDescription(remoteDesc(d)); P.remoteSet = true;
  } else throw new X.Fail('not_secure');
  for (const c of P.iceQ.splice(0)) await P.pc.addIceCandidate(c).catch(() => {});
}

function closePeer(p) {
  const P = peers.get(p);
  if (!P) return;
  peers.delete(p);
  try { P.pc.close(); } catch (e) { /* ignore */ }
  if (P.audio) { P.audio.srcObject = null; P.audio.remove(); }
}

// Mic on once frames really pass the worker; a connection whose frames never reach it stops the call.
let lastDrop = 0, lastOpen = 0, badWindows = 0;
function onStats(st) {
  wstats = st; X.frames(st);
  if (!guardOk && st.sent >= GUARD_SENT && st.opened + st.dropped >= 1) {
    guardOk = true;
    for (const tr of stream.getAudioTracks()) tr.enabled = !muted;
  }
}
function guardTick() {
  if (finished) return;
  const now = Date.now();
  for (const [, P] of peers) {
    const c = wstats.conns && wstats.conns[P.conn];
    if (P.connectedAt && member.active && now - Math.max(P.connectedAt, activeSince) > GUARD_MS && !(c && c.sent > 0 && c.seen > 0)) return fail(new X.Fail('unsupported'));
  }
  const dd = wstats.dropped - lastDrop, dop = wstats.opened - lastOpen;
  lastDrop = wstats.dropped; lastOpen = wstats.opened;
  badWindows = dd > 10 && dd > dop ? badWindows + 1 : 0;
  if (badWindows >= 2) X.warn(true);
}
let activeSince = 0, lastActive = 0;

// ---------- host ----------
async function hostLoop() {
  hostLoopOn = true;
  let v = 0, fails = 0;
  while (!finished && member.host === slot) {
    let r;
    try { r = await X.api('group.members', { room: roomHex, cap, after: v }); fails = 0; }
    catch (e) { if (finished || e.kind === 'aborted') break; if (++fails > 4) break; await X.sleep(1000 * fails); continue; }
    if (r.r !== 'ok') break;
    v = r.v; present = r.members; lobby = r.lobby; locked = r.locked;
    for (const k of lobby) if (!lobbyNames.has(k.knock)) lobbyNames.set(k.knock, k.blob ? await openName(k.blob) : null);
    enqueue(afterChange).catch(fail);
    if (r.ended) break;
  }
  hostLoopOn = false;
}
async function hostOp(op, extra) {
  const r = await X.api(op, Object.assign({ room: roomHex, cap }, extra));
  if (op === 'group.admit' && r.r === 'ok' && !present.includes(r.slot)) present = present.concat([r.slot]);
  render();
  return r;
}

// ---------- screen ----------
function render() {
  if (!X || finished) return;
  $('g-call-status').textContent = t(statusKey || 'g_connecting');
  const code = member && member.code;
  const ul = $('g-code'); ul.textContent = '';
  if (code) {
    for (const v of code) {
      const e = X.i18n().emoji[v], li = document.createElement('li');
      const g = document.createElement('span'); g.className = 'g'; g.setAttribute('aria-hidden', 'true'); g.textContent = e.g;
      const n = document.createElement('span'); n.className = 'n'; n.textContent = e.n[X.lang()] || e.n.en;
      li.append(g, n); ul.append(li);
    }
  }
  ul.dataset.epoch = member ? String(member.epoch) : '0';
  $('g-code-wait').hidden = !!code; $('g-code-wait').textContent = t('g_code_wait');
  $('g-code-new').hidden = !(code && Date.now() < codeNewUntil); $('g-code-new').textContent = t('g_code_new');
  const host = member ? member.host : 0, iAmHost = member && host === slot;
  // members: the current epoch's roster, or me and the pairs being made
  const ms = new Set(member && member.roster.length ? member.roster : [slot]);
  for (const p of peers.keys()) ms.add(p);
  const mul = $('g-members'); mul.textContent = '';
  for (const p of [...ms].sort((a, b) => a - b)) {
    const li = document.createElement('li'); li.dataset.slot = String(p);
    const who = document.createElement('span'); who.className = 'who';
    const nm = p === slot ? myName : names.get(p);
    who.textContent = p === slot ? t('g_you') + (nm ? ' (' + nm + ')' : '') : (nm ? t('g_says', { name: nm }) : t('g_noname'));
    const tag = document.createElement('span'); tag.className = 'tag';
    const P = peers.get(p);
    tag.textContent = [p === host ? t('g_host') : '', P && P.state === 'failed' ? t('g_no_path') : ''].filter(Boolean).join(' · ');
    li.append(who, tag);
    if (iAmHost && p !== slot) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'danger g-remove'; b.textContent = t('g_remove');
      b.addEventListener('click', () => { b.disabled = true; enqueue(() => hostOp('group.remove', { slot: p })).catch(fail); });
      li.append(b);
    }
    mul.append(li);
  }
  $('g-host').hidden = !iAmHost;
  $('g-share').hidden = !iAmHost;
  if (iAmHost) {
    $('g-link').value = location.origin + location.pathname + '#' + G.groupLinkString(s);
    const lul = $('g-lobby'); lul.textContent = '';
    for (const k of lobby) {
      const li = document.createElement('li'); li.dataset.knock = k.knock;
      const who = document.createElement('span'); who.className = 'who';
      const nm = lobbyNames.get(k.knock);
      who.textContent = nm ? t('g_says', { name: nm }) : t('g_noname');
      const a = document.createElement('button'); a.type = 'button'; a.className = 'g-admit'; a.textContent = t('g_admit');
      const d = document.createElement('button'); d.type = 'button'; d.className = 'danger g-deny'; d.textContent = t('g_deny');
      a.disabled = ms.size + 0 >= MAX;
      a.addEventListener('click', () => { a.disabled = d.disabled = true; hostOp('group.admit', { knock: k.knock }).catch(fail); });
      d.addEventListener('click', () => { a.disabled = d.disabled = true; hostOp('group.deny', { knock: k.knock }).catch(fail); });
      li.append(who, a, d); lul.append(li);
    }
    $('g-lobby-empty').hidden = lobby.length > 0;
    $('g-lock').textContent = locked ? t('g_unlock') : t('g_lock');
    $('g-lock').setAttribute('aria-pressed', String(locked));
  }
  $('g-mute').textContent = muted ? t('unmute') : t('mute');
  $('g-mute').setAttribute('aria-pressed', String(muted));
}

export function applyLang() {
  $('t-title').textContent = t('g_title'); document.title = t('g_title');
  $('g-intro').textContent = t('g_intro');
  $('t-g-name').textContent = t('g_name');
  $('g-start').textContent = isHost ? t('g_start_host') : t('g_start_guest');
  $('g-mic').textContent = t('mic_note');
  $('g-cancel').textContent = t('g_cancel');
  $('t-g-share').textContent = t('g_share'); $('t-g-share-help').textContent = t('g_share_help');
  $('g-copy').textContent = t('g_copy');
  $('t-g-code-title').textContent = t('g_code_title'); $('g-code-help').textContent = t('g_code_help');
  $('t-g-members').textContent = t('g_members'); $('t-g-lobby').textContent = t('g_lobby');
  $('g-lobby-empty').textContent = t('g_lobby_empty');
  $('g-hangup').textContent = t('hangup');
  if (statusKey && !$('view-globby').hidden) $('g-status').textContent = t(statusKey);
  render();
}

// ---------- ending ----------
function teardown() {
  finished = true;
  clearInterval(guardTimer);
  X.abort();
  for (const p of [...peers.keys()]) closePeer(p);
  if (worker) { try { worker.terminate(); } catch (e) { /* ignore */ } }
  if (stream) for (const tr of stream.getTracks()) tr.stop();
}
function end(key) {
  if (finished) return;
  const wasMember = member && cap !== null;
  teardown();
  X.ended(key);
  if (wasMember && key === 'ended') X.api('group.leave', { room: roomHex, slot, cap }).catch(() => {});
}
function fail(e) {
  if (finished) return;
  const kind = (e && e.kind && e.kind !== 'aborted') ? e.kind : (e && e.why ? 'not_secure' : 'network');
  const wasMember = member && cap !== null;
  teardown();
  X.error(kind);
  if (wasMember) X.api('group.leave', { room: roomHex, slot, cap }).catch(() => {});
}
async function hangup() {
  if (finished) return;
  const wasMember = member && cap !== null;
  teardown();
  X.ended('ended');
  if (wasMember) { await X.api('group.leave', { room: roomHex, slot, cap }).catch(() => {}); }
}

// ---------- start ----------
let guardTimer = null;
async function start() {
  if (started) return; started = true;
  $('g-start').disabled = true;
  myName = cleanName($('g-name').value || '');
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false });
  } catch (e) { return fail(new X.Fail('no_mic')); }
  for (const tr of stream.getAudioTracks()) tr.enabled = false;   // silent frames until the guard passes
  try {
    worker = new Worker('group-worker.js', { type: 'module' });
    worker.onmessage = (e) => { if (e.data && e.data.op === 'stats') onStats(e.data.stats); };
    let host = 0;
    if (isHost) {
      X.show('globby'); statusKey = 'connecting'; $('g-status').textContent = t('connecting'); $('g-cancel').hidden = true;
      const r = await X.api('group.create', Object.assign({ room: roomHex, join_hash: X.hex(link.joinHash), max: MAX, topology: 'mesh', ttl: TTL }, await X.pow(roomHex)));
      if (r.r !== 'ok') throw new X.Fail(r.r === 'limit' ? 'limit' : 'gone');
      cap = r.cap; slot = r.slot; present = [slot];
    } else {
      X.show('globby'); statusKey = 'g_knocking'; $('g-status').textContent = t('g_knocking'); $('g-cancel').hidden = false;
      const k = await X.api('group.knock', Object.assign({ room: roomHex, join: X.hex(link.join), blob: await sealName(myName) }, await X.pow(roomHex)));
      if (k.r !== 'ok') throw new X.Fail({ locked: 'g_locked', full: 'g_full', limit: 'limit' }[k.r] || 'gone');
      let w;
      for (;;) {
        w = await X.api('group.wait', { room: roomHex, knock: k.knock, cap: k.cap });
        if (finished) return;
        if (w.r !== 'ok') throw new X.Fail('gone');
        if (w.state !== 'waiting') break;
      }
      if (w.state === 'denied') { teardown(); return X.ended('g_denied'); }
      cap = w.cap; slot = w.slot; host = w.host;
    }
    member = await G.GroupMember.create(s, slot, { caps: 'codec=opus', host });
    mirrorKeys(member);
    statusKey = 'g_connecting';
    X.show('gcall'); render();
    guardTimer = setInterval(() => {
      if (member && member.active !== lastActive) { lastActive = member.active; activeSince = Date.now(); }
      if (member && member.code) statusKey = 'g_connected';
      guardTick(); render();
    }, 1000);
    if (!isHost) await enqueue(async () => { await sendOut(await member.connect(host)); });
    else enqueue(afterChange).catch(fail);
    await recvLoop();
  } catch (e) { fail(e); }
}

export async function run(ctx, secret, host) {
  X = ctx; s = secret; isHost = host;
  link = await G.deriveGroupLink(s);
  roomHex = X.hex(link.room);
  applyLang();
  $('g-start').addEventListener('click', () => start());
  $('g-cancel').addEventListener('click', () => { teardown(); X.ended('ended'); });
  $('g-hangup').addEventListener('click', hangup);
  $('g-copy').addEventListener('click', async () => {
    $('g-link').select();
    try { await navigator.clipboard.writeText($('g-link').value); $('g-copy').textContent = t('g_copied'); } catch (e) { /* selected: the person copies it */ }
  });
  $('g-lock').addEventListener('click', () => hostOp(locked ? 'group.unlock' : 'group.lock').then(() => { locked = !locked; render(); }).catch(fail));
  $('g-mute').addEventListener('click', () => {
    muted = !muted; if (stream) for (const tr of stream.getAudioTracks()) tr.enabled = !muted && guardOk;
    render();
  });
  X.show('group');
  $('g-start').focus();
}
