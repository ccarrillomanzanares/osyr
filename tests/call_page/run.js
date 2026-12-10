'use strict';
// Headless-browser tests of the call page. Usage: NODE_PATH=<dir with playwright> node run.js
// (REAL_CRYPTO=1 uses P1's callcrypto.js from the page directory instead of the stub; the break-key test is
// then skipped because it relies on the stub's key layout being only a Uint8Array `key`.)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { chromium } = require('playwright');
const { start, PAGE } = require('./mock-server');

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callpage-'));
function tone(file) {  // 3 s of 440 Hz, 48 kHz mono 16 bit
  const n = 48000 * 3, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
}
const wav = path.join(tmp, 'tone.wav'); tone(wav);

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const s43 = () => crypto.randomBytes(32).toString('base64url');
const spy = `(() => { window.__pcs = []; const O = RTCPeerConnection; window.RTCPeerConnection = function (...a) { const p = new O(...a); window.__pcs.push(p); return p; }; window.RTCPeerConnection.prototype = O.prototype; })();`;
// Corrupts the key of the receiving transform: the frames of the other side no longer open.
const breakKey = `(() => { const T = window.RTCRtpScriptTransform; if (T) window.RTCRtpScriptTransform = function (w, o) { if (o.dir === 'recv') { o.key = Object.assign({}, o.key, { key: new Uint8Array(32).fill(7) }); } return new T(w, o); };
  const P = Worker.prototype.postMessage; Worker.prototype.postMessage = function (m, t) { if (m && m.op === 'streams' && m.dir === 'recv') m.key = Object.assign({}, m.key, { key: new Uint8Array(32).fill(7) }); return P.call(this, m, t); }; })();`;
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const codeOf = (p) => p.$$eval('#code .g', (a) => a.map((x) => x.textContent).join(''));
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
async function until(fn, ms, msg) { // eslint-disable-line
  if (process.env.DBG) console.log('until', msg); const t = Date.now(); for (;;) { const v = await fn(); if (v) return v; if (Date.now() - t > ms) throw new Error('timeout: ' + msg); await new Promise((r) => setTimeout(r, 200)); } }

