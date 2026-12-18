#!/usr/bin/env python3
"""OSYR device sync server (runs on the person's server, behind Apache).

Keeps the encrypted items of one person's OSYR devices; it cannot read them (the devices seal everything
before it leaves them). The API is section 3 of docs/SYNC-PROTOCOL.md; Apache passes /osyr-sync/ to
127.0.0.1:8093 (the /osyr-sync prefix is accepted and removed, so either ProxyPass form works).
Standard library only (http.server, sqlite3).

Usage:
  sync-server.py serve [--port 8093] [--data /var/lib/osyr-sync]
  sync-server.py add-space NAME [--quota 2G] [--data DIR]   prints the setup code, once
  sync-server.py list-spaces [--data DIR]
  sync-server.py remove-space NAME [--data DIR]
The three admin commands run on the server by its administrator, never over HTTP. Tokens, setup codes and
invite codes are stored only as SHA-256; no item name, token, code or address goes to the logs.
"""
import argparse
import collections
import contextlib
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
import unicodedata
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIX = "/osyr-sync"
MAX_ITEM = 64 * 1024 * 1024        # one item
MAX_SMALL = 4096                   # pairing slot, rotation wrap, enroll body
DEFAULT_QUOTA = 2 * 1024 ** 3
DATA_DEFAULT = "/var/lib/osyr-sync"
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ"   # letters only, no I, L, O (easy to read and to type)
SETUP_LEN, INVITE_LEN = 16, 8
SETUP_TTL, INVITE_TTL, PAIRING_TTL = 7 * 86400, 600, 1800
MAX_ACTIVE_INVITES = 20            # per space
TOKEN_RATE = (600, 60)             # requests, seconds, per token (a first sync of a full folder needs many)
WRONG_PER_ADDRESS = (5, 60)        # wrong codes, seconds, per client address
WRONG_ALL = (300, 60)              # wrong codes, seconds, all addresses together
NAME_RE = re.compile(r"[0-9a-f]{32}")
DEVICE_RE = re.compile(r"[0-9a-f]{16}")
SLOTS = ("a_pub", "b_pub", "wrap", "b_commit")
SLOT_WRITER = {"a_pub": "inviter", "wrap": "inviter", "b_pub": "joiner", "b_commit": "joiner"}
SLOT_MAX = {"b_commit": 64}       # bytes; the other slots take MAX_SMALL
DRAIN_MAX = 256 * 1024             # bytes read and thrown away after an early refusal (so the answer arrives)

SCHEMA = """
CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, quota INTEGER NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, space TEXT NOT NULL, name TEXT NOT NULL,
    token_hash TEXT UNIQUE NOT NULL, created INTEGER NOT NULL, last_seen INTEGER NOT NULL, code_hash TEXT,
    confirmed INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS codes(hash TEXT PRIMARY KEY, space TEXT NOT NULL, kind TEXT NOT NULL,
    created INTEGER NOT NULL, expires INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0, inviter TEXT);
CREATE TABLE IF NOT EXISTS items(space TEXT NOT NULL, name TEXT NOT NULL, seq INTEGER NOT NULL,
    size INTEGER NOT NULL, gone INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(space, name));
CREATE INDEX IF NOT EXISTS items_seq ON items(space, seq);
CREATE TABLE IF NOT EXISTS pairing(code_hash TEXT NOT NULL, slot TEXT NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY(code_hash, slot));
CREATE TABLE IF NOT EXISTS keys(space TEXT NOT NULL, device TEXT NOT NULL, data BLOB NOT NULL,
    PRIMARY KEY(space, device));
CREATE TABLE IF NOT EXISTS retired(id TEXT PRIMARY KEY);
"""


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def norm_code(s):
    return "".join(c for c in (s or "").upper() if c in CODE_CHARS)[:32]


def new_code(n):
    return "".join(secrets.choice(CODE_CHARS) for _ in range(n))


def parse_quota(text):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGT]?)(?:i?B)?", text.strip(), re.I)
    if not m:
        raise ValueError(f"bad quota: {text!r} (use e.g. 500M or 2G)")
    n = int(float(m.group(1)) * 1024 ** ("KMGT".index(m.group(2).upper()) + 1 if m.group(2) else 0))
    if n <= 0:
        raise ValueError("quota must be above zero")
    return n


