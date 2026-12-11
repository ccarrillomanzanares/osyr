'use strict';
// Old <-> new: a call between this tree's page (video, caps "video=vp8") and an older release's page or OSYR helper
// (OSYR_OLD_TREE: a checkout of the older release, e.g. `git worktree add /tmp/v056 5a9f50e`; OSYR_OLD_RTC_BUILD:
// that tree's helper build, scripts/call-rtc-hostbuild.sh run there). Both directions, page<->page and page<->OSYR:
// connected, voice both ways, still in the call 12 s later (an older side must never get a video m-line it would
// take for a second voice channel), no video buttons on the new page. Through this tree's call server.
// Usage: NODE_PATH=<playwright> OSYR_OLD_TREE=... [OSYR_OLD_RTC_BUILD=...] node tests/call_page/compat.js
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const ROOT = path.resolve(__dirname, '../..');
const OLD = process.env.OSYR_OLD_TREE;
if (!OLD || !fs.existsSync(path.join(OLD, 'tests/call_page/page-server.js'))) { console.log('OSYR_OLD_TREE not set'); process.exit(77); }
const NEW_PS = require('./page-server'), OLD_PS = require(path.join(OLD, 'tests/call_page/page-server.js'));
const OLD_HELPER = process.env.OSYR_OLD_RTC_BUILD ? path.join(process.env.OSYR_OLD_RTC_BUILD, 'osyr-call-rtc') : '';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callcompat-'));
let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
const roomOf = (s) => hkdf(s, 'osyr-call room v1', 16).toString('hex');
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent).catch(() => '');
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden).catch(() => false);
async function until(fn, ms, msg) { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return; await sleep(200); } throw new Error('timeout: ' + msg); }
const wav = path.join(tmp, 'tone.wav');
(function tone(file) { const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b); })(wav);
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const mlines = (p) => p.evaluate(() => window.__pcs.map((pc) => (pc.localDescription && pc.localDescription.sdp.match(/^m=\w+/gm) || []).join(',')));
const inCall = async (p) => /end-to-end/.test(await txt(p, '#call-status'));
function callServer() {
  return new Promise((res, no) => {
    const p = spawn('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0'], { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = ''; p.stdout.on('data', (d) => { out += d; const m = /127\.0\.0\.1:(\d+)/.exec(out); if (m) res({ proc: p, port: +m[1] }); });
    p.on('exit', (c) => no(new Error('call-server exited ' + c)));
  });
}
async function mkpage(browser) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone', 'camera'] });
  const page = await ctx.newPage(); page.errs = [];
  page.on('pageerror', (e) => page.errs.push(String(e)));
  await page.addInitScript(spy);
  return page;
}
function osyr(tree, helper, side, s, apiPort) {
  const p = spawn('python3', [path.join(tree, 'tests/call_rtc_peer.py'), '--side', side, '--secret', b64u(s), '--api',
    `http://127.0.0.1:${apiPort}/call/api/v1`, '--helper', helper, '--tone', '660', '--out', path.join(tmp, side + '.s16'), '--seconds', '14'],
  { stdio: ['ignore', 'pipe', 'inherit'] });
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); } catch (e) { /* */ } } });
  p.done = new Promise((r) => p.on('exit', () => r(ev)));
  p.has = (k) => ev.some((e) => e.ev === k);
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i].data; return undefined; };
  return p;
}
async function pagePage(label, baseA, baseB, browser, newIs) {
  console.log(label);
  const s = crypto.randomBytes(32);
  const A = await mkpage(browser), B = await mkpage(browser);
  await A.goto(baseA + '?ice=none#v1.' + b64u(s) + '.a'); await A.click('#btn-start');
  await sleep(1500);
  await B.goto(baseB + '?ice=none#v1.' + b64u(s)); await B.click('#btn-start');
  await until(async () => (await inCall(A)) && (await inCall(B)), 40000, 'connected');
  ok(true, 'connected');
  const ea = await energy(A), eb = await energy(B);
  await sleep(12000);
  ok((await inCall(A)) && (await inCall(B)), 'still in the call 12 s later');
  ok((await energy(A)) - ea > 0.001 && (await energy(B)) - eb > 0.001, 'voice both ways');
  const N = newIs === 'a' ? A : B;
  ok(!(await shown(N, '#video-controls')), 'the new page shows no video buttons');
  ok((await mlines(A)).every((x) => x === 'm=audio') && (await mlines(B)).every((x) => x === 'm=audio'), 'audio m-line only: ' + JSON.stringify([await mlines(A), await mlines(B)]));
  ok(!A.errs.length && !B.errs.length, 'no page error ' + (A.errs[0] || B.errs[0] || ''));
  await A.context().close(); await B.context().close();
}
async function pageOsyr(label, base, browser, pageSide, helper, port) {
  console.log(label);
  const s = crypto.randomBytes(32);
  let H, P = await mkpage(browser);
  if (pageSide === 'a') { await P.goto(base + '?ice=none#v1.' + b64u(s) + '.a'); await P.click('#btn-start'); await sleep(1500); H = osyr(OLD, helper, 'b', s, port); }
  else { H = osyr(OLD, helper, 'a', s, port); await sleep(2500); await P.goto(base + '?ice=none#v1.' + b64u(s)); await P.click('#btn-start'); }
  await until(async () => (await inCall(P)) && H.has('guard'), 40000, 'connected');
  ok(true, 'connected, the old OSYR\'s guard passed');
  const e0 = await energy(P), o0 = (H.last('stats') || {}).opened || 0;
  await sleep(10000);
  ok(await inCall(P), 'the page is still in the call 10 s later');
  ok((await energy(P)) - e0 > 0.001 && ((H.last('stats') || {}).opened || 0) - o0 > 200, 'voice both ways');
  ok((await mlines(P)).every((x) => x === 'm=audio'), 'audio m-line only ' + JSON.stringify(await mlines(P)));
  ok(!(await shown(P, '#video-controls')), 'no video buttons');
  const ev = await H.done;
  ok(H.last('exit') === 'hangup', 'the old OSYR hung up itself at the end (' + H.last('exit') + ')');
  ok(!P.errs.length, 'no page error ' + (P.errs[0] || ''));
  await P.context().close();
}
(async () => {
  const cs = await callServer();
  const nw = await NEW_PS.start(cs.port), od = await OLD_PS.start(cs.port);
  const NEW = `http://127.0.0.1:${nw.port}/call/`, OLDP = `http://127.0.0.1:${od.port}/call/`;
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  try {
    await pagePage('new page (caller) <-> old page', NEW, OLDP, browser, 'a');
    await pagePage('old page (caller) <-> new page', OLDP, NEW, browser, 'b');
    if (OLD_HELPER && fs.existsSync(OLD_HELPER)) {
      await pageOsyr('new page (caller) <-> old OSYR', NEW, browser, 'a', OLD_HELPER, nw.port);
      await pageOsyr('old OSYR (caller) <-> new page', NEW, browser, 'b', OLD_HELPER, nw.port);
    } else ok(false, 'no old helper build (OSYR_OLD_RTC_BUILD)');
  } finally {
    await browser.close(); nw.close(); od.close(); cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