async function mkpage(browser, srv, opts = {}) {
  const ctx = await browser.newContext({ locale: opts.locale || 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.viol = []; page.errs = [];
  page.on('console', (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) page.viol.push(m.text()); });
  page.on('pageerror', (e) => page.errs.push(String(e)));
  for (const s of opts.init || []) await page.addInitScript(s);
  return page;
}

(async () => {
  const browser = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const real = !!process.env.REAL_CRYPTO;

  // 0. i18n completeness (no browser)
  console.log('i18n');
  const I = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8')), L = ['es', 'en', 'fr', 'ca', 'de', 'it', 'pt'];
  ok(JSON.stringify(Object.keys(I.langs)) === JSON.stringify(L), 'seven languages');
  const keys = Object.keys(I.langs.en.s);
  ok(L.every((l) => keys.every((k) => (I.langs[l].s[k] || '').length > 0)), 'every string in every language (' + keys.length + ' keys)');
  ok(I.emoji.length === 64 && new Set(I.emoji.map((e) => e.g)).size === 64, '64 distinct emoji');
  ok(I.emoji.every((e) => L.every((l) => e.n[l])), 'each emoji has a name in 7 languages');
  const html = fs.readFileSync(path.join(PAGE, 'call.html'), 'utf8') + fs.readFileSync(path.join(PAGE, 'call.js'), 'utf8');
  ok(!/(src|href)=["']https?:/.test(html) && !/fetch\(['"]https?:/.test(html), 'page and script name no external resource');

  // 1. happy path
  console.log('call: two browsers');
  let srv = await start();
  const s = s43(), base = `http://127.0.0.1:${srv.port}/call/`;
  let A = await mkpage(browser, srv, { init: [spy] }), B = await mkpage(browser, srv, { init: [spy] });
  await A.goto(base + '?ice=none#v1.' + s + '.a'); await B.goto(base + '?ice=none#v1.' + s);
  ok(!(await A.evaluate(() => location.hash)) && !(await B.evaluate(() => location.hash)), 'fragment removed from the address bar');
  const n0 = srv.rooms.size; await A.click('#btn-start'); await until(async () => srv.rooms.size === n0 + 1, 10000, 'room'); await B.click('#btn-start');
  await until(async () => (await codeOf(A)).length > 0 && (await codeOf(B)).length > 0, 20000, 'check code');
  const ca = await codeOf(A), cb = await codeOf(B);
  console.log('  code', ca, cb);
  ok(ca === cb && [...ca].length === 4, 'same 4 emoji on both screens');
  ok((await B.$$eval('#code .n', (a) => a.map((x) => x.textContent))).every(Boolean), 'emoji names shown');
  await until(async () => /end-to-end/.test(await txt(A, '#call-status')) && /end-to-end/.test(await txt(B, '#call-status')), 25000, 'connected');
  ok(true, 'both sides connected');
  await new Promise((r) => setTimeout(r, 2500));
  const e0 = [await energy(A), await energy(B)]; await new Promise((r) => setTimeout(r, 2000)); const e1 = [await energy(A), await energy(B)];
  ok(e1[0] - e0[0] > 0.0005 && e1[1] - e0[1] > 0.0005, `tone arrives both ways (energy +${(e1[0] - e0[0]).toFixed(3)} / +${(e1[1] - e0[1]).toFixed(3)})`);
  const fa = await txt(A, '#frames'), fb = await txt(B, '#frames');
  console.log('  ', fa, '|', fb);
  const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];
  ok(num(fa, 'opened') > 50 && num(fb, 'opened') > 50 && num(fa, 'dropped') === 0 && num(fb, 'dropped') === 0, 'frames sealed and opened, none dropped');
  const all = srv.log.urls.join('\n') + srv.log.bodies.join('\n');
  ok(!all.includes(s) && !all.includes(Buffer.from(s, 'base64url').toString('hex')), 'link secret never reached the server');
  ok(srv.log.urls.filter((u) => !u.startsWith('/call/') && !u.startsWith('/call/api')).length === 0, 'only same-origin requests');
  ok(A.viol.length === 0 && B.viol.length === 0, 'no CSP violations' + (A.viol[0] || B.viol[0] || ''));
  ok(A.errs.length === 0 && B.errs.length === 0, 'no page errors ' + (A.errs[0] || B.errs[0] || ''));
  // mute + hang up
  await B.click('#btn-mute'); ok(/silenc|mut/i.test(await txt(B, '#call-status')), 'mute shows state');
  await A.click('#btn-hangup');
  await until(async () => /hung up/.test(await txt(B, '#ended')), 10000, 'peer sees hang-up');
  ok(true, 'other side sees the hang-up');
  await until(async () => srv.rooms.size === 0, 5000, 'room dropped');
  ok(srv.rooms.size === 0, 'server holds nothing after the end');

  // 2. second guest refused
  console.log('single use');
  const s2 = s43(); A = await mkpage(browser, srv); B = await mkpage(browser, srv); const C3 = await mkpage(browser, srv);
  await A.goto(base + '?ice=none#v1.' + s2 + '.a'); const n1 = srv.rooms.size; await A.click('#btn-start'); await until(async () => srv.rooms.size === n1 + 1, 5000, 'room');
  await B.goto(base + '?ice=none#v1.' + s2); await B.click('#btn-start');
  await C3.goto(base + '?ice=none#v1.' + s2); await C3.click('#btn-start');
  await until(async () => !(await C3.$eval('#error', (e) => e.hidden)), 8000, 'gone');
  ok(/already used|expired/.test(await txt(C3, '#error')), 'second guest told the link was used');
  await A.context().close(); await B.context().close(); await C3.context().close();

  // 3. wrong key
  if (!real) {
    console.log('call: broken key on B');
    const s3 = s43();
    A = await mkpage(browser, srv, { init: [spy] }); B = await mkpage(browser, srv, { init: [spy, breakKey] });
    await A.goto(base + '?ice=none#v1.' + s3 + '.a'); await B.goto(base + '?ice=none#v1.' + s3);
    const n0 = srv.rooms.size; await A.click('#btn-start'); await until(async () => srv.rooms.size === n0 + 1, 10000, 'room'); await B.click('#btn-start');
    await until(async () => /end-to-end/.test(await txt(A, '#call-status')) && /end-to-end/.test(await txt(B, '#call-status')), 25000, 'connected');
    await new Promise((r) => setTimeout(r, 2500));
    const x0 = [await energy(A), await energy(B)]; await new Promise((r) => setTimeout(r, 2500)); const x1 = [await energy(A), await energy(B)];
    ok(x1[1] - x0[1] === 0, `B hears silence (energy +${(x1[1] - x0[1]).toFixed(4)})`);
    ok(x1[0] - x0[0] > 0.0005, `A still hears B (+${(x1[0] - x0[0]).toFixed(3)})`);
    const fbb = await txt(B, '#frames'); ok(num(fbb, 'dropped') > 20 && num(fbb, 'opened') === 0, 'B counts dropped frames: ' + fbb);
    await until(async () => !(await B.$eval('#warn', (e) => e.hidden)), 8000, 'warning');
    ok(true, 'B shows the unreadable-voice warning');
    await A.context().close(); await B.context().close();
  }

  // 3b. older Chrome path: createEncodedStreams only
  console.log('call: createEncodedStreams path');
  const noScript = `delete window.RTCRtpScriptTransform;`, s4 = s43();
  A = await mkpage(browser, srv, { init: [spy, noScript] }); B = await mkpage(browser, srv, { init: [spy, noScript] });
  await A.goto(base + '?ice=none#v1.' + s4 + '.a'); await B.goto(base + '?ice=none#v1.' + s4);
  const n4 = srv.rooms.size; await A.click('#btn-start'); await until(async () => srv.rooms.size === n4 + 1, 10000, 'room'); await B.click('#btn-start');
  await until(async () => /end-to-end/.test(await txt(A, '#call-status')) && /end-to-end/.test(await txt(B, '#call-status')), 25000, 'connected');
  await new Promise((r) => setTimeout(r, 3000));
  const g = [await txt(A, '#frames'), await txt(B, '#frames')];
  ok(g.every((x) => num(x, 'opened') > 50 && num(x, 'dropped') === 0), 'streams mode: frames sealed and opened (' + g[0] + ')');
  const y0 = await energy(B); await new Promise((r) => setTimeout(r, 2000)); ok((await energy(B)) - y0 > 0.0005, 'streams mode: tone arrives');
  await A.context().close(); await B.context().close();

  // 4. no transform API
  console.log('browser without Encoded Transform');
  const before = srv.log.bodies.length;
  const noT = `delete window.RTCRtpScriptTransform; delete RTCRtpSender.prototype.createEncodedStreams; delete RTCRtpReceiver.prototype.createEncodedStreams;`;
  B = await mkpage(browser, srv, { init: [noT] });
  await B.goto(base + '#v1.' + s43());
  ok(!(await B.$eval('#error', (e) => e.hidden)) && /cannot make a private call/.test(await txt(B, '#error')), 'refuses with a message');
  ok(await B.$eval('#view-start', (e) => e.hidden), 'no start button');
  ok(srv.log.bodies.length === before, 'nothing sent to the server');

  // 5. languages and accessibility
  console.log('languages');
  const want = { es: 'Llamada privada', fr: 'Appel privé', ca: 'Trucada privada', de: 'Privater Anruf', it: 'Chiamata privata', pt: 'Chamada privada', en: 'Private call' };
  for (const [l, title] of Object.entries(want)) {
    const P = await mkpage(browser, srv, { locale: l });
    await P.goto(base + '#v1.' + s43()); ok((await txt(P, '#t-title')) === title && (await P.evaluate(() => document.documentElement.lang)) === l, l + ': ' + title);
    await P.context().close();
  }
  const M = await browser.newContext({ locale: 'en-US', viewport: { width: 360, height: 640 }, isMobile: true, hasTouch: true }); const mp = await M.newPage();
  await mp.goto(base + '#v1.' + s43());
  ok(await mp.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'phone width: no sideways scroll');
  ok(await mp.$eval('#btn-start', (e) => e.getBoundingClientRect().height >= 44), 'big touch target');
  await mp.goto(base); ok(/missing|incomplete/.test(await txt(mp, '#error')), 'no link: clear message');
  await M.close();

  srv.close(); await browser.close();
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
