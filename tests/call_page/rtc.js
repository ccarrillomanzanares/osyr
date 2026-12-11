'use strict';
// The call page in headless Chromium <-> OSYR's desktop helper (osyr-call-rtc driven by osyr/call/rtc.py through
// tests/call_rtc_peer.py), through the REAL call server behind the logging proxy of page-server.js. Both ways:
// page = caller (a) with helper = guest (b), and helper = caller with page = guest. Checks: same check code, both
// connected, the page hears the helper's tone and the helper's output carries the page's 440 Hz, frames sealed and
// opened on both sides with none dropped, the server reads no SDP/candidate/address and never the link secret or
// psk, and a hang-up on either side reaches the other.
// Usage: NODE_PATH=<dir with playwright> node rtc.js     (python3 on PATH; helper built by scripts/call-rtc-hostbuild.sh)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start, PAGE } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callrtc-'));
const wav = path.join(tmp, 'tone.wav');
(function tone(file) {  // 30 s of 440 Hz, 48 kHz mono 16 bit (Chromium loops it)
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
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(200); }
}
function power(file, hz) {  // mean Goertzel power at hz over 20 ms blocks, skipping the first second
  const b = fs.readFileSync(file), n = Math.floor(b.length / 2), k = 2 * Math.cos(2 * Math.PI * hz / 48000);
  let tot = 0, blocks = 0;
  for (let o = 48000; o + 960 <= n; o += 960) {
    let s1 = 0, s2 = 0;
    for (let i = 0; i < 960; i++) { const s0 = b.readInt16LE(2 * (o + i)) + k * s1 - s2; s2 = s1; s1 = s0; }
    tot += (s1 * s1 + s2 * s2 - k * s1 * s2) / (960 * 960); blocks++;
  }
  return blocks ? tot / blocks : 0;
}

function callServer() {  // the real P2 server on a free port chosen by the OS; we kill only this child
  return new Promise((res, no) => {
    const p = spawn('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0'], { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    p.stdout.on('data', (d) => { out += d; const m = /127\.0\.0\.1:(\d+)/.exec(out); if (m) res({ proc: p, port: +m[1] }); });
    p.stderr.on('data', (d) => process.stderr.write(d));
    p.on('exit', (c) => no(new Error('call-server exited ' + c)));
  });
}
function peer(side, s, apiPort, out, seconds) {  // the helper side; resolves with its events at exit
  const args = [path.join(ROOT, 'tests/call_rtc_peer.py'), '--side', side, '--secret', b64u(s), '--api', `http://127.0.0.1:${apiPort}/call/api/v1`,
    '--helper', HELPER, '--tone', '660', '--out', out].concat(seconds ? ['--seconds', String(seconds)] : []);
  const p = spawn('python3', args, { stdio: ['ignore', 'pipe', 'inherit'] });
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); } catch (e) { /* not ours */ } } });
  p.done = new Promise((r) => p.on('exit', () => r(ev)));
  p.ev = ev;
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i].data; return undefined; };
  return p;
}
async function mkpage(browser) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.errs = [];
  page.on('pageerror', (e) => page.errs.push(String(e)));
  await page.addInitScript(spy);
  return page;
}

