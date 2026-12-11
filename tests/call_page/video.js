'use strict';
// Video in 1:1 calls (docs/VIDEO-CALLS-PLAN.md V2, V3): two headless Chromiums, each with its own fake camera (a y4m
// of one flat colour: A red, B blue), the REAL page, worker, crypto and call server (scripts/call-server.py on a free
// port behind page-server.js). Checks: the camera buttons appear only once both sides said "v":1; nothing is sent
// before a press; A's camera reaches B (B's tile shows red) and B's reaches A (blue); the own preview and the
// "camera is on" notices on both screens; every sealed video frame on a size bucket; no video frame dropped; the
// voice goes on; a screen share (Chromium's fake window) reaches the other side and stops when stopped, also from
// the browser's own "stop" (track ended); camera off stops the frames; the guard: a browser whose video transform
// is a stub (frames pass untouched) turns the camera off with "video cannot be private" and the voice call goes
// on; a side that cannot do video (no getCapabilities) gets no buttons and the voice works; the server never sees
// an SDP, a video m-line or a codec name; no CSP violation; no page error.
// Usage: NODE_PATH=<dir with playwright> node tests/call_page/video.js
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callvideo-'));
let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
const roomOf = (s) => hkdf(s, 'osyr-call room v1', 16).toString('hex');
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden).catch(() => false);
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(200); }
}

function tone(file) {
  const n = 48000 * 10, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
}
function y4m(file, [r, g, bl]) {  // 640x360, 15 fps, 15 frames of one colour (BT.601), with a small moving square
  const W = 640, H = 360, Y = Math.round(0.257 * r + 0.504 * g + 0.098 * bl + 16), U = Math.round(-0.148 * r - 0.291 * g + 0.439 * bl + 128), V = Math.round(0.439 * r - 0.368 * g - 0.071 * bl + 128);
  const parts = [Buffer.from(`YUV4MPEG2 W${W} H${H} F15:1 Ip A1:1 C420jpeg\n`)];
  for (let f = 0; f < 15; f++) {
    const y = Buffer.alloc(W * H, Y), u = Buffer.alloc(W * H / 4, U), v = Buffer.alloc(W * H / 4, V);
    for (let yy = 0; yy < 16; yy++) for (let xx = 0; xx < 16; xx++) y[(20 + yy) * W + 20 + f * 8 + xx] = 235;
    parts.push(Buffer.from('FRAME\n'), y, u, v);
  }
  fs.writeFileSync(file, Buffer.concat(parts));
}
const wav = path.join(tmp, 'tone.wav'); tone(wav);
const RED = [200, 30, 30], BLUE = [30, 40, 200];
y4m(path.join(tmp, 'red.y4m'), RED); y4m(path.join(tmp, 'blue.y4m'), BLUE);

// The padded sizes of videocrypto.js (u32 length + frame, up to the next bucket)
const BUCKETS = []; for (let i = 0; i < 90; i++) BUCKETS.push([256, 288, 336, 368, 416, 464][i % 6] * 2 ** Math.floor(i / 6));
// Test only: the video transforms of this page are a stub (frames pass untouched, never reach the worker), the voice's are real.
const stubVideo = `(() => { const T = window.RTCRtpScriptTransform; window.RTCRtpScriptTransform = function (w, o) { return new T(o && o.track ? new Worker('passthrough-worker.js') : w, o); }; })();`;
const noVideo = `(() => { RTCRtpSender.getCapabilities = undefined; })();`;
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;

