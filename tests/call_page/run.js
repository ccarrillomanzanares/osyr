'use strict';
// End-to-end tests of the call page in headless Chromium with fake microphones, against the REAL crypto
// (callcrypto.js, P1) and the REAL call server (scripts/call-server.py, P2) started here on a free port.
// Usage: NODE_PATH=<dir with playwright> node run.js     (python3 on PATH; exit 0 = all passed)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { spawn, spawnSync } = require('child_process');
const { chromium } = require('playwright');
const { start, PAGE } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callpage-'));
function tone(file) {  // 30 s of 440 Hz, 48 kHz mono 16 bit (Chromium loops it)
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
}
const wav = path.join(tmp, 'tone.wav'); tone(wav);

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const secret = () => crypto.randomBytes(32);
const b64u = (b) => Buffer.from(b).toString('base64url');
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
const roomOf = (s) => hkdf(s, 'osyr-call room v1', 16).toString('hex');

// Records the PeerConnections and the media keys handed to the transforms (to look for them in the traffic).
const spy = `(() => { window.__pcs = []; window.__keys = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype;
  const T = window.RTCRtpScriptTransform; if (T) { window.RTCRtpScriptTransform = function (w, o) { window.__keys.push(Array.from(o.key.key), Array.from(o.key.salt)); return new T(w, o); }; } })();`;
// Corrupts the key of the receiving transform: the other side's frames no longer open.
const breakKey = `(() => { const T = window.RTCRtpScriptTransform; if (T) window.RTCRtpScriptTransform = function (w, o) { if (o.dir === 'recv') o.key = Object.assign({}, o.key, { key: new Uint8Array(32).fill(7) }); return new T(w, o); }; })();`;
// WebKit's GStreamer stub (plan 4.3.1): the API exists, frames pass untouched and never reach the page's worker.
const stubTransform = `(() => { const T = window.RTCRtpScriptTransform; window.RTCRtpScriptTransform = function (w, o) { return new T(new Worker('passthrough-worker.js'), o); }; })();`;
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const codeOf = (p) => p.$$eval('#code .g', (a) => a.map((x) => x.textContent).join(''));
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];
async function until(fn, ms, msg) {
  const t = Date.now(); for (;;) { const v = await fn().catch(() => false); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await sleep(200); }
}

function callServer() {  // the real P2 server on a free port chosen by the OS; we kill only this child
  return new Promise((ok, no) => {
    const p = spawn('python3', ['-I', path.join(ROOT, 'scripts/call-server.py'), 'serve', '--port', '0'], { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    p.stdout.on('data', (d) => { out += d; const m = /127\.0\.0\.1:(\d+)/.exec(out); if (m) ok({ proc: p, port: +m[1] }); });
    p.stderr.on('data', (d) => process.stderr.write(d));
    p.on('exit', (c) => no(new Error('call-server exited ' + c)));
  });
}
async function direct(port, obj) {  // talk to P2 without the page
  const r = await fetch(`http://127.0.0.1:${port}/call/api/v1`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(obj) });
  return r.json();
}

async function mkpage(browser, opts = {}) {
  const ctx = await browser.newContext({ locale: opts.locale || 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.viol = []; page.errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) page.viol.push(m.text()); if (process.env.DBG) console.log('   [console]', m.text()); });
  page.on('pageerror', (e) => page.errs.push(String(e)));
  for (const s of opts.init || []) await page.addInitScript(s);
  return page;
}
const created = (web, room) => web.log.api.find((x) => x.req && x.req.op === 'room.create' && x.req.room === room && x.res && x.res.r === 'ok');
async function call(browser, web, base, s, initA, initB) {
  const A = await mkpage(browser, { init: initA }), B = await mkpage(browser, { init: initB });
  await A.goto(base + '?ice=none#v1.' + b64u(s) + '.a'); await B.goto(base + '?ice=none#v1.' + b64u(s));
  await A.click('#btn-start');
  await until(async () => created(web, roomOf(s)), 60000, 'room created (proof of work)');
  await B.click('#btn-start');
  return [A, B];
}
const bothConnected = (A, B) => until(async () => /end-to-end/.test(await txt(A, '#call-status')) && /end-to-end/.test(await txt(B, '#call-status')), 30000, 'connected');