async function scenario(browser, web, base, I18N, pageSide) {
  const s = crypto.randomBytes(32), room = roomOf(s), out = path.join(tmp, `helper-${pageSide}.s16`);
  const P = await mkpage(browser);
  let H;
  if (pageSide === 'a') {
    await P.goto(base + '?ice=none#v1.' + b64u(s) + '.a'); await P.click('#btn-start');
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room created');
    H = peer('b', s, web.port, out, 0);
  } else {
    H = peer('a', s, web.port, out, 8);
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'room created by the helper side');
    await P.goto(base + '?ice=none#v1.' + b64u(s)); await P.click('#btn-start');
  }
  await until(async () => (await codeOf(P)).length > 0 && H.last('code'), 30000, 'check code');
  const want = H.last('code').map((i) => I18N.emoji[i].g).join('');
  ok((await codeOf(P)) === want, `same 4 emoji on the page and in OSYR (${want})`);
  await until(async () => /end-to-end/.test(await txt(P, '#call-status')), 30000, 'page connected');
  await until(async () => H.last('guard'), 10000, 'helper guard');
  ok(true, 'page connected; helper guard passed (its frames sealed, the page\'s arriving)');
  await sleep(2000);
  const e0 = await energy(P); await sleep(2000); const e1 = await energy(P);
  ok(e1 - e0 > 0.0005, `the page hears the helper (energy +${(e1 - e0).toFixed(3)})`);
  const fp = await txt(P, '#frames');
  ok(num(fp, 'opened') > 50 && num(fp, 'dropped') === 0, 'page: helper frames opened, none dropped: ' + fp);
  const hs = H.last('stats') || {};
  ok(hs.opened > 50 && hs.dropped === 0, `helper: page frames opened ${hs.opened}, dropped ${hs.dropped}; playout ${JSON.stringify(hs.playout)}`);

  // hang-up
  if (pageSide === 'a') {
    await P.click('#btn-hangup');
    await H.done;
    ok(H.last('ended') === 'other', 'the page hangs up: OSYR sees "other" (' + H.last('ended') + ')');
  } else {
    await H.done;
    await until(async () => shown(P, '#ended'), 15000, 'page sees the hang-up');
    ok(/hung up/.test(await txt(P, '#ended')), 'OSYR hangs up: the page says the other person hung up');
  }
  const p440 = power(out, 440), p660 = power(out, 660);
  ok(p440 > 20 * p660 && p440 > 1e5, `OSYR's loudspeaker carries the page's 440 Hz (440/660 power ${(p440 / Math.max(p660, 1e-9)).toFixed(0)})`);

  const mine = web.log.api.filter((x) => x.req && x.req.room === room);
  const traffic = mine.map((x) => x.raw + JSON.stringify(x.res)).join('\n');
  const secrets = [s, hkdf(s, 'osyr-call psk v1', 32)];
  ok(secrets.every((b) => ![b.toString('hex'), b.toString('base64'), b.toString('base64url').slice(0, 20)].some((f) => traffic.includes(f))), 'link secret and psk never reached the server');
  const blobs = mine.filter((x) => x.req.op === 'room.send').map((x) => Buffer.from(x.req.blob, 'base64'));
  const hsMsgs = blobs.filter((b) => b[0] === 1).map((b) => JSON.parse(b.subarray(1).toString()).t);
  ok(hsMsgs.sort().join() === 'commit,confirm,confirm,hello,reveal', 'in the clear only the handshake: ' + hsMsgs.join(','));
  // the handshake's base64 fields (keys, nonces, sealed boxes) are left out, and the markers are long and
  // case-sensitive: random bytes matched /sdp/i now and then (a flaky check)
  const noB64 = (k, v) => (typeof v === 'string' && /^[A-Za-z0-9_+/-]{16,}={0,2}$/.test(v) ? 0 : v);
  const plain = blobs.filter((b) => b[0] !== 1).map((b) => b.toString('latin1')).join('\n')
    + blobs.filter((b) => b[0] === 1).map((b) => JSON.stringify(JSON.parse(b.subarray(1).toString()), noB64)).join('\n');
  ok(!/v=0\r\n|a=fingerprint|candidate:|ice-ufrag|127\.0\.0\.1|"sdp"|m=audio/.test(plain), 'no SDP, fingerprint, candidate or address readable by the server');
  ok(P.errs.length === 0, 'no page errors ' + (P.errs[0] || ''));
  await P.context().close();
}

(async () => {
  if (!fs.existsSync(HELPER)) { console.log('no helper at ' + HELPER + ' (scripts/call-rtc-hostbuild.sh)'); process.exit(2); }
  const I18N = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8'));
  const cs = await callServer();
  const web = await start(cs.port);
  const base = `http://127.0.0.1:${web.port}/call/`;
  const browser = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  try {
    console.log('page (caller) <-> OSYR helper (guest)');
    await scenario(browser, web, base, I18N, 'a');
    console.log('OSYR helper (caller) <-> page (guest)');
    await scenario(browser, web, base, I18N, 'b');
  } finally {
    await browser.close(); web.close();
    cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
