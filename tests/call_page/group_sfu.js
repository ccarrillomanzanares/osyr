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
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callsfu-'));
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

const spy = `(() => {
  window.__pcs = []; window.__cfg = []; window.__workers = [];
  const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { window.__cfg.push(JSON.parse(JSON.stringify(a[0] || {}))); const p = new O(...a); window.__pcs.push(p); return p; };
  window.RTCPeerConnection.prototype = O.prototype;
})();`;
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
const live = (P) => P.evaluate(async () => {
  const o = [];
  for (const [i, pc] of window.__pcs.entries()) {
    if (pc.connectionState === 'closed') continue;
    const c = [];
    for (const x of (await pc.getStats()).values()) if (x.type === 'remote-candidate') c.push([x.candidateType, x.address || x.ip, x.port]);
    o.push({ cfg: window.__cfg[i], state: pc.connectionState, sdp: (pc.localDescription || {}).sdp || '', rsdp: (pc.remoteDescription || {}).sdp || '', cands: c,
      tr: pc.getTransceivers().filter((t) => t.receiver.track.kind === 'audio').map((t) => t.currentDirection),
      vtr: pc.getTransceivers().filter((t) => t.receiver.track.kind === 'video').map((t) => t.currentDirection) });
  }
  return o;
});

async function newPage(browser, init) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.viol = []; page.errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) page.viol.push(m.text()); if (process.env.DBG) console.log('   [console]', m.text()); });
  page.on('pageerror', (e) => page.errs.push(String(e)));
  for (const sc of init || []) await page.addInitScript(sc);
  return page;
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

