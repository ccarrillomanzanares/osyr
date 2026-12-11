/* OSYR private GROUP call page: mesh up to 4, through the forwarder above (docs/GROUP-CALLS-PLAN.md sections 5-9,
 * pieces G3 and G6: group-sfu.js says when and how). Loaded by call.js
 * for #g1.<s> (guest: knocks and waits in the lobby) and #g1.<s>.h (host: makes the group, admits, denies,
 * removes, locks). Crypto: groupcrypto.js (G1), whose header and plan 5.3 are the byte-exact definition; server ops:
 * scripts/call-server.py group.* (G2).
 *
 * What goes through the server (group.send blob = base64 of these bytes, `to` = one slot, never "*"):
 *   0x01 || UTF-8 JSON {"p":G,"m":{..}}     a GroupMember pair-handshake message (commit, hello, reveal, confirm)
 *   0x02 || u32 G || u32 n || box           a GroupMember control message sealed on pair generation G (k_sig, counter n)
 *   0x03 || u32 G || u32 n || box           a page message sealed the same way, on the same pair chain and counter:
 *        {"t":"page.sdp","d":{type,sdp}}, {"t":"page.ice","c":{..}}, {"t":"page.name","n":".."} (and, from a rung OSYR
 *        guest to an OSYR host, {"t":"page.ticket","k":..}: ignored here, a page never rings). Domain separation:
 *        page types all begin "page." (GroupMember's parser refuses them) and the page refuses any other type; the
 *        kind byte says which reader opens it. Every sealed plaintext (control too) is JSON padded with spaces to
 *        one of PAD_CLASSES bytes, so sizes tell little (review G4.7, G4.10); boxes are not base64'd twice.
 *   knock blob: base64(iv(12) || AES-256-GCM(HKDF(s, "osyr-group knock v1", 32), iv, aad = room,
 *        JSON {"n":name} padded with spaces to KNOCK_PAD bytes)); names are cut to NAME_BYTES UTF-8 bytes: only
 *        the host, who holds the link, reads the name; the server sees one size.
 * Host admission end to end (review G4.1): the host pairs with and puts in an epoch only slots it admitted itself
 * (or that were in the roster it inherited); messages from other slots wait for the admit answer, and after
 * PENDING_MS the screen says the server added someone the host did not let in.
 * Removal (review G4.2): from a leave/removal (or an epoch whose roster drops someone) until the new epoch's key is
 * active, the worker sends NOTHING (it never seals with the old key again); not active within HOLD_MS = not secure.
 * The group code shown is the G1 code bound to the host's slot and name (displayCode), and the host is named on
 * every screen (review G4.3).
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
 * The forwarder from the start (decided 11 Dec 2026): when the call server has a forwarder (group.sfu on the new room
 * answers "gone", not "none"), the host makes the group with topology "sfu": every member goes through the forwarder,
 * whatever the size, and no member-to-member relay path is needed (the relay refuses to join two of its own
 * addresses). The mesh through TURN is only the fallback for a server without a forwarder.
 * No media (v0.55.0 test): a connection opened and none connected within NO_MEDIA_MS ends the call ("no_media");
 * the status says "in group call" only once a connection carries the call, never on the code alone.
 * Reconnecting (CALLS-PLAN 5.8, owner's decision of 11 Dec 2026): a forwarder connection that fails, or stays
 * "disconnected" for DISC_MS while someone else is in the epoch, is made again with a FRESH ticket (group.sfu gives one
 * only to a present member: a removed member never comes back this way, and the forwarder refuses a kicked slot), the
 * same worker and sender keys (one sealer, its counter goes on); a new attempt every LEG_MS, for at most RECONNECT_MS,
 * then the call ends ("lost"). In the mesh (fallback) a broken pair gets a new connection the same way: the higher
 * slot offers again with {"t":"page.sdp","d":..,"leg":L}, the lower slot asks with {"t":"page.rejoin","leg":L}; only
 * between roster members over their sealed pair, and only when both first page.sdp said "r":1. The status says
 * "reconnecting" meanwhile. Polls and sends wait out the drop (same seq and blob on a retry; a sealed message whose
 * counter was already opened is skipped).
 * Video (docs/VIDEO-CALLS-PLAN.md 5, 7.1, 8.1; piece V6; rules and guard in video.js): ONLY through the forwarder
 * (a mesh group stays voice-only: no camera or share button). The forwarder connection carries, fixed for the call,
 * a sendonly camera, a sendonly screen and the receive positions (group-sfu.js); turning a camera on or starting a
 * share is the person's own press each time (then a replaceTrack). Frames are sealed in group-worker.js with
 * GroupVideoSealer per track (keys from the epoch's sender key, rotated with the voice, kept across reconnect legs)
 * and opened by KID with GroupVideoOpener. Per track the guard of video.js: frames really sealed within 3 s, else
 * that track goes off ("video cannot be private in this browser") and the voice goes on. Each member tells the
 * others what it sends, sealed on the pair channel: {"t":"page.video","cam":bool,"share":bool} (sent to every ready
 * pair whenever it changes, and to a newcomer once something is on); the tiles and the roster show it with the
 * member's name; whose picture a position carries comes from the worker (the KID of the frames it opened there).
 * One share at a time (the forwarder's rule): while another member says it shares, the Share button says so; a
 * share whose frames the forwarder does not pass (our own screen position keeps getting another member's screen
 * frames) is given up after SHARE_LOST_MS with the same words.
 * Not here yet: pair re-handshakes every 30 min (plan 5.2 step 9), verified-contact badges, who-is-talking. */
import * as C from './callcrypto.js';
import * as G from './groupcrypto.js';
import * as F from './group-sfu.js';
import * as V from './video.js';