def bucket(address):
    """What counts as one visitor: an IPv4 address, or an IPv6 /64."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6 and ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address) + "/64"
    return address


def good_text(v, maxlen):
    """A short name: no control characters (C0, C1) and no invisible or direction-changing ones (Cf: bidi
    overrides would make a device's name read as another in a notice or a question)."""
    return isinstance(v, str) and 1 <= len(v) <= maxlen and not any(
        unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Co", "Cs", "Cn") for c in v)


class App:
    """The state of one server: data folder, database, rate counters, clock (injectable for tests)."""

    def __init__(self, data, clock=time.time):
        self.data, self.clock = data, clock
        os.makedirs(data, mode=0o700, exist_ok=True)
        self.dbpath = os.path.join(data, "sync.db")
        os.close(os.open(self.dbpath, os.O_CREAT | os.O_RDWR, 0o600))
        self.local = threading.local()
        db = self.db()
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        if "confirmed" not in [r[1] for r in db.execute("PRAGMA table_info(devices)")]:  # (a database from before)
            db.execute("ALTER TABLE devices ADD COLUMN confirmed INTEGER NOT NULL DEFAULT 1")
        self.lock = threading.Lock()
        self.token_hits = {}
        self.wrong = {}
        self.wrong_all = []
        self.drop_stale_files()

    # -- plumbing --------------------------------------------------------------------------
    def now(self):
        return int(self.clock())

    def db(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = sqlite3.connect(self.dbpath, timeout=30, isolation_level=None)
            self.local.c = c
        return c

    @contextlib.contextmanager
    def tx(self):
        db = self.db()
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")

    def space_dir(self, space):
        return os.path.join(self.data, space)

    def drop_stale_files(self):
        for e in os.scandir(self.data):
            if e.is_dir(follow_symlinks=False):
                for f in os.scandir(e.path):
                    if f.name.startswith(".tmp-"):
                        os.unlink(f.path)

    def purge(self):
        now = self.now()
        with self.tx() as db:
            db.execute("DELETE FROM pairing WHERE code_hash IN (SELECT hash FROM codes "
                       "WHERE kind='invite' AND created + ? <= ?)", (PAIRING_TTL, now))
            db.execute("DELETE FROM codes WHERE kind='invite' AND created + ? <= ?", (PAIRING_TTL, now))
            db.execute("DELETE FROM codes WHERE kind='setup' AND expires < ?", (now,))
            # A joiner its inviter never confirmed (the pairing was stopped, timed out or declined) goes
            db.execute("DELETE FROM keys WHERE device IN (SELECT id FROM devices WHERE confirmed=0 AND created + ? <= ?)",
                       (PAIRING_TTL, now))
            db.execute("DELETE FROM devices WHERE confirmed=0 AND created + ? <= ?", (PAIRING_TTL, now))

    # -- admin -----------------------------------------------------------------------------
    def add_space(self, name, quota):
        if not good_text(name, 64):
            raise ValueError("space name: 1 to 64 printable characters")
        space, code, now = secrets.token_hex(16), new_code(SETUP_LEN), self.now()
        try:
            with self.tx() as db:
                db.execute("INSERT INTO spaces(id, name, quota, seq, created) VALUES(?,?,?,0,?)",
                           (space, name, quota, now))
                db.execute("INSERT INTO codes(hash, space, kind, created, expires) VALUES(?,?,?,?,?)",
                           (sha(code), space, "setup", now, now + SETUP_TTL))
        except sqlite3.IntegrityError:
            raise ValueError(f"a space called {name!r} exists already")
        os.makedirs(self.space_dir(space), mode=0o700, exist_ok=True)
        return code

    def list_spaces(self):
        db = self.db()
        out = []
        for sid, name, quota, seq in db.execute("SELECT id, name, quota, seq FROM spaces ORDER BY name"):
            used = db.execute("SELECT COALESCE(SUM(size),0) FROM items WHERE space=? AND gone=0", (sid,)).fetchone()[0]
            devs = db.execute("SELECT COUNT(*) FROM devices WHERE space=?", (sid,)).fetchone()[0]
            out.append({"name": name, "id": sid, "quota": quota, "used": used, "devices": devs, "seq": seq})
        return out

    def remove_space(self, name):
        with self.tx() as db:
            row = db.execute("SELECT id FROM spaces WHERE name=?", (name,)).fetchone()
            if not row:
                return False
            sid = row[0]
            db.execute("DELETE FROM pairing WHERE code_hash IN (SELECT hash FROM codes WHERE space=?)", (sid,))
            for t in ("codes", "devices", "items", "keys"):
                db.execute(f"DELETE FROM {t} WHERE space=?", (sid,))
            db.execute("DELETE FROM spaces WHERE id=?", (sid,))
        shutil.rmtree(self.space_dir(sid), ignore_errors=True)
        return True

    # -- rate limits -----------------------------------------------------------------------
    def token_limited(self, th):
        n, window = TOKEN_RATE
        now = self.clock()
        with self.lock:
            h = self.token_hits.setdefault(th, collections.deque())
            while h and now - h[0] >= window:
                h.popleft()
            if len(h) >= n:
                return True
            h.append(now)
            if len(self.token_hits) > 2000:
                for k in [k for k, v in self.token_hits.items() if not v or now - v[-1] >= window]:
                    del self.token_hits[k]
            return False

    def enroll_blocked(self, who):
        now = self.clock()
        with self.lock:
            mine = [t for t in self.wrong.get(who, []) if now - t < WRONG_PER_ADDRESS[1]]
            self.wrong_all[:] = [t for t in self.wrong_all if now - t < WRONG_ALL[1]]
            return len(mine) >= WRONG_PER_ADDRESS[0] or len(self.wrong_all) >= WRONG_ALL[0]

    def note_wrong(self, who):
        now = self.clock()
        with self.lock:
            self.wrong[who] = [t for t in self.wrong.get(who, []) if now - t < WRONG_PER_ADDRESS[1]] + [now]
            self.wrong_all.append(now)
            if len(self.wrong) > 1000:
                for k in [k for k, v in self.wrong.items() if now - v[-1] >= WRONG_PER_ADDRESS[1]]:
                    del self.wrong[k]

    # -- enroll, devices, invites ----------------------------------------------------------
    def enroll(self, code, name, device=None):
        """The new device as {space, device, token}, or None when the code is wrong, used or expired, or False
        when the id the device chose is taken. The device makes its id itself (16 hex) and commits to it in the
        pairing: the server only stores it (an old client without one gets one made here)."""
        h, now = sha(code), self.now()
        with self.tx() as db:
            row = db.execute("SELECT hash, space, kind, expires, used FROM codes WHERE hash=?", (h,)).fetchone()
            if row is None or not hmac.compare_digest(row[0], h) or row[4] or row[3] <= now:
                return None
            if device is not None and (db.execute("SELECT 1 FROM devices WHERE id=?", (device,)).fetchone()
                                       or db.execute("SELECT 1 FROM retired WHERE id=?", (device,)).fetchone()):
                return False  # (the code is not used up: the device makes another id and tries again)
            db.execute("UPDATE codes SET used=1 WHERE hash=?", (h,))
            token, device = secrets.token_urlsafe(32), device or secrets.token_hex(8)
            # A device that enrols with an invite may only pair until its inviter confirms it (confirm())
            db.execute("INSERT INTO devices(id, space, name, token_hash, created, last_seen, code_hash, confirmed) "
                       "VALUES(?,?,?,?,?,?,?,?)",
                       (device, row[1], name, sha(token), now, now, h if row[2] == "invite" else None,
                        0 if row[2] == "invite" else 1))
        return {"space": row[1], "device": device, "token": token}

    def auth(self, header):
        """(device, space, token_hash, confirmed) for a valid Bearer token, else None."""
        if not header.startswith("Bearer "):
            return None
        th = sha(header[7:].strip())
        row = self.db().execute("SELECT id, space, token_hash, last_seen, confirmed FROM devices WHERE token_hash=?",
                                (th,)).fetchone()
        if row is None or not hmac.compare_digest(row[2], th):
            return None
        now = self.now()
        if now - row[3] >= 60:
            self.db().execute("UPDATE devices SET last_seen=? WHERE id=?", (now, row[0]))
        return row[0], row[1], th, bool(row[4])

    def confirm(self, space, inviter, device):
        """The inviter confirms the device that enrolled with its invite: from then on a full member.
        True, or None (no such waiting device), or False (not this device's inviter)."""
        with self.tx() as db:
            row = db.execute("SELECT d.confirmed, c.inviter FROM devices d LEFT JOIN codes c ON c.hash = d.code_hash "
                             "WHERE d.id=? AND d.space=?", (device, space)).fetchone()
            if row is None or row[0]:
                return None
            if row[1] != inviter:
                return False
            db.execute("UPDATE devices SET confirmed=1 WHERE id=? AND space=?", (device, space))
        return True

    def invite(self, space, device):
        self.purge()
        now = self.now()
        with self.tx() as db:
            active = db.execute("SELECT COUNT(*) FROM codes WHERE space=? AND kind='invite' AND created + ? > ?",
                                (space, PAIRING_TTL, now)).fetchone()[0]
            if active >= MAX_ACTIVE_INVITES:
                return None
            while True:
                code = new_code(INVITE_LEN)
                if not db.execute("SELECT 1 FROM codes WHERE hash=?", (sha(code),)).fetchone():
                    break
            db.execute("INSERT INTO codes(hash, space, kind, created, expires, inviter) VALUES(?,?,?,?,?,?)",
                       (sha(code), space, "invite", now, now + INVITE_TTL, device))
        return {"code": code, "expires": now + INVITE_TTL}

    def pairing_access(self, space, device, code):
        """(hash, role) when this device may use the invite's slots ("inviter", or "joiner" for the device
        that enrolled with it) and the invite is under 30 minutes old; else None."""
        h = sha(code)
        row = self.db().execute("SELECT hash, created, inviter FROM codes WHERE hash=? AND space=? AND kind='invite'",
                                (h, space)).fetchone()
        if row is None or not hmac.compare_digest(row[0], h) or row[1] + PAIRING_TTL <= self.now():
            return None
        if device == row[2]:
            return h, "inviter"
        joined = self.db().execute("SELECT 1 FROM devices WHERE id=? AND space=? AND code_hash=?",
                                   (device, space, h)).fetchone()
        return (h, "joiner") if joined else None

    def pairing_put(self, h, slot, data):
        """Write-once: False when the slot is already filled (INSERT OR IGNORE is atomic)."""
        return self.db().execute("INSERT OR IGNORE INTO pairing(code_hash, slot, data) VALUES(?,?,?)",
                                 (h, slot, data)).rowcount == 1

    def pairing_get(self, h, slot):
        row = self.db().execute("SELECT data FROM pairing WHERE code_hash=? AND slot=?", (h, slot)).fetchone()
        return bytes(row[0]) if row else None

    def devices(self, space):
        return [{"device": i, "name": n, "created": c, "last_seen": s, "confirmed": bool(f)} for i, n, c, s, f in
                self.db().execute("SELECT id, name, created, last_seen, confirmed FROM devices WHERE space=? "
                                  "ORDER BY created, id", (space,))]

    def forget(self, space, device):
        with self.tx() as db:
            if db.execute("DELETE FROM devices WHERE id=? AND space=?", (device, space)).rowcount == 0:
                return False
            db.execute("DELETE FROM keys WHERE space=? AND device=?", (space, device))
            db.execute("INSERT OR IGNORE INTO retired(id) VALUES(?)", (device,))  # (never given again)
        return True

    def device_in(self, space, device):
        return self.db().execute("SELECT 1 FROM devices WHERE id=? AND space=?", (device, space)).fetchone() is not None

    def keys_put(self, space, device, data):
        self.db().execute("INSERT OR REPLACE INTO keys(space, device, data) VALUES(?,?,?)", (space, device, data))

    def keys_get(self, space, device):
        row = self.db().execute("SELECT data FROM keys WHERE space=? AND device=?", (space, device)).fetchone()
        return bytes(row[0]) if row else None

    # -- items -----------------------------------------------------------------------------
    def room(self, space, name):
        """Bytes a new version of this item may have, by the quota."""
        db = self.db()
        quota = db.execute("SELECT quota FROM spaces WHERE id=?", (space,)).fetchone()[0]
        used = db.execute("SELECT COALESCE(SUM(size),0) FROM items WHERE space=? AND gone=0", (space,)).fetchone()[0]
        old = db.execute("SELECT size FROM items WHERE space=? AND name=? AND gone=0", (space, name)).fetchone()
        return quota - used + (old[0] if old else 0)

    def item_seq(self, space, name):
        row = self.db().execute("SELECT seq, gone FROM items WHERE space=? AND name=?", (space, name)).fetchone()
        return row

    def put_item(self, space, name, tmp, size, if_seq):
        """Install the written temporary file as the item, if its seq is still `if_seq`. One transaction
        (BEGIN IMMEDIATE) takes the check, the quota test, the new seq and the file replace together, so two
        writers cannot both win. Returns ("ok", seq), ("conflict", seq) or ("quota", None)."""
        with self.tx() as db:
            row = db.execute("SELECT seq, size, gone FROM items WHERE space=? AND name=?", (space, name)).fetchone()
            cur = row[0] if row else 0
            if cur != if_seq:
                return "conflict", cur
            quota, seq = db.execute("SELECT quota, seq FROM spaces WHERE id=?", (space,)).fetchone()
            used = db.execute("SELECT COALESCE(SUM(size),0) FROM items WHERE space=? AND gone=0", (space,)).fetchone()[0]
            old = row[1] if row and not row[2] else 0
            if used - old + size > quota:
                return "quota", None
            seq += 1
            db.execute("UPDATE spaces SET seq=? WHERE id=?", (seq, space))
            db.execute("INSERT OR REPLACE INTO items(space, name, seq, size, gone) VALUES(?,?,?,?,0)",
                       (space, name, seq, size))
            os.replace(tmp, os.path.join(self.space_dir(space), name))
            return "ok", seq

    def delete_item(self, space, name, if_seq):
        """("ok", seq), ("conflict", seq) or ("missing", None)."""
        with self.tx() as db:
            row = db.execute("SELECT seq, gone FROM items WHERE space=? AND name=?", (space, name)).fetchone()
            if row is None or row[1]:
                return "missing", None
            if row[0] != if_seq:
                return "conflict", row[0]
            seq = db.execute("SELECT seq FROM spaces WHERE id=?", (space,)).fetchone()[0] + 1
            db.execute("UPDATE spaces SET seq=? WHERE id=?", (seq, space))
            db.execute("UPDATE items SET seq=?, size=0, gone=1 WHERE space=? AND name=?", (seq, space, name))
            try:
                os.unlink(os.path.join(self.space_dir(space), name))
            except FileNotFoundError:
                pass
            return "ok", seq

    def changes(self, space, since, limit):
        rows = self.db().execute("SELECT name, seq, size, gone FROM items WHERE space=? AND seq>? ORDER BY seq LIMIT ?",
                                 (space, since, limit + 1)).fetchall()
        seq = self.db().execute("SELECT seq FROM spaces WHERE id=?", (space,)).fetchone()[0]
        return {"seq": seq, "more": len(rows) > limit,
                "items": [{"name": n, "seq": s, "size": z, "gone": bool(g)} for n, s, z, g in rows[:limit]]}


class Handler(BaseHTTPRequestHandler):
    server_version = "osyr-sync"
    sys_version = ""
    timeout = 60          # a client that stops sending does not hold a thread for ever

    def log_message(self, fmt, *a):
        pass              # nothing about requests is logged: they carry names, tokens and codes

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    # -- answers ---------------------------------------------------------------------------
    def send_bytes(self, code, body, ctype, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj, extra=()):
        self.send_bytes(code, json.dumps(obj).encode(), "application/json", extra)

    def error(self, code, text, extra=()):
        self.send_json(code, {"error": text}, extra)

    def client_ip(self):
        # One proxy (Apache on this machine) appends the real address at the end of X-Forwarded-For. From
        # any other peer the header means nothing.
        peer = self.client_address[0]
        if peer not in ("127.0.0.1", "::1"):
            return peer
        last = ",".join(self.headers.get_all("X-Forwarded-For", [])).split(",")[-1].strip()
        try:
            ipaddress.ip_address(last)
        except ValueError:
            return peer
        return last

    # -- bodies ----------------------------------------------------------------------------
    def body_length(self, maxlen):
        """Content-Length, checked BEFORE a byte of the body is read; None after answering 411/400/413."""
        cl = self.headers.get("Content-Length")
        if cl is None:
            self.error(411, "Content-Length required")
        elif not (cl.isascii() and cl.isdigit()):
            self.error(400, "bad Content-Length")
        elif int(cl) > maxlen:
            self.error(413, "too large")
        else:
            return int(cl)
        return None

    def read_body(self, n):
        self.consumed = True
        chunks, left = [], n
        while left:
            c = self.rfile.read(min(left, 1 << 16))
            if not c:
                return None
            chunks.append(c)
            left -= len(c)
        return b"".join(chunks)

    def small_body(self):
        n = self.body_length(MAX_SMALL)
        if n is None:
            return None
        b = self.read_body(n)
        if b is None:
            self.error(400, "body truncated")
        return b

    def drain(self):
        """After an answer that left a body unread, shut our side and throw away a bounded amount, so
        the client sees the answer instead of a reset."""
        cl = self.headers.get("Content-Length") if hasattr(self, "headers") else None
        if getattr(self, "consumed", True) or not (cl and cl.isascii() and cl.isdigit() and int(cl) > 0):
            return
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(10)
            # A body up to one item's size is read whole: a proxy in front (Apache) sends all of it before it
            # reads the answer, and turns an early close into a 502 the client cannot tell from a crash
            left = int(cl) if int(cl) <= MAX_ITEM else DRAIN_MAX
            while left > 0:
                c = self.connection.recv(min(left, 65536))
                if not c:
                    break
                left -= len(c)
        except OSError:
            pass

    # -- routing ---------------------------------------------------------------------------
    def dispatch(self, method):
        self.app = self.server.app
        self.consumed = False
        self.close_connection = True
        try:
            self.route(method)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except (sqlite3.Error, OSError) as e:
            print(f"error: {type(e).__name__}", file=sys.stderr, flush=True)   # the type only, never details
            try:
                self.error(500, "server error")
            except OSError:
                pass
        finally:
            self.drain()

    def route(self, method):
        path, _, query = self.path.partition("?")
        if path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        if self.headers.get("Transfer-Encoding") is not None:
            return self.error(411, "chunked bodies are not accepted")
        parts = path.split("/")
        if len(parts) < 3 or parts[0] != "" or parts[1] != "v1":
            return self.error(404, "not found")
        res, rest = parts[2], parts[3:]
        q = urllib.parse.parse_qs(query, keep_blank_values=True)
        if res == "enroll" and not rest:
            return self.enroll() if method == "POST" else self.error(405, "method not allowed")
        who = self.app.auth(self.headers.get("Authorization", ""))
        if who is None:
            return self.error(401, "unknown token")
        device, space, th, confirmed = who
        if self.app.token_limited(th):
            return self.error(429, "too many requests", [("Retry-After", "60")])
        self.device, self.space = device, space
        if not confirmed and res != "pairing":
            return self.error(403, "waiting for the inviting device to confirm this one")
        if res == "invite" and not rest:
            return self.invite() if method == "POST" else self.error(405, "method not allowed")
        if res == "changes" and not rest:
            return self.changes(q) if method == "GET" else self.error(405, "method not allowed")
        if res == "devices" and not rest:
            return self.send_json(200, self.app.devices(space)) if method == "GET" else self.error(405, "method not allowed")
        if res == "devices" and len(rest) == 1:
            return self.forget(rest[0]) if method == "DELETE" else self.error(405, "method not allowed")
        if res == "devices" and len(rest) == 2 and rest[1] == "confirm":
            return self.confirm(rest[0]) if method == "POST" else self.error(405, "method not allowed")
        if res == "pairing" and len(rest) == 1:
            if method in ("GET", "PUT"):
                return self.pairing(method, rest[0], q)
            return self.error(405, "method not allowed")
        if res == "items" and len(rest) == 1:
            if method in ("GET", "PUT", "DELETE"):
                return self.item(method, rest[0])
            return self.error(405, "method not allowed")
        if res == "keys" and len(rest) == 1:
            if method in ("GET", "PUT"):
                return self.keys(method, rest[0])
            return self.error(405, "method not allowed")
        return self.error(404, "not found")

    # -- calls -----------------------------------------------------------------------------
    def enroll(self):
        who = bucket(self.client_ip())
        if self.app.enroll_blocked(who):
            return self.error(429, "too many wrong codes, wait a minute", [("Retry-After", "60")])
        raw = self.small_body()
        if raw is None:
            return
        try:
            d = json.loads(raw.decode("utf-8"))   # strict UTF-8 (json.loads(bytes) would guess UTF-16 and UTF-32)
        except (ValueError, RecursionError):      # (4 KB of "[" is deeper than Python's recursion limit)
            d = None
        if not isinstance(d, dict) or not isinstance(d.get("code"), str) or not good_text(d.get("name"), 64):
            return self.error(400, "code and name required")
        code = norm_code(d["code"])
        device = d.get("device")
        if device is not None and not (isinstance(device, str) and re.fullmatch(r"[0-9a-f]{16}", device)):
            return self.error(400, "a device id is 16 hex characters")
        res = self.app.enroll(code, d["name"], device) if len(code) in (SETUP_LEN, INVITE_LEN) else None
        if res is False:
            return self.error(409, "that device id is taken")
        if res is None:
            self.app.note_wrong(who)
            return self.error(403, "wrong or expired code")
        self.send_json(200, res)

    def invite(self):
        res = self.app.invite(self.space, self.device)
        if res is None:
            return self.error(429, "too many open invites, wait for them to expire")
        self.send_json(200, res)

    def pairing(self, method, slot, q):
        if slot not in SLOTS:
            return self.error(400, "bad slot")
        code = norm_code(self.headers.get("X-Pair-Code", ""))   # a header, not the URL: URLs end up in web server logs
        if len(code) != INVITE_LEN:
            return self.error(400, "X-Pair-Code header required")
        access = self.app.pairing_access(self.space, self.device, code)
        if access is None:
            return self.error(403, "not for this device, or expired")
        h, role = access
        if method == "PUT":
            if SLOT_WRITER[slot] != role:
                return self.error(403, f"only the {SLOT_WRITER[slot]} writes {slot}")
            n = self.body_length(SLOT_MAX.get(slot, MAX_SMALL))
            if n is None:
                return
            data = self.read_body(n)
            if data is None:
                return self.error(400, "body truncated")
            if not self.app.pairing_put(h, slot, data):
                return self.send_json(409, {"error": "slot already written"})
            return self.send_json(200, {"ok": True})
        data = self.app.pairing_get(h, slot)
        if data is None:
            return self.error(404, "empty")
        self.send_bytes(200, data, "application/octet-stream")

    def confirm(self, dev):
        if not DEVICE_RE.fullmatch(dev):
            return self.error(400, "bad device id")
        done = self.app.confirm(self.space, self.device, dev)
        if done is None:
            return self.error(404, "no device of this space waits for confirmation under that id")
        if done is False:
            return self.error(403, "only the device that invited it confirms it")
        self.send_json(200, {"ok": True})

    def forget(self, dev):
        if not DEVICE_RE.fullmatch(dev):
            return self.error(400, "bad device id")
        if not self.app.forget(self.space, dev):
            return self.error(404, "no such device")
        self.send_json(200, {"ok": True})

    def changes(self, q):
        try:
            since = int((q.get("since") or ["0"])[0])
            limit = int((q.get("limit") or ["1000"])[0])
        except ValueError:
            return self.error(400, "since and limit are numbers")
        if since < 0 or limit < 1:
            return self.error(400, "bad since or limit")
        self.send_json(200, self.app.changes(self.space, since, min(limit, 1000)))

    def keys(self, method, dev):
        if not DEVICE_RE.fullmatch(dev):
            return self.error(400, "bad device id")
        if not self.app.device_in(self.space, dev):
            return self.error(404, "no such device")
        if method == "PUT":
            data = self.small_body()
            if data is None:
                return
            self.app.keys_put(self.space, dev, data)
            return self.send_json(200, {"ok": True})
        if dev != self.device:
            return self.error(403, "a device reads only its own")
        data = self.app.keys_get(self.space, dev)
        if data is None:
            return self.error(404, "nothing for this device")
        self.send_bytes(200, data, "application/octet-stream")

    def if_seq(self):
        v = self.headers.get("If-Seq")
        if v is None or not (v.isascii() and v.isdigit()) or len(v) > 18:
            self.error(400, "If-Seq required (a number, 0 = must be new)")
            return None
        return int(v)

    def item(self, method, name):
        if not NAME_RE.fullmatch(name):
            return self.error(400, "bad item name")
        app, space = self.app, self.space
        if method == "GET":
            row = app.item_seq(space, name)       # seq first, then the file: never a newer seq than the bytes
            if row is None or row[1]:
                return self.error(404, "no such item")
            try:
                f = open(os.path.join(app.space_dir(space), name), "rb")
            except FileNotFoundError:
                return self.error(404, "no such item")
            with f:
                size = os.fstat(f.fileno()).st_size
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("X-Seq", str(row[0]))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while True:
                    c = f.read(1 << 16)
                    if not c:
                        break
                    self.wfile.write(c)
            return
        seq = self.if_seq()
        if seq is None:
            return
        if method == "DELETE":
            st, cur = app.delete_item(space, name, seq)
            if st == "missing":
                return self.error(404, "no such item")
            if st == "conflict":
                return self.send_json(409, {"error": "changed meanwhile", "seq": cur})
            return self.send_json(200, {"seq": cur})
        # PUT: the length is judged before the body is read
        n = self.body_length(MAX_ITEM)
        if n is None:
            return
        if n > app.room(space, name):
            return self.error(507, "space full")
        tmp = os.path.join(app.space_dir(space), ".tmp-" + secrets.token_hex(8))
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            self.consumed = True
            with os.fdopen(fd, "wb") as f:
                left = n
                while left:
                    c = self.rfile.read(min(left, 1 << 16))
                    if not c:
                        break
                    f.write(c)
                    left -= len(c)
                if left:
                    return self.error(400, "body truncated")
                f.flush()
                os.fsync(f.fileno())
            st, cur = app.put_item(space, name, tmp, n, seq)
        finally:
            try:
                os.unlink(tmp)          # only still there when it was not installed
            except FileNotFoundError:
                pass
        if st == "ok":
            return self.send_json(200, {"seq": cur})
        if st == "conflict":
            return self.send_json(409, {"error": "changed meanwhile", "seq": cur})
        self.error(507, "space full")


def make_server(app, port=0, host="127.0.0.1"):
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.app = app
    return srv


def purge_loop(app):
    while True:
        time.sleep(3600)
        try:
            app.purge()
        except sqlite3.Error as e:
            print(f"purge failed: {type(e).__name__}", file=sys.stderr, flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description="OSYR device sync server")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--data", default=DATA_DEFAULT, help="data folder (default %(default)s)")
        return sp
    s = common(sub.add_parser("serve", help="run the server on 127.0.0.1"))
    s.add_argument("--port", type=int, default=8093)
    s = common(sub.add_parser("add-space", help="make a space and print its setup code (once)"))
    s.add_argument("name")
    s.add_argument("--quota", default="2G")
    common(sub.add_parser("list-spaces"))
    s = common(sub.add_parser("remove-space", help="delete a space and all its items"))
    s.add_argument("name")
    args = p.parse_args(argv)
    os.umask(0o077)
    try:
        app = App(args.data)
        if args.cmd == "add-space":
            code = app.add_space(args.name, parse_quota(args.quota))
            print(f"space {args.name!r} made. Setup code (shown once, valid 7 days): {code}")
        elif args.cmd == "list-spaces":
            for sp in app.list_spaces():
                print(f"{sp['name']}\t{sp['id']}\tused {sp['used']} of {sp['quota']} bytes\t{sp['devices']} devices")
        elif args.cmd == "remove-space":
            if not app.remove_space(args.name):
                print(f"sync-server: no space called {args.name!r}", file=sys.stderr)
                return 1
            print(f"space {args.name!r} removed")
        else:
            threading.Thread(target=purge_loop, args=(app,), daemon=True).start()
            srv = make_server(app, args.port)
            print(f"sync-server on 127.0.0.1:{args.port}, data in {args.data}", flush=True)
            srv.serve_forever()
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f"sync-server: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