const browsers = [];
let dbgWeb = null;
async function browserFor(i) {
  const b = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wavs[i]}`, '--autoplay-policy=no-user-gesture-required'] });
  browsers.push(b);
  return b;
}

(async () => {
  const secret = crypto.randomBytes(40).toString('hex');
  fs.writeFileSync(path.join(tmp, 'turn-secret'), secret + '\n');
  const sfuSecret = crypto.randomBytes(48).toString('hex');
  fs.writeFileSync(path.join(tmp, 'sfu-secret'), sfuSecret + '\n');
  const turn = await coturn(secret);
  const turnUrl = `turn:127.0.0.1:${turn.port}?transport=udp`;
  const sfuHttp = await freePort(), sfuUdp = await freePort(true), capFile = path.join(tmp, 'capture.jsonl');
  const sfu = await child(sfuBinary(), ['--secret-file', path.join(tmp, 'sfu-secret'), '--listen', `127.0.0.1:${sfuHttp}`, '--udp-ip', '127.0.0.1',
    '--ports', `${sfuUdp}-${sfuUdp}`, '--loopback', '--capture', capFile, '--stats-every', '2s'], (o) => /RAM only/.test(o));
  const cs = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8',
    '--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', turnUrl,
    '--sfu-secret-file', path.join(tmp, 'sfu-secret'), '--sfu-control', `http://127.0.0.1:${sfuHttp}/v1`], (o) => /127\.0\.0\.1:(\d+)/.exec(o));
  // one page server per page, each a different visitor for the call server's per-visitor limits (8 people from
  // 8 places, as in a real call); one log for all of them
  const webs = [];
  for (let i = 0; i < FREQ.length; i++) webs.push(await start(+cs.m[1], sfuHttp, `198.51.100.${i + 1}`));
  const web = { log: { get api() { return [].concat(...webs.map((w) => w.log.api)); }, get sfu() { return [].concat(...webs.map((w) => w.log.sfu || [])); } },
    close: () => webs.forEach((w) => w.close()) };
  const baseOf = (i) => `http://127.0.0.1:${webs[i].port}/call/`;
  dbgWeb = web;
  const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
  const names = ['Quorvantha', 'Belzinora', 'Tremulix', 'Oskaverd', 'Pelunadi', 'Vostrikel', 'Zumbaret', 'Ixolende', 'Galtherun'];
  const pages = [];
  try {
    console.log('host and three guests: the forwarder from the start');
    const H = await newPage(await browserFor(0), [spy]);
    await H.goto(baseOf(0) + '#g1.' + b64u(s) + '.h');
    await H.fill('#g-name', names[0]); await H.click('#g-start');
    const cr = await until(async () => web.log.api.find((x) => x.req && x.req.op === 'group.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'created');
    ok(cr.res.sfu === true && cr.req.max === 8, 'the host makes a group of up to 8 (the server has a forwarder)');
    const probe = web.log.api.find((x) => x.req && x.req.op === 'group.sfu' && x.req.room === room);
    ok(probe && probe.res && probe.res.r === 'gone' && web.log.api.indexOf(probe) < web.log.api.indexOf(cr) && cr.req.topology === 'sfu',
      'the host asked whether there is a forwarder ("gone": yes) and made the group "sfu" (decision of 11 Dec 2026)');
    pages.push([H, 0]);
    const join = async (i) => {
      const P = await newPage(await browserFor(i), [spy]);
      await P.goto(baseOf(i) + '#g1.' + b64u(s));
      await P.fill('#g-name', names[i]); await P.click('#g-start');
      await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock ' + i);
      await H.click('#g-lobby li .g-admit');
      pages.push([P, i]);
      return P;
    };
    for (let i = 1; i <= 3; i++) await join(i);
    await sameCode(pages, '4 members');
    await until(async () => (await Promise.all(pages.map(([P]) => live(P)))).every((x) => x.length === 1 && x[0].state === 'connected'), 30000, 'all on the forwarder');
    await hearsAll(pages, '4 members, forwarder');
    const l4 = await Promise.all(pages.map(([P]) => live(P)));
    ok(l4.every((x) => x.length === 1 && !x[0].cfg.iceTransportPolicy), 'with 4: ONE forwarder connection each (no relay)');
    const cfgs = await Promise.all(pages.map(([P]) => P.evaluate(() => window.__cfg)));
    ok(cfgs.every((c) => c.length === 1 && !c[0].iceTransportPolicy), 'no page ever opened a mesh (relayed) connection');

    console.log('the fifth join: still the forwarder');
    await join(4);
    await sameCode(pages, '5 members');
    await until(async () => (await Promise.all(pages.map(([P]) => live(P)))).every((x) => x.length === 1 && x[0].state === 'connected'), 30000, 'all on the forwarder');
    await hearsAll(pages, '5 members, forwarder');
    console.log('up to eight');
    for (let i = 5; i <= 7; i++) { await join(i); await sameCode(pages, `${i + 1} members`); }
    await hearsAll(pages, '8 members');
    const l8 = await Promise.all(pages.map(([P]) => live(P)));
    ok(l8.every((x) => x.length === 1), 'each page has ONE connection open, to the forwarder');
    ok(l8.every((x) => !x[0].cfg.iceTransportPolicy && x[0].cfg.iceServers.length === 0), 'the forwarder connection uses no relay (the forwarder is the only address a member sees)');
    ok(l8.every((x) => x[0].cands.length > 0 && x[0].cands.every((c) => c[2] === sfuUdp)), `every remote candidate is the forwarder's port ${sfuUdp} (no member sees another member's address)`);
    ok(l8.every((x) => x[0].tr.filter((d) => d === 'sendonly').length === 1 && x[0].tr.filter((d) => d === 'recvonly').length === 7),
      'one sendonly and 7 recvonly audio transceivers each (fixed positions, no renegotiation)');
    ok(l8.every((x) => x[0].vtr.length === 10 && x[0].vtr.slice(0, 2).every((d) => d === 'sendonly') && x[0].vtr.slice(2).every((d) => d === 'recvonly')),
      'video (V6), fixed for the call: a sendonly camera and screen, 7 camera positions and a screen position');
    ok(l8.every((x) => !/audio-level/.test(x[0].sdp + x[0].rsdp) && !/a=extmap:/.test(x[0].rsdp)), 'no audio-level extension in any SDP; the forwarder\'s answer has no extension at all');
    ok(l8.every((x) => /maxaveragebitrate=24000/.test(x[0].sdp) && /cbr=1/.test(x[0].sdp)), 'Opus 24 kbit/s CBR asked on the forwarder connection');
    const sz = await Promise.all(pages.map(([P]) => frames(P)));
    ok(sz.every((x) => x.sizes === '80'), 'every sealed voice frame is 80 bytes: ' + sz.map((x) => x.sizes).join(' / '));
    ok(sz.every((x) => Object.keys(x.slots).length >= 7), 'every page opened frames from 7 other slots: ' + sz.map((x) => Object.keys(x.slots).length).join(','));

    // what the forwarder itself received
    await sleep(2500);
    const cap = fs.readFileSync(capFile, 'utf8').trim().split('\n').map((l) => JSON.parse(l)).filter((c) => c.kind !== 'video');
    ok(!fs.readFileSync(capFile, 'utf8').includes('"video"'), 'no video packet reached the forwarder (no camera was turned on)');
    const hdrLen = (h) => {   // RFC 9605 header length from its first bytes (callcrypto.parseFrameHeader)
      const b = Buffer.from(h, 'hex'); let o = 1; const f = b[0];
      const kid = (f & 0x80) ? (() => { const n = ((f >> 4) & 7) + 1; let v = 0; for (let i = 0; i < n; i++) v = v * 256 + b[o + i]; o += n; return v; })() : (f >> 4) & 7;
      if (f & 0x08) o += (f & 7) + 1;
      return [o, kid];
    };
    const bodies = new Set(), kidSlots = new Set();
    for (const c of cap) { const [n, kid] = hdrLen(c.head); bodies.add(c.len - n); kidSlots.add(Math.floor(kid / 2 ** 32)); }
    ok(cap.length > 2000 && [...bodies].join() === '80', `the forwarder received ${cap.length} packets: every payload is an SFrame header + 80 sealed bytes (${[...bodies].join(',')})`);
    ok(cap.every((c) => c.ext === false && c.pad === false), 'no RTP header extension (no audio level) and no padding in anything the forwarder received');
    ok([...kidSlots].every((k) => k >= 0 && k <= 7) && kidSlots.size === 8, 'key ids name the 8 members\' slots only: ' + [...kidSlots].sort().join(','));

    console.log('removal');
    const [R] = pages[7];
    await H.click(`#g-members li[data-slot="7"] .g-remove`);
    await until(async () => shown(R, '#ended'), 20000, 'removed page told');
    const rest = pages.slice(0, 7);
    await sameCode(rest, 'after the removal');
    await until(async () => (await R.evaluate(() => window.__pcs.filter((p) => p.connectionState !== 'closed' && p.connectionState !== 'failed').length)) === 0, 30000, 'removed page off the forwarder');
    ok(true, 'the removed page\'s forwarder connection ended');
    await sleep(2500);
    ok(/"kicks":[1-9]/.test(sfu.proc.out), 'the call server kicked the removed slot out of the forwarder');
    await hearsAll(rest, 'after the removal (7)');

    console.log('a late joiner of a group already on the forwarder');
    pages.pop();
    const L = await join(8);
    await sameCode(pages, 'late joiner');
    const lj = await live(L);
    ok(lj.length === 1 && !lj[0].cfg.iceTransportPolicy && (await L.evaluate(() => window.__cfg.length)) === 1, 'the late joiner went straight to the forwarder (never a mesh connection)');
    await hearsAll(pages, 'late joiner, 8 members');

    // what the call server and the forwarder saw
    const mine = web.log.api.filter((x) => x.req && x.req.room === room);
    const traffic = mine.map((x) => x.raw + JSON.stringify(x.res)).join('\n');
    ok(!/v=0|a=fingerprint|candidate|ice-ufrag|m=audio/.test(traffic), 'the call server saw no SDP');
    ok(names.every((n) => !traffic.includes(n)), 'no name reached the call server');
    const sfuReq = (web.log.sfu || []).map((x) => JSON.parse(x.req));
    ok(sfuReq.length >= 9 && sfuReq.every((q) => q.op === 'join' && !JSON.stringify(q).includes(room) && names.every((n) => !q.sdp.includes(n))), `${sfuReq.length} joins at the forwarder: an offer and a ticket, no room id, no name`);
    for (const [P] of pages) ok(P.viol.length === 0 && P.errs.length === 0, 'no CSP violation or page error ' + (P.viol[0] || P.errs[0] || ''));
    const slog = sfu.proc.out.split('\n').slice(1).join('\n');
    ok(/stats/.test(slog) && !slog.includes('127.0.0.1') && !slog.includes(room) && !/[0-9a-f]{32}/.test(slog), 'the forwarder\'s log: counters only');
    for (const [P] of pages) await P.context().close();

    if (!fs.existsSync(HELPER)) { fails++; console.log('  FAIL no helper at ' + HELPER + ' (scripts/call-rtc-hostbuild.sh)'); } else {
      console.log('OSYR with pages: a page hosts, OSYR goes straight to the forwarder');
      const s2 = crypto.randomBytes(32);
      const Q = await newPage(await browserFor(0), [spy]);
      await Q.goto(baseOf(0) + '#g1.' + b64u(s2) + '.h');
      await Q.fill('#g-name', 'Tamsk'); await Q.click('#g-start');
      await until(() => shown(Q, '#view-gcall'), 30000, 'host screen');
      const admitNext = async () => { await until(async () => (await Q.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock'); await Q.click('#g-lobby li .g-admit'); };
      const pg = [[Q, 0]];
      const pageJoin = async (i, name) => {
        const P = await newPage(await browserFor(i), [spy]);
        await P.goto(baseOf(i) + '#g1.' + b64u(s2)); await P.fill('#g-name', name); await P.click('#g-start');
        await admitNext(); pg.push([P, i]); return P;
      };
      await pageJoin(1, 'Bexol'); await pageJoin(2, 'Corvane');
      const O1 = osyr(`http://127.0.0.1:${webs[4].port}/call/api/v1`, s2, { tone: FREQ[4], name: 'Umbrel' });
      await admitNext(); await O1.wait('joined', 30000);
      await sameCode(pg, '3 pages + OSYR');
      await O1.wait('code', 60000);
      await O1.wait('stats', 60000, (st) => st.conns && Object.keys(st.conns).join() === '65536' && st.conns['65536'].s === 'connected' && st.conns['65536'].opened > 50);
      ok(true, 'OSYR joined ONE forwarder connection (the helper\'s "sfu" op, never a mesh one), and opens frames on it');
      await pageJoin(3, 'Drevak');   // the 5th member
      const [, eB] = await sameCode(pg, '4 pages + OSYR');
      const O2 = osyr(`http://127.0.0.1:${webs[5].port}/call/api/v1`, s2, { tone: FREQ[5], name: 'Vexmor' });
      await admitNext(); await O2.wait('joined', 30000);
      await until(async () => (await epochOf(Q)) > eB, 60000, 'the epoch with the second OSYR');
      const [cB, eB2] = await sameCode(pg, '4 pages + 2 OSYR');
      const c1 = await O2.wait('code', 60000, (d) => d.epoch === eB2);
      const c0 = await O1.wait('code', 60000, (d) => d.epoch === eB2);
      const EMO = JSON.parse(fs.readFileSync(path.join(ROOT, 'board/osyr/rootfs-overlay/usr/share/osyr/call/i18n.json'), 'utf8')).emoji;
      ok([c0, c1].every((c) => c.code.map((i) => EMO[i].g).join('') === cB), `both OSYR members show the pages' code ${cB} (epoch ${eB2})`);
      await O2.wait('stats', 60000, (st) => st.conns && Object.keys(st.conns).join() === '65536' && st.conns['65536'].opened > 50);
      ok(true, 'the second OSYR, joining a group already on the forwarder, went straight to it');
      const want = (me) => [0, 1, 2, 3, 4, 5].filter((k) => k !== me).map((k) => FREQ[k]);
      await osyrHears(O1, want(4), '6 members');
      await osyrHears(O2, want(5), '6 members');
      const tonesOnly = pg.concat([[null, 4], [null, 5]]);
      let all = true;
      for (const [P, me] of pg) {
        const w = tonesOnly.filter(([, k]) => k !== me).map(([, k]) => FREQ[k]);
        let got = [];
        const good = () => w.every((f) => got.some((g) => Math.abs(g - f) <= 20));
        for (let i = 0; i < 8 && !good(); i++) { got = await peaks(P); if (!good()) await sleep(1000); }
        if (!good()) console.log('    tone', FREQ[me], 'hears', JSON.stringify(got), 'wants', JSON.stringify(w));
        all = all && good();
      }
      ok(all, '6 members: every page hears every page and both OSYR members (FFT)');
      const st = O1.last('stats'), st2 = O2.last('stats');
      ok([st, st2].every((x) => x.conns['65536'].rtp_ext === 0 && x.sealed_body[0] === 80 && x.sealed_body[1] === 80),
        'OSYR\'s forwarder connection: no RTP header extension arrives, every frame it seals is 80 bytes');
      ok(Object.keys(st.slots).length >= 5, 'OSYR opened frames from 5 other slots: ' + Object.keys(st.slots).join(','));
      ok(c1 && c1.code && c1.code.length === 4, 'OSYR shows the group code too');
      for (const [P] of pg) await P.context().close();
      for (const O of [O1, O2]) O.stdin.write(JSON.stringify({ op: 'hangup' }) + '\n');
      await sleep(1000);
    }
  } catch (e) {
    fails++; console.log('ERROR', e);
  } finally {
    for (const b of browsers) await b.close().catch(() => {});
    web.close();
    for (const p of children) { p.removeAllListeners('exit'); p.kill('SIGTERM'); }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); for (const p of children) { try { p.kill('SIGTERM'); } catch (x) { /* gone */ } } process.exit(2); });
