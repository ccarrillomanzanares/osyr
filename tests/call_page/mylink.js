'use strict';
// The personal call link (docs/CALLS-PLAN.md 5.7) end to end: the page in headless Chromium opens a person's link,
// rings, and OSYR's real listener (tests/call_mylink_osyr.py: osyr/call/private.py Listener, Session, rtc.py and the
// host-built osyr-call-rtc on file audio) answers, through the REAL call server behind page-server.js's logging proxy.
// Checks: the page shows "Call <name>"; the server holds the link only sealed (no name, no key) and never sees the
// link secret, the room secret or the psk; OSYR rings as an unknown caller with no identity proof; same 4 emoji; voice
// both ways (the page hears 660 Hz, OSYR's loudspeaker file carries the page's 440 Hz); no RTP audio-level header
// extension in any SDP the page set, and no header extension in the packets OSYR received; a decline reaches the page
// at once; a rotated link is refused and the new one works. Also: an old one-person link (#v1.) still opens.
// Usage: NODE_PATH=<dir with playwright> node mylink.js   (no DISPLAY: a dead X forward stalls Chromium's frames)
//   (python3 on PATH; helper built by scripts/call-rtc-hostbuild.sh)
const fs = require('fs'), os = require('os'), path = require('path'), crypto = require('crypto');
const { spawn } = require('child_process');
const { chromium } = require('playwright');
const { start, PAGE } = require('./page-server');

const ROOT = path.resolve(__dirname, '../..');
const HELPER = path.join(process.env.OSYR_RTC_BUILD || path.join(ROOT, 'build/host/rtc-build'), 'osyr-call-rtc');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'callmylink-'));
const wav = path.join(tmp, 'tone.wav');
(function tone(file) {
  const n = 48000 * 30, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(48000, 24); b.writeUInt32LE(96000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / 48000)), 44 + i * 2);
  fs.writeFileSync(file, b);
})(wav);

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log('  FAIL', m); } else console.log('  ok  ', m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const hkdf = (s, info, n) => Buffer.from(crypto.hkdfSync('sha256', s, Buffer.alloc(0), Buffer.from(info), n));
const txt = (p, sel) => p.$eval(sel, (e) => e.textContent);
const shown = (p, sel) => p.$eval(sel, (e) => !e.hidden);
const num = (x, k) => +new RegExp(k + ' (\\d+)').exec(x)[1];
const codeOf = (p) => p.$$eval('#code .g', (a) => a.map((x) => x.textContent).join(''));
const energy = (p) => p.evaluate(async () => { let e = 0; for (const pc of window.__pcs) for (const r of (await pc.getStats()).values()) if (r.type === 'inbound-rtp' && r.kind === 'audio') e += r.totalAudioEnergy || 0; return e; });
const sdps = (p) => p.evaluate(() => window.__pcs.map((pc) => [pc.localDescription && pc.localDescription.sdp, pc.remoteDescription && pc.remoteDescription.sdp].join('\n')).join('\n'));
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
function osyr(api, out) {  // the OSYR side, with a home of its own
  const home = fs.mkdtempSync(path.join(tmp, 'home-')), run = path.join(home, 'run');
  fs.mkdirSync(run, { mode: 0o700 });
  const env = Object.assign({}, process.env, { HOME: home, XDG_CONFIG_HOME: path.join(home, '.config'), XDG_DATA_HOME: path.join(home, '.local/share'),
    XDG_STATE_HOME: path.join(home, '.local/state'), XDG_RUNTIME_DIR: run, LANG: 'en_US.UTF-8', OSYR_CALL_SERVER: api });
  const p = spawn('python3', [path.join(ROOT, 'tests/call_mylink_osyr.py'), '--api', api, '--helper', HELPER, '--out', out, '--name', 'Marcos'],
    { stdio: ['pipe', 'pipe', 'inherit'], env });
  const ev = []; let buf = '';
  p.stdout.on('data', (d) => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const l = buf.slice(0, i); buf = buf.slice(i + 1); try { ev.push(JSON.parse(l)); } catch (e) { /* not ours */ } } });
  p.ev = ev; p.home = home;
  p.last = (k) => { for (let i = ev.length - 1; i >= 0; i--) if (ev[i].ev === k) return ev[i]; return undefined; };
  p.count = (k) => ev.filter((e) => e.ev === k).length;
  p.say = (c) => p.stdin.write(c + '\n');
  p.done = new Promise((r) => p.on('exit', r));
  return p;
}
async function mkpage(browser) {
  const ctx = await browser.newContext({ locale: 'en-US', permissions: ['microphone'] });
  const page = await ctx.newPage();
  page.errs = [];
  page.on('pageerror', (e) => page.errs.push(String(e)));
  await page.addInitScript(spy);
  return page;
}

