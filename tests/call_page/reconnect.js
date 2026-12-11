'use strict';
// Reconnecting private calls in the call page (docs/CALLS-PLAN.md 5.8), against the REAL call server (with TURN
// credentials) and a local coturn on loopback. Every connection is forced relay-only, so stopping the relay blocks
// the path for both sides as a network change does (its allocations are gone); starting it again gives a new path.
// 1. page <-> page: the relay stops after the call is up and comes back 6 s later: both pages say "reconnecting",
//    then "in call" again with the same check code, frames open again with none dropped, and the server still read
//    only the handshake in the clear (no SDP, candidate or address).
// 2. OSYR (rtc.Peer + osyr-call-rtc, caller) <-> page (guest): the same; OSYR says reconnecting / reconnected, the
//    page hears it again, OSYR hangs up 5 s later and the page says so.
// 3. page <-> page, the relay never comes back: after the window (45 s) both pages say the connection was lost
//    (never "possible interference").
// 1v. page <-> page with both cameras on (VIDEO-CALLS-PLAN 8.3): after the drop the video comes back on the new leg
//    by itself (the same tracks on the new connection), video frames open again and none is dropped: the per-track
//    counters went on under the same keys (a restarted counter would be dropped as a replay).
// Usage: NODE_PATH=<dir with playwright> node reconnect.js   (python3, turnserver; helper from scripts/call-rtc-hostbuild.sh)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'), dgram = require('dgram');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start, PAGE } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callrec-'));
const wav = path.join(tmp, 'tone.wav');
(function tone(file) {
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
})(wav);

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
const roomOf = (s) => hkdf(s, 'osyr-call room v1', 16).toString('hex');
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];
const codeOf = (p) => p.$$eval('#code .g', (a) => a.map((x) => x.textContent).join(''));
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats().catch(() => new Map())).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
// Records the connections and forces relay-only paths (the test's stand-in for a network that can only go through the relay).
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (c, ...a) { const p = new O(Object.assign({}, c || {}, { iceTransportPolicy: 'relay' }), ...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(200); }
}
function child(cmd, args, ready) {
  return new Promise((res, no) => {
    const p = spawn(cmd, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    const on = (d) => { out += d; const m = ready(out); if (m) { p.stdout.removeAllListeners('data'); p.stdout.resume(); res({ proc: p, m }); } };
    p.stdout.on('data', on); p.stderr.on('data', () => {});
    p.on('exit', (c) => no(new Error(cmd + ' exited ' + c)));
  });
}
function freeUdpPort() {
  return new Promise((res) => { const u = dgram.createSocket('udp4'); u.bind(0, '127.0.0.1', () => { const p = u.address().port; u.close(() => res(p)); }); });
}
const relay = { port: 0, lo: 40000 + Math.floor(Math.random() * 20000), proc: null };
async function turnStart(secret) {   // a coturn of our own, on the same port each time (killed by its own handle only)
  const c = await child('turnserver', ['-n', '--listening-ip=127.0.0.1', '--relay-ip=127.0.0.1', `--listening-port=${relay.port}`,
    `--min-port=${relay.lo}`, `--max-port=${relay.lo + 200}`, '--use-auth-secret', `--static-auth-secret=${secret}`, '--realm=osyr-test',
    '--allow-loopback-peers', '--no-cli', '--no-tls', '--no-dtls', '--log-file=stdout', '--simple-log', '--no-tcp-relay',
    `--pidfile=${path.join(tmp, 'turn.pid')}`], (o) => /Relay ports initialization done/.test(o));
  c.proc.removeAllListeners('exit');
  relay.proc = c.proc;
  await sleep(500);
}
function turnStop() { if (relay.proc) { relay.proc.kill('SIGKILL'); relay.proc = null; } }
function peer(side, s, apiPort, out, extra) {
  const args = [path.join(ROOT, 'tests/call_rtc_peer.py'), '--side', side, '--secret', b64u(s), '--api', `http://127.0.0.1:${apiPort}/call/api/v1`,
    '--helper', HELPER, '--tone', '660', '--out', out, '--relay', ...(extra || [])];
  const p = spawn('python3', args, { stdio: ['ignore', 'pipe', 'inherit'] });
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); } catch (e) { /* not ours */ } } });
  p.done = new Promise((r) => p.on('exit', () => r(ev)));
  p.has = (k, d) => ev.some((e) => e.ev === k && (d === undefined || e.data === d));
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i].data; return undefined; };
  return p;
}
async function mkpage(browser) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone', 'camera'] });
  const page = await ctx.newPage();
  page.errs = [];
  page.on('pageerror', (e) => page.errs.push(String(e)));
  await page.addInitScript(spy);
  return page;
}
function serverSawNothing(web, room, label) {
  const mine = web.log.api.filter((x) => x.req && x.req.room === room);
  const blobs = mine.filter((x) => x.req.op === 'room.send').map((x) => Buffer.from(x.req.blob, 'base64'));
  const hsMsgs = blobs.filter((b) => b[0] === 1).map((b) => JSON.parse(b.subarray(1).toString()).t);
  ok(hsMsgs.sort().join() === 'commit,confirm,confirm,hello,reveal', label + ': in the clear only the one handshake: ' + hsMsgs.join(','));
  const plain = blobs.filter((b) => b[0] !== 1).map((b) => b.toString('latin1')).join('\n');
  ok(!/v=0\r\n|a=fingerprint|candidate:|ice-ufrag|127\.0\.0\.1|"sdp"|m=audio|rejoin|"leg"/.test(plain), label + ': no SDP, candidate, address or reconnect message readable by the server');
  return blobs.length;
}

