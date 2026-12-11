// Reconnecting group calls through the forwarder (CALLS-PLAN 5.8): the REAL page, call server, forwarder (osyr-sfu,
// built here with Go or given as SFU_BIN) and OSYR (tests/call_group_peer.py: GroupPeer + osyr-call-rtc).
// A page host, a page guest and an OSYR guest, each a distinct tone. 1. The forwarder process stops (its legs and
// groups are gone, as a network change loses the path) and starts again 5 s later on the same ports: every member says
// "reconnecting", rejoins with a fresh ticket, the same group code stays, every member hears the others again and
// no frame is dropped. 2. It never comes back: after the 45 s window both pages say the connection was lost and OSYR
// ends with "lost". 3. The mesh (a call server without a forwarder, two pages through a local coturn): the relay
// stops and comes back 5 s later on the same port: the pair makes a new connection and both hear each other again.
// ONLY=mesh runs only the third.
// Usage: NODE_PATH=<dir with playwright> node group_reconnect.js   (python3, go or SFU_BIN; helper from scripts/call-rtc-hostbuild.sh)
'use strict';
// Group calls through the forwarder (docs/GROUP-CALLS-PLAN.md 4.3 and 7.6, piece G6) in headless Chromium: the REAL
// page (group.js + group-sfu.js), the REAL call server (scripts/call-server.py with TURN and a forwarder secret), the
// REAL forwarder (sfu/, osyr-sfu built here with Go or given as SFU_BIN) with its test capture on, and a local
// coturn (for TURN credentials; unused here). 8 pages, one browser each with its own tone.
// Checks (decision of 11 Dec 2026: with a forwarder, every group uses it from the start): the host asks group.sfu
// before making the group and makes it "sfu"; from 2 members every page has ONE connection, to the forwarder (no
// relay, never a mesh connection); all 8 hear all 7 others (FFT of every position), the same group code on every screen; a
// late joiner of a group already on the forwarder goes straight to it; the forwarder's own capture of what it
// receives: every payload is an SFrame header + 80 sealed bytes, no RTP header extension, no padding, key ids of the
// members' slots only; a removal kicks the removed page out of the forwarder (its connection ends) and the others go
// on hearing each other; the server never sees SDP; the forwarder's log has no ids or addresses.
// Then OSYR (tests/call_group_peer.py: GroupPeer + the osyr-call-rtc helper, scripts/call-rtc-hostbuild.sh) in a
// group with pages: an OSYR member goes straight to the forwarder (the helper's "sfu" op, never a mesh connection),
// a second OSYR joins it later; OSYR hears every page (Goertzel of its
// loudspeaker file) and every page hears OSYR; the helper's forwarder connection sees no header extension.
// Usage: NODE_PATH=<dir with playwright> node group_sfu.js   (python3, turnserver, and go or SFU_BIN; exit 0 = passed)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'), net = require('net');
const { spawn, spawnSync } = require('child_process');
const { chromium } = require('playwright');
const { start } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callgrec-'));
const FREQ = [300, 400, 500, 600, 700, 800, 900, 1000, 1100];
function tone(file, hz) {
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * hz * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
}
const wavs = FREQ.map((f) => { const w = path.join(tmp, `tone${f}.wav`); tone(w, f); return w; });

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(250); }
}
const children = [];
function child(cmd, args, ready) {  // only processes started here are ever stopped, by their own handle
  return new Promise((res, no) => {
    const p = spawn(cmd, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    children.push(p);
    let out = '';
    const on = (d) => { out += d; p.out = out; if (process.env.DBG) process.stderr.write(d); const m = ready(out); if (m) res({ proc: p, m }); };
    p.stdout.on('data', on); p.stderr.on('data', on);
    p.on('exit', (c) => no(new Error(cmd + ' exited ' + c + ': ' + out.slice(-400))));
  });
}
function freePort(udpOnly) {  // a port free for UDP (and TCP) on loopback
  const dgram = require('dgram');
  return new Promise((res) => {
    const u = dgram.createSocket('udp4');
    u.bind(0, '127.0.0.1', () => {
      const port = u.address().port;
      if (udpOnly) { u.close(); return res(port); }
      const t = net.createServer().once('error', () => { u.close(); res(freePort()); })
        .listen(port, '127.0.0.1', () => { t.close(); u.close(); res(port); });
    });
  });
}
async function coturn(secret) {
  const port = await freePort(), lo = 40000 + Math.floor(Math.random() * 9000);
  const c = await child('turnserver', ['-n', '--listening-ip=127.0.0.1', '--relay-ip=127.0.0.1', `--listening-port=${port}`,
    `--min-port=${lo}`, `--max-port=${lo + 200}`, '--use-auth-secret', `--static-auth-secret=${secret}`, '--realm=osyr-test',
    '--allow-loopback-peers', '--no-cli', '--no-tls', '--no-dtls', '--log-file=stdout', '--simple-log', '--no-tcp-relay',
    `--pidfile=${path.join(tmp, 'turn.pid')}`], (o) => /Relay ports initialization done/.test(o));
  await sleep(500);
  return { proc: c.proc, port };
}
function sfuBinary() {
  if (process.env.SFU_BIN) return process.env.SFU_BIN;
  const out = path.join(tmp, 'osyr-sfu');
  const r = spawnSync('go', ['build', '-o', out, '.'], { cwd: path.join(ROOT, 'sfu'), encoding: 'utf8' });
  if (r.status !== 0) throw new Error('cannot build osyr-sfu (go on PATH, or SFU_BIN): ' + (r.stderr || r.error));
  return out;
}

const codeOf = (p) => p.$$eval('#g-code .g', (a) => a.map((x) => x.textContent).join(''));
const epochOf = (p) => p.$eval('#g-code', (e) => +e.dataset.epoch);
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const frames = (p) => p.$eval('#frames', (e) => ({ t: e.textContent, sizes: e.dataset.sizes, slots: JSON.parse(e.dataset.slots || '{}') }));
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];