let MAX = F.MESH_MAX;            // G6: up to SFU_MAX when the server has a forwarder (group.create says so)
const SFU_MAX = 8, TTL = 3600, GUARD_SENT = 5, GUARD_MS = 8000, HOLD_MS = 10000, PENDING_MS = 5000, NO_MEDIA_MS = 30000;
const NAME_BYTES = 60, KNOCK_PAD = 160;
const RECONNECT_MS = 45000, DISC_MS = 1500, LEG_MS = 12000, REJOIN_V = 1;   // plan 5.8 of CALLS-PLAN
export const PAD_CLASSES = [160, 640, 2560, 5120];
const K_HS = 1, K_CTL = 2, K_PAGE = 3;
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
const admitted = new Set();      // host: slots it admitted itself (or inherited in a roster)
const pending = new Map();       // host: slot -> {since, msgs} from slots not (yet) admitted by this host
const unadmitted = new Set();    // host: slots the server added without this host's admit
let holdSince = 0, holdEpoch = 0, wasHost = false;
let topology = 'mesh', sfu = null, sfuOn = false;   // G6: the forwarder connection (group-sfu.js)
let sfuBroken = 0, sfuLegAt = 0, sfuDisc = 0, sfuOpening = false, netFail = 0;   // reconnecting (5.8)
let mediaSince = 0, mediaOk = false;   // the first connection opened; whether any one ever connected
let work = Promise.resolve();
const videoPeers = new Set();   // members whose page.name said "v":1: only they get page.video (an older OSYR
                                // ends the call on a page message it does not know)
// video (V6): only on the forwarder; vOk = this page can; peerVideo: slot -> {cam, share} as its page.video said
let vOk = false, vWarn = null, scrBase = 0, scrLostAt = 0, busyName = null;
const SHARE_LOST_MS = 4000;
const peerVideo = new Map(), videoSent = new Map(), remoteV = new Map();   // remoteV: pos -> remote video track of this leg
const cam = new V.Local(V.CAMERA, (why) => videoFail(V.CAMERA, why)), scr = new V.Local(V.SCREEN, (why) => videoFail(V.SCREEN, why));
const t = (k, v) => X.t(k, v);
const $ = (id) => X.$(id);

// Everything that reads or posts goes through one chain: sealed messages reach each peer in counter order.
function enqueue(fn) { const p = work.then(() => (finished ? undefined : fn())); work = p.catch(() => {}); return p; }

// ---------- server ----------
// Blob framing (header above): GroupMember's {p, m} objects and the page's {p, a} objects to bytes and back.
const te = new TextEncoder(), td = new TextDecoder();
function frameSealed(kind, gen, m) {
  const box = C.fromB64url(m.box), b = new Uint8Array(9 + box.length), dv = new DataView(b.buffer);
  b[0] = kind; dv.setUint32(1, gen); dv.setUint32(5, m.n); b.set(box, 9);
  return b;
}
export function encodeBlob(obj) {
  if (obj.a) return frameSealed(K_PAGE, obj.p, obj.a);
  if (obj.m && obj.m.t === 'sealed') return frameSealed(K_CTL, obj.p, obj.m);
  const j = te.encode(JSON.stringify(obj)), b = new Uint8Array(1 + j.length);
  b[0] = K_HS; b.set(j, 1);
  return b;
}
export function decodeBlob(b) {  // -> [kind, {p, m} | {p, a}] ; anything malformed -> [0, null]
  try {
    if (b[0] === K_HS) {
      const o = JSON.parse(td.decode(b.subarray(1)));
      if (!o || typeof o !== 'object' || !o.m || o.m.t === 'sealed' || Object.hasOwn(o, 'a')) return [0, null];
      return [K_HS, o];
    }
    if ((b[0] === K_CTL || b[0] === K_PAGE) && b.length > 9) {
      const dv = new DataView(b.buffer, b.byteOffset), m = { t: 'sealed', n: dv.getUint32(5), box: C.b64url(b.subarray(9)) };
      return [b[0], b[0] === K_CTL ? { p: dv.getUint32(1), m } : { p: dv.getUint32(1), a: m }];
    }
  } catch (e) { /* malformed */ }
  return [0, null];
}
export function padJSON(obj) {  // JSON + spaces to the next size class (JSON.parse ignores trailing spaces)
  const j = te.encode(JSON.stringify(obj));
  const n = PAD_CLASSES.find((c) => c >= j.length);
  if (!n) throw new Error('message too large');
  const out = new Uint8Array(n).fill(0x20); out.set(j);
  return out;
}
async function netWait() {     // a request failed in the call: wait a little, or end when the window is over (5.8)
  const now = Date.now();
  netFail = netFail || now;
  if (now - Math.min(netFail, sfuBroken || now) > RECONNECT_MS) throw new X.Fail('lost');
  await X.sleep(1000);
}
async function post(to, obj) {
  const body = { room: roomHex, slot, cap, to, seq: ++seq, blob: X.b64.enc(encodeBlob(obj)) };
  let r;
  for (;;) {
    try { r = await X.api('group.send', body); netFail = 0; break; }
    catch (e) { if (e.kind !== 'network' || !member || finished) throw e; await netWait(); }   // same seq and blob
  }
  if (r.r === 'limit') throw new X.Fail('limit');
  return r.r;                    // ok | absent (the peer left meanwhile) | gone (we were removed: recv says so)
}
async function sendOut(list) { for (const [to, b] of list || []) await post(to, b); }