(async () => {
  if (!fs.existsSync(HELPER)) { console.log('no helper at ' + HELPER + ' (scripts/call-rtc-hostbuild.sh)'); process.exit(2); }
  const I18N = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8'));
  const en = I18N.langs.en.s;
  const secret = crypto.randomBytes(32).toString('hex'), secFile = path.join(tmp, 'secret');
  fs.writeFileSync(secFile, secret + '\n');
  relay.port = await freeUdpPort();
  await turnStart(secret);
  const cs = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8',
    '--turn-secret-file', secFile, '--turn-url', `turn:127.0.0.1:${relay.port}?transport=udp`], (o) => /127\.0\.0\.1:(\d+)/.exec(o));
  const web = await start(+cs.m[1]);
  const base = `http://127.0.0.1:${web.port}/call/`;
  const browser = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const inCall = async (p) => (await txt(p, '#call-status')) === en.connected;
  const reconnecting = async (p) => (await txt(p, '#call-status')) === en.reconnecting;
  try {
    // ---------- 1 ----------
    console.log('1. page <-> page: the relay stops and comes back 6 s later');
    let s = crypto.randomBytes(32), room = roomOf(s);
    let A = await mkpage(browser), B = await mkpage(browser);
    await A.goto(base + '#v1.' + b64u(s) + '.a'); await A.click('#btn-start');
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room');
    await B.goto(base + '#v1.' + b64u(s)); await B.click('#btn-start');
    await until(async () => (await inCall(A)) && (await inCall(B)), 40000, 'both in call');
    await until(async () => num(await txt(A, '#frames'), 'opened') > 50 && num(await txt(B, '#frames'), 'opened') > 50, 20000, 'frames');
    const code = await codeOf(A);
    ok(code.length > 0 && code === await codeOf(B), 'same check code before the drop ' + code);
    const before = [num(await txt(A, '#frames'), 'opened'), num(await txt(B, '#frames'), 'opened')];
    let t0 = Date.now();
    turnStop();
    await until(async () => (await reconnecting(A)) && (await reconnecting(B)), 20000, 'both reconnecting');
    ok(true, `both pages say "${en.reconnecting}" (${((Date.now() - t0) / 1000).toFixed(1)} s after the drop)`);
    await sleep(Math.max(0, 6000 - (Date.now() - t0)));
    await turnStart(secret);
    t0 = Date.now();
    await until(async () => (await inCall(A)) && (await inCall(B)), 40000, 'both back in call');
    ok(true, `both pages back "in call" ${((Date.now() - t0) / 1000).toFixed(1)} s after the relay came back`);
    await sleep(3000);
    const fa = await txt(A, '#frames'), fb = await txt(B, '#frames');
    ok(num(fa, 'opened') > before[0] + 50 && num(fb, 'opened') > before[1] + 50, `frames open again both ways (${fa} | ${fb})`);
    ok(num(fa, 'dropped') === 0 && num(fb, 'dropped') === 0, 'no frame dropped: the counters went on under the same keys');
    ok(await codeOf(A) === code && await codeOf(B) === code, 'the same check code (no new handshake)');
    const e0 = await energy(B); await sleep(1500); const e1 = await energy(B);
    ok(e1 - e0 > 0.0005, `the guest hears the caller again (energy +${(e1 - e0).toFixed(3)})`);
    ok((await A.evaluate(() => window.__pcs.length)) >= 2 && (await B.evaluate(() => window.__pcs.length)) >= 2, 'a new connection on each side (a new leg)');
    await A.click('#btn-hangup');
    await until(async () => shown(B, '#ended'), 15000, 'guest sees the hang-up');
    ok(/hung up/.test(await txt(B, '#ended')), 'the hang-up reaches the other page');
    serverSawNothing(web, room, 'page <-> page');
    ok(A.errs.length === 0 && B.errs.length === 0, 'no page errors ' + (A.errs[0] || B.errs[0] || ''));
    await A.context().close(); await B.context().close();

    // ---------- 1v ----------
    console.log('1v. page <-> page with both cameras on: the relay stops and comes back');
    {
      const vnum = async (p, k) => { const m = new RegExp(k + ' (\\d+)').exec(await txt(p, '#vframes')); return m ? +m[1] : 0; };
      s = crypto.randomBytes(32); room = roomOf(s);
      A = await mkpage(browser); B = await mkpage(browser);
      await A.goto(base + '#v1.' + b64u(s) + '.a'); await A.click('#btn-start');
      await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room');
      await B.goto(base + '#v1.' + b64u(s)); await B.click('#btn-start');
      await until(async () => (await inCall(A)) && (await inCall(B)) && (await shown(A, '#video-controls')) && (await shown(B, '#video-controls')), 40000, 'both in call with video');
      await A.click('#btn-cam'); await B.click('#btn-cam');
      await until(async () => (await vnum(A, 'opened')) > 20 && (await vnum(B, 'opened')) > 20, 20000, 'video frames both ways');
      const vb = [await vnum(A, 'opened'), await vnum(B, 'opened')];
      let t1 = Date.now();
      turnStop();
      await until(async () => (await reconnecting(A)) && (await reconnecting(B)), 20000, 'both reconnecting');
      await sleep(Math.max(0, 6000 - (Date.now() - t1)));
      await turnStart(secret);
      await until(async () => (await inCall(A)) && (await inCall(B)), 40000, 'both back in call');
      await until(async () => (await vnum(A, 'opened')) > vb[0] + 20 && (await vnum(B, 'opened')) > vb[1] + 20, 20000, 'video again');
      ok(true, `video frames open again both ways on the new leg (${await txt(A, '#vframes')} | ${await txt(B, '#vframes')})`);
      ok((await vnum(A, 'dropped')) === 0 && (await vnum(B, 'dropped')) === 0, 'no video frame dropped: the per-track counters went on (no counter reused under a key)');
      ok(/camera is on/.test(await txt(A, '#v-live')) && /camera is on/.test(await txt(B, '#v-peer')), 'the camera stays on as the person left it, and both screens still say so');
      ok(!!(await B.$('[data-tile="peer-cam"]')) && !!(await A.$('[data-tile="peer-cam"]')), 'both tiles shown again');
      serverSawNothing(web, room, 'page <-> page with video');
      ok(A.errs.length === 0 && B.errs.length === 0, 'no page errors ' + (A.errs[0] || B.errs[0] || ''));
      await A.click('#btn-hangup'); await sleep(500);
      await A.context().close(); await B.context().close();
    }

    // ---------- 2 ----------
    console.log('2. OSYR (caller) <-> page (guest): the relay stops and comes back');
    s = crypto.randomBytes(32); room = roomOf(s);
    const H = peer('a', s, web.port, path.join(tmp, 'h.s16'), ['--after-reconnect', '5']);
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room by OSYR');
    const P = await mkpage(browser);
    await P.goto(base + '#v1.' + b64u(s)); await P.click('#btn-start');
    await until(async () => (await inCall(P)) && H.has('guard'), 40000, 'in call');
    await until(async () => num(await txt(P, '#frames'), 'opened') > 50, 20000, 'frames');
    const pb = num(await txt(P, '#frames'), 'opened'), hb = (H.last('stats') || {}).opened || 0;
    turnStop();
    t0 = Date.now();
    await until(async () => (await reconnecting(P)) && H.has('state', 'reconnecting'), 20000, 'both reconnecting');
    ok(true, `page and OSYR say reconnecting (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
    await sleep(Math.max(0, 6000 - (Date.now() - t0)));
    await turnStart(secret);
    t0 = Date.now();
    await until(async () => (await inCall(P)) && H.has('state', 'reconnected'), 40000, 'both back');
    ok(true, `page and OSYR back in call ${((Date.now() - t0) / 1000).toFixed(1)} s after the relay came back`);
    await sleep(2500);
    const fp = await txt(P, '#frames'), hs = H.last('stats') || {};
    ok(num(fp, 'opened') > pb + 50 && hs.opened > hb + 50, `frames open again both ways (page: ${fp}; OSYR opened ${hs.opened})`);
    ok(num(fp, 'dropped') === 0 && hs.dropped === 0 && (hs.drops || {}).replay === 0, 'nothing dropped, no replay on either side');
    await H.done;
    ok(H.last('exit') === 'hangup', 'OSYR hung up after the reconnect (' + H.last('exit') + ')');
    await until(async () => shown(P, '#ended'), 15000, 'page sees the hang-up');
    ok(/hung up/.test(await txt(P, '#ended')), 'the page says the other person hung up');
    serverSawNothing(web, room, 'OSYR <-> page');
    ok(P.errs.length === 0, 'no page errors ' + (P.errs[0] || ''));
    await P.context().close();

    // ---------- 3 ----------
    console.log('3. page <-> page: the relay never comes back (45 s window)');
    s = crypto.randomBytes(32); room = roomOf(s);
    A = await mkpage(browser); B = await mkpage(browser);
    await A.goto(base + '#v1.' + b64u(s) + '.a'); await A.click('#btn-start');
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room');
    await B.goto(base + '#v1.' + b64u(s)); await B.click('#btn-start');
    await until(async () => (await inCall(A)) && (await inCall(B)), 40000, 'both in call');
    await sleep(2000);
    turnStop();
    t0 = Date.now();
    await until(async () => (await shown(A, '#ended')) && (await shown(B, '#ended')), 75000, 'both ended');
    const secs = (Date.now() - t0) / 1000;
    ok((await txt(A, '#ended')) === en.lost && (await txt(B, '#ended')) === en.lost, `both pages: "${en.lost}" after ${secs.toFixed(0)} s (the first one's bye says "lost" too)`);
    ok(secs > 40 && secs < 70, 'after the window, not before');
    ok(!(await shown(A, '#error')) && !(await shown(B, '#error')), 'never "possible interference" or another error');
    ok(web.log.api.some((x) => x.req && x.req.op === 'room.end' && x.req.room === room), 'the room was ended');
    await A.context().close(); await B.context().close();
  } finally {
    await browser.close(); web.close(); turnStop();
    cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); turnStop(); process.exit(2); });
