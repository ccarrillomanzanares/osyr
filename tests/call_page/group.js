'use strict';
// Group calls in the call page (docs/GROUP-CALLS-PLAN.md, piece G3: mesh up to 4) in headless Chromium, against the
// REAL crypto (groupcrypto.js), the REAL call server (scripts/call-server.py, started here with TURN credentials) and
// a local coturn on loopback started here (relay-only: every connection must go through it). One browser per page,
// each with its own tone (300/400/500/600 Hz) as its microphone. Checks: 2, 3 and 4 pages hear every other page
// (FFT of each remote stream), the same group code on every screen at each step, a late joiner cannot open frames
// sent before it joined, a removed page gets only frames it cannot open while the others still hear each other,
// every sealed frame has one size, the server never sees SDP, names or keys, no audio-level header extension in any
// SDP, iceTransportPolicy relay and only relay candidates, Opus 24 kbit/s CBR; without TURN the call refuses to start;
// with a relay that refuses relay-to-relay paths (its own address denied, as on ccmai.org) the call ends "no media".
// Usage: NODE_PATH=<dir with playwright> node group.js      (python3 and turnserver on PATH; exit 0 = all passed)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto'), net = require('net');
const { spawn, spawnSync } = require('child_process');
const { chromium } = require('playwright');
const { start } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callgroup-'));
const FREQ = [300, 400, 500, 600];
function tone(file, hz) {  // 30 s, 48 kHz mono 16 bit (Chromium loops it)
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
    const on = (d) => { out += d; if (process.env.DBG) process.stderr.write(d); const m = ready(out); if (m) res({ proc: p, m }); };
    p.stdout.on('data', on); p.stderr.on('data', on);
    p.on('exit', (c) => no(new Error(cmd + ' exited ' + c + ': ' + out.slice(-400))));
  });
}
function freeUdpPort() {  // a port free for UDP and TCP on loopback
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
async function coturn(secret, denyOwn) {   // denyOwn: like ccmai.org's coturn, its own address is a denied peer
  const port = await freeUdpPort(), lo = 40000 + Math.floor(Math.random() * 20000);
  const c = await child('turnserver', ['-n', '--listening-ip=127.0.0.1', '--relay-ip=127.0.0.1', `--listening-port=${port}`,
    `--min-port=${lo}`, `--max-port=${lo + 200}`, '--use-auth-secret', `--static-auth-secret=${secret}`, '--realm=osyr-test',
    ...(denyOwn ? ['--denied-peer-ip=127.0.0.0-127.255.255.255'] : ['--allow-loopback-peers']),
    '--no-cli', '--no-tls', '--no-dtls', '--log-file=stdout', '--simple-log', '--no-tcp-relay',
    `--pidfile=${path.join(tmp, denyOwn ? 'turn2.pid' : 'turn.pid')}`], (o) => /Relay ports initialization done/.test(o));
  await sleep(500);
  return { proc: c.proc, port };
}
async function callServer(extra) {
  const c = await child('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0', '--pow-bits', '8', ...extra],
    (o) => /127\.0\.0\.1:(\d+)/.exec(o));
  return { proc: c.proc, port: +c.m[1] };
}

// Records configs and connections; swaps the page's frame worker for the test tap (which runs it unchanged).
const spy = `(() => {
  window.__pcs = []; window.__cfg = []; window.__workers = [];
  const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { window.__cfg.push(JSON.parse(JSON.stringify(a[0] || {}))); const p = new O(...a); window.__pcs.push(p); return p; };
  window.RTCPeerConnection.prototype = O.prototype;
  const W = window.Worker; window.Worker = function (u, o) { const w = new W(String(u).includes('group-worker') ? 'group-tap-worker.js' : u, o); window.__workers.push(w); return w; };
  window.Worker.prototype = W.prototype;
  window.__ask = (msg) => new Promise((res) => { const w = window.__workers[0]; const f = (e) => { if (e.data && e.data.op === msg.op) { w.removeEventListener('message', f); res(e.data); } }; w.addEventListener('message', f); w.postMessage(msg); });
})();`;
// A relay or a server that keeps forwarding to a removed member: nobody's connections really close.
const keepOpen = `(() => { RTCPeerConnection.prototype.close = function () {}; const T = Worker.prototype.terminate; Worker.prototype.terminate = function () {}; })();`;