async function knockKey(secret) {
  const raw = await C.hkdf(secret, new Uint8Array(0), C.utf8('osyr-group knock v1'), 32);
  return crypto.subtle.importKey('raw', raw, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
}
export async function sealName(secret, room, name) {
  let n = cleanName(name);
  while (te.encode(JSON.stringify({ n })).length > KNOCK_PAD) n = Array.from(n).slice(0, -1).join('');
  const pt = new Uint8Array(KNOCK_PAD).fill(0x20); pt.set(te.encode(JSON.stringify({ n })));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: room }, await knockKey(secret), pt));
  const out = new Uint8Array(12 + ct.length); out.set(iv); out.set(ct, 12);
  let bin = ''; for (const x of out) bin += String.fromCharCode(x);
  return btoa(bin);
}
export async function openName(secret, room, b64) {
  try {
    const b = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const pt = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b.subarray(0, 12), additionalData: room }, await knockKey(secret), b.subarray(12));
    const n = JSON.parse(td.decode(pt)).n;
    return typeof n === 'string' ? cleanName(n) : '';
  } catch (e) { return null; }   // not made with this link and room: shown as "no name", the host decides
}
// Names are the person's own words: control and direction characters out, at most NAME_BYTES UTF-8 bytes.
export function cleanName(n) {
  let x = String(n).replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]/g, '').trim();
  while (te.encode(x).length > NAME_BYTES) x = Array.from(x).slice(0, -1).join('');
  return x;
}
// The code on screen: G1's group code bound to the host's slot and name, so a group with another host shows
// another code (review G4.3). 24 bits, the 1:1 emoji list.
export async function displayCode(code, host, hostName) {
  const nm = te.encode(hostName), b = new Uint8Array(8 + nm.length);
  b.set(code, 0); b[4] = host >> 8; b[5] = host & 255; b[6] = nm.length >> 8; b[7] = nm.length & 255; b.set(nm, 8);
  const h = await C.sha256(C.utf8('osyr-group page code v1'), b);
  const x = (h[0] << 16) | (h[1] << 8) | h[2];
  return [18, 12, 6, 0].map((sh) => (x >> sh) & 63);
}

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
  m.activate = async (st, now) => {
    await activate(st, now);
    worker.postMessage({ op: 'send-key', slot, epoch: st.e, K: st.myKey });
    if (holdSince && st.e > holdEpoch) holdSince = 0;
  };
  m.seal = async (peer, msg) => {   // GroupMember's control messages, padded to a size class
    const [gen, hs] = m.readyPair(peer);
    return [peer, { p: gen, m: await hs.sealSignal(padJSON(msg)) }];
  };
  const startEpoch = m.startEpoch.bind(m);
  m.startEpoch = async (e, host, roster) => {
    const before = m.cur ? m.cur.roster : [];
    if (before.some((x) => !roster.includes(x))) hold(roster.length >= 2);
    return startEpoch(e, host, roster);
  };
  const op = m.opener, add = op.addKey.bind(op), forget = op.forget.bind(op);
  op.addKey = async (sl, e, K) => { worker.postMessage({ op: 'open-key', slot: sl, epoch: e, K }); return add(sl, e, K); };
  op.forget = (sl) => { worker.postMessage({ op: 'forget', slot: sl }); return forget(sl); };
}

// From a removal until the next epoch's key is active nothing is sealed (never the old key again).
function hold(expectEpoch) {
  worker.postMessage({ op: 'hold' });
  holdEpoch = member ? Math.max(member.active, member.epoch) : 0;
  if (expectEpoch && !holdSince) holdSince = Date.now();
}