function callServer() {
  return new Promise((res, no) => {
    const p = spawn('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0'], { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    p.stdout.on('data', (d) => { out += d; const m = /127\.0\.0\.1:(\d+)/.exec(out); if (m) res({ proc: p, port: +m[1] }); });
    p.stderr.on('data', (d) => process.stderr.write(d));
    p.on('exit', (c) => no(new Error('call-server exited ' + c)));
  });
}
const launch = (colour) => chromium.launch({ args: ['--disable-gpu-compositing', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
  `--use-file-for-fake-audio-capture=${wav}`, `--use-file-for-fake-video-capture=${path.join(tmp, colour + '.y4m')}`,
  '--auto-select-desktop-capture-source=Entire screen', '--autoplay-policy=no-user-gesture-required'] });
async function mkpage(browser, init) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone', 'camera'] });
  const page = await ctx.newPage();
  page.viol = []; page.errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) page.viol.push(m.text()); if (process.env.DBG) console.log('   [console]', m.text()); });
  page.on('pageerror', (e) => page.errs.push(String(e)));
  for (const s of [spy, ...(init || [])]) await page.addInitScript(s);
  return page;
}
const tileColour = (p, id) => p.evaluate((id) => {
  const v = document.querySelector('[data-tile="' + id + '"] video');
  if (!v || !v.videoWidth) return null;
  const c = document.createElement('canvas'); c.width = 32; c.height = 18;
  const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(v, 0, 0, 32, 18);
  const d = g.getImageData(0, 0, 32, 18).data; const m = [0, 0, 0];
  for (let i = 0; i < d.length; i += 4) { m[0] += d[i]; m[1] += d[i + 1]; m[2] += d[i + 2]; }
  return m.map((x) => Math.round(x / (d.length / 4)));
}, id);
const near = (c, want) => c && c.every((x, i) => Math.abs(x - want[i]) < 45);
const vstats = (p) => p.evaluate(() => {
  const e = document.getElementById('vframes'); const m = /sent (\d+), opened (\d+), dropped (\d+)/.exec(e.textContent) || [0, 0, 0, 0];
  return { sent: +m[1], opened: +m[2], dropped: +m[3], sizes: (e.dataset.sizes || '').split(',').filter(Boolean).map(Number) };
});
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const inboundVideo = (p) => p.evaluate(async () => { let n = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'video') n += r.framesDecoded || 0; return n; });

function osyr(s, apiPort, helper, extra) {   // one OSYR side: tests/call_rtc_peer.py with the real helper
  const p = spawn('python3', [path.join(ROOT, 'tests/call_rtc_peer.py'), '--side', 'a', '--secret', b64u(s), '--api',
    `http://127.0.0.1:${apiPort}/call/api/v1`, '--helper', helper, '--tone', '660', '--out', path.join(tmp, 'h.s16'), ...extra],
  { stdio: ['ignore', 'pipe', 'inherit'] });
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); } catch (e) { /* not ours */ } } });
  p.ev = ev;
  p.done = new Promise((r) => p.on('exit', () => r(ev)));
  p.has = (k) => ev.some((e) => e.ev === k);
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i].data; return undefined; };
  return p;
}
async function call(web, base, bA, bB, initA, initB) {
  const s = crypto.randomBytes(32);
  const A = await mkpage(bA, initA), B = await mkpage(bB, initB);
  await A.goto(base + '?ice=none#v1.' + b64u(s) + '.a'); await B.goto(base + '?ice=none#v1.' + b64u(s));
  await A.click('#btn-start');
  await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === roomOf(s) && x.res && x.res.r === 'ok'), 60000, 'room created');
  await B.click('#btn-start');
  await until(async () => /end-to-end/.test(await txt(A, '#call-status')) && /end-to-end/.test(await txt(B, '#call-status')), 30000, 'connected');
  return { A, B, room: roomOf(s) };
}