(async () => {
  // 0. i18n completeness and the check-code list (no browser)
  console.log('i18n');
  const I = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8')), L = ['es', 'en', 'fr', 'ca', 'de', 'it', 'pt'];
  ok(JSON.stringify(Object.keys(I.langs)) === JSON.stringify(L), 'seven languages');
  const keys = Object.keys(I.langs.en.s);
  ok(L.every((l) => keys.every((k) => (I.langs[l].s[k] || '').length > 0)), 'every string in every language (' + keys.length + ' keys)');
  const cc = fs.readFileSync(path.join(PAGE, 'callcrypto.js'), 'utf8');
  const sas = [...cc.slice(cc.indexOf('export const SAS_EMOJI'), cc.indexOf('];', cc.indexOf('export const SAS_EMOJI'))).matchAll(/\['([^']+)', '([^']+)'\]/g)];
  ok(sas.length === 64 && I.emoji.length === 64 && sas.every((m, i) => I.emoji[i].g === m[1] && I.emoji[i].n.en === m[2]), 'emoji list = callcrypto.js SAS_EMOJI, same order and English names');
  ok(I.emoji.every((e) => L.every((l) => e.n[l])), 'each emoji has a name in 7 languages');
  ok(L.every((l) => new Set(I.emoji.map((e) => e.n[l].toLowerCase())).size === 64), 'names distinct within each language');
  const html = fs.readFileSync(path.join(PAGE, 'call.html'), 'utf8') + fs.readFileSync(path.join(PAGE, 'call.js'), 'utf8');
  ok(!/(src|href)=["']https?:/.test(html) && !/fetch\(['"]https?:/.test(html) && !/import .* from ['"]https?:/.test(html), 'page and script name no external resource');
  const pin = spawnSync('python3', ['-I', path.join(ROOT, 'scripts/call-page-pin.py'), '--check'], { encoding: 'utf8' });
  ok(pin.status === 0, 'import map, i18n and css hashes and the CSP are up to date ' + (pin.stdout || '').trim());
  const im = /<script type="importmap">([\s\S]*?)<\/script>/.exec(fs.readFileSync(path.join(PAGE, 'call.html'), 'utf8'));
  const imap = im ? JSON.parse(im[1]) : { integrity: {} };
  ok(['./call.js', './callcrypto.js', './vendor/noble/hashes/sha2.js', './vendor/noble/post-quantum/hybrid.js'].every((f) => /^sha384-/.test(imap.integrity[f] || '')), 'import map pins call.js, callcrypto.js and the vendored modules');

  const cs = await callServer();
  const web = await start(cs.port);
  const base = `http://127.0.0.1:${web.port}/call/`;
  const browser = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  try {
    // 1. happy path through the real server
    console.log('call: two browsers, real crypto, real call server');
    const s = secret(), room = roomOf(s);
    let [A, B] = await call(browser, web, base, s, [spy], [spy]);
    ok(!(await A.evaluate(() => location.hash)) && !(await B.evaluate(() => location.hash)), 'fragment removed from the address bar');
    await until(async () => (await codeOf(A)).length > 0 && (await codeOf(B)).length > 0, 30000, 'check code');
    const ca = await codeOf(A), cb = await codeOf(B);
    console.log('  code', ca, cb, (await B.$$eval('#code .n', (a) => a.map((x) => x.textContent))).join(' '));
    ok(ca === cb && [...ca].length === 4, 'same 4 emoji on both screens');
    ok((await B.$$eval('#code .n', (a) => a.map((x) => x.textContent))).every(Boolean), 'emoji names shown');
    await bothConnected(A, B); ok(true, 'both sides connected');
    await sleep(2500);
    const e0 = [await energy(A), await energy(B)]; await sleep(2000); const e1 = [await energy(A), await energy(B)];
    ok(e1[0] - e0[0] > 0.0005 && e1[1] - e0[1] > 0.0005, `tone heard both ways (energy +${(e1[0] - e0[0]).toFixed(3)} / +${(e1[1] - e0[1]).toFixed(3)})`);
    const fa = await txt(A, '#frames'), fb = await txt(B, '#frames');
    console.log('  ', fa, '|', fb);
    ok(num(fa, 'opened') > 50 && num(fb, 'opened') > 50 && num(fa, 'dropped') === 0 && num(fb, 'dropped') === 0, 'frames sealed and opened, none dropped');
    const sz = [await A.$eval('#frames', (e) => e.dataset.sizes), await B.$eval('#frames', (e) => e.dataset.sizes)];
    ok(sz[0] === '144' && sz[1] === '144', 'every sealed voice frame has the same size on the wire (' + sz.join(' / ') + ')');
    const sdps = [await A.evaluate(() => window.__pcs[0].remoteDescription.sdp), await B.evaluate(() => window.__pcs[0].remoteDescription.sdp)];
    ok(sdps.every((x) => /a=fmtp:\d+ [^\r\n]*cbr=1/.test(x) && /usedtx=0/.test(x)), 'both sides ask for Opus CBR without DTX');
    // the RTP audio-level header extensions travel outside the encryption (who talks when): never negotiated
    const all = [A, B].map((p) => p.evaluate(() => window.__pcs.map((pc) => pc.localDescription.sdp + pc.remoteDescription.sdp).join('')));
    const plainOffer = await A.evaluate(async () => { const pc = new RTCPeerConnection(); pc.addTransceiver('audio'); const o = await pc.createOffer(); pc.close(); return o.sdp; });
    ok(/ssrc-audio-level/.test(plainOffer), 'this browser offers the audio-level extension by itself (the control)');
    ok((await Promise.all(all)).every((x) => /m=audio/.test(x) && !/audio-level/i.test(x)), 'no audio-level extension in any SDP either page set (local and remote)');
    ok(A.viol.length === 0 && B.viol.length === 0, 'no CSP violations ' + (A.viol[0] || B.viol[0] || ''));
    ok(A.errs.length === 0 && B.errs.length === 0, 'no page errors ' + (A.errs[0] || B.errs[0] || ''));

    // what the server saw
    const mine = web.log.api.filter((x) => x.req && x.req.room === room);
    const traffic = web.log.urls.join('\n') + mine.map((x) => x.raw + JSON.stringify(x.res)).join('\n');
    const keysSeen = [...(await A.evaluate(() => window.__keys)), ...(await B.evaluate(() => window.__keys))].map((k) => Buffer.from(k));
    const secrets = [s, hkdf(s, 'osyr-call psk v1', 32), ...keysSeen];
    const forms = (b) => [b.toString('hex'), b.toString('base64'), b.toString('base64url').slice(0, 20)];
    ok(keysSeen.length >= 8 && secrets.every((b) => forms(b).every((f) => !traffic.includes(f))), `link secret, psk and the ${keysSeen.length / 2} media keys/salts never reached the server`);
    const blobs = mine.filter((x) => x.req.op === 'room.send').map((x) => Buffer.from(x.req.blob, 'base64'));
    const hsMsgs = blobs.filter((b) => b[0] === 1).map((b) => JSON.parse(b.subarray(1).toString()));
    const sealed = blobs.filter((b) => b[0] === 2);
    ok(hsMsgs.map((m) => m.t).sort().join() === 'commit,confirm,confirm,hello,reveal', 'in the clear only the handshake: ' + hsMsgs.map((m) => m.t).join(','));
    const capsClear = hsMsgs.filter((m) => 'caps' in m).map((m) => m.caps);
    // (and whether the side can do video, since 11 Dec 2026: an older peer must get no video m-line; nothing else)
    ok(capsClear.length === 2 && capsClear.every((c) => c === 'codec=opus' || c === 'codec=opus;video=vp8'), 'capabilities in the clear name the codec and video only: ' + capsClear.join(' | '));
    ok(mine.some((x) => x.req.op === 'room.create' && /^[0-9a-f]+\.[0-9a-f]{32}\.[0-9a-f]{32}$/.test(x.req.challenge || '')), 'proof of work answers a server challenge');
    ok(sealed.length >= 3 && blobs.length === hsMsgs.length + sealed.length, `${sealed.length} sealed signalling messages, nothing else`);
    // base64 fields of the handshake are left out: random text matched "sdp" now and then (a flaky check)
    const plain = sealed.map((b) => b.toString('latin1')).join('\n') + JSON.stringify(hsMsgs.map((m) => Object.assign({}, m, { pk: 0, ct: 0, n: 0, c: 0, box: 0 })));
    ok(!/v=0\r\n|a=fingerprint|candidate:|ice-ufrag|127\.0\.0\.1|"sdp"|m=audio/.test(plain), 'no SDP, fingerprint, ICE candidate or address readable by the server');
    ok(web.log.urls.every((u) => u.startsWith('/call/')), 'only same-origin requests');

    // mute + hang up, then the room is gone from the server
    await B.click('#btn-mute'); ok(/silenc|mut/i.test(await txt(B, '#call-status')), 'mute shows state');
    const capA = created(web, room).res.cap;
    await A.click('#btn-hangup');
    await until(async () => /hung up/.test(await txt(B, '#ended')), 10000, 'peer sees hang-up');
    ok(true, 'other side sees the hang-up');
    const r1 = await direct(cs.port, { op: 'room.recv', room, side: 'a', cap: capA, after: 0 });
    ok(r1.r === 'ok' && r1.ended === true && r1.msgs.length === 0, 'right after: room marked ended, messages dropped');
    const t0 = Date.now();
    await until(async () => (await direct(cs.port, { op: 'room.recv', room, side: 'a', cap: capA, after: 0 })).r === 'gone', 20000, 'room forgotten');
    ok(true, `room forgotten by the server ${((Date.now() - t0) / 1000).toFixed(0)} s later`);
    await A.context().close(); await B.context().close();

    // 2. single use: a second guest is refused
    console.log('single use');
    const s2 = secret();
    A = await mkpage(browser); B = await mkpage(browser); const C3 = await mkpage(browser);
    await A.goto(base + '?ice=none#v1.' + b64u(s2) + '.a'); await A.click('#btn-start'); await until(async () => created(web, roomOf(s2)), 60000, 'room');
    await B.goto(base + '?ice=none#v1.' + b64u(s2)); await B.click('#btn-start');
    await until(async () => (await codeOf(B)).length > 0, 30000, 'B in');
    await C3.goto(base + '?ice=none#v1.' + b64u(s2)); await C3.click('#btn-start');
    await until(async () => shown(C3, '#error'), 10000, 'gone');
    ok(/no longer works|already used|expire/.test(await txt(C3, '#error')), 'second guest told the link was used');
    ok((await codeOf(A)) === (await codeOf(B)), 'the call of the first two goes on');
    await A.context().close(); await B.context().close(); await C3.context().close();

    // 3. wrong link secret: the guest cannot even find the room
    console.log('wrong link secret');
    const s3 = secret(), bad = Buffer.from(s3); bad[5] ^= 1;
    A = await mkpage(browser); B = await mkpage(browser);
    await A.goto(base + '?ice=none#v1.' + b64u(s3) + '.a'); await A.click('#btn-start'); await until(async () => created(web, roomOf(s3)), 60000, 'room');
    await B.goto(base + '?ice=none#v1.' + b64u(bad)); await B.click('#btn-start');
    await until(async () => shown(B, '#error'), 10000, 'refused');
    ok(/no longer works|already used|expire/.test(await txt(B, '#error')) && !(await codeOf(B)), 'guest with a wrong secret refused, no check code');
    ok(/Waiting/.test(await txt(A, '#status')), 'caller still waiting, nothing leaked to the wrong guest');
    await A.context().close(); await B.context().close();

    // 4. wrong frame key: silence and a warning, never noise
    console.log('call: broken frame key on B');
    [A, B] = await call(browser, web, base, secret(), [spy], [spy, breakKey]);
    await bothConnected(A, B);
    await sleep(2500);
    const x0 = [await energy(A), await energy(B)]; await sleep(2500); const x1 = [await energy(A), await energy(B)];
    ok(x1[1] - x0[1] === 0, `B hears silence (energy +${(x1[1] - x0[1]).toFixed(4)})`);
    ok(x1[0] - x0[0] > 0.0005, `A still hears B (+${(x1[0] - x0[0]).toFixed(3)})`);
    const fbb = await txt(B, '#frames'); ok(num(fbb, 'dropped') > 20 && num(fbb, 'opened') === 0, 'B counts dropped frames: ' + fbb);
    await until(async () => shown(B, '#warn'), 8000, 'warning');
    ok(/cannot be opened/.test(await txt(B, '#warn')), 'B shows the unreadable-voice warning');
    await A.context().close(); await B.context().close();

    // 5. the WebKit trap: the transform API exists but frames never pass the worker -> mic never on, call stops
    console.log('call: stub transform on B (plan 4.3.1)');
    [A, B] = await call(browser, web, base, secret(), [spy], [spy, stubTransform]);
    await until(async () => shown(B, '#error'), 30000, 'B stops');
    ok(/cannot make a private call/.test(await txt(B, '#error')), 'B stops with "cannot make a private call"');
    const fa5 = await txt(A, '#frames');
    ok(num(fa5, 'opened') === 0, 'A never opened a frame from B (nothing unsealed accepted): ' + fa5);
    await until(async () => shown(A, '#ended') || shown(A, '#error'), 15000, 'A sees the end');
    ok(true, 'A sees the call end');
    await A.context().close(); await B.context().close();

    // 6. older Chrome path: createEncodedStreams only
    console.log('call: createEncodedStreams path');
    const noScript = 'delete window.RTCRtpScriptTransform;';
    [A, B] = await call(browser, web, base, secret(), [spy, noScript], [spy, noScript]);
    await bothConnected(A, B);
    await sleep(3000);
    const g = [await txt(A, '#frames'), await txt(B, '#frames')];
    ok(g.every((x) => num(x, 'opened') > 50 && num(x, 'dropped') === 0), 'streams mode: frames sealed and opened (' + g[0] + ')');
    const y0 = await energy(B); await sleep(2000); ok((await energy(B)) - y0 > 0.0005, 'streams mode: tone arrives');
    await A.context().close(); await B.context().close();

    // 6b. one sealer per direction: a second send transform in the same call does not restart the counter
    console.log('worker: one sealer per direction');
    {
      const P = await mkpage(browser);
      await P.goto(base + '#v1.' + b64u(secret()));
      const heads = await P.evaluate(async () => {
        const w = new Worker('transform-worker.js', { type: 'module' });
        const key = new Uint8Array(32).fill(3), salt = new Uint8Array(12).fill(4);
        async function once() {
          const readable = new ReadableStream({ start(c) { for (let i = 0; i < 3; i++) c.enqueue({ data: new Uint8Array([i, 1, 2]).buffer }); c.close(); } });
          const out = [];
          const writable = new WritableStream({ write(f) { out.push(new Uint8Array(f.data)[0]); } });
          w.postMessage({ op: 'streams', dir: 'send', key: { key, salt }, readable, writable }, [readable, writable]);
          for (let i = 0; i < 40 && out.length < 3; i++) await new Promise((r) => setTimeout(r, 50));
          return out;
        }
        const a = await once(), b = await once();
        w.terminate();
        return [...a, ...b];
      });
      ok(heads.length === 6 && new Set(heads).size === 6, 'second send transform continues the counter (headers ' + heads.join(',') + ')');
      // no service worker can be registered on the page's origin
      const sw = await P.evaluate(() => navigator.serviceWorker.register('transform-worker.js', { type: 'module' }).then(() => 'registered', (e) => 'refused'));
      ok(sw === 'refused', 'service worker registration refused (' + sw + ')');
      await P.context().close();
    }

    // 6c. a tampered module is refused by the import map's integrity
    console.log('tampered page files');
    for (const f of ['callcrypto.js', 'vendor/noble/hashes/sha2.js', 'call.js']) {
      web.hooks.file = (name, bytes) => (name === f ? Buffer.concat([bytes, Buffer.from('\n// changed\n')]) : bytes);
      const P = await mkpage(browser);
      await P.goto(base + '#v1.' + b64u(secret()));
      await sleep(800);
      ok(!(await shown(P, '#view-start')) && !(await txt(P, '#t-intro')), 'changed ' + f + ': the page does not run');
      await P.context().close();
    }
    web.hooks.file = null;

    // 6d. a middle-man breaks the key confirmation after the reveal: "possible interference", link spent
    console.log('failure after the reveal');
    {
      const s6 = secret(), room6 = roomOf(s6);
      web.hooks.api = (q) => {
        if (q.op !== 'room.send' || q.room !== room6 || q.side !== 'a') return q;
        const b = Buffer.from(q.blob, 'base64');
        if (b[0] !== 1) return q;
        const m = JSON.parse(b.subarray(1).toString());
        if (m.t !== 'confirm') return q;
        m.box = (m.box[0] === 'A' ? 'B' : 'A') + m.box.slice(1);
        return Object.assign({}, q, { blob: Buffer.concat([Buffer.from([1]), Buffer.from(JSON.stringify(m))]).toString('base64') });
      };
      [A, B] = await call(browser, web, base, s6, [], []);
      await until(async () => shown(B, '#error'), 30000, 'B stops');
      web.hooks.api = null;
      ok(/interference/i.test(await txt(B, '#error')) && /not retry/i.test(await txt(B, '#error')), 'B: possible interference, do not retry this link');
      await A.context().close();
      const A2 = await mkpage(browser);
      await A2.goto(base + '?ice=none#v1.' + b64u(s6) + '.a'); await A2.click('#btn-start');
      await until(async () => shown(A2, '#error'), 60000, 'reuse refused');
      ok(/no longer works|already used|expire/.test(await txt(A2, '#error')), 'the same link cannot open a room again');
      await A2.context().close(); await B.context().close();
    }

    // 7. no transform API at all
    console.log('browser without Encoded Transform');
    const before = web.log.api.length;
    const noT = 'delete window.RTCRtpScriptTransform; delete RTCRtpSender.prototype.createEncodedStreams; delete RTCRtpReceiver.prototype.createEncodedStreams;';
    B = await mkpage(browser, { init: [noT] });
    await B.goto(base + '#v1.' + b64u(secret()));
    ok((await shown(B, '#error')) && /cannot make a private call/.test(await txt(B, '#error')), 'refuses with a message');
    ok(await B.$eval('#view-start', (e) => e.hidden), 'no start button');
    // long polls of earlier sections' pages may still land; only a new request from this page counts
    ok(web.log.api.slice(before).every((e) => e.req.op === 'room.recv'), 'nothing sent to the server');
    await B.context().close();

    // 8. languages and phone layout
    console.log('languages');
    const want = { es: 'Llamada privada', fr: 'Appel privé', ca: 'Trucada privada', de: 'Privater Anruf', it: 'Chiamata privata', pt: 'Chamada privada', en: 'Private call' };
    for (const [l, title] of Object.entries(want)) {
      const P = await mkpage(browser, { locale: l });
      await P.goto(base + '#v1.' + b64u(secret())); ok((await txt(P, '#t-title')) === title && (await P.evaluate(() => document.documentElement.lang)) === l, l + ': ' + title);
      await P.context().close();
    }
    const M = await browser.newContext({ locale: 'en-US', viewport: { width: 360, height: 640 }, isMobile: true, hasTouch: true }); const mp = await M.newPage();
    await mp.goto(base + '#v1.' + b64u(secret()));
    ok(await mp.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'phone width: no sideways scroll');
    ok(await mp.$eval('#btn-start', (e) => e.getBoundingClientRect().height >= 44), 'big touch target');
    await mp.goto(base); ok(/missing|incomplete/.test(await txt(mp, '#error')), 'no link: clear message');
    await M.close();
  } finally {
    await browser.close(); web.close();
    cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