// ---------- receiving ----------
async function recvLoop() {
  let fails = 0;
  while (!finished) {
    let r;
    try { r = await X.api('group.recv', { room: roomHex, slot, cap, after }); fails = 0; netFail = 0; }
    catch (e) {
      if (e.kind === 'aborted' || finished) return;
      fails++;
      if (e.kind === 'network') await netWait();     // plan 5.8: the signalling waits out a network change
      else if (fails > 4) throw e; else await X.sleep(1000 * fails);
      continue;
    }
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
  if (m.gone) { pending.delete(m.from); return peerGone(m.from); }
  if (member.host === slot && !admitted.has(m.from) && !member.roster.includes(m.from)) {
    // end to end admission: the host never pairs with a slot it did not let in (review G4.1)
    const q = pending.get(m.from) || { since: Date.now(), msgs: [] };
    if (q.msgs.length < 32) q.msgs.push(m);
    pending.set(m.from, q);
    return;
  }
  let kind = 0, b = null;
  try { [kind, b] = decodeBlob(X.b64.dec(m.blob)); } catch (e) { kind = 0; }
  if (kind === K_CTL || kind === K_PAGE) {    // a retried send that was already opened (5.8): nothing new
    const gens = member.pairs.get(m.from), hs = gens && gens.get(b.p), box = b.m || b.a;
    if (hs && hs.ready && box && box.n < hs.recvN) return;
  }
  if (kind === K_PAGE) await onApp(m.from, b);
  else await sendOut(await member.receive(m.from, kind ? b : {}));
  await afterChange();
}
function admit(sl) {
  admitted.add(sl);
  const q = pending.get(sl);
  pending.delete(sl);
  if (q) for (const m of q.msgs) enqueue(() => onMsg(m)).catch(fail);
}

async function onApp(frm, b) {
  const inRoster = () => member.roster.includes(frm) || peers.has(frm);
  const gens = member.pairs.get(frm), hs = gens && Number.isInteger(b.p) ? gens.get(b.p) : null;
  if (!hs || !hs.ready || Object.keys(b).length !== 2) { if (inRoster()) throw new X.Fail('not_secure'); return; }
  let msg;
  try { msg = await member.serial(async () => JSON.parse(X.dec.decode(await hs.openSignal(b.a)))); }
  catch (e) { if (inRoster()) throw new X.Fail('not_secure'); return; }
  if (!msg || typeof msg !== 'object') throw new X.Fail('not_secure');
  if (typeof msg.t !== 'string' || !msg.t.startsWith('page.')) throw new X.Fail('not_secure');   // a control box moved here
  if (msg.t === 'page.name') { if (typeof msg.n === 'string') names.set(frm, cleanName(msg.n)); if (msg.v === 1 && !videoPeers.has(frm)) { videoPeers.add(frm); enqueue(afterChange).catch(fail); } render(); return; }
  if (msg.t === 'page.sdp') return sfuOn || topology === 'sfu' ? undefined : onSdp(frm, msg.d, msg.leg === undefined ? 0 : msg.leg, msg.r);   // G6: no mesh on the forwarder
  if (msg.t === 'page.rejoin') return onPairRejoin(frm, msg.leg);
  if (msg.t === 'page.ticket') return;
  if (msg.t === 'page.video') {         // what that member sends now (V6): shown on its tile and in the roster
    if (typeof msg.cam !== 'boolean' || typeof msg.share !== 'boolean') throw new X.Fail('not_secure');
    peerVideo.set(frm, { cam: msg.cam, share: msg.share }); render(); return;
  }   // a rung OSYR guest proves its ticket to an OSYR host (G5); a page never rings
  if (msg.t === 'page.ice') {
    const P = peers.get(frm);
    if (!P || !msg.c || typeof msg.c !== 'object' || (msg.leg === undefined ? 0 : msg.leg) !== P.leg) return;
    if (P.remoteSet) await P.pc.addIceCandidate(msg.c).catch(() => {}); else if (P.iceQ.length < 64) P.iceQ.push(msg.c);
    return;
  }
  throw new X.Fail('not_secure');
}

async function sealApp(peer, obj) {
  const out = await member.serial(async () => {
    const rp = member.readyPair(peer);
    return rp ? { p: rp[0], a: await rp[1].sealSignal(padJSON(obj)) } : null;
  });
  if (out) await post(peer, out);
}

async function peerGone(p) {
  closePeer(p); names.delete(p); nameSent.delete(p); peerVideo.delete(p); videoSent.delete(p); videoPeers.delete(p);
  present = present.filter((x) => x !== p);
  admitted.delete(p);
  if (member.roster.includes(p)) hold(member.roster.filter((x) => x !== p && !member.gone.has(x)).length >= 2);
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
    if (!wasHost) { wasHost = true; admitted.add(slot); for (const p of member.roster) admitted.add(p); }   // inherited roster
    if (!hostLoopOn) hostLoop();
    const ready = present.filter((p) => p !== slot && admitted.has(p) && member.readyPair(p) && !member.gone.has(p));
    const want = [slot, ...ready].sort((a, b) => a - b);
    if (want.length >= 2 && want.some((p) => !member.roster.includes(p))) await sendOut(await member.newEpoch(want));
  }
  // (a group made "sfu": its host goes once its epoch has someone else; alone, the server has no ticket for it)
  if (!sfuOn && F.wantSfu(false, member.roster, topology) && !(member.host === slot && member.roster.length < 2)) await toSfu();
  for (const [p] of member.pairs) {
    if (member.gone.has(p) || !member.readyPair(p)) continue;
    if (!nameSent.has(p)) { nameSent.add(p); await sealApp(p, { t: 'page.name', n: myName, v: 1 }); }
    const vk = videoKey();
    if (sfuOn && videoPeers.has(p) && (videoSent.has(p) ? videoSent.get(p) !== vk : vk !== '00')) { videoSent.set(p, vk); await sealApp(p, { t: 'page.video', cam: cam.on, share: scr.on }); }
    if (!sfuOn && topology !== 'sfu' && !peers.has(p)) await openPeer(p);
  }
  await updateCode();
  if (member.epoch && shown.code && member.epoch !== lastCodeEpoch) {
    if (lastCodeEpoch) codeNewUntil = Date.now() + 30000;
    lastCodeEpoch = member.epoch;
  }
  render();
}

// ---------- media ----------
// The code on screen waits for the host's name (sent by the host over its sealed pair), then binds it.
let shown = { key: '', code: null };
const hostNameOf = (h) => (h === slot ? myName : names.get(h));
async function updateCode() {
  const c = member && member.code, h = member ? member.host : 0, hn = hostNameOf(h);
  const key = c && hn !== undefined ? [member.epoch, c.join('.'), h, hn].join('|') : '';
  if (key === shown.key) return;
  shown = { key, code: key ? await displayCode(c, h, hn) : null };
}

async function turnEntry() {
  if (turn) return turn;
  let r = null;
  for (let i = 0; i < 10; i++) {   // "wait": the server gives a relay only once the group has two members
    r = await X.api('turn.cred', { room: roomHex, slot, cap });
    if (!r || r.r !== 'wait') break;
    await X.sleep(1000);
  }
  if (r && r.r === 'ok' && typeof r.username === 'string' && typeof r.credential === 'string' && Array.isArray(r.urls)) {
    const urls = r.urls.filter((u) => typeof u === 'string' && /^turns?:[A-Za-z0-9.\-\[\]:]+(\?transport=(udp|tcp))?$/.test(u)).slice(0, 4);
    if (urls.length) return (turn = { urls, username: r.username, credential: r.credential });
  }
  throw new X.Fail('no_relay');
}

function attach(rtp, dir, conn, track, pos) {
  const v = track ? { track, pos } : {};
  if (X.mode() === 'script') rtp.transform = new RTCRtpScriptTransform(worker, Object.assign({ dir, conn }, v));
  else {
    const st = rtp.createEncodedStreams();
    worker.postMessage(Object.assign({ op: 'streams', dir, conn, readable: st.readable, writable: st.writable }, v), [st.readable, st.writable]);
  }
}