// FFT of every remote audio element of a page -> the list of peak frequencies (positions are not slots).
const peaks = (p) => p.evaluate(async () => {
  const ac = new AudioContext(); await ac.resume();
  const an = [];
  for (const a of document.querySelectorAll('#g-audio audio')) {
    if (!a.srcObject) continue;
    const src = ac.createMediaStreamSource(a.srcObject), x = ac.createAnalyser(); x.fftSize = 8192; src.connect(x);
    an.push(x);
  }
  await new Promise((r) => setTimeout(r, 1500));
  const out = [];
  for (const x of an) {
    const d = new Float32Array(x.frequencyBinCount); x.getFloatFrequencyData(d);
    let best = 0; for (let i = 1; i < d.length; i++) if (d[i] > d[best]) best = i;
    if (d[best] > -90) out.push(Math.round(best * ac.sampleRate / x.fftSize));
  }
  ac.close();
  return out;
});
async function hearsAll(pages, label) {  // pages: [[page, toneIndex]]
  let all = true;
  for (const [P, me] of pages) {
    const want = pages.filter(([, k]) => k !== me).map(([, k]) => FREQ[k]);
    let got = [];
    const good = () => want.every((f) => got.some((g) => Math.abs(g - f) <= 20));
    for (let i = 0; i < 8 && !good(); i++) { got = await peaks(P); if (!good()) await sleep(1000); }
    all = all && good();
    if (!good()) console.log('    tone', FREQ[me], 'hears', JSON.stringify(got.sort((a, b) => a - b)), 'wants', JSON.stringify(want));
  }
  ok(all, `${label}: every page hears every other page's own tone (FFT of each position)`);
}
async function sameCode(pages, label) {
  try {
    await until(async () => {
      const c = await Promise.all(pages.map(([P]) => codeOf(P))), e = await Promise.all(pages.map(([P]) => epochOf(P)));
      return c.every((x) => [...x].length === 4 && x === c[0]) && e.every((x) => x === e[0]);
    }, 90000, label + ': same code');
  } catch (err) {   // what each screen shows, to find the cause
    for (const [P, i] of pages) {
      console.log('   ', i, await codeOf(P).catch(() => '?'), await epochOf(P).catch(() => '?'), JSON.stringify(await P.evaluate(() =>
        [document.getElementById('g-call-status').textContent, document.getElementById('frames').textContent, document.getElementById('g-members').textContent])).slice(0, 300), P.errs.slice(0, 2));
    }
    if (dbgWeb) {
      console.log('    sfu joins', JSON.stringify((dbgWeb.log.sfu || []).map((x) => [x.status, x.res.slice(0, 40)])));
      const st = {}; for (const x of dbgWeb.log.api) { const k = (x.req && x.req.op) + ':' + x.status + ':' + (x.res && x.res.r); st[k] = (st[k] || 0) + 1; }
      console.log('    api', JSON.stringify(st));
      console.log('    group.sfu', JSON.stringify(dbgWeb.log.api.filter((x) => x.req && x.req.op === 'group.sfu').map((x) => [x.req.slot, x.res.r])));
    }
    throw err;
  }
  const c = await codeOf(pages[0][0]), e = await epochOf(pages[0][0]);
  ok(true, `${label}: the same group code on all ${pages.length} screens (${c}, epoch ${e})`);
  return [c, e];
}
// ---- OSYR members (as in group_rtc.js) ----
function osyr(api, s, opts) {
  const out = path.join(tmp, `osyr-${opts.tone}.s16`);
  const args = [path.join(ROOT, 'tests/call_group_peer.py'), '--secret', b64u(s), '--api', api, '--helper', HELPER,
    '--tone', String(opts.tone), '--out', out, '--name', opts.name];
  const p = spawn('python3', args, { stdio: ['pipe', 'pipe', 'inherit'] });
  children.push(p);
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); if (process.env.DBG) console.log('   [osyr ' + opts.tone + ']', l.slice(0, 200)); } catch (e) { /* not ours */ } } });
  p.ev = ev; p.out = out; p.tone = opts.tone;
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i].data; return undefined; };
  p.wait = (k, ms, pred) => until(async () => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k && (!pred || pred(ev[i].data))) return ev[i].data || true; return false; }, ms, 'osyr ' + opts.tone + ' ' + k);
  return p;
}
function power(file, hz, from, to) {  // mean Goertzel power at hz over 20 ms blocks in [from, to) bytes
  const b = fs.readFileSync(file), k = 2 * Math.cos(2 * Math.PI * hz / 48000);
  const n0 = Math.floor((from || 0) / 2), n1 = Math.min(Math.floor((to || b.length) / 2), Math.floor(b.length / 2));
  let tot = 0, blocks = 0;
  for (let o = n0; o + 960 <= n1; o += 960) {
    let s1 = 0, s2 = 0;
    for (let i = 0; i < 960; i++) { const s0 = b.readInt16LE(2 * (o + i)) + k * s1 - s2; s2 = s1; s1 = s0; }
    tot += (s1 * s1 + s2 * s2 - k * s1 * s2) / (960 * 960); blocks++;
  }
  return blocks ? tot / blocks : 0;
}
async function osyrHears(O, tones, label) {
  let got = [], quiet = 1, good = false;
  for (let i = 0; i < 4 && !good; i++) {
    const a = fs.statSync(O.out).size; await sleep(3000); const b = fs.statSync(O.out).size;
    quiet = power(O.out, 1150, a, b) + power(O.out, 1350, a, b) + power(O.out, 1450, a, b) + 1;
    got = tones.map((hz) => [hz, power(O.out, hz, a, b)]);
    good = got.every(([, p]) => p > 20 * quiet && p > 1e4);
  }
  if (!good) { const st = O.last('stats') || {}; console.log('    stats', JSON.stringify({ playout: st.playout, conns: st.conns, drops: st.drops })); }
  ok(good, `${label}: OSYR (${O.tone} Hz) hears ${tones.join(', ')} Hz in its loudspeaker (${got.map(([h, p]) => h + ':' + (p / quiet).toFixed(0)).join(' ')} x the floor)`);
}


