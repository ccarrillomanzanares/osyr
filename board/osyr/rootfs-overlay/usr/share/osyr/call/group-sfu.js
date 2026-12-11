/* OSYR group calls through the forwarder (docs/GROUP-CALLS-PLAN.md 4.2, 4.3 and 7.6, piece G6), used by group.js.
 *
 * When to use it (the same rule in the page, GroupPeer and the helper): a member uses the forwarder once an epoch's
 * roster has more than MESH_MAX members, or when group.wait said the group's topology is "sfu" (the call server
 * marks a group "sfu" when it gives the first forwarder ticket). It never goes back to the mesh in that call, so a
 * late joiner and the members already there agree without a message. Below that, the mesh of G3.
 *
 * One RTCPeerConnection to the forwarder: one sendonly audio transceiver (this member's voice, through the same
 * worker and GroupSealer as the mesh) and max-1 recvonly ones ("positions"; the forwarder fills one per other member,
 * a join or leave never renegotiates). Frames are opened by their key id (slot, epoch) only, whatever position they
 * came on. Signalling: a 60 s ticket from the call server (group.sfu), then ONE POST of the offer to the forwarder
 * (same origin, SFU_API) which answers with its candidates; it is ICE-lite on a public address, so no TURN: members
 * see the forwarder's address only, never each other's (G-D4), and the forwarder sees only sealed frames.
 * No audio-level extension is offered (the same filters as the mesh) and the forwarder registers none. */

export const MESH_MAX = 4;
export const SFU_API = (typeof document !== 'undefined' && (document.querySelector('meta[name=osyr-sfu-api]') || {}).content) || 'sfu/v1';

// Does this member use the forwarder now? sticky: once true, true for the rest of the call.
export function wantSfu(already, roster, topology) {
  return !!already || topology === 'sfu' || (Array.isArray(roster) && roster.length > MESH_MAX);
}

/* open(o) -> {pc, conn, close()}. o: {X, cfgExtra, stream, max, room, slot, cap, conn, attach(rtp, dir, conn),
 * localDesc, remoteDesc, noLevels, audioParent, onState(state)}. Throws X.Fail('no_relay') when the server has no
 * forwarder, X.Fail('network') when it cannot be reached. */
export async function open(o) {
  const X = o.X;
  let r = null;
  for (let i = 0; i < 10; i++) {   // "wait": the server gives a ticket only once the group has two members
    r = await X.api('group.sfu', { room: o.room, slot: o.slot, cap: o.cap });
    if (!r || r.r !== 'wait') break;
    await X.sleep(1000);
  }
  if (!r || r.r === 'none') throw new X.Fail('no_relay');
  if (r.r !== 'ok' || typeof r.ticket !== 'string' || r.ticket.length > 200) throw new X.Fail(r && r.r === 'limit' ? 'limit' : 'network');
  const max = Number.isInteger(r.max) && r.max >= 2 && r.max <= 32 ? r.max : o.max;

  const pc = new RTCPeerConnection(Object.assign({ iceServers: [], bundlePolicy: 'max-bundle' }, o.cfgExtra || {}));
  const S = { pc, conn: o.conn, audios: [], state: 'new', connectedAt: 0, closed: false };
  S.close = () => {
    if (S.closed) return;
    S.closed = true;
    try { pc.close(); } catch (e) { /* ignore */ }
    for (const a of S.audios) { a.srcObject = null; a.remove(); }
  };
  pc.onconnectionstatechange = () => {
    if (S.closed) return;
    S.state = pc.connectionState;
    if (S.state === 'connected' && !S.connectedAt) S.connectedAt = Date.now();
    o.onState(S.state);
  };
  let pos = 0;
  pc.ontrack = (e) => {
    o.attach(e.receiver, 'recv', o.conn);
    const a = document.createElement('audio');
    a.autoplay = true; a.setAttribute('playsinline', ''); a.dataset.pos = String(pos++);
    a.srcObject = new MediaStream([e.track]);
    o.audioParent.append(a); S.audios.push(a);
    const pl = a.play(); if (pl && pl.catch) pl.catch(() => {});
  };
  const tr = pc.addTransceiver(o.stream.getAudioTracks()[0], { direction: 'sendonly', streams: [o.stream] });
  o.noLevels(tr);
  o.attach(tr.sender, 'send', o.conn);
  for (let i = 0; i < max - 1; i++) o.noLevels(pc.addTransceiver('audio', { direction: 'recvonly' }));
  // no waiting for our candidates: the forwarder (ICE-lite) learns our address from our own checks
  await pc.setLocalDescription(o.localDesc(await pc.createOffer()));
  let ans;
  try {
    const res = await fetch(SFU_API, { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ op: 'join', ticket: r.ticket, sdp: pc.localDescription.sdp }),
      cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer' });
    if (res.status === 429) throw new X.Fail('limit');
    ans = await res.json();
  } catch (e) { S.close(); if (e instanceof X.Fail) throw e; throw new X.Fail('network'); }
  if (!ans || ans.r !== 'ok' || typeof ans.sdp !== 'string' || ans.sdp.length > 40000) { S.close(); throw new X.Fail('network'); }
  await pc.setRemoteDescription(o.remoteDesc({ type: 'answer', sdp: ans.sdp }));
  return S;
}
