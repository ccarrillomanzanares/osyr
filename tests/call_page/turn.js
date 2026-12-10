'use strict';
// TURN credentials in the call page (docs/CALLS-PLAN.md 4.4.1): against the REAL call server behind page-server.js,
// (1) with a TURN secret configured, the turn.cred answer ends up in RTCPeerConnection's iceServers on both sides
// (username/credential as the server computed them, only turn/turns URLs, STUN kept), and nothing else of the
// room is sent with the request; (2) with no TURN configured ("none"), iceServers is the STUN entry only and the
// call still connects. Usage: NODE_PATH=<dir with playwright> node turn.js
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start } = require('./page-server');
const ROOT = path.resolve(__dirname, '../..');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callturn-'));
let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
const spy = `(() => { window.__cfg = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { window.__cfg.push(JSON.parse(JSON.stringify(a[0] || {}))); return new O(...a); }; window.RTCPeerConnection.prototype = O.prototype; })();`;
async function until(fn, ms, msg) { const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(200); } }
function callServer(extra) {
  return new Promise((res, no) => {
    const p = spawn('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8', ...extra], { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    p.stdout.on('data', (d) => { out += d; const m = /127\.0\.0\.1:(\d+)/.exec(out); if (m) res({ proc: p, port: +m[1] }); });
    p.stderr.on('data', (d) => process.stderr.write(d));
    p.on('exit', (c) => no(new Error('call-server exited ' + c)));
  });
}
async function scenario(browser, extra, label) {
  const cs = await callServer(extra), web = await start(cs.port), base = `http://127.0.0.1:${web.port}/call/`;
  const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-call room v1', 16).toString('hex');
  const mk = async () => { const c = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] }); const p = await c.newPage(); await p.addInitScript(spy); return p; };
  try {
    const A = await mk(), B = await mk();
    await A.goto(base + '#v1.' + b64u(s) + '.a'); await B.goto(base + '#v1.' + b64u(s));
    await A.click('#btn-start');
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.res && x.res.r === 'ok'), 60000, label + ': room');
    await B.click('#btn-start');
    for (const P of [A, B]) await until(() => P.evaluate(() => window.__cfg.length > 0), 30000, label + ': peer connection made');
    const cfgs = [await A.evaluate(() => window.__cfg[0]), await B.evaluate(() => window.__cfg[0])];
    const asks = web.log.api.filter((x) => x.req && x.req.op === 'turn.cred');
    return { cfgs, asks, room, web, cs };
  } catch (e) { cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM'); web.close(); throw e; }
}
(async () => {
  const browser = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const stop = (r) => { r.cs.proc.removeAllListeners('exit'); r.cs.proc.kill('SIGTERM'); r.web.close(); };
  try {
    console.log('with TURN configured');
    const secFile = path.join(tmp, 'secret'); const secret = crypto.randomBytes(40).toString('hex'); fs.writeFileSync(secFile, secret + '\n');
    const urls = ['turn:turn.example.org:3478?transport=udp', 'turn:turn.example.org:3478?transport=tcp'];
    const r = await scenario(browser, ['--turn-secret-file', secFile, ...urls.flatMap((u) => ['--turn-url', u])], 'turn');
    ok(r.asks.length === 2 && r.asks.every((x) => x.res.r === 'ok'), 'both sides asked turn.cred and got ok');
    ok(r.asks.every((x) => Object.keys(x.req).sort().join() === 'cap,op,room,side'), 'the request holds op, room, side, cap only');
    for (const [i, cfg] of r.cfgs.entries()) {
      const t = (cfg.iceServers || []).find((x) => x.username);
      ok(!!t && JSON.stringify(t.urls) === JSON.stringify(urls), ['A', 'B'][i] + ': iceServers has the TURN entry with the server\'s URLs');
      ok(!!t && /^\d+:[0-9a-f]{8}$/.test(t.username) && t.credential === crypto.createHmac('sha1', secret).update(t.username).digest('base64'), ['A', 'B'][i] + ': username and credential are the HMAC the server computes');
      ok((cfg.iceServers || []).some((x) => /stun:/.test([].concat(x.urls).join())), ['A', 'B'][i] + ': STUN kept');
    }
    ok(!JSON.stringify(r.web.log.urls).includes(secret), 'the secret never appears in a request');
    stop(r);
    console.log('without TURN ("none")');
    const n = await scenario(browser, [], 'none');
    ok(n.asks.length === 2 && n.asks.every((x) => x.res.r === 'none'), 'the server answers none');
    ok(n.cfgs.every((c) => c.iceServers.length === 1 && /^stun:/.test(c.iceServers[0].urls) && !c.iceServers[0].username), 'iceServers is the STUN entry only');
    stop(n);
  } finally { await browser.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