async function openPeer(p, keep) {
  const cfg = { iceServers: [await turnEntry()], iceTransportPolicy: 'relay', bundlePolicy: 'max-bundle' };
  if (X.mode() === 'streams') cfg.encodedInsertableStreams = true;
  const pc = new RTCPeerConnection(cfg);
  const P = Object.assign({ pc, conn: ++connN, remoteSet: false, iceQ: [], sdpDone: false, state: 'new', connectedAt: 0,
    leg: 0, peerR: false, broken: 0, legAt: Date.now(), hintAt: 0, disc: 0, answered: new Set() }, keep || {}, { pc, conn: connN, remoteSet: false, iceQ: [], state: 'new', legAt: Date.now(), disc: 0 });
  peers.set(p, P);
  if (!mediaSince) mediaSince = Date.now();
  pc.onicecandidate = (e) => {
    if (peers.get(p) !== P) return;
    if (e.candidate && e.candidate.candidate && / typ relay/.test(e.candidate.candidate)) enqueue(() => sealApp(p, Object.assign({ t: 'page.ice', c: e.candidate.toJSON() }, P.leg ? { leg: P.leg } : {}))).catch(fail);
  };
  pc.onconnectionstatechange = () => {
    if (peers.get(p) !== P) return;
    P.state = pc.connectionState;
    if (P.state === 'connected') {
      P.disc = 0;
      if (!P.connectedAt) { P.connectedAt = Date.now(); mediaOk = true; }
      P.ever = true;
      if (P.broken) { P.broken = 0; }
    } else if (P.state === 'disconnected') P.disc = P.disc || Date.now();
    else if (P.state === 'failed') enqueue(() => pairBroken(p)).catch(fail);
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
  if (slot > p) {                                  // the higher slot offers, once per connection
    const tr = pc.addTransceiver(stream.getAudioTracks()[0], { direction: 'sendrecv', streams: [stream] });
    noLevels(tr);
    attach(tr.sender, 'send', P.conn);
    await pc.setLocalDescription(localDesc(await pc.createOffer()));
    await sealApp(p, Object.assign({ t: 'page.sdp', d: { type: 'offer', sdp: pc.localDescription.sdp } }, P.leg ? { leg: P.leg } : { r: REJOIN_V }));
  }
}

// ---------- reconnecting in the mesh (5.8): a new connection for a broken pair ----------
async function newPairLeg(p, leg) {
  const P = peers.get(p);
  const keep = { leg, peerR: P.peerR, broken: P.broken || Date.now(), sdpDone: true, answered: P.answered, ever: true };   // (connectedAt anew: the guard checks the new connection)
  closePeer(p);
  await openPeer(p, keep);
}
async function pairBroken(p) {
  const P = peers.get(p);
  if (!P || !P.peerR || !P.ever || !member.roster.includes(p) || sfuOn || P.broken) return;   // (never connected: no path at all, not a drop)
  P.broken = Date.now();
  if (slot > p) await newPairLeg(p, P.leg + 1); else await pairHint(p);
}
async function pairHint(p) { const P = peers.get(p); P.hintAt = Date.now(); await sealApp(p, { t: 'page.rejoin', leg: P.leg + 1 }); }
async function onPairRejoin(p, leg) {
  if (!Number.isInteger(leg) || leg < 1 || slot < p) throw new X.Fail('not_secure');
  const P = peers.get(p);
  if (!P || !P.peerR || !member.roster.includes(p) || leg <= P.leg) return;
  if (!P.broken) P.broken = Date.now();
  await newPairLeg(p, leg);
}

async function onSdp(p, d, leg, r) {
  if (!d || typeof d.sdp !== 'string' || d.sdp.length > 20000) throw new X.Fail('not_secure');
  if (!Number.isInteger(leg) || leg < 0) throw new X.Fail('not_secure');
  if (leg) {           // a later connection of this pair (5.8): never a renegotiation of one
    const Q = peers.get(p);
    if (!Q || !Q.peerR || !member.roster.includes(p)) throw new X.Fail('not_secure');
    if (leg < Q.leg) return;
    if (slot < p && d.type === 'offer' && leg > Q.leg) await newPairLeg(p, leg);
    else if (!(slot > p && d.type === 'answer' && leg === Q.leg && !Q.answered.has(leg))) throw new X.Fail('not_secure');
    peers.get(p).answered.add(leg);
  } else {
    if (!peers.has(p)) await openPeer(p);
    const Q = peers.get(p);
    if (Q.sdpDone) { if (Q.leg) return; throw new X.Fail('not_secure'); }   // one offer and one answer per connection
    Q.sdpDone = true;
    Q.peerR = Number.isInteger(r) && r >= REJOIN_V;
  }
  const P = peers.get(p);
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
    await sealApp(p, Object.assign({ t: 'page.sdp', d: { type: 'answer', sdp: P.pc.localDescription.sdp } }, P.leg ? { leg: P.leg } : { r: REJOIN_V }));
  } else if (slot > p && d.type === 'answer') {
    await P.pc.setRemoteDescription(remoteDesc(d)); P.remoteSet = true;
  } else throw new X.Fail('not_secure');
  for (const c of P.iceQ.splice(0)) await P.pc.addIceCandidate(c).catch(() => {});
}

function closePeer(p) {
  const P = peers.get(p);
  if (!P) return;
  peers.delete(p);
  if (!peers.size && !sfuOn && !mediaOk) mediaSince = 0;   // the one being connected left: waiting alone is no failure
  try { P.pc.close(); } catch (e) { /* ignore */ }
  if (P.audio) { P.audio.srcObject = null; P.audio.remove(); }
}