const codeOf = (p) => p.$$eval('#g-code .g', (a) => a.map((x) => x.textContent).join(''));
const epochOf = (p) => p.$eval('#g-code', (e) => +e.dataset.epoch);
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const frames = (p) => p.$eval('#frames', (e) => ({ t: e.textContent, sizes: e.dataset.sizes, slots: JSON.parse(e.dataset.slots || '{}') }));
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];

// FFT of every remote stream of a page: {slot: peak Hz}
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
async function hearsAll(pages, label) {  // pages: [[page, slot]]
  let all = true;
  for (const [P, me] of pages) {
    let got = {};
    for (let i = 0; i < 6; i++) {
      got = await peaks(P);
      if (pages.every(([, k]) => k === me || Math.abs((got[k] || 0) - FREQ[k]) <= 20)) break;
      await sleep(1000);
    }
    const good = pages.every(([, k]) => k === me || Math.abs((got[k] || 0) - FREQ[k]) <= 20);
    all = all && good;
    if (!good) console.log('    slot', me, 'hears', JSON.stringify(got));
  }
  ok(all, `${label}: every page hears every other page's own tone (FFT)`);
}
async function sameCode(pages, label) {
  await until(async () => {
    const c = await Promise.all(pages.map(([P]) => codeOf(P))), e = await Promise.all(pages.map(([P]) => epochOf(P)));
    return c.every((x) => [...x].length === 4 && x === c[0]) && e.every((x) => x === e[0]);
  }, 60000, label + ': same code');
  const c = await codeOf(pages[0][0]), e = await epochOf(pages[0][0]);
  ok(true, `${label}: the same group code on all ${pages.length} screens (${c}, epoch ${e})`);
  return [c, e];
}

