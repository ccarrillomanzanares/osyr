'use strict';
// Group video through the forwarder (docs/VIDEO-CALLS-PLAN.md V6; group.js, group-sfu.js, group-worker.js) in headless
// Chromium: the REAL page, the REAL call server (scripts/call-server.py with a forwarder secret) and the REAL
// forwarder (sfu/, built here with Go or given as SFU_BIN) with its test capture on. One browser per member, each
// with its own fake camera (a y4m of one flat colour) and fake screen.
// Checks: nothing is sent and no button works before a press; three members turn their cameras on and each page shows
// the other two cameras in tiles named after the member, in the right colour; "your camera is on" on the own screen
// and "camera on" next to the member in every roster; frames sealed and opened, none dropped, every sealed frame on a
// size bucket; a late fourth member gets everyone's picture (a new epoch: new video keys) and the others go on seeing
// each other; one share at a time: two members press Share at the same moment, the forwarder passes one, the other
// page gives up with "<name> is already sharing" and the third sees the winner's screen; while one shares, the
// others' Share buttons say who shares; a share stopped frees the button; camera off removes the tile on the other
// pages and stops the frames; the forwarder's capture: every video payload it received starts with a VP8 descriptor
// and, on a frame start, the synthetic prefix followed by a group-video SFrame header (key id: track 1 or 2, a member's
// slot), no header extension, so it only ever saw sealed frames; the call server saw no SDP and no name; no CSP
// violation; no page error; the guard: a member whose video transform is a stub gets "video cannot be private", its
// camera goes off, its voice call goes on and nobody shows a picture from it. (Mesh groups get no buttons:
// tests/call_page/group.js.)
// Usage: NODE_PATH=<dir with playwright> node tests/call_page/group_video.js   (python3, turnserver, go or SFU_BIN)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'), net = require('net');
const { spawn, spawnSync } = require('child_process');
const { chromium } = require('playwright');
const { start } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callgvideo-'));
let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(250); }
}
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden).catch(() => false);

function tone(file, hz) {
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * hz * i / 48000)), 44 + i * 2);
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
const COLOURS = [[200, 30, 30], [30, 40, 200], [30, 170, 40], [210, 200, 40]];   // red, blue, green, yellow
const FREQ = [400, 600, 800, 1000];
COLOURS.forEach((c, i) => { y4m(path.join(tmp, `c${i}.y4m`), c); tone(path.join(tmp, `t${i}.wav`), FREQ[i]); });
const BUCKETS = []; for (let i = 0; i < 90; i++) BUCKETS.push([256, 288, 336, 368, 416, 464][i % 6] * 2 ** Math.floor(i / 6));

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
function freePort(udpOnly) {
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
  const go = process.env.GO || 'go';
  const r = spawnSync(go, ['build', '-o', out, '.'], { cwd: path.join(ROOT, 'sfu'), encoding: 'utf8', env: Object.assign({ GOTOOLCHAIN: 'local' }, process.env) });
  if (r.status !== 0) throw new Error('cannot build osyr-sfu (go on PATH, GO, or SFU_BIN): ' + (r.stderr || r.error));
  return out;
}

