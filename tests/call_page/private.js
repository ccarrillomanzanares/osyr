'use strict';
// End to end: `osyr call private Ana` (the real command, its confirmation, the detached session process, osyr/call/rtc.py
// and the REAL osyr-call-rtc helper, file audio: a 660 Hz tone in, a raw file out; tests/call_private_driver.py) <->
// the call page in headless Chromium as the guest who got the mail, through the REAL call server (scripts/call-server.py
// on a free port) behind the logging proxy of page-server.js. Twice: OSYR hangs up (osyr call hangup), then the page
// hangs up. Checks: same 4 emoji, both connected, voice both ways (the page hears OSYR; OSYR's loudspeaker file
// carries the page's 440 Hz), frames opened with none dropped, the assistant's result and every file the session
// wrote carry no link, secret or address, the server never sees the secret or any SDP/candidate, the end reaches
// the other side.
// Usage: NODE_PATH=<dir with playwright> node tests/call_page/private.js  (helper by scripts/call-rtc-hostbuild.sh)
// OSYR_CALL_LIVE=https://call.ccmai.org/api/v1: the same against the installed server and page (no proxy log, so
// the server-side checks are skipped; one scenario).
const fs = require('fs'), os = require('os'), path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start, PAGE } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const LIVE = process.env.OSYR_CALL_LIVE || '';
const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callpriv-'));
const wav = path.join(tmp, 'tone.wav');
(function tone(file) {  // 30 s of 440 Hz, 48 kHz mono 16 bit
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
})(wav);

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];
const codeOf = (p) => p.$$eval('#code .g', (a) => a.map((x) => x.textContent).join(''));
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(200); }
}
function power(file, hz) {
  const b = fs.readFileSync(file), n = Math.floor(b.length / 2), k = 2 * Math.cos(2 * Math.PI * hz / 48000);
  let tot = 0, blocks = 0;
  for (let o = 48000; o + 960 <= n; o += 960) {
    let s1 = 0, s2 = 0;
    for (let i = 0; i < 960; i++) { const s0 = b.readInt16LE(2 * (o + i)) + k * s1 - s2; s2 = s1; s1 = s0; }
    tot += (s1 * s1 + s2 * s2 - k * s1 * s2) / (960 * 960); blocks++;
  }
  return blocks ? tot / blocks : 0;
}
function callServer() {  // the real server on a free port chosen by the OS; we kill only this child
  return new Promise((res, no) => {
    const p = spawn('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0'], { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    p.stdout.on('data', (d) => { out += d; const m = /127\.0\.0\.1:(\d+)/.exec(out); if (m) res({ proc: p, port: +m[1] }); });
    p.stderr.on('data', (d) => process.stderr.write(d));
    p.on('exit', (c) => no(new Error('call-server exited ' + c)));
  });
}
function osyr(api, out) {  // `osyr call private Ana` and its session; resolves with its events at exit
  const p = spawn('python3', [path.join(ROOT, 'tests/call_private_driver.py'), '--api', api,
    '--helper', HELPER, '--out', out], { stdio: ['pipe', 'pipe', 'inherit'] });
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); } catch (e) { /* not ours */ } } });
  p.done = new Promise((r) => p.on('exit', () => r(ev)));
  p.find = (k, f) => ev.find((e) => e.ev === k && (!f || f(e)));
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i]; return undefined; };
  return p;
}

