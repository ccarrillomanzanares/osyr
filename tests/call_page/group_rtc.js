'use strict';
// OSYR joins group calls (docs/GROUP-CALLS-PLAN.md, piece G5): the desktop helper osyr-call-rtc in group mode, driven
// by osyr/call/grouppeer.py (tests/call_group_peer.py), with call pages in headless Chromium, through the REAL call
// server (scripts/call-server.py, with TURN credentials) and a local coturn on loopback (relay only). Every member
// has its own tone. Scenarios:
//   A. OSYR hosts; pages 300 and 400 Hz knock and are admitted by OSYR; a third page (500 Hz) joins late: every
//      member hears every other (FFT of each remote stream in the pages, Goertzel of OSYR's loudspeaker), the same
//      group code everywhere at every epoch, the late joiner cannot open frames sent before it joined, then OSYR
//      removes a page: it opens nothing more while the others still hear each other.
//   B. A page hosts (300 Hz); two OSYR helpers (700, 800 Hz) and a page (400 Hz) join: 2 helpers <-> 2 pages.
//   C. OSYR hosts and rings another OSYR with a ticket: it comes in without the lobby (the server's knock answer is
//      "admitted"); a ticket that was never registered waits in the lobby.
// Usage: NODE_PATH=<dir with playwright> node group_rtc.js   (python3, turnserver; helper from scripts/call-rtc-hostbuild.sh)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'), net = require('net');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start, PAGE } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callgrouprtc-'));
const I18N = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8'));
function tone(file, hz) {
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(9000 * Math.sin(2 * Math.PI * hz * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
}
const wav = {};
for (const hz of [300, 400, 500]) { wav[hz] = path.join(tmp, `tone${hz}.wav`); tone(wav[hz], hz); }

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
    const on = (d) => { out += d; if (process.env.DBG) process.stderr.write(d); const m = ready(out); if (m) res({ proc: p, m }); };
    p.stdout.on('data', on); p.stderr.on('data', on);
    p.on('exit', (c) => no(new Error(cmd + ' exited ' + c + ': ' + out.slice(-400))));
  });
}
function freeUdpPort() {
  const dgram = require('dgram');
  return new Promise((res) => {
    const u = dgram.createSocket('udp4');
    u.bind(0, '127.0.0.1', () => {
      const port = u.address().port;
      const t = net.createServer().once('error', () => { u.close(); res(freeUdpPort()); })
        .listen(port, '127.0.0.1', () => { t.close(); u.close(); res(port); });
    });
  });
}
async function coturn(secret) {
  const port = await freeUdpPort(), lo = 40000 + Math.floor(Math.random() * 20000);
  const c = await child('turnserver', ['-n', '--listening-ip=127.0.0.1', '--relay-ip=127.0.0.1', `--listening-port=${port}`,
    `--min-port=${lo}`, `--max-port=${lo + 300}`, '--use-auth-secret', `--static-auth-secret=${secret}`, '--realm=osyr-test',
    '--allow-loopback-peers', '--no-cli', '--no-tls', '--no-dtls', '--log-file=stdout', '--simple-log', '--no-tcp-relay',
    `--pidfile=${path.join(tmp, 'turn.pid')}`], (o) => /Relay ports initialization done/.test(o));
  await sleep(500);
  return { proc: c.proc, port };
}
async function callServer(extra) {
  const c = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8', ...extra],
    (o) => /127\.0\.0\.1:(\d+)/.exec(o));
  return { proc: c.proc, port: +c.m[1] };
}