// ---------- G6: the forwarder ----------
// Once on, for the rest of the call: the mesh connections close and one connection to the forwarder carries
// this member's voice and everybody else's (group-sfu.js).
async function toSfu() {
  sfuOn = true;
  for (const p of [...peers.keys()]) closePeer(p);
  await openSfu();
}
async function openSfu() {
  if (finished) return;
  if (!mediaSince) mediaSince = Date.now();
  const conn = ++connN;
  const cfgExtra = X.mode() === 'streams' ? { encodedInsertableStreams: true } : {};
  sfuLegAt = Date.now();
  remoteV.clear();
  const video = vOk ? { vp8Only: V.vp8Only, filterSdp: V.filterSdp,
    onVideo: (rc, track, kind, pos) => { if (sfu === me || sfu === null) { remoteV.set(pos, track); renderVideo(); } } } : null;
  let me = null;
  me = await F.open({ X, cfgExtra, stream, max: MAX, room: roomHex, slot, cap, conn, attach, localDesc, remoteDesc, noLevels,
    audioParent: $('g-audio'), video,
    onState: (st) => {
      if (sfu !== me && sfu !== null) return;
      if (st === 'connected') { mediaOk = true; sfuDisc = 0; if (sfuBroken) { sfuBroken = 0; statusKey = 'g_connected'; } }
      else if (st === 'disconnected') sfuDisc = sfuDisc || Date.now();
      else if (st === 'failed' && !finished) sfuLost();
      render();
    } });
  sfu = me;
  for (const [k, loc] of [[V.CAMERA, cam], [V.SCREEN, scr]]) {   // a new leg: what was on goes on (no new question)
    if (loc.on && me.vsend[k]) { await me.vsend[k].sender.replaceTrack(loc.track); V.tune(me.vsend[k].sender, k); }
  }
  render();
}
// The forwarder path broke (a network change): a fresh ticket and a new connection, again every LEG_MS (5.8).
function sfuLost() {
  if (finished) return;
  if (!sfuBroken) { sfuBroken = Date.now(); statusKey = 'g_reconnecting'; render(); }
  sfuAgain();
}
function sfuAgain() {
  if (sfuOpening || finished) return;
  sfuOpening = true;
  const old = sfu; sfu = null; if (old) old.close();
  sfuLegAt = Date.now();
  enqueue(async () => {
    for (;;) {
      try { await openSfu(); break; } catch (e) {
        if ((e.kind !== 'network' && e.kind !== 'no_relay') || finished) throw e;   // (no_relay: the forwarder is down for now)
        if (Date.now() - sfuBroken > RECONNECT_MS) throw new X.Fail('lost');
        await X.sleep(1500);
      }
    }
  }).catch(fail).finally(() => { sfuOpening = false; });
}
function reconnectTick(now) {
  if (sfu && sfuDisc && !sfuBroken && now - sfuDisc > DISC_MS && member.roster.length >= 2) { sfuDisc = 0; sfuLost(); }
  if (sfuBroken) {
    if (now - sfuBroken > RECONNECT_MS) return fail(new X.Fail('lost'));
    if (now - sfuLegAt > LEG_MS) sfuAgain();
  }
  for (const [p, P] of peers) {
    if (P.disc && P.ever && !P.broken && now - P.disc > DISC_MS) { P.disc = 0; enqueue(() => pairBroken(p)).catch(fail); }
    if (!P.broken) continue;
    if (now - P.broken > RECONNECT_MS) {          // this pair is gone for good: "no path", as before
      P.broken = 0; P.state = 'failed'; try { P.pc.close(); } catch (e) { /* ignore */ }
      if (![...peers.values()].some((Q) => Q.state === 'connected')) return fail(new X.Fail('lost'));
    } else if (slot > p && now - P.legAt > LEG_MS) enqueue(() => newPairLeg(p, P.leg + 1)).catch(fail);
    else if (slot < p && now - Math.max(P.hintAt, P.legAt) > LEG_MS) enqueue(() => pairHint(p)).catch(fail);
  }
}

// Mic on once frames really pass the worker; a connection whose frames never reach it stops the call.
let lastDrop = 0, lastOpen = 0, badWindows = 0;
function onStats(st) {
  wstats = st; X.frames(st);
  const v = st.video || {};
  $('vframes').dataset.vslots = JSON.stringify(st.vslots || {});
  $('vframes').dataset.vpos = JSON.stringify(sfu ? Object.fromEntries(Object.entries(st.vpos || {}).filter(([k]) => k.startsWith(sfu.conn + ':')).map(([k, x]) => [k.split(':')[1], x.slot])) : {});
  $('vframes').dataset.held = String(((v[1] || {}).held || 0) + ((v[2] || {}).held || 0));
  if (cam.check((v[1] || {}).sent || 0)) renderVideo();
  if (scr.check((v[2] || {}).sent || 0)) renderVideo();
  shareCheck();
  if (!guardOk && st.sent >= GUARD_SENT && st.opened + st.dropped >= 1) {
    guardOk = true;
    for (const tr of stream.getAudioTracks()) tr.enabled = !muted;
  }
}
function guardTick() {
  if (finished) return;
  const now = Date.now();
  if (holdSince && now - holdSince > HOLD_MS) return fail(new X.Fail('not_secure'));   // the leaver must not hear on
  reconnectTick(now); if (finished) return;
  if (mediaSince && !mediaOk && now - mediaSince > NO_MEDIA_MS) return fail(new X.Fail('no_media'));   // no path at all
  for (const [p, q] of pending) if (now - q.since > PENDING_MS && !unadmitted.has(p)) { unadmitted.add(p); render(); }
  for (const [, P] of peers) {
    const c = wstats.conns && wstats.conns[P.conn];
    if (P.connectedAt && member.active && now - Math.max(P.connectedAt, activeSince) > GUARD_MS && !(c && c.sent > 0 && c.seen > 0)) return fail(new X.Fail('unsupported'));
  }
  if (sfu && sfu.connectedAt && member.active && member.roster.length >= 2) {
    const c = wstats.conns && wstats.conns[sfu.conn];
    if (now - Math.max(sfu.connectedAt, activeSince) > GUARD_MS && !(c && c.sent > 0 && c.seen > 0)) return fail(new X.Fail('unsupported'));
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
    catch (e) { if (finished || e.kind === 'aborted') break; if (++fails > 4 && e.kind !== 'network') break; await X.sleep(1000 * Math.min(fails, 3)); continue; }
    if (r.r !== 'ok') break;
    v = r.v; present = r.members; lobby = r.lobby; locked = r.locked;
    for (const k of lobby) if (!lobbyNames.has(k.knock)) lobbyNames.set(k.knock, k.blob ? await openName(s, link.room, k.blob) : null);
    enqueue(afterChange).catch(fail);
    if (r.ended) break;
  }
  hostLoopOn = false;
}
async function hostOp(op, extra) {
  const r = await X.api(op, Object.assign({ room: roomHex, cap }, extra));
  if (op === 'group.admit' && r.r === 'ok') {
    if (!present.includes(r.slot)) present = present.concat([r.slot]);
    enqueue(() => admit(r.slot)).catch(fail);
  }
  render();
  return r;
}