async function newPage(browser, init) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.viol = []; page.errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) page.viol.push(m.text()); if (process.env.DBG) console.log('   [console]', m.text()); });
  page.on('pageerror', (e) => page.errs.push(String(e)));
  for (const sc of init || []) await page.addInitScript(sc);
  return page;
}
const browsers = [];
async function browserFor(i) {
  const b = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wavs[i]}`, '--autoplay-policy=no-user-gesture-required'] });
  browsers.push(b);
  return b;
}

async function host(web, base, s, name, init) {
  const P = await newPage(await browserFor(0), init);
  await P.goto(base + '#g1.' + b64u(s) + '.h');
  await P.fill('#g-name', name); await P.click('#g-start');
  const room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
  await until(async () => web.log.api.find((x) => x.req && x.req.op === 'group.create' && x.req.room === room && x.res && x.res.r === 'ok'), 60000, 'group created');
  await until(() => shown(P, '#view-gcall'), 10000, 'host screen');
  return P;
}
async function join(H, i, base, s, name, init) {
  const P = await newPage(await browserFor(i), init);
  await P.goto(base + '#g1.' + b64u(s));
  await P.fill('#g-name', name); await P.click('#g-start');
  await until(() => shown(P, '#view-globby'), 10000, 'lobby');
  await until(async () => (await H.$$('#g-lobby li .g-admit')).length > 0, 60000, 'host sees the knock');
  return P;
}
const admit = async (H) => { await H.click('#g-lobby li .g-admit'); };

(async () => {
  console.log('static');
  const I = JSON.parse(fs.readFileSync(path.join(ROOT, 'board/osyr/rootfs-overlay/usr/share/osyr/call/i18n.json'), 'utf8'));
  const gk = Object.keys(I.langs.en.s).filter((k) => /^g_|^no_relay$|^no_media$/.test(k));
  ok(gk.length >= 30 && ['es', 'en', 'fr', 'ca', 'de', 'it', 'pt'].every((l) => gk.every((k) => (I.langs[l].s[k] || '').length > 0)), `group strings in 7 languages (${gk.length} keys)`);
  const pin = spawnSync('python3', ['-I', path.join(ROOT, 'scripts/call-page-pin.py'), '--check'], { encoding: 'utf8' });
  ok(pin.status === 0, 'import map (group.js, groupcrypto.js), i18n and CSP pinned');

  const secret = crypto.randomBytes(40).toString('hex');
  fs.writeFileSync(path.join(tmp, 'turn-secret'), secret + '\n');
  const turn = await coturn(secret);
  const turnUrl = `turn:127.0.0.1:${turn.port}?transport=udp`;
  const cs = await callServer(['--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', turnUrl]);
  const web = await start(cs.port);
  const base = `http://127.0.0.1:${web.port}/call/`;
  try {
    if (!process.env.ONLY_LAST) {   // ONLY_LAST=1: only the last two scenarios (debugging)
    // ---- 2, 3 and 4 members, the late joiner, then a removal -----------------------------------------------
    const s = crypto.randomBytes(32), room = hkdf(s, 'osyr-group room v1', 16).toString('hex');
    const names = ['Quorvantha', 'Belzinora', 'Tremulix', 'Oskaverd' + '\u{1F98A}'.repeat(30)];   // the last: 124 UTF-8 bytes
    console.log('two members');
    const H = await host(web, base, s, names[0], [spy, keepOpen]);
    ok(/#g1\.[A-Za-z0-9_-]{43}$/.test(await H.$eval('#g-link', (e) => e.value)) && !(await H.$eval('#g-link', (e) => e.value)).endsWith('.h'), 'host sees the guest link (without the host mark)');
    ok(!(await H.evaluate(() => location.hash)), 'fragment removed from the address bar');
    const B = await join(H, 1, base, s, names[1], [spy, keepOpen]);
    ok((await txt(H, '#g-lobby li .who')).includes(names[1]), 'host reads the knocker\'s name (sealed with the link)');
    await admit(H);
    let pages = [[H, 0], [B, 1]];
    const [c2] = await sameCode(pages, '2 members');
    await hearsAll(pages, '2 members');
    ok((await txt(H, '#g-members')).includes(names[1]) && (await txt(B, '#g-members')).includes(names[0]), 'each sees the other\'s name as their own words');
    ok(!(await shown(H, '#g-video-controls')) && !(await shown(B, '#g-video-controls')), 'a mesh group (no forwarder) is voice-only: no camera or share button (V6)');

    console.log('three members');
    const Cp = await join(H, 2, base, s, names[2], [spy, keepOpen]);
    await admit(H);
    pages = [[H, 0], [B, 1], [Cp, 2]];
    const [c3, e3] = await sameCode(pages.slice(), '3 members');
    await hearsAll(pages, '3 members');
    // frames the host sends in this epoch, before the 4th joins
    await sleep(1000);
    const early = (await H.evaluate(() => window.__ask({ op: 'tap', n: 100 }))).frames;
    const pB = await B.evaluate((f) => window.__ask({ op: 'probe', frames: f }), early);
    ok(early.length >= 50 && pB.after.nokey === pB.before.nokey && pB.after.replay + pB.after.old > pB.before.replay + pB.before.old, `a member of the epoch holds the key for those frames (${early.length} frames: replays, not "no key")`);

    console.log('four members (late joiner)');
    const D = await join(H, 3, base, s, names[3], [spy, keepOpen]);
    await admit(H);
    pages = [[H, 0], [B, 1], [Cp, 2], [D, 3]];
    const [c4, e4] = await sameCode(pages, '4 members');
    ok(e4 > e3, `a join starts a new epoch (${e3} -> ${e4}) and a new code (${c3} -> ${c4})`);
    ok(await shown(H, '#g-code-new'), 'the screens say the code changed');
    ok(/you/i.test(await txt(H, '#g-hostline')) && [B, Cp, D].length === 3 && (await Promise.all([B, Cp, D].map((P) => txt(P, '#g-hostline')))).every((x) => x.includes(names[0])),
      'every screen names the host ("Host: says they are ' + names[0] + '"; the host: "you") (review G4.3)');
    {
      const r = await H.evaluate(async (sec) => {
        const m = await import('./group.js');
        const s2 = new Uint8Array(sec), roomA = new Uint8Array(16).fill(1), roomB = new Uint8Array(16).fill(2);
        const dc = async (h, n) => (await m.displayCode([1, 2, 3, 4], h, n)).join('.');
        const blob = await m.sealName(s2, roomA, 'Zed');
        return { a: await dc(0, 'Ana'), b: await dc(0, 'Anb'), c: await dc(1, 'Ana'), same: await dc(0, 'Ana'),
          open: await m.openName(s2, roomA, blob), other: await m.openName(s2, roomB, blob),
          cut: new TextEncoder().encode(m.cleanName('\u{1F98A}'.repeat(40))).length };
      }, [...s]);
      ok(r.a === r.same && r.a !== r.b && r.a !== r.c, 'the code on screen is bound to the host\'s slot and name (review G4.3)');
      ok(r.open === 'Zed' && r.other === null, 'a knock name opens only with its own room as AAD (review G4.8)');
      ok(r.cut <= 60, 'names are cut to 60 UTF-8 bytes (' + r.cut + ')');
      const ov = await H.evaluate(async () => {
        const w = new Worker('group-worker.js', { type: 'module' });
        w.postMessage({ op: 'send-key', slot: 9, epoch: 1, K: new Uint8Array(32).fill(5) });
        const out = [];
        const readable = new ReadableStream({ start(c) { for (const n of [30, 100, 62]) c.enqueue({ data: new Uint8Array(n).buffer }); c.close(); } });
        const writable = new WritableStream({ write(f) { out.push(f.data.byteLength); } });
        let st = null; w.onmessage = (e) => { if (e.data.op === 'stats') st = e.data.stats; };
        w.postMessage({ op: 'streams', dir: 'send', conn: 1, readable, writable }, [readable, writable]);
        for (let i = 0; i < 40 && !(st && st.oversize + st.sent >= 3); i++) await new Promise((r2) => setTimeout(r2, 100));
        w.terminate();
        return { out, oversize: st && st.oversize };
      });
      ok(ov.out.length === 2 && ov.oversize === 1 && ov.out.every((n) => n === ov.out[0]), `a frame too big for one pad unit is dropped, never sent bigger (out ${ov.out.join(',')}, oversize ${ov.oversize}) (review G4.10)`);
    }
    await hearsAll(pages, '4 members');
    const pD = await D.evaluate((f) => window.__ask({ op: 'probe', frames: f }), early);
    ok(pD.opened === 0 && pD.after.nokey - pD.before.nokey === early.length, `late joiner cannot open the ${early.length} frames sent before it joined (all "no key")`);
    const sz = await Promise.all(pages.map(([P]) => frames(P)));
    ok(sz.every((x) => x.sizes === '80'), 'every sealed voice frame is 80 bytes (Opus 24k CBR padded to 64): ' + sz.map((x) => x.sizes).join(' / '));
    ok(sz.every((x) => num(x.t, 'opened') > 100), 'frames opened on every page');
    const lockb = await H.$('#g-lock'); await lockb.click();
    await until(async () => /Unlock/.test(await txt(H, '#g-lock')), 10000, 'locked');
    const E = await newPage(browsers[0]);
    await E.goto(base + '#g1.' + b64u(s)); await E.click('#g-start');
    await until(() => shown(E, '#error'), 30000, 'locked refused');
    ok(/locked/.test(await txt(E, '#error')), 'a knock on a locked call is refused: ' + await txt(E, '#error'));
    await E.context().close();
    await (await H.$('#g-lock')).click();

    // media: relay only, no audio level, Opus 24 kbit/s CBR
    let relayOnly = true, noLevel = true, opus = true, cfgOk = true;
    for (const [P] of pages) {
      const r = await P.evaluate(async () => {
        const o = { cands: [], sdps: [], cfg: window.__cfg };
        for (const pc of window.__pcs) {
          if (pc.connectionState === 'closed') continue;
          o.sdps.push(pc.localDescription ? pc.localDescription.sdp : '', pc.remoteDescription ? pc.remoteDescription.sdp : '');
          for (const x of (await pc.getStats()).values()) if (x.type === 'local-candidate' || x.type === 'remote-candidate') o.cands.push(x.candidateType);
        }
        return o;
      });
      relayOnly = relayOnly && r.cands.length > 0 && r.cands.every((c) => c === 'relay');
      noLevel = noLevel && r.sdps.every((x) => !/audio-level/.test(x));
      opus = opus && r.sdps.every((x) => /a=fmtp:\d+ [^\r\n]*maxaveragebitrate=24000/.test(x) && /cbr=1/.test(x) && /usedtx=0/.test(x));
      cfgOk = cfgOk && r.cfg.length >= 3 && r.cfg.every((c) => c.iceTransportPolicy === 'relay' && c.iceServers.length === 1 && c.iceServers[0].username && JSON.stringify(c.iceServers[0].urls) === JSON.stringify([turnUrl]));
    }
    ok(cfgOk, 'every connection: iceTransportPolicy relay, our TURN only');
    ok(relayOnly, 'every local and remote ICE candidate is a relay candidate (no member sees another\'s address)');
    ok(noLevel, 'no audio-level header extension in any local or remote SDP');
    ok(opus, 'every SDP asks Opus for 24 kbit/s CBR without DTX');

    // what the server saw
    const mine = web.log.api.filter((x) => x.req && x.req.room === room);
    const sends = mine.filter((x) => x.req.op === 'group.send').map((x) => Buffer.from(x.req.blob, 'base64'));
    const hsJson = sends.filter((b) => b[0] === 1).map((b) => JSON.parse(b.subarray(1).toString()));
    const sealedK = (k) => sends.filter((b) => b[0] === k && b.length > 9);
    const traffic = mine.map((x) => x.raw + JSON.stringify(x.res)).join('\n');
    ok(sends.length > 20 && hsJson.every((j) => Object.keys(j).sort().join() === 'm,p' && j.m.t !== 'sealed') && hsJson.length + sealedK(2).length + sealedK(3).length === sends.length,
      `${sends.length} relayed blobs: ${hsJson.length} handshake, ${sealedK(2).length} sealed control, ${sealedK(3).length} sealed page messages (binary boxes, base64 once)`);
    const boxSizes = (k) => [...new Set(sealedK(k).map((b) => b.length))].sort((a, b) => a - b);
    ok(boxSizes(2).length <= 4 && boxSizes(3).length <= 4, `sealed messages come in a few sizes only: control ${boxSizes(2).join('/')}, page ${boxSizes(3).join('/')} (review G4.7)`);
    const plain = hsJson.map((j) => JSON.stringify(Object.assign({}, j.m, { pk: 0, ct: 0, n: 0, c: 0, box: 0 }))).join('\n');
    ok(!/v=0|a=fingerprint|candidate|ice-ufrag|127\.0\.0\.1|"sdp"|m=audio|rtpmap|extmap/.test(plain), 'the server reads no SDP, ICE candidate or address');
    const capsClear = hsJson.filter((j) => j.m && 'caps' in j.m).map((j) => j.m.caps);
    ok(capsClear.length >= 12 && capsClear.every((c) => /^group=\d+\.\d+\.\d+;codec=opus$/.test(c)), 'in the clear the handshakes name only the pair, its generation and the codec');
    ok(names.every((n) => !traffic.includes(n)) && !traffic.includes(b64u(s)) && !traffic.includes(s.toString('hex')), 'no name and no link secret reached the server');
    ok(mine.filter((x) => x.req.op === 'group.knock').every((x) => x.req.blob && Buffer.from(x.req.blob, 'base64').length === 12 + 160 + 16), 'every knock blob has one size, a 124-byte name too (sealed, cut and padded by bytes) (review G4.7)');
    ok(mine.filter((x) => x.req.op === 'group.send').every((x) => x.req.to !== '*'), 'nothing broadcast: every message to one slot');

    console.log('removal');
    const cRemoved = 2;
    const fC0 = await frames(Cp);
    await H.evaluate(() => window.__ask({ op: 'events' }));
    await H.click(`#g-members li[data-slot="${cRemoved}"] .g-remove`);
    await until(async () => shown(Cp, '#ended'), 20000, 'removed page told');
    ok(/no longer in the call/.test(await txt(Cp, '#ended')), 'removed page says so');
    pages = [[H, 0], [B, 1], [D, 3]];
    const [c5, e5] = await sameCode(pages, 'after the removal');
    ok(e5 > e4 && c5 !== c4, `removal starts a new epoch (${e4} -> ${e5})`);
    await sleep(3000);                             // old keys live 2 s for frames in flight
    const fC1 = await frames(Cp); await sleep(4000); const fC2 = await frames(Cp);
    const dOpen = num(fC2.t, 'opened') - num(fC1.t, 'opened'), dDrop = num(fC2.t, 'dropped') - num(fC1.t, 'dropped');
    ok(dOpen === 0 && dDrop > 100, `removed page still receives the others' frames but opens none (opened +${dOpen}, dropped +${dDrop}; before: ${fC0.t})`);
    await hearsAll(pages, 'after the removal');
    for (const [P, sl] of pages) {
      const ev = (await P.evaluate(() => window.__ask({ op: 'events' }))).events;
      const h = ev.map((x) => x[0]).lastIndexOf('hold');
      const k = ev.findIndex((x, i) => i > h && x[0] === 'key');
      const between = h >= 0 && k > h ? ev.slice(h + 1, k).filter((x) => x[0] === 'frame').length : -1;
      const after = k > 0 ? ev.slice(k + 1).filter((x) => x[0] === 'frame') : [];
      ok(h >= 0 && k > h && between <= 3 && after.length > 50 && after.slice(3).every((x) => x[1] === ev[k][1]),
        `slot ${sl}: from the removal until the new key nothing is sealed (${between} frames in flight), then only epoch ${k > 0 ? ev[k][1] : '?'} (review G4.2)`);
    }
    for (const [P] of pages.concat([[Cp]])) { ok(P.viol.length === 0 && P.errs.length === 0, 'no CSP violation or page error ' + (P.viol[0] || P.errs[0] || '')); }

    console.log('leave');
    await B.click('#g-hangup');
    pages = [[H, 0], [D, 3]];
    const [, e6] = await sameCode(pages, 'after a leave');
    ok(e6 > e5, 'a leave starts a new epoch');
    await hearsAll(pages, 'after a leave');
    console.log('host leaves');
    await H.click('#g-hangup');
    await until(async () => /host/.test(await txt(D, `#g-members li[data-slot="3"] .tag`)), 20000, 'D is host');
    ok(await shown(D, '#g-host'), 'the last one left gets the host controls');
    for (const P of [H, B, Cp, D]) await P.context().close();

    }
    // ---- the server admits someone the host did not; a removal whose new epoch never completes ----------------
    console.log('server-added member, stalled removal');
    {   // a fresh server: the closed pages' long polls still count against this one visitor (127.0.0.1)
      const cs3 = await callServer(['--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', turnUrl]);
      const web3 = await start(cs3.port), base3 = `http://127.0.0.1:${web3.port}/call/`;
      const s3 = crypto.randomBytes(32), room3 = hkdf(s3, 'osyr-group room v1', 16).toString('hex');
      const H3 = await host(web3, base3, s3, 'Hostia', [spy]);
      const B3 = await join(H3, 1, base3, s3, 'Bea', [spy]); await admit(H3);
      const C3 = await join(H3, 2, base3, s3, 'Cid', [spy]); await admit(H3);
      const [, e1] = await sameCode([[H3, 0], [B3, 1], [C3, 2]], 'second group');
      const hcap = web3.log.api.find((x) => x.req && x.req.op === 'group.create' && x.req.room === room3).res.cap;
      const E3 = await newPage(await browserFor(3), [spy]);
      await E3.goto(base3 + '#g1.' + b64u(s3)); await E3.fill('#g-name', 'Eve'); await E3.click('#g-start');
      const knocks = () => web3.log.api.filter((x) => x.req && x.req.op === 'group.knock' && x.req.room === room3 && x.res && x.res.r === 'ok');
      const kn = await until(async () => knocks().length === 3 && knocks()[2], 30000, 'E knocks');
      const ad = await (await fetch(`http://127.0.0.1:${cs3.port}/call/api/v1`, { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ op: 'group.admit', room: room3, cap: hcap, knock: kn.res.knock }) })).json();   // the server, not the host
      if (process.env.DBG) { await sleep(8000); console.log('DBG', JSON.stringify(ad), await txt(E3, '#error'), await txt(E3, '#ended'), await E3.evaluate(() => [...document.querySelectorAll('section')].filter((x) => !x.hidden).map((x) => x.id).join())); }
      await until(() => shown(H3, '#g-unadmitted'), 20000, 'host flags the server-added slot');
      ok(ad.r === 'ok' && /did not let in/.test(await txt(H3, '#g-unadmitted')), 'host: "the server added someone you did not let in" (review G4.1)');
      await sleep(3000);
      ok(!(await codeOf(E3)) && (await epochOf(H3)) === e1 && !(await txt(H3, '#g-members')).includes('Eve'), 'the server-added page gets no pair, no epoch, no code; the roster is unchanged');
      // a relay that swallows B's answers to the host: the host's next epoch never completes
      web3.hooks.api = (q) => (q.op === 'group.send' && q.room === room3 && q.slot === 1 && q.to === 0 ? Object.assign({}, q, { to: ad.slot }) : q);
      await H3.click('#g-members li[data-slot="2"] .g-remove');
      await until(() => shown(H3, '#error'), 30000, 'host stops');
      web3.hooks.api = null;
      ok(/NOT SECURE/.test(await txt(H3, '#error')), 'a removal whose new key is not active within 10 s stops the call as not secure (review G4.2)');
      for (const P of [H3, B3, C3, E3]) await P.context().close();
      web3.close();
    }

    // ---- no TURN on the server: the group call does not start --------------------------------------------------
    console.log('no relay');
    const cs2 = await callServer([]);
    const web2 = await start(cs2.port), base2 = `http://127.0.0.1:${web2.port}/call/`;
    const s2 = crypto.randomBytes(32);
    const H2 = await host(web2, base2, s2, 'A', [spy]);
    const B2 = await join(H2, 1, base2, s2, 'B', [spy]);
    await admit(H2);
    await until(async () => (await shown(H2, '#error')) && (await shown(B2, '#error')), 30000, 'no relay error');
    ok(/cannot relay/.test(await txt(B2, '#error')), 'without TURN: "' + (await txt(B2, '#error')).slice(0, 60) + '…"');
    ok((await H2.evaluate(() => window.__pcs.length)) === 0 && (await B2.evaluate(() => window.__pcs.length)) === 0, 'and no connection was made (never a direct fallback)');
    web2.close();

    // ---- a relay that refuses relay-to-relay paths (ccmai.org's coturn denies its own address, v0.55.0 test):
    // no media can flow; the page must end the call with "no_media", never say "in group call" ----------------------
    console.log('no media through the relay');
    const turn4 = await coturn(secret, true);
    const cs4 = await callServer(['--turn-secret-file', path.join(tmp, 'turn-secret'), '--turn-url', `turn:127.0.0.1:${turn4.port}?transport=udp`]);
    const web4 = await start(cs4.port), base4 = `http://127.0.0.1:${web4.port}/call/`;
    const s4 = crypto.randomBytes(32);
    const H4 = await host(web4, base4, s4, 'A', [spy]);
    const B4 = await join(H4, 1, base4, s4, 'B', [spy]);
    await admit(H4);
    const said = new Set();
    const t0 = Date.now();
    // (whichever page's timer fires first ends with "no media" and leaves; the other is then alone, waiting: no error)
    while (Date.now() - t0 < 60000 && !((await shown(H4, '#error')) || (await shown(B4, '#error')))) {
      for (const P of [H4, B4]) said.add(await P.evaluate(() => (document.getElementById('g-call-status') || {}).textContent || ''));
      await sleep(1000);
    }
    const took = Math.round((Date.now() - t0) / 1000);
    await sleep(3000);
    for (const P of [H4, B4]) said.add(await P.evaluate(() => (document.getElementById('g-call-status') || {}).textContent || ''));
    const ends = [await txt(H4, '#error'), await txt(B4, '#error')];
    ok(ends.some((e) => /No sound reaches anyone/.test(e)), 'no path through the relay: the call ends with "no media" (' + ends.map((e) => e.slice(0, 40)).join(' | ') + ')');
    ok(![...said].some((x) => /In group call/.test(x)), 'and no page ever said "in group call": ' + [...said].filter(Boolean).join(' / '));
    ok(took < 50, `within ~30 s of the connections opening (${took} s)`);
    web4.close();
  } finally {
    for (const b of browsers) await b.close().catch(() => {});
    web.close();
    for (const p of children) { p.removeAllListeners('exit'); p.kill('SIGTERM'); }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); for (const p of children) { try { p.kill('SIGTERM'); } catch (x) { /* gone */ } } process.exit(2); });
