'use strict';
// Test server for the call page: serves the page directory (with its CSP header) and passes POST /call/api/v1 to
// the REAL call server (scripts/call-server.py, started by run.js on a free port), logging every request and
// answer body so the test can check that nothing secret reaches the server. Same rules as the Apache snippet
// (scripts/osyr-call-apache.conf): CSP and the other headers, and no service worker (a request carrying the
// "Service-Worker: script" header is refused). Hooks for the tests: hooks.api(reqObject) may change a request to
// the call server (to play a middle-man), hooks.file(name, bytes) may change a served file (to play a tampered
// server).
const http = require('http'), fs = require('fs'), path = require('path');
const PAGE = path.resolve(__dirname, '../../board/osyr/rootfs-overlay/usr/share/osyr/call');
const CSP = fs.readFileSync(path.join(PAGE, 'csp.txt'), 'utf8').trim();
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.json': 'application/json', '.css': 'text/css' };

function start(upstreamPort, sfuPort, visitor) {   // G6: sfuPort: POST /call/sfu/v1 goes to a local osyr-sfu; visitor: an
  // X-Forwarded-For address for the call server, so 8 pages are 8 visitors (each with its own per-visitor limits)
  const log = { urls: [], api: [] };   // api: {req: object, status, res: object}
  const hooks = { api: null, file: null };
  const read = (s) => new Promise((ok) => { const b = []; s.on('data', (d) => b.push(d)); s.on('end', () => ok(Buffer.concat(b))); });
  const srv = http.createServer(async (req, res) => {
    log.urls.push(req.url + ' ' + JSON.stringify(req.headers));
    if (sfuPort && req.url === '/call/sfu/v1') {
      const body = await read(req);
      const up = http.request({ host: '127.0.0.1', port: sfuPort, path: '/sfu/v1', method: req.method,
        headers: { 'content-type': 'application/json', 'content-length': body.length } }, async (ur) => {
        const out = await read(ur);
        log.sfu = log.sfu || []; log.sfu.push({ req: body.toString(), status: ur.statusCode, res: out.toString() });
        res.writeHead(ur.statusCode, { 'content-type': 'application/json', 'cache-control': 'no-store' }); res.end(out);
      });
      up.on('error', () => { res.writeHead(502); res.end(); });
      return up.end(body);
    }
    if (req.url === '/call/api/v1') {
      let body = await read(req);
      if (hooks.api) { try { body = Buffer.from(JSON.stringify(hooks.api(JSON.parse(body)))); } catch (e) { /* not JSON */ } }
      const up = http.request({ host: '127.0.0.1', port: upstreamPort, path: '/call/api/v1', method: req.method,
        headers: Object.assign({ 'content-type': 'application/json', 'content-length': body.length }, visitor ? { 'x-forwarded-for': visitor } : {}) }, async (ur) => {
        const out = await read(ur);
        let q = null, a = null; try { q = JSON.parse(body); } catch (e) { q = body.toString(); } try { a = JSON.parse(out); } catch (e) { a = out.toString(); }
        log.api.push({ req: q, raw: body.toString(), status: ur.statusCode, res: a });
        res.writeHead(ur.statusCode, { 'content-type': 'application/json', 'cache-control': 'no-store' }); res.end(out);
      });
      up.on('error', () => { res.writeHead(502); res.end(); });
      return up.end(body);
    }
    let f = req.url.split('?')[0].replace(/^\/call\/?/, '') || 'call.html';
    if (f === 'index.html') f = 'call.html';
    let file = path.normalize(path.join(PAGE, f));
    const TEST_FILES = ['passthrough-worker.js', 'group-tap-worker.js'];   // test only (see each file's header)
    if (TEST_FILES.includes(f)) file = path.join(__dirname, f);
    if (!(file.startsWith(PAGE + path.sep) || TEST_FILES.some((x) => file === path.join(__dirname, x))) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); return res.end('no'); }
    if (req.headers['service-worker']) { res.writeHead(403); return res.end('no service worker'); }
    res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'content-security-policy': CSP,
      'referrer-policy': 'no-referrer', 'x-content-type-options': 'nosniff', 'cache-control': 'no-store',
      'cross-origin-opener-policy': 'same-origin', 'cross-origin-resource-policy': 'same-origin',
      'permissions-policy': 'microphone=(self), camera=(self), display-capture=(self), geolocation=(), payment=(), usb=()' });
    let bytes = fs.readFileSync(file);
    if (hooks.file) bytes = hooks.file(path.relative(PAGE, file), bytes);
    res.end(bytes);
  });
  return new Promise((ok) => srv.listen(0, '127.0.0.1', () => ok({ port: srv.address().port, log, hooks, close: () => srv.close() })));
}
module.exports = { start, PAGE };