// ---- OSYR members (tests/call_group_peer.py) ----
function osyr(web, s, opts) {
  const out = path.join(tmp, `osyr-${opts.tone}-${Date.now()}.s16`);
  const args = [path.join(ROOT, 'tests/call_group_peer.py'), '--secret', b64u(s), '--api', `http://127.0.0.1:${web.port}/call/api/v1`,
    '--helper', HELPER, '--tone', String(opts.tone), '--out', out, '--name', opts.name]
    .concat(opts.host ? ['--host'] : []).concat(opts.ticket ? ['--ticket', opts.ticket] : [])
    .concat(process.env.DBG ? ['--helper-log', path.join(tmp, `helper-${opts.tone}.log`)] : []);
  const p = spawn('python3', args, { stdio: ['pipe', 'pipe', 'inherit'] });
  children.push(p);
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { const e = JSON.parse(l); ev.push(e); if (process.env.DBG && e.ev !== 'stats') console.log('   [osyr ' + opts.tone + ']', l.slice(0, 200)); } catch (e) { /* not ours */ } } });
  p.done = new Promise((r) => p.on('exit', () => r(ev)));
  p.ev = ev; p.out = out; p.tone = opts.tone;
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i].data; return undefined; };
  p.cmd = (o) => p.stdin.write(JSON.stringify(o) + '\n');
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
async function osyrHears(O, tones, label) {  // the loudspeaker file of the last 3 s carries every other tone
  const a = fs.statSync(O.out).size; await sleep(3000); const b = fs.statSync(O.out).size;
  // (every tone is a multiple of 100 Hz, so are all products of the mixer's soft knee: the floor is read between them)
  const quiet = power(O.out, 1150, a, b) + power(O.out, 1350, a, b) + 1;
  const got = tones.map((hz) => [hz, power(O.out, hz, a, b)]);
  const good = got.every(([, p]) => p > 20 * quiet && p > 1e4);
  if (!good) { const st = O.last('stats') || {}; console.log('    stats', JSON.stringify({ playout: st.playout, conns: st.conns, drops: st.drops })); }
  ok(good, `${label}: OSYR (${O.tone} Hz) hears ${tones.join(', ')} Hz in its loudspeaker (${got.map(([h, p]) => h + ':' + (p / quiet).toFixed(0)).join(' ')} x the floor ${quiet.toFixed(0)})`);
}