(async () => {
  const cs = await callServer();
  const web = await start(cs.port);
  const base = `http://127.0.0.1:${web.port}/call/`;
  const red = await launch('red'), blue = await launch('blue');
  try {
    console.log('camera both ways, then a screen share');
    let { A, B, room } = await call(web, base, red, blue);
    await until(async () => (await shown(A, '#video-controls')) && (await shown(B, '#video-controls')), 10000, 'video buttons');
    ok(true, 'camera and share buttons on both sides once both said "v":1');
    ok(!(await shown(A, '#v-live')) && !(await shown(B, '#v-peer')) && !(await shown(A, '#tiles')), 'nothing sent, nothing shown before a press');
    await sleep(1000);
    ok((await inboundVideo(A)) === 0 && (await inboundVideo(B)) === 0, 'no video frame decoded on either side before a press');
    await A.click('#btn-cam');
    await until(async () => near(await tileColour(B, 'peer-cam'), RED), 20000, "B sees A's red camera");
    ok(true, "B's tile shows A's camera (red) " + JSON.stringify(await tileColour(B, 'peer-cam')));
    ok(await shown(A, '#v-live') && /camera is on/.test(await txt(A, '#v-live')), 'A: "your camera is on" shown');
    ok(near(await tileColour(A, 'self-cam'), RED), 'A: own preview shown');
    ok(await shown(B, '#v-peer') && /camera is on/.test(await txt(B, '#v-peer')), 'B: "the other person\'s camera is on" shown');
    await B.click('#btn-cam');
    await until(async () => near(await tileColour(A, 'peer-cam'), BLUE), 20000, "A sees B's blue camera");
    ok(true, "A's tile shows B's camera (blue) " + JSON.stringify(await tileColour(A, 'peer-cam')));
    await sleep(3000);
    const [va, vb] = [await vstats(A), await vstats(B)];
    console.log('   A', JSON.stringify(va), '\n   B', JSON.stringify(vb));
    ok(va.sent > 20 && vb.sent > 20 && va.opened > 20 && vb.opened > 20, 'video frames sealed and opened both ways');
    ok(va.dropped === 0 && vb.dropped === 0, 'no video frame dropped');
    ok(va.sizes.length > 0 && [...va.sizes, ...vb.sizes].every((x) => BUCKETS.includes(x)), 'every sealed video frame padded to a size bucket (' + [...new Set([...va.sizes, ...vb.sizes])].sort((x, y) => x - y).slice(0, 12).join(',') + ')');
    const e0 = await energy(A); await sleep(1500);
    ok((await energy(A)) - e0 > 0.0003, 'the voice goes on with video');
    // screen share from A
    await A.click('#btn-share');
    await until(async () => (await shown(B, '#v-peer')) && /sharing/.test(await txt(B, '#v-peer')) && (await tileColour(B, 'peer-screen')), 20000, "B sees A's share");
    ok(true, "B sees A's shared window and the notice " + JSON.stringify(await txt(B, '#v-peer')));
    ok(/You are sharing/.test(await txt(A, '#v-live')), 'A: "you are sharing" shown');
    await A.evaluate(() => { const v = document.querySelector('[data-tile="self-screen"] video'); v.srcObject.getVideoTracks()[0].stop(); v.srcObject.getVideoTracks()[0].dispatchEvent(new Event('ended')); });
    await until(async () => !(await B.$('[data-tile="peer-screen"]')) && !/sharing/.test(await txt(B, '#v-peer')), 10000, 'share stopped from the browser bar');
    ok(!/sharing/.test(await txt(A, '#v-live')), 'stopping in the browser\'s own bar stops the share on both screens');
    // camera off
    await A.click('#btn-cam');
    await until(async () => !(await B.$('[data-tile="peer-cam"]')), 10000, "A's camera off on B");
    const s0 = (await vstats(A)).sent; await sleep(1500); const s1 = (await vstats(A)).sent;
    ok(s1 - s0 < 3, `camera off: A sends no more video frames (+${s1 - s0} in 1.5 s)`);
    ok(!/camera is on/.test(await txt(A, '#v-live')) || await A.$eval('#v-live', (e) => e.hidden), 'A: the notice goes when the camera is off');
    // what the server saw
    const mine = web.log.api.filter((x) => x.req && x.req.room === room);
    const strip = (o) => JSON.stringify(o, (k, v) => (k === 'blob' ? '' : v));   // (sealed blobs are random base64)
    const blobs = mine.filter((x) => x.req.op === 'room.send').map((x) => Buffer.from(x.req.blob, 'base64'));
    const traffic = mine.map((x) => strip(x.req) + strip(x.res)).join('\n');
    ok(blobs.every((b) => b[0] === 1 || b[0] === 2) && blobs.filter((b) => b[0] === 1).every((b) => ['commit', 'hello', 'reveal', 'confirm'].includes(JSON.parse(b.subarray(1).toString()).t)), 'in the clear only the handshake; the SDPs and video states travel sealed');
    ok(mine.length > 5 && !/m=video|VP8|a=rtpmap|candidate/i.test(traffic), 'the server never sees an SDP, a video m-line or a codec name');
    ok([A, B].every((p) => !p.viol.length && !p.errs.length), 'no CSP violation, no page error ' + (A.viol[0] || B.viol[0] || A.errs[0] || B.errs[0] || ''));
    await A.click('#btn-hangup'); await sleep(500);
    await A.context().close(); await B.context().close();

    console.log('guard: a browser whose video transform is a stub');
    ({ A, B } = await call(web, base, red, blue, [stubVideo], []));
    await until(async () => shown(A, '#video-controls'), 10000, 'buttons');
    await A.click('#btn-cam');
    await until(async () => /cannot be private/.test(await txt(A, '#warn')), 8000, 'video not private');
    ok(true, 'A: "video cannot be private in this browser", camera turned off');
    ok(!(await A.$('[data-tile="self-cam"]')) && /end-to-end/.test(await txt(A, '#call-status')) && /end-to-end/.test(await txt(B, '#call-status')), 'the voice call goes on');
    ok(!(await tileColour(B, 'peer-cam')), 'B never shows a picture from the stub');
    await A.context().close(); await B.context().close();

    console.log('OSYR (caller, the helper) <-> page (guest): cameras both ways');
    {
      const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
      if (!fs.existsSync(HELPER)) ok(false, 'no helper build at ' + HELPER);
      else {
        const s = crypto.randomBytes(32), room = roomOf(s);
        const H = osyr(s, web.port, HELPER, ['--video', '--camera-test', '1e28c8', '--seconds', '14']);
        await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room by OSYR');
        const P = await mkpage(red);
        await P.goto(base + '?ice=none#v1.' + b64u(s)); await P.click('#btn-start');
        await until(async () => /end-to-end/.test(await txt(P, '#call-status')) && H.has('guard'), 40000, 'in call');
        await until(async () => shown(P, '#video-controls'), 10000, 'video buttons on the page');
        ok(true, 'the page offers video with an OSYR that said "v":1');
        await until(async () => near(await tileColour(P, 'peer-cam'), BLUE), 20000, "the page sees OSYR's blue test camera");
        ok(true, "the page shows OSYR's camera (blue) " + JSON.stringify(await tileColour(P, 'peer-cam')));
        ok(await shown(P, '#v-peer'), 'the page says the other side\'s camera is on (sealed state from OSYR)');
        await P.click('#btn-cam');
        // (the helper only opens the frames; the viewer decodes them: its --stats mode when built, else frames counted)
        await until(async () => H.ev.some((e) => e.ev === 'view' && e.data.track === 1 && e.data.n > 15), 20000, "OSYR gets the page's camera");
        const v = H.ev.filter((e) => e.ev === 'view' && e.data.track === 1).pop().data;
        const want = [16 + (65.481 * 200 + 128.553 * 30 + 24.966 * 30) / 255, 128 + (-37.797 * 200 - 74.203 * 30 + 112 * 30) / 255, 128 + (112 * 200 - 93.786 * 30 - 18.214 * 30) / 255];
        if (v.yuv) ok(v.w === 640 && v.h === 360 && v.yuv.every((x, i) => Math.abs(x - want[i]) < 25), "OSYR's viewer decodes the page's red camera " + JSON.stringify(v));
        else ok(v.bytes > 0, "OSYR passes the page's camera frames on to its viewer (no viewer build: counted, not decoded) " + JSON.stringify(v));
        await sleep(2000);
        const vp = await vstats(P), hs = (H.last('stats') || {}).video || {};
        ok(vp.opened > 20 && vp.dropped === 0, 'the page opens OSYR\'s frames, none dropped ' + JSON.stringify(vp));
        ok((hs.camera || {}).opened > 20 && (hs.camera || {}).dropped === 0, 'OSYR opens the page\'s frames, none dropped ' + JSON.stringify(hs.camera));
        await H.done;
        await P.context().close();
      }
    }

    console.log('a side without video');
    ({ A, B } = await call(web, base, red, blue, [], [noVideo]));
    await sleep(2000);
    ok(!(await shown(A, '#video-controls')) && !(await shown(B, '#video-controls')), 'no camera buttons on either side');
    const n0 = await energy(B); await sleep(1500);
    ok((await energy(B)) - n0 > 0.0003, 'voice works');
    ok([A, B].every((p) => !p.errs.length), 'no page error ' + (A.errs[0] || B.errs[0] || ''));
    await A.context().close(); await B.context().close();
    ({ A, B } = await call(web, base, red, blue, [noVideo], []));
    await sleep(2000);
    ok(!(await shown(A, '#video-controls')) && !(await shown(B, '#video-controls')), 'the same when the offerer cannot');
    await A.context().close(); await B.context().close();
  } finally {
    await red.close(); await blue.close(); web.close();
    cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
