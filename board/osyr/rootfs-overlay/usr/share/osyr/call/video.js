/* OSYR private calls: camera and screen sharing in the page (docs/VIDEO-CALLS-PLAN.md 7.1, 8.1; pieces V2, V3, V6).
 * Shared by call.js (1:1) and group.js (through the forwarder). Frames are sealed in the same workers as the voice
 * (transform-worker.js, group-worker.js) with videocrypto.js: per-track keys and counters, sizes padded to buckets,
 * a synthetic VP8 start in the clear.
 *
 * Rules (plan 7.1): every call starts with the camera off and nothing shared; the camera goes on and a share starts
 * only when the person presses the button at that moment (a fresh yes each time, nothing remembered); the browser's
 * own prompt and picker come on top; while anything is sent the page shows it ("● Your camera is on", "● You are
 * sharing", the own preview); off is always one press, and a share stopped in the browser's own bar stops here too.
 * Share: the browser's picker, asked to offer a window first (displaySurface "window"); the whole screen only if the
 * person picks it; this tab is never offered (selfBrowserSurface "exclude").
 * Guard (plan 5.4, the P4 rule of CALLS-PLAN 4.3.1 per video track): a new camera track stays disabled (black frames,
 * still sealed) until the worker has sealed GUARD_FRAMES frames of that track; if that has not happened in GUARD_MS,
 * the track is turned off with "video cannot be private in this browser" and the voice call goes on.
 * Codec: VP8 only (setCodecPreferences); camera 640x360 at 15 fps (~300 kbit/s), screen up to 1920x1080 at 5 fps
 * (~800 kbit/s). Header extensions on video: only transport-wide-cc may stay (plan 6, V-D5), every other a=extmap of
 * a video section is removed from local and remote SDPs (no video-orientation, no abs-capture-time, no dependency
 * descriptor). */

export const CAMERA = 1, SCREEN = 2;
export const GUARD_FRAMES = 2, GUARD_MS = 3000;
export const CAM = { width: 640, height: 360, fps: 15, bps: 300000 };
export const SCR = { width: 1920, height: 1080, fps: 5, bps: 800000 };
const TWCC = 'http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01';

// Can this browser send and receive sealed VP8? (the transform API was already checked for the voice)
export function capable() {
  try {
    if (!self.RTCRtpSender || !RTCRtpSender.getCapabilities || !RTCRtpReceiver.getCapabilities) return false;
    if (!navigator.mediaDevices) return false;
    const has = (c) => c && c.codecs.some((x) => /^video\/vp8$/i.test(x.mimeType));
    return has(RTCRtpSender.getCapabilities('video')) && has(RTCRtpReceiver.getCapabilities('video'));
  } catch (e) { return false; }
}
export function canShare() { return !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia); }

// VP8 only on a video transceiver (RTX kept when the browser lists it: retransmissions carry the sealed bytes).
export function vp8Only(tr) {
  if (!tr.setCodecPreferences) return;
  const all = RTCRtpReceiver.getCapabilities('video').codecs;
  const vp8 = all.filter((c) => /^video\/vp8$/i.test(c.mimeType));
  try { tr.setCodecPreferences(vp8); } catch (e) { /* the SDP filter below still keeps the m-line VP8-only on our side */ }
}

// In every video section of an SDP, drop every header extension except transport-wide-cc.
export function filterSdp(desc) {
  if (!desc || typeof desc.sdp !== 'string') return desc;
  const parts = desc.sdp.split(/(?=\r?\nm=)/);
  const out = parts.map((p) => {
    if (!/^\r?\nm=video /.test(p)) return p;
    return p.replace(/\r?\na=extmap:[^\r\n]*/g, (line) => (line.includes(TWCC) ? line : ''));
  });
  return { type: desc.type, sdp: out.join('') };
}

export async function openCamera() {
  const s = await navigator.mediaDevices.getUserMedia({ audio: false,
    video: { width: { ideal: CAM.width }, height: { ideal: CAM.height }, frameRate: { ideal: CAM.fps, max: CAM.fps } } });
  const tr = s.getVideoTracks()[0];
  if (!tr) throw new Error('no camera');
  try { tr.contentHint = 'motion'; } catch (e) { /* ignore */ }
  return tr;
}

export async function openScreen() {
  const s = await navigator.mediaDevices.getDisplayMedia({ audio: false, selfBrowserSurface: 'exclude', surfaceSwitching: 'exclude',
    systemAudio: 'exclude', video: { displaySurface: 'window', frameRate: { ideal: SCR.fps, max: SCR.fps },
      width: { max: SCR.width }, height: { max: SCR.height } } });
  const tr = s.getVideoTracks()[0];
  if (!tr) throw new Error('nothing shared');
  try { tr.contentHint = 'detail'; } catch (e) { /* ignore */ }
  return tr;
}

// Encoder limits for a sender (best effort: the browser may refuse some fields).
export async function tune(sender, kind) {
  const p = kind === SCREEN ? SCR : CAM;
  try {
    const prm = sender.getParameters();
    if (!prm.encodings || !prm.encodings.length) prm.encodings = [{}];
    prm.encodings[0].maxBitrate = p.bps;
    prm.encodings[0].maxFramerate = p.fps;
    if (kind === SCREEN) prm.degradationPreference = 'maintain-resolution';
    await sender.setParameters(prm);
  } catch (e) { /* defaults then */ }
}

// The own state of one track: {track, guardOk, timer}. guard(sentOf) checks the worker counts.
export class Local {
  constructor(kind, onFail) { this.kind = kind; this.track = null; this.ok = false; this.timer = null; this.onFail = onFail; this.base = 0; }
  get on() { return !!this.track; }
  start(track, sentNow) {
    this.track = track; this.ok = false; this.base = sentNow || 0;
    track.enabled = false;                            // black frames, still sealed, until the guard passes
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { if (this.track === track && !this.ok) this.onFail('video_not_private'); }, GUARD_MS);
  }
  check(sentNow) {
    if (this.track && !this.ok && sentNow - this.base >= GUARD_FRAMES) { this.ok = true; clearTimeout(this.timer); this.track.enabled = true; return true; }
    return false;
  }
  stop() { clearTimeout(this.timer); if (this.track) { try { this.track.stop(); } catch (e) { /* ignore */ } } this.track = null; this.ok = false; }
}

// A video tile: <figure class="tile"><video muted autoplay playsinline></video><figcaption></figcaption></figure>
export function tile(parent, id, label, self) {
  let f = parent.querySelector('[data-tile="' + id + '"]');
  if (!f) {
    f = document.createElement('figure'); f.className = 'tile' + (self ? ' self' : ''); f.dataset.tile = id;
    const v = document.createElement('video'); v.muted = true; v.autoplay = true; v.setAttribute('playsinline', '');
    const c = document.createElement('figcaption');
    f.append(v, c); parent.append(f);
  }
  f.querySelector('figcaption').textContent = label;
  return f;
}
export function showIn(f, track) {
  const v = f.querySelector('video');
  if (!track) { v.srcObject = null; return; }
  if (!v.srcObject || v.srcObject.getVideoTracks()[0] !== track) v.srcObject = new MediaStream([track]);
  const p = v.play(); if (p && p.catch) p.catch(() => {});
}
export function dropTile(parent, id) { const f = parent.querySelector('[data-tile="' + id + '"]'); if (f) { const v = f.querySelector('video'); v.srcObject = null; f.remove(); } }
