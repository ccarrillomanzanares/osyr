'use strict';
// Tiny local mock of P2's call server (same wire format) + static server for the page, with the CSP header.
const http = require('http'), fs = require('fs'), path = require('path');
const PAGE = path.resolve(__dirname, '../../board/osyr/rootfs-overlay/usr/share/osyr/call');
const CSP = fs.readFileSync(path.join(PAGE, 'csp.txt'), 'utf8').trim();
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.json': 'application/json', '.css': 'text/css' };

function start({ realCrypto = false, waitMs = 2000 } = {}) {
  const rooms = new Map(), seen = [], log = { urls: [], bodies: [] };
  const read = (req) => new Promise((ok) => { let b = ''; req.on('data', (d) => (b += d)); req.on('end', () => ok(b)); });
  const rnd = () => require('crypto').randomBytes(16).toString('hex');
  async function recv(d) {
    const r = rooms.get(d.room); if (!r || r.cap[d.side] !== d.cap) return { r: 'gone' };
    const o = d.side === 'a' ? 'b' : 'a', end = Date.now() + waitMs;
    for (;;) {
      r.q[o] = r.q[o].filter((m) => m.n > d.after);
      if (r.q[o].length || r.ended || Date.now() > end) return { r: 'ok', msgs: r.q[o], joined: !!r.cap.b, ended: !!r.ended };
      await new Promise((k) => setTimeout(k, 50));
    }
  }
  async function api(d) {
    const r = rooms.get(d.room);
    switch (d.op) {
      case 'room.create': if (r) return { r: 'exists' }; rooms.set(d.room, { jh: d.join_hash, cap: { a: rnd(), b: null }, q: { a: [], b: [] }, n: 0 }); return { r: 'ok', cap: rooms.get(d.room).cap.a };
      case 'room.join': {
        const h = require('crypto').createHash('sha256').update(Buffer.from(d.join, 'hex')).digest('hex');
        if (!r || r.cap.b || h !== r.jh) return { r: 'gone' }; r.cap.b = rnd(); return { r: 'ok', cap: r.cap.b };
      }
      case 'room.send': if (!r || r.cap[d.side] !== d.cap) return { r: 'gone' }; r.q[d.side].push({ n: ++r.n, seq: d.seq, blob: d.blob }); return { r: 'ok', n: r.n };
      case 'room.recv': return recv(d);
      case 'room.end': if (!r || (r.cap.a !== d.cap && r.cap.b !== d.cap)) return { r: 'gone' }; r.ended = true; setTimeout(() => rooms.delete(d.room), 1000); return { r: 'ok' };
    }
    return { r: 'gone' };
  }
  const srv = http.createServer(async (req, res) => {
    log.urls.push(req.url + ' ' + JSON.stringify(req.headers));
    if (req.method === 'POST' && req.url === '/call/api/v1') {
      const body = await read(req); log.bodies.push(body);
      const out = await api(JSON.parse(body));
      res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }); return res.end(JSON.stringify(out));
    }
    let f = req.url.split('?')[0].replace(/^\/call\/?/, '') || 'call.html';
    if (f === 'index.html') f = 'call.html';
    let file = path.join(PAGE, f);
    if (f === 'callcrypto.js' && !realCrypto) file = path.join(__dirname, 'stub/callcrypto.js');
    if (!file.startsWith(PAGE) && !file.startsWith(__dirname) || !fs.existsSync(file)) { res.writeHead(404); return res.end('no'); }
    res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'content-security-policy': CSP,
      'referrer-policy': 'no-referrer', 'x-content-type-options': 'nosniff', 'cache-control': 'no-store' });
    res.end(fs.readFileSync(file));
  });
  return new Promise((ok) => srv.listen(0, '127.0.0.1', () => ok({ port: srv.address().port, rooms, log, close: () => srv.close() })));
}
module.exports = { start, PAGE };