// ---------- screen ----------
function render() {
  if (!X || finished) return;
  $('g-call-status').textContent = t(statusKey || 'g_connecting');
  const code = shown.code;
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
    const pv = p === slot ? { cam: cam.on, share: scr.on } : (sfuOn && peerVideo.get(p)) || {};
    tag.textContent = [p === host ? t('g_host') : '', P && P.state === 'failed' ? t('g_no_path') : '',
      pv.cam ? t('g_peer_cam') : '', pv.share ? t('g_peer_share') : ''].filter(Boolean).join(' · ');
    li.append(who, tag);
    if (iAmHost && p !== slot) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'danger g-remove'; b.textContent = t('g_remove');
      b.addEventListener('click', () => { b.disabled = true; enqueue(() => hostOp('group.remove', { slot: p })).catch(fail); });
      li.append(b);
    }
    mul.append(li);
  }
  const hn = member ? hostNameOf(host) : undefined;
  $('g-hostline').textContent = !member ? '' : iAmHost ? t('g_host_you') : t('g_host_is', { name: hn ? hn : t('g_noname') });
  $('g-unadmitted').hidden = !(iAmHost && unadmitted.size);
  $('g-unadmitted').textContent = t('g_unadmitted');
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
  renderVideo();
}

// ---------- video (V6): only through the forwarder ----------
function videoKey() { return (cam.on ? '1' : '0') + (scr.on ? '1' : '0'); }
function videoReady() { return !finished && vOk && sfuOn && !!sfu && sfu.video && sfu.state === 'connected' && !!member && !!member.active; }
function sendVideoState() { enqueue(afterChange).catch(fail); }
const nameOf = (p) => names.get(p) || t('g_noname');
// another member that says it shares now (the forwarder passes one share at a time)
function otherSharer() { for (const [p, v] of peerVideo) if (p !== slot && v.share && member && member.roster.includes(p)) return p; return null; }
const scrPos = () => (sfu ? sfu.max - 1 : -1);
function screenFrom() { return (sfu && (wstats.vpos || {})[sfu.conn + ':' + scrPos()]) || null; }
async function setVideoTrack(k, track) {
  const tr = sfu && sfu.vsend[k];
  if (tr) { await tr.sender.replaceTrack(track); if (track) V.tune(tr.sender, k); }
}
// The camera goes on only from the person's press on the button (a fresh yes each time, plan 7.1).
async function toggleCamera() {
  if (cam.on) return stopVideo(V.CAMERA);
  if (!videoReady()) return;
  let track;
  try { track = await V.openCamera(); } catch (e) { vWarn = 'no_camera'; renderVideo(); return; }
  if (!videoReady() || cam.on) { track.stop(); return; }
  vWarn = null;
  cam.start(track, ((wstats.video || {})[1] || {}).sent || 0);
  await setVideoTrack(V.CAMERA, track);
  render(); sendVideoState();
}
async function toggleShare() {
  if (scr.on) return stopVideo(V.SCREEN);
  if (!videoReady() || otherSharer() !== null) return;
  let track;
  try { track = await V.openScreen(); } catch (e) { vWarn = 'share_cancelled'; renderVideo(); return; }
  if (!videoReady() || scr.on) { track.stop(); return; }
  vWarn = null; busyName = null;
  track.addEventListener('ended', () => { if (scr.track === track) stopVideo(V.SCREEN); });   // stopped in the browser's own bar
  scr.start(track, ((wstats.video || {})[2] || {}).sent || 0);
  const f = screenFrom(); scrBase = f ? f.n : 0; scrLostAt = 0;
  await setVideoTrack(V.SCREEN, track);
  render(); sendVideoState();
}
async function stopVideo(k) {      // off is always free: no question
  const loc = k === V.CAMERA ? cam : scr;
  if (!loc.on) return;
  loc.stop();
  try { await setVideoTrack(k, null); } catch (e) { /* closing */ }
  render(); if (!finished) sendVideoState();
}
function videoFail(k, why) { stopVideo(k); vWarn = why; renderVideo(); }
// Our share does not get through: our own screen position keeps receiving another member's screen (the forwarder
// gave the screen to the first sharer). After SHARE_LOST_MS of that, our share stops: "<name> is already sharing".
function shareCheck() {
  if (!scr.on) { scrLostAt = 0; return; }
  const f = screenFrom();
  if (!f || f.slot === slot || f.n <= scrBase) return;
  scrBase = f.n;
  if (!scrLostAt) scrLostAt = Date.now();
  else if (Date.now() - scrLostAt > SHARE_LOST_MS) { busyName = nameOf(f.slot); stopVideo(V.SCREEN); vWarn = 'g_share_busy'; renderVideo(); }
}
function renderVideo() {
  if (!X || finished) return;
  const ready = videoReady();
  $('g-video-controls').hidden = !ready && !cam.on && !scr.on;
  $('g-cam').textContent = cam.on ? t('cam_off') : t('cam_on');
  $('g-cam').setAttribute('aria-pressed', String(cam.on));
  $('g-cam').disabled = !ready && !cam.on;
  const other = otherSharer();
  $('g-vshare').textContent = scr.on ? t('share_stop') : other !== null ? t('g_share_busy', { name: nameOf(other) }) : t('share');
  $('g-vshare').setAttribute('aria-pressed', String(scr.on));
  $('g-vshare').disabled = !scr.on && (!ready || other !== null);
  $('g-vshare').hidden = !V.canShare();
  const live = [cam.on ? t('g_cam_live') : '', scr.on ? t('g_share_live') : ''].filter(Boolean);
  $('g-v-live').hidden = !live.length; $('g-v-live').textContent = live.join(' ');
  $('g-vwarn').hidden = !vWarn; if (vWarn) $('g-vwarn').textContent = t(vWarn, { name: busyName || t('g_noname') });
  // the tiles: whose picture a position carries is what the worker opened there (the KID's slot)
  const tiles = $('g-tiles'), want = new Map();
  const vpos = wstats.vpos || {};
  for (const [pos, track] of sfu ? remoteV : []) {
    const x = vpos[sfu.conn + ':' + pos];
    if (!x || x.slot === slot || !member || !member.roster.includes(x.slot)) continue;
    const pv = peerVideo.get(x.slot) || {};
    if (pos === scrPos()) { if (pv.share) want.set('screen-' + x.slot, [nameOf(x.slot) + ' · ' + t('g_peer_share'), track, false]); }
    else if (pv.cam) want.set('cam-' + x.slot, [nameOf(x.slot) + ' · ' + t('g_peer_cam'), track, false]);
  }
  if (cam.on) want.set('self-cam', [t('g_you'), cam.track, true]);
  if (scr.on) want.set('self-screen', [t('g_you') + ' · ' + t('g_peer_share'), scr.track, true]);
  for (const f of [...tiles.children]) if (!want.has(f.dataset.tile)) V.dropTile(tiles, f.dataset.tile);
  for (const [id, [label, track, self]] of want) V.showIn(V.tile(tiles, id, label, self), track);
  tiles.hidden = !tiles.children.length;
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
  if (sfu) { sfu.close(); sfu = null; }
  if (worker) { try { worker.terminate(); } catch (e) { /* ignore */ } }
  if (stream) for (const tr of stream.getTracks()) tr.stop();
  cam.stop(); scr.stop(); remoteV.clear(); peerVideo.clear();
  const tiles = $('g-tiles'); for (const f of [...tiles.children]) V.dropTile(tiles, f.dataset.tile);
  tiles.hidden = true; $('g-v-live').hidden = true; $('g-video-controls').hidden = true;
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
  if (kind === 'lost') X.ended('lost'); else X.error(kind);   // lost: the reconnect window ended (5.8)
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
  vOk = V.capable();
  try {
    worker = new Worker('group-worker.js', { type: 'module' });
    worker.onmessage = (e) => { if (e.data && e.data.op === 'stats') onStats(e.data.stats); };
    let host = 0;
    if (isHost) {
      X.show('globby'); statusKey = 'connecting'; $('g-status').textContent = t('connecting'); $('g-cancel').hidden = true;
      // the forwarder from the start when the server has one ("gone": no such group yet, but a forwarder; "none": none)
      const probe = await X.api('group.sfu', { room: roomHex, slot: 0, cap: X.hex(crypto.getRandomValues(new Uint8Array(16))) }).catch(() => null);
      if (probe && probe.r === 'gone') topology = 'sfu';
      const r = await X.api('group.create', Object.assign({ room: roomHex, join_hash: X.hex(link.joinHash), max: SFU_MAX, topology, ttl: TTL }, await X.pow(roomHex)));
      if (r.r !== 'ok') throw new X.Fail(r.r === 'limit' ? 'limit' : 'gone');
      if (r.sfu === true) MAX = SFU_MAX;   // G6: more than 4 only with a forwarder
      cap = r.cap; slot = r.slot; present = [slot];
    } else {
      X.show('globby'); statusKey = 'g_knocking'; $('g-status').textContent = t('g_knocking'); $('g-cancel').hidden = false;
      const k = await X.api('group.knock', Object.assign({ room: roomHex, join: X.hex(link.join), blob: await sealName(s, link.room, myName) }, await X.pow(roomHex)));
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
      if (w.topology === 'sfu') topology = 'sfu';   // G6: the group is already on the forwarder
      if (Number.isInteger(w.max)) MAX = Math.min(Math.max(w.max, 2), 32);
    }
    member = await G.GroupMember.create(s, slot, { caps: 'codec=opus', host });
    mirrorKeys(member);
    statusKey = 'g_connecting';
    X.show('gcall'); render();
    guardTimer = setInterval(() => {
      if (member && member.active !== lastActive) { lastActive = member.active; activeSince = Date.now(); }
      const brokenNow = sfuBroken || [...peers.values()].some((P) => P.broken);
      statusKey = brokenNow ? 'g_reconnecting' : shown.code && mediaOk ? 'g_connected' : 'g_connecting';   // never "in call" without a path
      guardTick(); updateCode().then(render).catch(() => {});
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
  $('g-cam').addEventListener('click', () => { toggleCamera().catch(() => {}); });
  $('g-vshare').addEventListener('click', () => { toggleShare().catch(() => {}); });
  $('g-copy').addEventListener('click', async () => {
    $('g-link').select();
    try { await navigator.clipboard.writeText($('g-link').value); $('g-copy').textContent = t('g_copied'); } catch (e) { /* selected: the person copies it */ }
  });
  $('g-lock').addEventListener('click', () => { const want = !locked; hostOp(want ? 'group.lock' : 'group.unlock').then((r) => { if (r.r === 'ok') { locked = want; render(); } }).catch(fail); });
  $('g-mute').addEventListener('click', () => {
    muted = !muted; if (stream) for (const tr of stream.getAudioTracks()) tr.enabled = !muted && guardOk;
    render();
  });
  X.show('group');
  $('g-start').focus();
}