const browsers = [];
async function browserFor(i) {
  const b = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${path.join(tmp, `t${i}.wav`)}`,
    `--use-file-for-fake-video-capture=${path.join(tmp, `c${i}.y4m`)}`, '--auto-select-desktop-capture-source=Entire screen',
    '--autoplay-policy=no-user-gesture-required'] });
  browsers.push(b);
  return b;
}
async function newPage(browser) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone', 'camera'] });
  const page = await ctx.newPage();
  page.viol = []; page.errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) page.viol.push(m.text()); if (process.env.DBG) console.log('   [console]', m.text()); });
  page.on('pageerror', (e) => page.errs.push(String(e)));
  return page;
}
// The mean colour of the tile whose caption starts with `who` and whose id starts with `kind` ('cam-', 'screen-', 'self-')
const tileColour = (p, kind, who) => p.evaluate(([kind, who]) => {
  const f = [...document.querySelectorAll('#g-tiles figure')].find((x) => x.dataset.tile.startsWith(kind) && x.querySelector('figcaption').textContent.startsWith(who));
  const v = f && f.querySelector('video');
  if (!v || !v.videoWidth) return null;
  const c = document.createElement('canvas'); c.width = 32; c.height = 18;
  const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(v, 0, 0, 32, 18);
  const d = g.getImageData(0, 0, 32, 18).data; const m = [0, 0, 0];
  for (let i = 0; i < d.length; i += 4) { m[0] += d[i]; m[1] += d[i + 1]; m[2] += d[i + 2]; }
  return m.map((x) => Math.round(x / (d.length / 4)));
}, [kind, who]);
const tiles = (p) => p.$$eval('#g-tiles figure', (a) => a.map((f) => f.dataset.tile + '|' + f.querySelector('figcaption').textContent));
const near = (c, want) => c && c.every((x, i) => Math.abs(x - want[i]) < 45);
const vstats = (p) => p.evaluate(() => {
  const e = document.getElementById('vframes'); const m = /sent (\d+), opened (\d+), dropped (\d+)/.exec(e.textContent) || [0, 0, 0, 0];
  return { sent: +m[1], opened: +m[2], dropped: +m[3], sizes: (e.dataset.sizes || '').split(',').filter(Boolean).map(Number), vslots: JSON.parse(e.dataset.vslots || '{}') };
});
const inboundVideo = (p) => p.evaluate(async () => { let n = 0; for (const pc of window.__pcs || []) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'video') n += r.framesDecoded || 0; return n; });
// Test only: the video transforms of a page are a stub (frames pass untouched, never reach the worker), the voice's are real.
const stubVideo = `(() => { const T = window.RTCRtpScriptTransform; window.RTCRtpScriptTransform = function (w, o) { return new T(o && o.track ? new Worker('passthrough-worker.js') : w, o); }; })();`;
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;

// RFC 7741 descriptor length, S bit and PID (as sfu/video.go vp8Desc)
function vp8Desc(p) {
  const b = p[0]; let n = 1;
  if (b & 0x80) { const x = p[1]; n = 2; if (x & 0x80) { if (p[n] & 0x80) n++; n++; } if (x & 0x40) n++; if (x & 0x30) n++; }
  return { n, start: !!(b & 0x10), pid: b & 7 };
}
const PREFIX_KEY = '1000009d012a80026801', PREFIX_DELTA = '110000';

(async () => {
  const secret = crypto.randomBytes(40).toString('hex');
  fs.writeFileSync(path.join(tmp, 'turn-secret'), secret + '\n');
  fs.writeFileSync(path.join(tmp, 'sfu-secret'), crypto.randomBytes(48).toString('hex') + '\n');
  const turn = await coturn(secret);
  const sfuHttp = await freePort(), sfuUdp = await freePort(true), capFile = path.join(tmp, 'capture.jsonl');
  const sfu = await child(sfuBinary(), ['--secret-file', path.join(tmp, 'sfu-secret'), '--listen', `127.0.0.1:${sfuHttp}`, '--udp-ip', '127.0.0.1',
    '--ports', `${sfuUdp}-${sfuUdp}`, '--loopback', '--capture', capFile, '--stats-every', '2s'], (o) => /RAM only/.test(o));
  const cs = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8',
    '--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', `turn:127.0.0.1:${turn.port}?transport=udp`,
    '--sfu-secret-file', path.join(tmp, 'sfu-secret'), '--sfu-control', `http://127.0.0.1:${sfuHttp}/v1`], (o) => /127\.0\.0\.1:(\d+)/.exec(o));
  const webs = [];
  for (let i = 0; i < 4; i++) webs.push(await start(+cs.m[1], sfuHttp, `198.51.100.${i + 1}`));
  const apiLog = () => [].concat(...webs.map((w) => w.log.api));
  const baseOf = (i) => `http://127.0.0.1:${webs[i].port}/call/`;
  const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
  const names = ['Quorvantha', 'Belzinora', 'Tremulix', 'Oskaverd'];
  const P = [];
  try {
    console.log('three members on the forwarder');
    const H = await newPage(await browserFor(0)); await H.addInitScript(spy);
    await H.goto(baseOf(0) + '#g1.' + b64u(s) + '.h');
    await H.fill('#g-name', names[0]); await H.click('#g-start');
    await until(async () => apiLog().find((x) => x.req && x.req.op === 'group.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'created');
    P.push(H);
    const join = async (i) => {
      const Q = await newPage(await browserFor(i)); await Q.addInitScript(spy);
      await Q.goto(baseOf(i) + '#g1.' + b64u(s));
      await Q.fill('#g-name', names[i]); await Q.click('#g-start');
      await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock ' + i);
      await H.click('#g-lobby li .g-admit');
      P.push(Q);
      return Q;
    };
    await join(1); await join(2);
    const three = P.slice();
    await until(async () => (await Promise.all(three.map((Q) => shown(Q, '#g-video-controls')))).every(Boolean), 60000, 'video buttons');
    ok(true, 'camera and share buttons on every page once on the forwarder with keys');
    ok((await Promise.all(three.map((Q) => shown(Q, '#g-v-live')))).every((x) => !x) && (await Promise.all(three.map(tiles))).every((x) => !x.length),
      'every call starts with every camera off and nothing shared (no notice, no tile)');
    await sleep(1000);
    ok((await Promise.all(three.map(inboundVideo))).every((n) => n === 0), 'no video frame decoded anywhere before a press');

    console.log('cameras on');
    for (const Q of three) await Q.click('#g-cam');
    const seesAll = async (pages, label) => {
      let good = true;
      for (const Q of pages) {
        const me = P.indexOf(Q);
        for (const R of pages) {
          if (R === Q) continue;
          const k = P.indexOf(R);
          try { await until(async () => near(await tileColour(Q, 'cam-', names[k]), COLOURS[k]), 25000, `${names[me]} sees ${names[k]}`); } catch (e) {
            good = false; console.log('    ', names[me], 'does not see', names[k], JSON.stringify(await tileColour(Q, 'cam-', names[k])), JSON.stringify(await tiles(Q)));
          }
        }
      }
      ok(good, `${label}: every page shows every other member's camera in a tile named after them, in their own colour`);
    };
    await seesAll(three, '3 members');
    ok((await Promise.all(three.map((Q) => txt(Q, '#g-v-live')))).every((x) => /camera is on: everyone/.test(x)), 'every page: "your camera is on" shown');
    ok((await Promise.all(three.map((Q, i) => tileColour(Q, 'self-cam', '').then((c) => near(c, COLOURS[i]))))).every(Boolean), 'every page: own preview shown');
    ok((await Promise.all(three.map((Q) => txt(Q, '#g-members')))).every((x) => (x.match(/camera on/g) || []).length === 3), 'every roster says "camera on" for the three members');
    await sleep(3000);
    const st3 = await Promise.all(three.map(vstats));
    console.log('   ', JSON.stringify(st3.map((x) => [x.sent, x.opened, x.dropped, x.vslots])));
    ok(st3.every((x) => x.sent > 20 && x.opened > 30), 'video frames sealed and opened on every page');
    ok(st3.every((x) => x.dropped === 0), 'no video frame dropped: ' + st3.map((x) => x.dropped).join(','));
    ok(st3.every((x) => Object.keys(x.vslots).length === 2 && Object.values(x.vslots).every((v) => v[1] > 10)), 'each page opened camera frames from both other slots');
    ok(st3.every((x) => x.sizes.length && x.sizes.every((n) => BUCKETS.includes(n))), 'every sealed video frame padded to a size bucket (' + [...new Set([].concat(...st3.map((x) => x.sizes)))].sort((a, b) => a - b).slice(0, 10).join(',') + ')');

    console.log('a late joiner (a new epoch: new video keys)');
    const D = await join(3);
    await until(async () => shown(D, '#g-video-controls'), 60000, 'D buttons');
    try {
      await until(async () => (await Promise.all([0, 1, 2].map((k) => tileColour(D, 'cam-', names[k])))).every((c, k) => near(c, COLOURS[k])), 30000, 'D sees the three');
      ok(true, 'the late joiner sees the three cameras, each in its colour');
    } catch (e) { ok(false, 'the late joiner sees the three cameras: ' + JSON.stringify(await tiles(D))); }
    const before = await Promise.all(three.map(vstats));
    await sleep(3000);
    const after = await Promise.all(three.map(vstats));
    ok(after.every((x, i) => x.opened - before[i].opened > 40), 'after the new epoch the three go on opening each other\'s frames');
    ok(!(await D.$('#g-tiles figure[data-tile^="cam-"] figcaption')) || !(await tiles(D)).some((x) => x.includes(names[3])), 'nobody shows the late joiner\'s camera (it is off)');
    ok((await Promise.all(three.map(tiles))).every((x) => !x.some((y) => y.includes(names[3]))), 'the others show no tile for the late joiner (its camera is off)');

    console.log('one share at a time');
    const [A, B, C] = three;
    await Promise.all([A.click('#g-vshare'), B.click('#g-vshare')]);
    let winner = null, loser = null;
    try {
      await until(async () => {
        const [a, b] = [await txt(A, '#g-vwarn').catch(() => ''), await txt(B, '#g-vwarn').catch(() => '')];
        const [sa, sb] = [await shown(A, '#g-vwarn'), await shown(B, '#g-vwarn')];
        if (sa && /already sharing/.test(a)) { winner = B; loser = A; } else if (sb && /already sharing/.test(b)) { winner = A; loser = B; }
        return winner;
      }, 25000, 'one gives up');
    } catch (e) {
      console.log('    A', await txt(A, '#g-v-live'), '|', await txt(A, '#g-vwarn'), '| B', await txt(B, '#g-v-live'), '|', await txt(B, '#g-vwarn'));
    }
    if (winner) {
      const w = P.indexOf(winner), l = P.indexOf(loser);
      ok(new RegExp(names[w] + ' is already sharing').test(await txt(loser, '#g-vwarn')), `two pressed Share at once: the forwarder passed ${names[w]}'s, ${names[l]}'s page gave up ("${await txt(loser, '#g-vwarn')}")`);
      ok(/You are sharing/.test(await txt(winner, '#g-v-live')) && !/You are sharing/.test(await txt(loser, '#g-v-live')), 'only the winner says "you are sharing"');
      await until(async () => (await tileColour(C, 'screen-', names[w])) !== null, 20000, 'C sees the share');
      ok(true, `the third member sees ${names[w]}'s screen in a tile named after them`);
      await until(async () => /already sharing/.test(await txt(C, '#g-vshare')) && await C.$eval('#g-vshare', (e) => e.disabled), 10000, 'busy button');
      ok(new RegExp(names[w] + ' is already sharing').test(await txt(C, '#g-vshare')), 'the others\' Share button says who shares and is off: ' + await txt(C, '#g-vshare'));
      ok((await txt(C, '#g-members')).includes('is sharing'), 'the roster says who is sharing');
      await winner.click('#g-vshare');   // stop
      await until(async () => !(await C.$('#g-tiles figure[data-tile^="screen-"]')) && !(await C.$eval('#g-vshare', (e) => e.disabled)), 15000, 'share stopped');
      ok(/Share a window/.test(await txt(C, '#g-vshare')), 'a stopped share frees the Share button on the other pages');
    } else ok(false, 'two pressed Share at once: one page gives up with "already sharing"');

    console.log('camera off');
    await A.click('#g-cam');
    await until(async () => (await Promise.all([B, C, D].map(tiles))).every((x) => !x.some((y) => y.startsWith('cam-') && y.includes(names[0]))), 15000, "A's tile gone");
    ok(true, 'camera off: the tile goes from every other page');
    const s0 = (await vstats(A)).sent; await sleep(1500); const s1 = (await vstats(A)).sent;
    ok(s1 - s0 < 3, `camera off: A sends no more video frames (+${s1 - s0} in 1.5 s)`);
    ok(!(await shown(A, '#g-v-live')), 'the own "camera is on" notice goes');
    ok(near(await tileColour(A, 'cam-', names[1]), COLOURS[1]), 'A still sees the others');

    // what the forwarder received
    await sleep(2500);
    const cap = fs.readFileSync(capFile, 'utf8').trim().split('\n').map((l) => JSON.parse(l)).filter((c) => c.kind === 'video' && c.dir === 'in');
    let starts = 0, bad = 0;
    const kinds = new Set(), slots = new Set();
    for (const c of cap) {
      const h = Buffer.from(c.head, 'hex'), d = vp8Desc(h);
      if (!d.start || d.pid !== 0) continue;
      starts++;
      const rest = h.subarray(d.n).toString('hex');
      const pre = rest.startsWith(PREFIX_KEY) ? PREFIX_KEY.length / 2 : rest.startsWith(PREFIX_DELTA) ? PREFIX_DELTA.length / 2 : -1;
      if (pre < 0) { bad++; continue; }
      const f = h[d.n + pre];
      if (f === undefined) continue;   // (the head is cut at 16 bytes: a key frame's SFrame header may be outside it)
      if (!(f & 0x80) || ((f >> 4) & 7) !== 6) { bad++; continue; }   // a 7-byte KID: track * 2^48 + slot * 2^32 + ...
      const kb = h.subarray(d.n + pre + 1, d.n + pre + 8);
      if (kb.length < 3) continue;
      kinds.add(kb[0]); slots.add(kb[1] * 256 + kb[2]);
    }
    ok(cap.length > 300 && starts > 50 && bad === 0, `the forwarder received ${cap.length} video packets (${starts} frame starts): every frame starts with the synthetic VP8 prefix and a group-video SFrame header (${bad} not)`);
    ok([...kinds].every((k) => k === 1 || k === 2) && kinds.has(1) && kinds.has(2) && [...slots].every((x) => x >= 0 && x < 8), `key ids: tracks ${[...kinds]} and member slots ${[...slots]} only`);
    ok(cap.every((c) => c.ext === false && c.pad === false), 'no RTP header extension and no padding on any video packet');

    const mine = apiLog().filter((x) => x.req && x.req.room === room);
    // (sealed blobs are random base64: dropped before the search, or "vp8" turns up by chance; what is in them is sealed)
    const traffic = mine.map((x) => x.raw + JSON.stringify(x.res)).join('\n').replace(/"(blob|a|box|b)":"[A-Za-z0-9+/=_-]{16,}"/g, '"$1":""');
    ok(!/v=0|m=video|VP8|candidate|page\.video/i.test(traffic), 'the call server saw no SDP, no video line and no video state');
    ok(names.every((n) => !traffic.includes(n)), 'no name reached the call server');
    for (const Q of P) ok(Q.viol.length === 0 && Q.errs.length === 0, 'no CSP violation or page error ' + (Q.viol[0] || Q.errs[0] || ''));

    console.log('guard: a member whose video transform is a stub');
    const E = await newPage(await browserFor(0)); await E.addInitScript(spy); await E.addInitScript(stubVideo);
    await E.goto(baseOf(0) + '#g1.' + b64u(s));
    await E.fill('#g-name', 'Stubmember'); await E.click('#g-start');
    await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock stub');
    await H.click('#g-lobby li .g-admit');
    await until(async () => (await shown(E, '#g-video-controls')) && !(await E.$eval('#g-cam', (e) => e.disabled)), 60000, 'stub buttons');
    await E.click('#g-cam');
    await until(async () => /cannot be private/.test(await txt(E, '#g-vwarn')), 10000, 'video not private');
    ok(true, 'the stub page: "video cannot be private in this browser", its camera turned off');
    ok(!(await E.$('[data-tile="self-cam"]')) && !(await shown(E, '#g-v-live')) && (await txt(E, '#g-call-status')) === (await txt(B, '#g-call-status')), 'its voice call goes on: ' + await txt(E, '#g-call-status'));
    await sleep(1500);
    ok((await Promise.all([B, C, D].map(tiles))).every((x) => !x.some((y) => y.includes('Stubmember'))), 'no other page ever shows a picture from the stub');
  } catch (e) {
    fails++; console.log('ERROR', e);
  } finally {
    for (const b of browsers) await b.close().catch(() => {});
    for (const w of webs) w.close();
    for (const p of children) { p.removeAllListeners('exit'); p.kill('SIGTERM'); }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); for (const p of children) { try { p.kill('SIGTERM'); } catch (x) { /* gone */ } } process.exit(2); });