// ---- pages ----
const spy = `(() => {
  window.__pcs = []; window.__workers = [];
  const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; };
  window.RTCPeerConnection.prototype = O.prototype;
  const W = window.Worker; window.Worker = function (u, o) { const w = new W(String(u).includes('group-worker') ? 'group-tap-worker.js' : u, o); window.__workers.push(w); return w; };
  window.Worker.prototype = W.prototype;
  window.__ask = (msg) => new Promise((res) => { const w = window.__workers[0]; const f = (e) => { if (e.data && e.data.op === msg.op) { w.removeEventListener('message', f); res(e.data); } }; w.addEventListener('message', f); w.postMessage(msg); });
})();`;
const codeOf = (p) => p.$$eval('#g-code .g', (a) => a.map((x) => x.textContent).join(''));
const epochOf = (p) => p.$eval('#g-code', (e) => +e.dataset.epoch);
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const frames = (p) => p.$eval('#frames', (e) => ({ t: e.textContent, sizes: e.dataset.sizes }));
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];
const emoji = (idx) => idx.map((i) => I18N.emoji[i].g).join('');
const peaks = (p) => p.evaluate(async () => {
  const ac = new AudioContext(); await ac.resume();
  const out = {}, an = [];
  for (const a of document.querySelectorAll('#g-audio audio')) {
    if (!a.srcObject) continue;
    const src = ac.createMediaStreamSource(a.srcObject), x = ac.createAnalyser(); x.fftSize = 8192; src.connect(x);
    an.push([a.dataset.slot, x]);
  }
  await new Promise((r) => setTimeout(r, 1500));
  for (const [slot, x] of an) {
    const d = new Float32Array(x.frequencyBinCount); x.getFloatFrequencyData(d);
    let best = 0; for (let i = 1; i < d.length; i++) if (d[i] > d[best]) best = i;
    out[slot] = d[best] > -90 ? Math.round(best * ac.sampleRate / x.fftSize) : 0;
  }
  ac.close();
  return out;
});
async function pagesHear(pages, want, label) {  // pages: [[page, slot]], want: {slot: Hz} of every member
  let all = true;
  for (const [P, me] of pages) {
    let got = {};
    const good = () => Object.entries(want).every(([k, hz]) => +k === me || Math.abs((got[k] || 0) - hz) <= 20);
    for (let i = 0; i < 8 && !good(); i++) { got = await peaks(P); if (!good()) await sleep(1000); }
    all = all && good();
    if (!good()) console.log('    page slot', me, 'hears', JSON.stringify(got), 'want', JSON.stringify(want));
  }
  ok(all, `${label}: every page hears every other member's own tone, OSYR's too (FFT per remote stream)`);
}
async function sameCode(pages, osyrs, label) {  // the pages' emoji and OSYR's code events, same epoch
  const want = await until(async () => {
    const c = await Promise.all(pages.map(([P]) => codeOf(P))), e = await Promise.all(pages.map(([P]) => epochOf(P)));
    if (!(c.every((x) => [...x].length === 4 && x === c[0]) && e.every((x) => x === e[0]))) return false;
    const os = osyrs.map((O) => O.last('code'));
    if (!os.every((x) => x && x.epoch === e[0] && emoji(x.code) === c[0])) return false;
    return [c[0], e[0]];
  }, 60000, label + ': same code');
  ok(true, `${label}: the same group code on ${pages.length} pages and ${osyrs.length} OSYR (${want[0]}, epoch ${want[1]})`);
  return want;
}
const browsers = [];
async function page(hz, init) {
  const b = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav[hz]}`, '--autoplay-policy=no-user-gesture-required'] });
  browsers.push(b);
  const ctx = await b.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const P = await ctx.newPage();
  P.errs = [];
  P.on('pageerror', (e) => P.errs.push(String(e)));
  if (process.env.DBG) P.on('console', (m) => console.log('   [page ' + hz + ']', m.text()));
  for (const sc of init || [spy]) await P.addInitScript(sc);
  return P;
}
async function knock(base, s, hz, name) {
  const P = await page(hz);
  await P.goto(base + '#g1.' + b64u(s));
  await P.fill('#g-name', name); await P.click('#g-start');
  await until(() => shown(P, '#view-globby'), 10000, 'lobby');
  return P;
}
const admitted = (P) => until(() => shown(P, '#view-gcall'), 30000, 'admitted');

async function scenarioA(web, base) {
  console.log('A. OSYR hosts, three pages (one late), a removal');
  const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
  const H = osyr(web, s, { host: true, tone: 700, name: 'Ostrova' });
  await H.wait('joined', 60000);
  const P1 = await knock(base, s, 300, 'Pelinor');
  await H.wait('lobby', 30000, (l) => l.length === 1 && l[0].name === 'Pelinor');
  ok(true, 'OSYR (host) reads the knocker\'s name from the sealed knock blob');
  H.cmd({ op: 'admit' });
  await admitted(P1);
  const [c2] = await sameCode([[P1, 1]], [H], '2 members');
  const P2 = await knock(base, s, 400, 'Quillane');
  await H.wait('lobby', 30000, (l) => l.length === 1 && l[0].name === 'Quillane');
  H.cmd({ op: 'admit' });
  await admitted(P2);
  let pages = [[P1, 1], [P2, 2]];
  const [c3, e3] = await sameCode(pages, [H], '3 members');
  ok(c3 !== c2, 'a join changes the code');
  await pagesHear(pages, { 0: 700, 1: 300, 2: 400 }, '3 members');
  await osyrHears(H, [300, 400], '3 members');
  await sleep(1000);
  const early = (await P1.evaluate(() => window.__ask({ op: 'tap', n: 100 }))).frames;
  console.log('   late joiner');
  const P3 = await knock(base, s, 500, 'Rhodask');
  await H.wait('lobby', 30000, (l) => l.length === 1 && l[0].name === 'Rhodask');
  H.cmd({ op: 'admit' });
  await admitted(P3);
  pages = [[P1, 1], [P2, 2], [P3, 3]];
  const [c4, e4] = await sameCode(pages, [H], '4 members');
  ok(e4 > e3 && c4 !== c3, `a late join starts a new epoch (${e3} -> ${e4})`);
  await pagesHear(pages, { 0: 700, 1: 300, 2: 400, 3: 500 }, '4 members');
  await osyrHears(H, [300, 400, 500], '4 members');
  const pr = await P3.evaluate((f) => window.__ask({ op: 'probe', frames: f }), early);
  ok(early.length >= 50 && pr.opened === 0 && pr.after.nokey - pr.before.nokey === early.length, `the late joiner cannot open the ${early.length} frames sent before it joined (all "no key")`);
  const hs = H.last('stats');
  ok(hs && JSON.stringify(hs.sealed_body) === '[80,80]' && hs.oversize === 0, `OSYR seals every voice frame to 80 bytes (${JSON.stringify(hs && hs.sealed_body)}), none oversize`);
  ok(hs && Object.values(hs.conns).length === 3 && Object.values(hs.conns).every((c) => c.rtp_ext === 0 && c.opened > 50 && c.wrong === 0),
    'OSYR: three connections, frames opened on each, no RTP header extension arrives, no frame of another member on a connection');
  {
    const cs = Object.values(hs.conns).map((c) => c.sent), top = Math.max(...cs), sum = cs.reduce((a, b) => a + b, 0);
    ok(hs.sent > 100 && top <= hs.sent && top >= hs.sent - 300 && sum > 2 * hs.sent,
      `OSYR encodes and seals once (${hs.sent} frames), the same frame to every connection (sent per connection: ${cs.join(', ')})`);
  }
  const sz = await Promise.all(pages.map(([P]) => frames(P)));
  ok(sz.every((x) => x.sizes === '80'), 'every page\'s sealed frames are 80 bytes: ' + sz.map((x) => x.sizes).join(' / '));
  // what the server saw: no SDP, no names, no secret
  const mine = web.log.api.filter((x) => x.req && x.req.room === room);
  const traffic = mine.map((x) => x.raw + JSON.stringify(x.res)).join('\n');
  const sends = mine.filter((x) => x.req.op === 'group.send').map((x) => Buffer.from(x.req.blob, 'base64'));
  const hsJson = sends.filter((b) => b[0] === 1).map((b) => b.subarray(1).toString()).join('\n');
  ok(!/v=0|a=fingerprint|candidate|ice-ufrag|"sdp"|m=audio|rtpmap|extmap/.test(hsJson) && ['Ostrova', 'Pelinor', 'Quillane', 'Rhodask'].every((n) => !traffic.includes(n)) && !traffic.includes(b64u(s)),
    'the server reads no SDP, candidate, name or link secret (OSYR\'s messages too)');
  const osyrSends = mine.filter((x) => x.req.op === 'group.send' && x.req.slot === 0).map((x) => Buffer.from(x.req.blob, 'base64'));
  ok(osyrSends.length > 10 && osyrSends.filter((b) => b[0] === 2 || b[0] === 3).every((b) => [160, 640, 2560, 5120].includes(b.length - 25)),
    `OSYR's sealed messages are padded to the page's size classes (${[...new Set(osyrSends.filter((b) => b[0] > 1).map((b) => b.length - 25))].join('/')} bytes inside)`);
  ok(mine.filter((x) => x.req.op === 'group.send').every((x) => x.req.to !== '*'), 'nothing broadcast');

  console.log('   OSYR removes a page');
  H.cmd({ op: 'remove', slot: 2 });
  await until(() => shown(P2, '#ended'), 20000, 'removed page told');
  ok(/no longer in the call/.test(await txt(P2, '#ended')), 'the removed page says so');
  pages = [[P1, 1], [P3, 3]];
  const [c5, e5] = await sameCode(pages, [H], 'after the removal');
  ok(e5 > e4 && c5 !== c4, `a removal starts a new epoch (${e4} -> ${e5})`);
  await pagesHear(pages, { 0: 700, 1: 300, 3: 500 }, 'after the removal');
  await osyrHears(H, [300, 500], 'after the removal');
  const hs2 = H.last('stats');
  ok(hs2 && !('2' in hs2.conns) && hs2.epoch === e5, 'OSYR closed the removed member\'s connection and seals with the new epoch only');
  for (const [P] of [[P1], [P2], [P3]]) ok(P.errs.length === 0, 'no page error ' + (P.errs[0] || ''));
  console.log('   OSYR (the host) hangs up');
  H.cmd({ op: 'hangup' });
  await H.done;
  ok(H.last('exit') === 'hangup', 'OSYR ended: hangup');
  await until(async () => /host/.test(await txt(P1, '#g-members li[data-slot="1"] .tag')), 20000, 'P1 is host');
  ok(await shown(P1, '#g-host'), 'the host rights pass to the lowest page left');
  await sameCode(pages, [], 'after OSYR left');
  for (const P of [P1, P2, P3]) await P.context().close();
}

async function scenarioB(web, base) {
  console.log('B. a page hosts; two OSYR and another page join');
  const s = crypto.randomBytes(32);
  const Q0 = await page(300);
  await Q0.goto(base + '#g1.' + b64u(s) + '.h');
  await Q0.fill('#g-name', 'Tamsk'); await Q0.click('#g-start');
  await until(() => shown(Q0, '#view-gcall'), 30000, 'host screen');
  const admitNext = async () => { await until(async () => (await Q0.$$('#g-lobby li .g-admit')).length > 0, 60000, 'knock'); await Q0.click('#g-lobby li .g-admit'); };
  const G1 = osyr(web, s, { tone: 700, name: 'Umbrel' });
  await admitNext();
  await G1.wait('joined', 30000);
  await until(async () => (await txt(Q0, '#g-members')).includes('Umbrel'), 20000, 'name');
  ok(true, 'the page host sees OSYR\'s name (its own words, sealed)');
  const G2 = osyr(web, s, { tone: 800, name: 'Vexmor' });
  await admitNext();
  await G2.wait('joined', 30000);
  const Q3 = await knock(base, s, 400, 'Wendral');
  await admitNext();
  await admitted(Q3);
  const pages = [[Q0, 0], [Q3, 3]];
  await sameCode(pages, [G1, G2], '2 OSYR + 2 pages');
  await pagesHear(pages, { 0: 300, 1: 700, 2: 800, 3: 400 }, '2 OSYR + 2 pages');
  await osyrHears(G1, [300, 400, 800], '2 OSYR + 2 pages');
  await osyrHears(G2, [300, 400, 700], '2 OSYR + 2 pages');
  const v = await (async () => { G1.cmd({ op: 'view' }); return G1.wait('view', 5000); })();
  ok(v.members.length === 4 && v.members.find((m) => m.host).name === 'Tamsk' && v.members.find((m) => m.slot === 2).name === 'Vexmor' && !v.i_host,
    'OSYR\'s window data: 4 members, the host named by its own words, the other OSYR\'s name');
  console.log('   the page host removes an OSYR');
  await Q0.click('#g-members li[data-slot="2"] .g-remove');
  await G2.done;
  ok(G2.last('exit') === 'removed', 'the removed OSYR ends with "removed" (' + G2.last('exit') + ')');
  await sameCode(pages, [G1], 'after removing an OSYR');
  await osyrHears(G1, [300, 400], 'after removing an OSYR');
  const hs = G1.last('stats');
  ok(hs && !('2' in hs.conns), 'the other OSYR closed the removed member\'s connection');
  G1.cmd({ op: 'hangup' });
  await G1.done;
  for (const P of [Q0, Q3]) { ok(P.errs.length === 0, 'no page error ' + (P.errs[0] || '')); await P.context().close(); }
}

async function scenarioC(web, base) {
  console.log('C. OSYR rings another OSYR with a ticket');
  const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
  const H = osyr(web, s, { host: true, tone: 700, name: 'Xandor' });
  await H.wait('joined', 60000);
  H.cmd({ op: 'invite' });
  const ticket = await H.wait('ticket', 10000);
  ok(/^[0-9a-f]{64}$/.test(ticket), 'the host registers a ticket (its hash only goes to the server)');
  const reg = web.log.api.find((x) => x.req && x.req.op === 'group.invite' && x.req.room === room);
  // (review of G5) the ticket never leaves as itself: the server holds sha256 of HKDF(t, server label) and sees that
  // value in the knock; the end-to-end proof is HKDF(t, e2e label), which the server never sees
  const tSrv = hkdf(Buffer.from(ticket, 'hex'), 'osyr-group ticket server v1', 32);
  const tE2e = hkdf(Buffer.from(ticket, 'hex'), 'osyr-group ticket e2e v1', 32);
  ok(reg && reg.req.invite_hash === crypto.createHash('sha256').update(tSrv).digest('hex'), 'group.invite carries sha256 of the ticket\'s server value, not the ticket');
  const G = osyr(web, s, { tone: 800, name: 'Yorvel', ticket });
  await G.wait('joined', 30000);
  const kn = web.log.api.find((x) => x.req && x.req.op === 'group.knock' && x.req.room === room && x.req.ticket);
  ok(kn && kn.res.state === 'admitted', 'the rung OSYR knocks with its ticket and is admitted at once (no lobby)');
  ok(kn && kn.req.ticket === tSrv.toString('hex') && kn.req.ticket !== ticket, 'the knock carries the server value, never the ticket');
  ok(!JSON.stringify(web.log.api).includes(tE2e.toString('hex')) && !JSON.stringify(web.log.api).includes(ticket), 'the server never sees the ticket nor its end-to-end proof');
  ok(!H.ev.some((e) => e.ev === 'lobby' && e.data.length > 0), 'the host never saw it in the lobby');
  const [c] = await until(async () => { const a = H.last('code'), b = G.last('code'); return a && b && a.epoch === b.epoch && emoji(a.code) === emoji(b.code) && [emoji(a.code)]; }, 60000, 'code');
  ok(true, 'the same code on both OSYR (' + c + ')');
  await osyrHears(H, [800], 'two OSYR');
  await osyrHears(G, [700], 'two OSYR');
  const v = await (async () => { H.cmd({ op: 'view' }); return H.wait('view', 5000); })();
  ok(v.members.find((m) => m.slot === 1 && m.rung && m.name === 'Yorvel'), 'the host proved the ticket end to end (page.ticket over the sealed pair): marked as rung');
  console.log('   a ticket the host never registered');
  const F = osyr(web, s, { tone: 900, name: 'Zelk', ticket: crypto.randomBytes(32).toString('hex') });
  await H.wait('lobby', 30000, (l) => l.length === 1 && l[0].name === 'Zelk');
  ok(true, 'an unknown ticket waits in the lobby like any knock');
  H.cmd({ op: 'deny' });
  await F.done;
  ok(F.last('exit') === 'denied', 'denied: ' + F.last('exit'));
  H.cmd({ op: 'hangup' }); G.cmd({ op: 'hangup' });
  await H.done; await G.done;
}

(async () => {
  if (!fs.existsSync(HELPER)) { console.log('no helper at ' + HELPER + ' (scripts/call-rtc-hostbuild.sh)'); process.exit(2); }
  const secret = crypto.randomBytes(40).toString('hex');
  fs.writeFileSync(path.join(tmp, 'turn-secret'), secret + '\n');
  const turn = await coturn(secret);
  const turnUrl = `turn:127.0.0.1:${turn.port}?transport=udp`;
  try {
    const only = process.env.ONLY || 'ABC';
    for (const [k, fn] of [['A', scenarioA], ['B', scenarioB], ['C', scenarioC]]) {
      if (!only.includes(k)) continue;
      // a fresh server each time: closed pages' long polls still count against the one visitor (127.0.0.1)
      const cs = await callServer(['--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', turnUrl]);
      const web = await start(cs.port);
      try { await fn(web, `http://127.0.0.1:${web.port}/call/`); } finally { web.close(); }
    }
  } finally {
    for (const b of browsers) await b.close().catch(() => {});
    for (const p of children) { p.removeAllListeners('exit'); try { p.kill('SIGTERM'); } catch (e) { /* gone */ } }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); for (const p of children) { try { p.kill('SIGTERM'); } catch (x) { /* gone */ } } process.exit(2); });