async function scenario(browser, web, base, I18N, who) {
  const out = path.join(tmp, `osyr-${who}.s16`);
  const O = osyr(LIVE || `http://127.0.0.1:${web.port}/call/api/v1`, out);
  const L = await until(async () => O.find('link') || (O.find('error') && Promise.reject(new Error(JSON.stringify(O.find('error'))))), 60000, 'link mailed');
  const res = O.find('result');
  ok(res.question.code === 'CONFIRM_REQUIRED' && res.r.ok && res.r.data.state === 'waiting', 'osyr call private asks first, then sends the link and waits');
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const P = await ctx.newPage(); P.errs = []; P.on('pageerror', (e) => P.errs.push(String(e))); await P.addInitScript(spy);
  const [where, frag] = L.link.split('#');
  ok(where === base, 'the mailed link points at the page (' + where + ')');
  await P.goto(where + '?ice=none#' + frag); await P.click('#btn-start');
  const st = await until(async () => O.find('state', (e) => e.code && e.code.length === 4) && (await codeOf(P)).length > 0 && O.find('state', (e) => e.code), 30000, 'check code');
  const want = st.code.map((i) => I18N.emoji[i].g).join('');
  ok((await codeOf(P)) === want, `same 4 emoji on the page and in OSYR (${want})`);
  await until(async () => /end-to-end/.test(await txt(P, '#call-status')), 30000, 'page connected');
  const act = await until(async () => O.find('state', (e) => e.state === 'active'), 15000, 'OSYR session active');
  ok(act.status && act.status.call && act.status.call.kind === 'private' && !JSON.stringify(act.status).includes('code'), 'osyr call status: an active private call, no check code in it');
  await sleep(2500);
  const e0 = await energy(P); await sleep(2000); const e1 = await energy(P);
  ok(e1 - e0 > 0.0005, `the page hears OSYR (energy +${(e1 - e0).toFixed(3)})`);
  const fp = await txt(P, '#frames');
  ok(num(fp, 'opened') > 50 && num(fp, 'dropped') === 0, 'page: OSYR frames opened, none dropped: ' + fp);
  if (who === 'osyr') {
    O.stdin.write('hangup\n');
    await until(async () => shown(P, '#ended'), 15000, 'page sees the hang-up');
    ok(/hung up/.test(await txt(P, '#ended')), 'osyr call hangup: the page says the other person hung up');
  } else {
    await P.click('#btn-hangup');
  }
  O.stdin.end();
  await O.done;
  const d = O.last('done') || {};
  const end = (d.trace || []).filter((r) => r.event === 'ended' || r.event === 'fail').pop() || {};
  ok(end.event === 'ended' && end.code === (who === 'osyr' ? 'ENDED' : 'ENDED_OTHER'), `OSYR's session ends as "${end.code}" (${end.event})`);
  const m = /sent (\d+) opened (\d+) dropped (\d+)/.exec(end.detail || '') || [];
  ok(+m[2] > 50 && +m[3] === 0, `OSYR's helper: page frames opened ${m[2]}, dropped ${m[3]} (sent ${m[1]})`);
  ok((d.trace || []).some((r) => r.event === 'guard' && r.code === 'OK'), 'OSYR trace: handshake, connected, guard passed');
  ok(d.exit === 0, 'the session process exited by itself (' + d.exit + ')');
  const p440 = power(out, 440), p660 = power(out, 660);
  ok(p440 > 20 * p660 && p440 > 1e5, `OSYR's loudspeaker carries the page's 440 Hz (440/660 power ${(p440 / Math.max(p660, 1e-9)).toFixed(0)})`);
  ok(!d.model_has_secret, 'the assistant\'s result has no link, secret or (after the question) address');
  ok(d.leaks && d.leaks.length === 0, 'no file the session wrote holds the link, secret or address ' + JSON.stringify(d.leaks));
  ok(d.rtc_err_mode === '0o600', 'the helper\'s log is private (' + d.rtc_err_mode + ')');
  ok((d.history || []).some((h) => h.kind === 'private' && h.answered && h.dir === 'out'), 'history: an answered private call out');
  const secret = frag.slice(3);
  if (LIVE) { ok(P.errs.length === 0, 'no page errors ' + (P.errs[0] || '')); await ctx.close(); return; }
  const traffic = web.log.api.map((x) => x.raw + JSON.stringify(x.res)).join('\n');
  ok(!traffic.includes(secret) && !traffic.includes(Buffer.from(secret, 'base64url').toString('hex')), 'the server never saw the link secret');
  // the handshake's base64 fields are left out and the markers are long and case-sensitive: random bytes matched
  // a short marker now and then (a flaky check)
  const blobs = web.log.api.filter((x) => x.req && x.req.op === 'room.send').map((x) => Buffer.from(x.req.blob, 'base64'));
  const noB64 = (k, v) => (typeof v === 'string' && /^[A-Za-z0-9_+/-]{16,}={0,2}$/.test(v) ? 0 : v);
  const plain = blobs.filter((b) => b[0] !== 1).map((b) => b.toString('latin1')).join('\n')
    + blobs.filter((b) => b[0] === 1).map((b) => JSON.stringify(JSON.parse(b.subarray(1).toString()), noB64)).join('\n');
  ok(!/v=0\r\n|a=fingerprint|candidate:|ice-ufrag|127\.0\.0\.1|"sdp"|m=audio/.test(plain), 'no SDP, candidate or address readable by the server');
  ok(P.errs.length === 0, 'no page errors ' + (P.errs[0] || ''));
  web.log.api.length = 0;
  await ctx.close();
}

(async () => {
  if (!fs.existsSync(HELPER)) { console.log('no helper at ' + HELPER + ' (scripts/call-rtc-hostbuild.sh)'); process.exit(2); }
  const I18N = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8'));
  const cs = LIVE ? null : await callServer();
  const web = LIVE ? { log: { api: [] }, close: () => {} } : await start(cs.port);
  const base = LIVE ? LIVE.replace(/api\/v1\/?$/, '') : `http://127.0.0.1:${web.port}/call/`;
  const browser = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  try {
    console.log('osyr call private (OSYR caller) <-> page guest; OSYR hangs up');
    await scenario(browser, web, base, I18N, 'osyr');
    if (!LIVE) {
      console.log('osyr call private (OSYR caller) <-> page guest; the page hangs up');
      await scenario(browser, web, base, I18N, 'page');
    }
  } finally {
    await browser.close(); web.close();
    if (cs) { cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM'); }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