(async () => {
  if (!fs.existsSync(HELPER)) { console.log('no helper at ' + HELPER + ' (scripts/call-rtc-hostbuild.sh)'); process.exit(2); }
  const I18N = JSON.parse(fs.readFileSync(path.join(PAGE, 'i18n.json'), 'utf8'));
  const cs = await callServer();
  const web = await start(cs.port);
  const api = `http://127.0.0.1:${web.port}/call/api/v1`;
  const browser = await chromium.launch({ args: ['--disable-gpu-compositing', '--disable-software-rasterizer', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}`, '--autoplay-policy=no-user-gesture-required'] });
  const out = path.join(tmp, 'osyr-out.s16');
  const O = osyr(api, out);
  try {
    await until(async () => O.last('link'), 60000, 'OSYR made its link');
    const url1 = O.last('link').url;
    ok(url1.startsWith(`http://127.0.0.1:${web.port}/call/#r2.`), 'a personal link on the page\'s host: ' + url1.replace(/#.*/, '#r2.…'));
    const [L1b, C1b] = url1.split('#r2.')[1].split('.');
    const lid1 = hkdf(Buffer.concat([Buffer.from(L1b, 'base64url'), Buffer.from(C1b, 'base64url')]), 'osyr-call link id v2', 16).toString('hex');
    const setReq = web.log.api.find((x) => x.req && x.req.op === 'link.set');
    ok(setReq && setReq.req.link === lid1 && !/Marcos/.test(setReq.raw), 'the server got the link id and a sealed card (no name in it)');

    console.log('browser calls the personal link, OSYR answers');
    const P = await mkpage(browser);
    await P.goto(url1.replace('/call/#', '/call/?ice=none#'));
    await until(async () => shown(P, '#view-start'), 20000, 'start view');
    ok((await txt(P, '#t-title')) === 'Call Marcos', 'the page says "Call Marcos" (from the sealed card)');
    ok(!/#/.test(await P.evaluate(() => location.href)), 'the fragment left the address bar');
    await P.click('#btn-start');
    await until(async () => O.last('ringing'), 60000, 'OSYR rings');
    const ring = O.last('ringing');
    ok(ring.name === '' && ring.card === '', 'OSYR rings as an unknown caller (no name, no card)');
    ok(O.ev.some((e) => e.ev === 'notice' && /call link/i.test(e.data)), 'notice: "private call through your call link"');
    ok(/Ringing/.test(await txt(P, '#status')), 'the page says it is ringing');
    O.say('accept');
    await until(async () => (await codeOf(P)).length > 0 && O.last('code'), 30000, 'check code');
    const want = O.last('code').data.map((i) => I18N.emoji[i].g).join('');
    ok((await codeOf(P)) === want, `same 4 emoji on the page and in OSYR (${want})`);
    ok(O.last('code').identity === false && O.last('code').trust === null, 'no identity proof in a link call (trust: none)');
    await until(async () => /end-to-end/.test(await txt(P, '#call-status')), 30000, 'page connected');
    await sleep(3000);
    const e0 = await energy(P); await sleep(2000); const e1 = await energy(P);
    ok(e1 - e0 > 0.0005, `the page hears OSYR (energy +${(e1 - e0).toFixed(3)})`);
    const fp = await txt(P, '#frames');
    ok(num(fp, 'opened') > 50 && num(fp, 'dropped') === 0, 'page: OSYR\'s frames opened, none dropped: ' + fp);
    const sdp = await sdps(P);
    ok(/m=audio/.test(sdp) && !/audio-level/i.test(sdp), 'no RTP audio-level extension in the SDP the page set (local and remote)');
    await until(async () => O.last('stats') && O.last('stats').data.opened > 50, 10000, 'OSYR stats');
    const st = O.last('stats').data;
    ok(st.opened > 50 && st.dropped === 0, `OSYR: the page's frames opened ${st.opened}, dropped ${st.dropped}`);
    // the header extensions that did arrive (ids, mapped to the URIs of the SDP): never an audio-level one
    const uri = {};
    for (const m of sdp.matchAll(/^a=extmap:(\d+)(?:\/\w+)? (\S+)/gm)) uri[m[1]] = m[2];
    ok(Array.isArray(st.ext_ids) && st.ext_ids.every((id) => uri[id] && !/audio-level/i.test(uri[id])),
       `RTP header extensions OSYR received: ${JSON.stringify((st.ext_ids || []).map((id) => uri[id] || id))} (${st.rtp_ext} packets), none audio-level`);
    await P.click('#btn-hangup');
    await until(async () => O.last('ended'), 20000, 'OSYR ends');
    ok(['ended_other', 'ended'].includes(O.last('ended').data), 'the page hangs up: OSYR ends (' + O.last('ended').data + ')');
    const p440 = power(out, 440), p660 = power(out, 660);
    ok(p440 > 20 * p660 && p440 > 1e5, `OSYR's loudspeaker carries the page's 440 Hz (440/660 ${(p440 / Math.max(p660, 1e-9)).toFixed(0)})`);
    const s = Buffer.from(ring.s, 'base64url');
    const traffic = web.log.api.map((x) => x.raw + JSON.stringify(x.res)).join('\n') + web.log.urls.join('\n');
    const L1 = Buffer.from(L1b, 'base64url');
    const secrets = [s, hkdf(s, 'osyr-call psk v1', 32), L1, hkdf(Buffer.concat([L1, Buffer.from(C1b, 'base64url')]), 'osyr-call link key v2', 32)];
    ok(secrets.every((b) => ![b.toString('hex'), b.toString('base64'), b.toString('base64url').slice(0, 20)].some((f) => traffic.includes(f))),
      'the server never saw the room secret, the psk, the link secret or the link key');
    const rr = web.log.api.find((x) => x.req && x.req.op === 'link.ring');
    ok(rr && rr.req.link === lid1 && Buffer.from(rr.req.blob, 'base64')[0] === 3, 'the ring went sealed (0x03 || X-Wing ciphertext ...) to the link id');
    ok(P.errs.length === 0, 'no page errors ' + (P.errs[0] || ''));
    await P.context().close();

    console.log('decline');
    const D = await mkpage(browser);
    await D.goto(url1.replace('/call/#', '/call/?ice=none#'));
    await until(async () => shown(D, '#view-start'), 20000, 'start view');
    const nRing = O.count('ringing');
    await D.click('#btn-start');
    await until(async () => O.count('ringing') > nRing, 60000, 'OSYR rings again');
    O.say('decline');
    await until(async () => shown(D, '#ended'), 15000, 'page told');
    ok(/did not take/.test(await txt(D, '#ended')), 'the page says the person did not take the call: ' + await txt(D, '#ended'));
    await D.context().close();

    console.log('rotation');
    const nLink = O.count('link');
    O.say('rotate');
    await until(async () => O.count('link') > nLink, 30000, 'new link');
    const url2 = O.last('link').url;
    ok(url2 !== url1, 'a new link');
    const R = await mkpage(browser);
    await R.goto(url1.replace('/call/#', '/call/?ice=none#'));
    await until(async () => shown(R, '#error'), 20000, 'old link refused');
    ok(/no longer works/.test(await txt(R, '#error')), 'the old link is refused: ' + await txt(R, '#error'));
    await R.goto('about:blank');
    await R.goto(url2.replace('/call/#', '/call/?ice=none#'));
    await until(async () => shown(R, '#view-start'), 20000, 'new link works');
    ok((await txt(R, '#t-title')) === 'Call Marcos', 'the new link works');
    // a card under the right link key but with another public key than the link commits to is refused (a link id
    // taken over by someone who knows the link cannot ring anybody but its owner)
    const forged = await R.evaluate(async () => {
      const C = await import('./callcrypto.js');
      const L = crypto.getRandomValues(new Uint8Array(32)), pk = crypto.getRandomValues(new Uint8Array(C.XWING_PK));
      const other = crypto.getRandomValues(new Uint8Array(C.XWING_PK));
      const commit = (await C.sha256(pk)).subarray(0, C.LINK_COMMIT);
      const d = await C.deriveMyLink(L, commit);
      const seal = async (key) => {
        const nonce = crypto.getRandomValues(new Uint8Array(12));
        const k = await crypto.subtle.importKey('raw', d.lkey, 'AES-GCM', false, ['encrypt']);
        const aad = new Uint8Array([...new TextEncoder().encode('osyr-call link card v2'), ...d.lid]);
        const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad }, k,
          new TextEncoder().encode(JSON.stringify({ pk: C.b64url(key), name: 'Marcos', hours: null }))));
        return C.b64url(new Uint8Array([...nonce, ...ct]));
      };
      const good = await C.openLinkCard(d.lkey, d.lid, await seal(pk), d.commit);
      const bad = await C.openLinkCard(d.lkey, d.lid, await seal(other), d.commit);
      return { good: !!good && good.name === 'Marcos', bad: bad === null };
    });
    ok(forged.good && forged.bad, 'the page opens a card with the committed key and refuses one with another key ' + JSON.stringify(forged));
    await R.context().close();

    console.log('the one-person link (#v1.) still opens');
    const V = await mkpage(browser);
    await V.goto(`http://127.0.0.1:${web.port}/call/?ice=none#v1.` + crypto.randomBytes(32).toString('base64url'));
    await until(async () => shown(V, '#view-start'), 20000, 'v1 start view');
    ok((await txt(V, '#t-title')) === I18N.langs.en.s.title, 'a #v1. link shows the guest page as before');
    await V.context().close();
  } finally {
    O.say('quit'); await Promise.race([O.done, sleep(5000)]);
    if (O.exitCode === null) O.kill('SIGTERM');
    await browser.close(); web.close();
    cs.proc.removeAllListeners('exit'); cs.proc.kill('SIGTERM');
    fs.rmSync(tmp, { recursive: true, force: true });
  }
  console.log(fails ? `\n${fails} FAILED` : '\nall passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('ERROR', e); process.exit(2); });