const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;
async function newPage(browser) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.errs = [];
  page.on('pageerror', (e) => page.errs.push(String(e)));
  await page.addInitScript(spy);
  return page;
}
const browsers = [];
async function browserFor(i) {
  const b = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wavs[i]}`, '--autoplay-policy=no-user-gesture-required'] });
  browsers.push(b);
  return b;
}
let dbgWeb = null;

(async () => {
  const I18N = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../board/osyr/rootfs-overlay/usr/share/osyr/call/i18n.json'), 'utf8'));
  const en = I18N.langs.en.s;
  const sfuSecret = crypto.randomBytes(48).toString('hex');
  fs.writeFileSync(path.join(tmp, 'sfu-secret'), sfuSecret + '\n');
  const sfuHttp = await freePort(), sfuUdp = await freePort(true), bin = sfuBinary();
  let sfu = null;
  const sfuStart = async () => {
    sfu = await child(bin, ['--secret-file', path.join(tmp, 'sfu-secret'), '--listen', `127.0.0.1:${sfuHttp}`, '--udp-ip', '127.0.0.1',
      '--ports', `${sfuUdp}-${sfuUdp}`, '--loopback'], (o) => /RAM only/.test(o));
    sfu.proc.removeAllListeners('exit');
  };
  const sfuStop = () => { if (sfu) { sfu.proc.kill('SIGKILL'); sfu = null; } };
  await sfuStart();
  const cs = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8',
    '--sfu-secret-file', path.join(tmp, 'sfu-secret'), '--sfu-control', `http://127.0.0.1:${sfuHttp}/v1`], (o) => /127\.0\.0\.1:(\d+)/.exec(o));
  const webs = [];
  for (let i = 0; i < 3; i++) webs.push(await start(+cs.m[1], sfuHttp, `198.51.100.${i + 1}`));
  const web = { log: { get api() { return [].concat(...webs.map((w) => w.log.api)); }, get sfu() { return [].concat(...webs.map((w) => w.log.sfu || [])); } } };
  dbgWeb = web;
  const baseOf = (i) => `http://127.0.0.1:${webs[i].port}/call/`;
  const api = `http://127.0.0.1:${webs[2].port}/call/api/v1`;
  const status = (P) => txt(P, '#g-call-status');
  const run = async (label, comesBack) => {
    console.log(label);
    const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
    const H = await newPage(await browserFor(0));
    await H.goto(baseOf(0) + '#g1.' + b64u(s) + '.h'); await H.fill('#g-name', 'Quorvantha'); await H.click('#g-start');
    await until(async () => web.log.api.find((x) => x.req && x.req.op === 'group.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'created');
    const G = await newPage(await browserFor(1));
    await G.goto(baseOf(1) + '#g1.' + b64u(s)); await G.fill('#g-name', 'Belzinora'); await G.click('#g-start');
    await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock');
    await H.click('#g-lobby li .g-admit');
    const O = osyr(api, s, { tone: FREQ[2], name: 'Tremulix' });
    await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'osyr knock');
    await H.click('#g-lobby li .g-admit');
    const pages = [[H, 0], [G, 1]];
    await sameCode(pages, 'host, a page guest and OSYR');
    await until(async () => (await status(H)) === en.g_connected && (await status(G)) === en.g_connected, 30000, 'in call');
    await O.wait('guard', 30000);
    await hearsAll(pages, 'before the drop');
    await osyrHears(O, [FREQ[0], FREQ[1]], 'before the drop');
    const code = await codeOf(H);
    const joins0 = web.log.sfu.filter((x) => /"op": ?"join"/.test(x.req)).length;
    sfuStop();
    let t0 = Date.now();
    await until(async () => (await status(H)) === en.g_reconnecting && (await status(G)) === en.g_reconnecting && O.ev.some((e) => e.ev === 'reconnecting' && e.data === true), 20000, 'reconnecting');
    ok(true, `both pages say "${en.g_reconnecting}" and OSYR says reconnecting (${((Date.now() - t0) / 1000).toFixed(1)} s after the forwarder stopped)`);
    if (comesBack) {
      await sleep(Math.max(0, 5000 - (Date.now() - t0)));
      await sfuStart();
      t0 = Date.now();
      await until(async () => (await status(H)) === en.g_connected && (await status(G)) === en.g_connected && O.ev.some((e) => e.ev === 'reconnecting' && e.data === false), 40000, 'back').catch(async (e) => {
        console.log('    status', await status(H).catch(() => '?'), '|', await status(G).catch(() => '?'), '| ended', await txt(H, '#ended').catch(() => ''), await txt(H, '#error').catch(() => ''));
        console.log('    osyr', JSON.stringify(O.ev.filter((x) => x.ev !== 'stats').slice(-8)).slice(0, 900));
        console.log('    sfu', JSON.stringify(web.log.sfu.map((x) => [x.status, x.res.slice(0, 60)])));
        console.log('    api', JSON.stringify(web.log.api.filter((x) => x.req && x.req.op === 'group.sfu').map((x) => [x.req.slot, x.res && x.res.r])));
        console.log('    errs', H.errs, G.errs);
        throw e;
      });
      ok(true, `everyone back in the call ${((Date.now() - t0) / 1000).toFixed(1)} s after the forwarder came back`);
      const old = new Set(web.log.sfu.slice(0, joins0).filter((x) => /"op": ?"join"/.test(x.req)).map((y) => JSON.parse(y.req).ticket));
      const joins = web.log.sfu.filter((x) => /"op": ?"join"/.test(x.req)).slice(joins0);
      ok(joins.length >= 3 && joins.every((x) => !old.has(JSON.parse(x.req).ticket)), `every member rejoined with a fresh ticket (${joins.length} joins)`);
      ok(await codeOf(H) === code && await codeOf(G) === code, 'the same group code (same epoch and keys)');
      await hearsAll(pages, 'after the drop');
      await osyrHears(O, [FREQ[0], FREQ[1]], 'after the drop');
      const fr = await Promise.all(pages.map(([P]) => txt(P, '#frames')));
      ok(fr.every((x) => num(x, 'dropped') === 0), 'no frame dropped on either page (the counters went on): ' + fr.join(' | '));
      O.stdin.write(JSON.stringify({ op: 'hangup' }) + '\n');
      await O.wait('exit', 20000);
      ok(O.last('exit') === 'hangup', 'OSYR leaves normally (' + O.last('exit') + ')');
    } else {
      t0 = Date.now();
      await until(async () => (await shown(H, '#ended')) && (await shown(G, '#ended')) && O.last('exit'), 80000, 'all ended');
      const secs = (Date.now() - t0) / 1000;
      ok((await txt(H, '#ended')) === en.lost && (await txt(G, '#ended')) === en.lost, `both pages: "${en.lost}" (${secs.toFixed(0)} s)`);
      ok(O.last('exit') === 'lost', 'OSYR ends with lost (' + O.last('exit') + ')');
      ok(!(await shown(H, '#error')) && !(await shown(G, '#error')), 'no error shown');
      await sfuStart();
    }
    ok(H.errs.length === 0 && G.errs.length === 0, 'no page errors ' + (H.errs[0] || G.errs[0] || ''));
    await H.context().close(); await G.context().close();
  };
  // 3. the mesh (a call server without a forwarder): the relay stops and comes back on the same port
  const mesh = async () => {
    console.log('3. mesh through the relay: the relay stops and comes back 5 s later');
    const secret = crypto.randomBytes(40).toString('hex');
    fs.writeFileSync(path.join(tmp, 'turn-secret'), secret + '\n');
    let turn = await coturn(secret);
    const tport = turn.port;
    const cs2 = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8',
      '--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', `turn:127.0.0.1:${tport}?transport=udp`], (o) => /127\.0\.0\.1:(\d+)/.exec(o));
    const w2 = [await start(+cs2.m[1], 0, '198.51.100.21'), await start(+cs2.m[1], 0, '198.51.100.22')];
    webs.push(...w2);
    const s = crypto.randomBytes(32);
    const H = await newPage(await browserFor(0)), G = await newPage(await browserFor(1));
    await H.goto(`http://127.0.0.1:${w2[0].port}/call/#g1.` + b64u(s) + '.h'); await H.fill('#g-name', 'Quorvantha'); await H.click('#g-start');
    await sleep(1500);
    await G.goto(`http://127.0.0.1:${w2[1].port}/call/#g1.` + b64u(s)); await G.fill('#g-name', 'Belzinora'); await G.click('#g-start');
    await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock');
    await H.click('#g-lobby li .g-admit');
    const pages = [[H, 0], [G, 1]];
    await sameCode(pages, 'mesh');
    await until(async () => (await status(H)) === en.g_connected && (await status(G)) === en.g_connected, 30000, 'in call');
    await hearsAll(pages, 'mesh before the drop');
    const code = await codeOf(H);
    turn.proc.removeAllListeners('exit');
    turn.proc.kill('SIGKILL');
    let t0 = Date.now();
    await until(async () => (await status(H)) === en.g_reconnecting || (await status(G)) === en.g_reconnecting, 30000, 'mesh reconnecting').catch(async (e) => { console.log('    pcs', JSON.stringify(await Promise.all([H, G].map((P) => P.evaluate(() => window.__pcs.map((c) => [c.connectionState, c.iceConnectionState])))))); throw e; });
    ok(true, `"${en.g_reconnecting}" (${((Date.now() - t0) / 1000).toFixed(1)} s after the relay stopped)`);
    await sleep(Math.max(0, 5000 - (Date.now() - t0)));
    const lo = 40000 + Math.floor(Math.random() * 9000);
    turn = await child('turnserver', ['-n', '--listening-ip=127.0.0.1', '--relay-ip=127.0.0.1', `--listening-port=${tport}`,
      `--min-port=${lo}`, `--max-port=${lo + 200}`, '--use-auth-secret', `--static-auth-secret=${secret}`, '--realm=osyr-test',
      '--allow-loopback-peers', '--no-cli', '--no-tls', '--no-dtls', '--log-file=stdout', '--simple-log', '--no-tcp-relay',
      `--pidfile=${path.join(tmp, 'turn2.pid')}`], (o) => /Relay ports initialization done/.test(o));
    turn.proc.removeAllListeners('exit');
    t0 = Date.now();
    await until(async () => (await status(H)) === en.g_connected && (await status(G)) === en.g_connected, 45000, 'mesh back').catch(async (e) => {
      console.log('    status', await status(H).catch(() => '?'), '|', await status(G).catch(() => '?'), await txt(H, '#ended').catch(() => ''), await txt(H, '#error').catch(() => ''));
      throw e;
    });
    ok(true, `both pages back in the call ${((Date.now() - t0) / 1000).toFixed(1)} s after the relay came back`);
    ok(await codeOf(H) === code && await codeOf(G) === code, 'mesh: the same group code (same epoch and keys)');
    await hearsAll(pages, 'mesh after the drop');
    const fr = await Promise.all(pages.map(([P]) => txt(P, '#frames')));
    ok(fr.every((x) => num(x, 'dropped') === 0), 'mesh: no frame dropped (the counters went on): ' + fr.join(' | '));
    ok(H.errs.length === 0 && G.errs.length === 0, 'no page errors ' + (H.errs[0] || G.errs[0] || ''));
    await H.context().close(); await G.context().close();
    turn.proc.kill('SIGKILL');
  };
  try {
    if (process.env.ONLY === 'mesh') { await mesh(); throw null; }
    await run('1. the forwarder stops and comes back 5 s later', true);
    await run('2. the forwarder never comes back (45 s window)', false);
    await mesh();
  } catch (e) { if (e !== null) { console.log('ERROR', e); fails++; } }
  finally {
    for (const b of browsers) await b.close().catch(() => {});
    for (const w of webs) w.close();
    sfuStop();
    for (const c of children) { try { c.kill('SIGTERM'); } catch (e) { /* gone */ } }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})();
