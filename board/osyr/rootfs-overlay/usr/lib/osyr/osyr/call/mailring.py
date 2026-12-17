"""Ring mode, the receiver's half (docs/CALLS-PLAN.md 5.10, R2): this device watches the person's mailbox and rings
like a phone for a call invitation from a VERIFIED contact. Anything else stays a mail.

Off by default: `osyr call mailring on` (the person's alone, at a terminal, after the consent text) turns on the user
unit osyr-mail-ring.service, whose program (/usr/lib/osyr/osyr-mail-ring) runs main() here. Written so that the phone
can run the same module unchanged in a thread of its own (RING-MODE-PLAN 4.2): nothing systemd or desktop is imported
at module level; the IMAP connection, the clock, the notices and the ringing are injected (Watcher's arguments).

The mailbox: a second IMAP connection of its own (Mail's sync keeps its own), over TLS with the certificate checked
(Mail's own rules: mail_net.load_account / tls / imap_login, so a refused certificate or a plain-text server is
never used), INBOX opened READ-ONLY (EXAMINE; Spam is never read), IDLE re-issued every IDLE_S seconds, or a look
every POLL_S seconds when the server has no IDLE (the status says so). Only BODY.PEEK, so no flag of a mail changes;
of each new mail only a few header fields and the first PART_MAX bytes of its text are fetched. A mail is never
moved, flagged or deleted: it stays the fallback (its link works in any mail program).

What makes a mail ring (the plan's section 2.3 as its security review rewrote it; every step in this order, and
nothing touches the network before the last one):
  1. tag pattern: 1 to 4 X-OSYR-Ring header values, raw (never decoded), one of them of the strict pattern
     (ringkey.ring_tag_parse);                                          else MAILRING_BAD_TAG (no header: nothing)
  2. kid lookup: its kid is one of this device's pair ring keys made with this device's card;     else BAD_TAG
     (and a mail from the person's own address never rings: MAILRING_OWN)
  3. the plain-text part holds exactly ONE call link of the configured server (email.policy.default; HTML-only,
     two links, no link: not an invitation);                                                  else MAILRING_NO_LINK
  4. MAC: ringkey.ring_tag_check with the address of the account this device is logged in to (never the mail's To)
     and this device's card fingerprint;                                                          else BAD_TAG
  5. the card that made the tag is a verified ring card of a contact NOW (trust.ring_cards); the name shown is that
     contact's, from the person's own contacts, never anything of the mail;           else MAILRING_NOT_VERIFIED
  6. time: the tag's t no more than AHEAD_S after the provider's INTERNALDATE nor after this clock; MAILRING_BAD_TIME
  7. seen: SHA-256(room) not in the persisted seen-set (pruned after SEEN_KEEP_S);           else MAILRING_SEEN
     fresh: now - t <= FRESH_S; an older valid one is a missed call (MAILRING_STALE, while the link may live)
  8. limits (persisted): LIMITS per contact, ALL_LIMIT over all;     else a quiet "tried N times" (MAILRING_LIMIT)
  9. quiet hours, mute (both skipped for a contact on the "always" list);   else a quiet missed call (_QUIET, _SILENT)
 10. room.peek (within PEEK_BUDGET): "gone" -> nothing rings (MAILRING_GONE); a server that cannot tell (an old one
     without room.peek, answering "bad op"; no network; a limit) -> it rings all the same, and the status says so
 11. ring (MAILRING_RING) through the call listener's ring path (private.Listener): handed to the running card
     listener over its control socket (op ring_mail; same-uid peers only), else a Listener of this process while it
     rings. One ringing owner. On answer the call runs the identity proof (5.6) with that card; a proof that fails
     ends the call and deletes that card's pair keys (private.Listener._ring).

State, 0600: settings in ~/.config/osyr/call/mailring.json ({"on", "hours", "mute_until", "always"}, written by the
command only), the watcher's own in ~/.local/state/osyr/mailring.json ({"v", "uidvalidity", "last_uid", "seen",
"rings", "all", "peeks", "status"}): no address, subject, link, name or key (contacts by a salted hash).
Traces: tools.log, tool "call mailring", fixed codes only.
"""
import email.parser
import email.policy
import email.utils
import fcntl
import hashlib
import imaplib
import json
import os
import re
import socket
import stat
import threading
import time

from .. import filekey, trace
from . import callcrypto as cc
from . import contacts as ct
from . import private as pv
from . import ringkey
from . import store
from . import trust

TOOL = "call mailring"
FRESH_S = 180            # a ring lives this long after the tag's time (then a missed call)
AHEAD_S = pv.RING_SKEW   # 120: how far the tag's time may be after the provider's INTERNALDATE or this clock
MISSED_S = 3600          # a stale invitation is a missed call while its link may still live (the link's life)
HANDOFF_SLACK = 30       # seconds a ring handed to the card listener may take on its way
SEEN_KEEP_S = 7200
CATCHUP_MAX = 50         # newest UIDs looked at after a (re)connection; the rest are skipped unread
CATCHUP_AGE = 3600       # ... and none that arrived longer ago than this
IDLE_S = 9 * 60          # IDLE is re-issued this often (under RFC 2177's 29 minutes and common NAT timeouts)
POLL_S = 60              # a look this often when the server has no IDLE
PART_MAX = 16384         # bytes fetched of the header fields and of the text
LIMITS = ((3, 600), (6, 3600))   # rings per contact: 3 in 10 minutes, 6 in an hour
ALL_LIMIT = (12, 3600)           # rings over all contacts in an hour
PEEK_BUDGET = (5, 60)            # room.peek before a ring, at most 5 a minute (the server blocks at 10 wrong guesses a
                                 # minute per address, shared with room.join; a waiting room costs none)
BACKOFF = (30, 900)              # seconds between connection attempts: first, most
REFUSED_WAIT = 1800              # after a refused login or certificate (the person must fix the account)
SESSION_OK_S = 300               # a session that lived this long starts the backoff again; shorter ones let it grow
LITERAL_MAX = 65536      # a literal the server announces above this drops the connection (ours are at most PART_MAX)
READ_MAX = 4 << 20       # bytes read from the server for one command (or one wait), whatever they are
HANDOFF_WAIT = 3         # seconds the card listener has to take a hand-off ...
HUNG_S = 300             # ... and when it did not, it is not asked again for this long (a missed call meanwhile)
KEEPALIVE = (60, 15, 4)  # TCP keepalive: first probe after 60 s idle, then every 15 s, 4 lost -> the link is dead
CLOCK_NOTE_S = 86400     # status says "the clock may be wrong" for this long after a sign of it
FIELDS = ("FROM", "X-OSYR-RING", "CONTENT-TYPE", "CONTENT-TRANSFER-ENCODING", "MIME-VERSION")
FETCH_ITEMS = (f"(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS ({' '.join(FIELDS)})]<0.{PART_MAX}> "
               f"BODY.PEEK[TEXT]<0.{PART_MAX}>)")
LINK_AT = re.compile(r"#v1\.", re.ASCII)
LINK_SECRET = re.compile(r"[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])", re.ASCII)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
UID_RE = re.compile(rb"\bUID (\d{1,10})\b")
DATE_RE = re.compile(rb'INTERNALDATE "[^"]{1,40}"')
NEW_MSG = re.compile(rb"\d{1,10} \(")
SALT = b"osyr mailring contact v1"


TRANSPORT = (OSError, EOFError, imaplib.IMAP4.abort)   # the connection broke (TooMuch is one: dropped on purpose)


class MailringError(Exception):
    """A connection that cannot be made: code MAILRING_CONNECT | _LOGIN | _CERT | _NO_ACCOUNT."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# --- places, settings, state ------------------------------------------------------------------------------------

def settings_path():
    return os.path.join(store.conf_dir(), "mailring.json")


def state_path():
    return os.path.join(trace.state_dir(), "mailring.json")


def _read_json(path, bad=None):
    """A dict from a regular file of this user's, never through a link; {} for anything else. `bad`: a list that gets
    True appended when the file is THERE but cannot be used (a link, not ours, too big, not JSON, unreadable)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return {}
    except OSError:
        if bad is not None:
            bad.append(True)
        return {}
    d = None
    try:
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_size <= 1 << 20:
                d = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        d = None
    if not isinstance(d, dict):
        if bad is not None:
            bad.append(True)
        return {}
    return d


def load_settings():
    """{"on": bool, "hours": [from, to] | None, "mute_until": unix seconds, "always": [folded contact names]}."""
    d = _read_json(settings_path())
    hours = d.get("hours")
    if not (isinstance(hours, list) and len(hours) == 2 and all(type(h) is int for h in hours)
            and pv.parse_hours(f"{hours[0]}-{hours[1]}") == hours):
        hours = None
    mute = d.get("mute_until")
    always = [a for a in d.get("always") or [] if isinstance(a, str) and a][:64]
    return {"on": d.get("on") is True, "hours": hours, "mute_until": mute if type(mute) is int else 0,
            "always": always}


def save_settings(s):
    store.private_dir(store.conf_dir())
    store.write_private(settings_path(), json.dumps({"on": bool(s.get("on")), "hours": s.get("hours"),
                                                     "mute_until": int(s.get("mute_until") or 0),
                                                     "always": list(s.get("always") or [])}))


def load_state(bad=None):
    """The watcher's state; `bad` (a list) gets True when the file is there but could not be read (fail closed)."""
    d = _read_json(state_path(), bad)

    def nums(v):
        return [x for x in v if type(x) in (int, float)][-256:] if isinstance(v, list) else []
    rings = d.get("rings") if isinstance(d.get("rings"), dict) else {}
    seen = d.get("seen") if isinstance(d.get("seen"), dict) else {}
    return {"v": 1,
            "uidvalidity": d.get("uidvalidity") if type(d.get("uidvalidity")) is int else 0,
            "last_uid": d.get("last_uid") if type(d.get("last_uid")) is int else 0,
            "seen": {k: v for k, v in seen.items() if isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k)
                     and type(v) in (int, float)},
            "rings": {k: nums(v) for k, v in rings.items() if isinstance(k, str) and re.fullmatch(r"[0-9a-f]{16}", k)},
            "all": nums(d.get("all")), "peeks": nums(d.get("peeks")), "bad_time": nums(d.get("bad_time")),
            "closed_before": d.get("closed_before") if type(d.get("closed_before")) in (int, float) else 0,
            "clock": d.get("clock") if type(d.get("clock")) in (int, float) else 0,
            "status": d.get("status") if isinstance(d.get("status"), dict) else {}}


def save_state(st):
    store.private_dir(trace.state_dir())
    store.write_private(state_path(), json.dumps(st, separators=(",", ":")))


def contact_key(name):
    """How a contact is counted in the state file: a hash, never the name."""
    return hashlib.sha256(SALT + trust._key(name).encode("utf-8")).hexdigest()[:16]


def in_hours(hours, when):
    """True inside [from, to) of this computer's clock (it may cross midnight: 23-7)."""
    if not hours:
        return False
    h = time.localtime(when).tm_hour
    a, b = hours[0], hours[1] % 24
    return a <= h < b if a < b else (h >= a or h < b)


# --- reading a mail (attacker-controlled bytes: bounded, strict, never decoded beyond the text part) -------------

def header_values(head, name):
    """The raw values of a header (unfolded, NOT decoded: an encoded-word is not a tag)."""
    msg = email.parser.BytesHeaderParser(policy=email.policy.default).parsebytes(bytes(head[:PART_MAX]))
    return [str(v).strip(" \t") for k, v in msg.raw_items() if k.lower() == name.lower()]


def from_addresses(head):
    vals = header_values(head, "from")
    return [a.strip().lower() for _, a in email.utils.getaddresses(vals) if a]


def one_link(head, text, page):
    """The link secret (32 bytes) when the mail's plain-text part holds exactly one call link and it is one of this
    device's call server (page: "https://call.ccmai.org/"), else None. HTML-only mails have none."""
    raw = bytes(head[:PART_MAX]).rstrip(b"\r\n") + b"\r\n\r\n" + bytes(text[:PART_MAX])
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw)
    body = msg.get_body(preferencelist=("plain",))
    if body is None or body.get_content_type() != "text/plain":
        return None
    content = body.get_content()
    if not isinstance(content, str):
        return None
    spots = [m.start() for m in LINK_AT.finditer(content)]
    if len(spots) != 1:
        return None
    i = spots[0]
    if content[max(0, i - len(page)):i] != page:
        return None
    m = LINK_SECRET.match(content, i + 4)
    if not m:
        return None
    try:
        return cc.parse_link("v1." + m.group(0))
    except ValueError:
        return None


def parse_internaldate(meta):
    """Unix seconds of an INTERNALDATE in a FETCH answer, or None for anything else (a hostile server's string: an
    unknown month is a KeyError in imaplib, an odd year an OverflowError...: nothing it sends may raise from here)."""
    try:
        m = DATE_RE.search(meta)
        if not m:
            return None
        t = imaplib.Internaldate2tuple(m.group(0))
        return float(time.mktime(t)) if t else None
    except Exception:  # noqa: BLE001
        return None


def fetch_parts(data):
    """{uid: {"date": unix seconds | None, "head": bytes, "text": bytes}} of a UID FETCH answer (imaplib's list of
    pieces: (meta, literal) tuples and bytes), each part cut at PART_MAX. Whatever the server sent: {} at worst."""
    try:
        return _fetch_parts(data)
    except Exception:  # noqa: BLE001
        return {}


def _fetch_parts(data):
    msgs = []
    for part in (data if isinstance(data, list) else [])[:8 * CATCHUP_MAX + 8]:
        meta, lit = (part[0], part[1]) if isinstance(part, tuple) and len(part) == 2 else (part, None)
        if not isinstance(meta, bytes):
            continue
        if NEW_MSG.match(meta):
            msgs.append({"meta": b"", "head": b"", "text": b""})
        if not msgs:
            continue
        cur = msgs[-1]
        cur["meta"] += meta[:1024]
        if isinstance(lit, bytes):
            section = meta.rsplit(b"BODY[", 1)
            name = section[1].upper() if len(section) == 2 else b""
            if name.startswith(b"HEADER.FIELDS"):
                cur["head"] = lit[:PART_MAX]
            elif name.startswith(b"TEXT"):
                cur["text"] = lit[:PART_MAX]
    out = {}
    for m in msgs:
        u = UID_RE.search(m["meta"])
        if u:
            out[int(u.group(1))] = {"date": parse_internaldate(m["meta"]), "head": m["head"], "text": m["text"]}
    return out


# --- the contact behind a verified card ---------------------------------------------------------------------------

def _cards_json():
    try:
        with open(store.cards_file()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def verified_contact(fp):
    """(name, card text) of the contact for whom `fp` is a verified ring card now (trust.ring_cards), with the name
    as the person wrote it in their contacts; None when it is nobody's (any more)."""
    for key in trust.load():
        if not isinstance(key, str) or fp not in trust.ring_cards(key):
            continue
        for k, v in _cards_json().items():
            if trust._key(k) == key and isinstance(v, str) and trust._fp_of_card(v) == fp:
                return str(k)[:60], v
        for k in trust._more_file():
            if trust._key(k) == key:
                for c in trust.more_cards(k):
                    if trust._fp_of_card(c) == fp:
                        return str(k)[:60], c
        for p in ct.lookup(key):
            if trust._key(p.get("name")) == key and p.get("card") and trust._fp_of_card(p["card"]) == fp:
                return str(p["name"])[:60], p["card"]
    return None


def handoff_info(kw, now=None):
    """The card listener's check of a ring the watcher hands over (op ring_mail): {"s", "fp", "kind", "t"} of the
    right shapes, a tag time still fresh, and a card that is a verified ring card of a contact now. -> the ring's
    info for private.Listener._ring, or None. The name and the card come from here, never from the message."""
    s, fp, kind, t = kw.get("s"), kw.get("fp"), kw.get("kind"), kw.get("t")
    if not (isinstance(s, str) and len(s) <= 64 and isinstance(fp, str) and ringkey.FP_RE.fullmatch(fp)
            and kind in ("voice", "video") and type(t) is int):
        return None
    try:
        secret = cc.parse_link(s)
    except (ValueError, TypeError):
        return None
    now = time.time() if now is None else now
    if now - t > FRESH_S + HANDOFF_SLACK or t - now > AHEAD_S:
        return None
    try:
        contact = verified_contact(fp)
    except (OSError, ValueError, filekey.Locked):
        return None
    if contact is None:
        return None
    return {"s": secret, "card": contact[1], "name": contact[0], "fp": fp, "kind": kind, "t": t, "via": "mail"}


# --- the IMAP connection -----------------------------------------------------------------------------------------

def _since(t):
    g = time.gmtime(t)
    return f"{g.tm_mday:02d}-{MONTHS[g.tm_mon - 1]}-{g.tm_year}"


class TooMuch(imaplib.IMAP4.abort):
    """The server sent more than the watcher reads (a literal above LITERAL_MAX, or READ_MAX for one command): the
    connection is dropped (MAILRING_TOO_BIG) and made again after the backoff."""


def _guard(conn):
    """Bounds what imaplib reads into memory from this connection: it reads a literal whole, whatever size the server
    announces, and keeps untagged answers until the command ends. Its read()/readline() are wrapped (instance
    attributes, imaplib's own _get_response calls them): a literal above LITERAL_MAX, or more than READ_MAX bytes
    for one command, shuts the socket and raises TooMuch."""
    read, readline = getattr(conn, "read", None), getattr(conn, "readline", None)
    if read is None or readline is None or hasattr(conn, "_mailring_used"):
        return       # (no reader, or guarded already: from the greeting on, by mail_connect)
    conn._mailring_used = 0

    def too_much():
        conn._mailring_too_much = True    # (imaplib re-raises it as a plain abort: ImapClient._call tells them apart)
        try:
            conn.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        raise TooMuch("MAILRING_TOO_BIG")

    def count(n):
        conn._mailring_used += n
        if conn._mailring_used > READ_MAX:
            too_much()

    def guarded_read(size):
        if size > LITERAL_MAX:
            too_much()
        data = read(size)
        count(len(data))
        return data

    def guarded_readline():
        line = readline()
        count(len(line))
        return line
    conn.read, conn.readline = guarded_read, guarded_readline


def _keepalive(conn):
    """TCP keepalive on the connection's socket: a mailbox connection that died quietly (a suspend, a wifi change, a
    NAT that forgot it) is noticed in about two minutes, not at the next IDLE."""
    sock = getattr(conn, "sock", None)
    if not isinstance(sock, socket.socket):
        return
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, KEEPALIVE[0])
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, KEEPALIVE[1])
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, KEEPALIVE[2])
    except (OSError, AttributeError):
        pass


class ImapClient:
    """What the watcher needs of an imaplib connection (logged in already). `address`: the account's own address
    (the recipient of every tag; lower case). What the server sends is bounded (_guard) and untagged answers do not
    pile up (_tidy after each command)."""

    def __init__(self, conn, address):
        self.conn = conn
        self.address = str(address or "").strip().lower()
        _guard(conn)
        _keepalive(conn)

    def _begin(self):
        if hasattr(self.conn, "_mailring_used"):
            self.conn._mailring_used = 0

    def _call(self, name, *args, tidy=True, **kw):
        """One imaplib command, bounded (_guard) and tidied; TooMuch when the guard dropped the connection."""
        self._begin()
        try:
            return getattr(self.conn, name)(*args, **kw)
        except imaplib.IMAP4.abort:
            if getattr(self.conn, "_mailring_too_much", False):
                raise TooMuch("MAILRING_TOO_BIG") from None
            raise
        finally:
            if tidy:
                self._tidy()

    def _tidy(self):
        """Drops what the server said besides the answer (kept by imaplib until asked for); remembers only whether a
        new mail came (EXISTS)."""
        d = getattr(self.conn, "untagged_responses", None)
        if isinstance(d, dict):
            exists = "EXISTS" in d
            d.clear()
            if exists:
                d["EXISTS"] = [b"1"]

    @property
    def has_idle(self):
        return "IDLE" in getattr(self.conn, "capabilities", ())

    def examine(self):
        """(UIDVALIDITY, UIDNEXT or None) of INBOX, opened read-only."""
        typ, _ = self._call("select", "INBOX", readonly=True, tidy=False)
        if typ != "OK":
            raise MailringError("MAILRING_NO_INBOX")

        def num(name):
            try:
                v = self.conn.response(name)[1]
                n = int(v[0]) if v and v[0] else None
                return n if n is not None and 0 < n < 1 << 32 else None
            except Exception:  # noqa: BLE001 (whatever the server said)
                return None
        out = num("UIDVALIDITY") or 0, num("UIDNEXT")
        self._tidy()
        return out

    def search(self, lo, since):
        """The UIDs from `lo` up of mails that arrived on or after the day of `since` (the day bounds the answer)."""
        typ, data = self._call("uid", "SEARCH", "UID", f"{max(1, int(lo))}:*", "SINCE", _since(since))
        if typ != "OK":
            raise MailringError("MAILRING_CONNECT")
        out = []
        for chunk in data if isinstance(data, list) else []:
            if isinstance(chunk, bytes):
                out += [int(x) for x in chunk.split() if x.isdigit() and len(x) <= 10]
        return sorted(u for u in set(out) if lo <= u < 1 << 32)

    def dates(self, uids):
        if not uids:
            return {}
        typ, data = self._call("uid", "FETCH", ",".join(str(u) for u in uids), "(UID INTERNALDATE)")
        if typ != "OK":
            raise MailringError("MAILRING_CONNECT")
        return {u: v["date"] for u, v in fetch_parts(data).items()}

    def fetch(self, uid):
        """(INTERNALDATE, header fields, text) of one mail, each part at most PART_MAX bytes, read with BODY.PEEK."""
        typ, data = self._call("uid", "FETCH", str(int(uid)), FETCH_ITEMS)
        if typ != "OK":
            raise MailringError("MAILRING_CONNECT")
        got = fetch_parts(data).get(int(uid))
        return (got["date"], got["head"], got["text"]) if got else (None, b"", b"")

    def wait(self, seconds, stop):
        """Until the server says a mail came (IDLE), `seconds` passed, or `stop` is set. Without IDLE: a look after
        `seconds` (NOOP). -> True when it may be worth looking for new mail."""
        pending = self.conn.untagged_responses.pop("EXISTS", None)   # (one that came during the last commands)
        if pending:
            return True
        self._begin()
        if not self.has_idle:
            if stop.wait(seconds):
                return False
            self._call("noop")
            return True
        try:
            with self.conn.idle(duration=seconds) as idler:
                for typ, _ in idler:
                    if stop.is_set():
                        return False
                    if typ == "EXISTS":
                        return True
        except imaplib.IMAP4.abort:
            if getattr(self.conn, "_mailring_too_much", False):
                raise TooMuch("MAILRING_TOO_BIG") from None
            raise
        finally:
            self._tidy()
        return False

    def abort(self):
        """From another thread: ends a wait at once (the socket is shut)."""
        try:
            self.conn.shutdown()
        except (OSError, AttributeError, imaplib.IMAP4.error):
            pass

    def close(self):
        try:
            self.conn.logout()
        except (OSError, EOFError, imaplib.IMAP4.error, ValueError, AttributeError):
            pass


def _mail_net():
    """Falken Mail's network module (its TLS and account rules), loaded from beside OSYR: /usr/lib/falken/apps/mail
    in the image, the same tree in a checkout. Under a name of its own, never put on sys.path."""
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (os.path.join(here, "..", "..", "..", "falken", "apps", "mail"), "/usr/lib/falken/apps/mail"):
        path = os.path.realpath(os.path.join(base, "mail_net.py"))
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("osyr_mailring_mail_net", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.RUN["name"] = "mailring"      # (its connection steps go to Mail's own log under this run's name)
            return mod
    raise MailringError("MAILRING_NO_MAIL")


def mail_connect():
    """An ImapClient on the person's own Mail account (OSYR): Mail's account file (0600, the person's own, checked by
    mail_net.load_account), Mail's TLS (certificates checked, TLS 1.2 or newer, no plain-text fallback), Mail's login.
    The password is read here for the login only and dropped at once: it is never kept by the watcher, never in an
    argument, a trace or a log (a new connection reads the file again)."""
    net = _mail_net()
    try:
        acc = net.load_account()
    except net.MailError:
        raise MailringError("MAILRING_NO_ACCOUNT") from None
    address = acc.get("address") or ""
    made = []

    class Guarded(net.IMAPConnection):
        """Mail's connection, bounded (_guard) from the greeting on: the greeting, CAPABILITY and LOGIN answers are
        read under the same limits as the rest (imaplib reads a literal whole, whatever size is announced)."""
        def open(self, *a, **kw):
            super().open(*a, **kw)
            made.append(self)
            _guard(self)
    net.IMAPConnection = Guarded     # (this module copy only: _mail_net loads a new one for each connection)

    def too_much():
        return bool(made) and getattr(made[0], "_mailring_too_much", False)
    try:
        conn = net.imap_login(acc)
    except net.MailError as e:
        if too_much():
            raise MailringError("MAILRING_TOO_BIG") from None
        raise MailringError({"LOGIN_FAILED": "MAILRING_LOGIN", "BAD_CERTIFICATE": "MAILRING_CERT"}.get(
            e.code, "MAILRING_CONNECT")) from None
    except (OSError, ValueError, imaplib.IMAP4.error):
        raise MailringError("MAILRING_TOO_BIG" if too_much() else "MAILRING_CONNECT") from None
    finally:
        acc.clear()
        del acc
    return ImapClient(conn, address)


# --- ringing ------------------------------------------------------------------------------------------------------

class Ringer:
    """OSYR's ringing (one ringing owner): the ring goes to the running card listener (osyr-call-ring) over its control
    socket, op ring_mail (the socket is 0600 in the person's runtime folder and answers this same user only); when
    no listener runs, a private.Listener of this process rings, with the control socket only while it rings and the
    call lasts, so `osyr call answer` and Super+Alt+A work the same. -> "handed" | "rung" | "busy"."""

    def __init__(self, server, card, run=None, helper=None, notice=None, speak=None, answer_s=pv.RING_ANSWER_S,
                 peek_every=pv.PEEK_EVERY_S):
        self.server, self.card, self.run, self.helper = server, card, run or store.run_dir(), helper
        self.notice, self.speak, self.answer_s, self.peek_every = notice, speak, answer_s, peek_every
        self.listener = None
        self.thread = None
        self.own_pid = os.getpid()
        self.hung_until = 0     # a card listener that did not take a hand-off is not asked again before this

    def __call__(self, info):
        pid = pv.private_pid(self.run)
        if pid and pid != self.own_pid:
            if time.time() < self.hung_until:
                return "busy"       # (it hung a moment ago: a missed call at once, not HANDOFF_WAIT per mail)
            res, why = pv.ask("ring_mail", self.run, wait=HANDOFF_WAIT, s=cc.link_string(info["s"]), fp=info["fp"],
                              kind=info["kind"], t=info["t"])
            if res is not None:
                self.hung_until = 0
                return "handed" if res.get("ok") else "busy"
            if why != "absent":
                # there, but it did not answer: never a second ringing owner (its socket is the one `osyr call
                # answer` and the keys reach); a missed call, and it is left alone for HUNG_S
                self.hung_until = time.time() + HUNG_S
                trace.record(TOOL, "handoff", "MAILRING_LISTENER_HUNG", None, str(why)[:20])
                return "busy"
        return self.own(info)

    def own(self, info):
        lst = self.listener
        if lst is None:
            lst = self.listener = pv.Listener(server=self.server, helper=self.helper, run=self.run, card=self.card,
                                              notice=self.notice, speak=self.speak, answer_s=self.answer_s,
                                              peek_every=self.peek_every)
        if not lst.ring_lock.acquire(blocking=False):
            return "busy"

        def go():
            ctl = None
            try:
                ctl = pv.Control(lst.handle, lst.run_dir)
                lst._ring(info)
            except Exception:  # noqa: BLE001 (a ring that breaks is a trace, never the watcher's end)
                trace.record(TOOL, "ring", "MAILRING_RING_FAILED")
            finally:
                if ctl is not None:
                    ctl.close()
                if store.read_private(lst.run_dir).get("pid") == os.getpid():   # (the Listener wrote it)
                    try:
                        os.unlink(store.private_state_file(lst.run_dir))
                    except OSError:
                        pass
                lst.ring_lock.release()
        self.thread = threading.Thread(target=go, daemon=True)
        self.thread.start()
        return "rung"

    def stop(self):
        if self.listener is not None:
            self.listener.stop.set()
            if self.listener.session is not None:
                self.listener.session.finish()


def _notify(title, body, tag):
    from .. import notify
    notify.send(title, body, "low", 15000, replace=tag)


# --- the watcher --------------------------------------------------------------------------------------------------

class Watcher:
    """connect() -> an ImapClient (or the like) logged in, or MailringError; server: the call server (peek only);
    card: this device's call card (private.card_load()); ring(info) -> "handed" | "rung" | "busy"; notice(title,
    body, tag): a quiet notice (a missed call); clock: unix seconds."""

    def __init__(self, connect, server, card, ring, notice=None, clock=time.time):
        self.connect, self.server, self.ring = connect, server, ring
        self.notice = notice or _notify
        self.clock = clock
        self.my_fp = trust.fingerprint(cc.xwing_keygen(cc.from_b64url(card["seed"], 32)))
        self.page = pv.page_url(getattr(server, "url", None) or pv.settings()["server"])
        bad = []
        self.state = load_state(bad)
        self.started = clock()
        self.state_bad = None       # None | MAILRING_STATE_BAD (unreadable at start) | MAILRING_STATE_WRITE_FAILED
        if bad:
            # the seen-set is lost: fail closed. Every tag older than this start counts as seen (persisted, so a
            # restart keeps it), and status says so
            self.state["closed_before"] = max(self.state.get("closed_before") or 0, int(self.started) + 1)
            self.state_bad = "MAILRING_STATE_BAD"
            trace.record(TOOL, "state", "MAILRING_STATE_BAD")
        self.examined = False
        self.stop = threading.Event()
        self.client = None
        self.address = ""
        self.peek_state = None        # ok | unsupported (a server without room.peek) | unreachable | budget
        self._quiet = {}              # code -> [last trace time, count since]

    # -- state and traces --
    def save(self):
        try:
            save_state(self.state)
            if self.state_bad == "MAILRING_STATE_WRITE_FAILED":
                self.state_bad = None
        except (OSError, ValueError, TypeError):
            # what this process saw stays in memory (no replay while it runs); a restart then reads an older file:
            # every tag older than this process's start counts as seen from now on (closed_before, when it can write)
            self.state_bad = "MAILRING_STATE_WRITE_FAILED"
            self.state["closed_before"] = max(self.state.get("closed_before") or 0, int(self.started) + 1)
            self.trace("state", "MAILRING_STATE_WRITE_FAILED", quiet=True)

    def set_status(self, mode, code=None):
        self.state["status"] = {"mode": mode, "code": code, "t": int(self.clock()), "peek": self.peek_state,
                                "pid": os.getpid(), "state": self.state_bad}
        self.save()

    def trace(self, event, code, detail=None, quiet=False):
        """A fixed code in tools.log. quiet: at most one line a minute for that code, with how many there were."""
        if quiet:
            now = self.clock()
            last, n = self._quiet.get(code, (None, 0))
            n += 1
            if last is not None and now - last < 60:
                self._quiet[code] = (last, n)
                return
            self._quiet[code] = (now, 0)
            detail = f"n {n}"
        trace.record(TOOL, event, code, None, detail)

    def refuse(self, code):
        self.trace("mail", code, quiet=True)
        return code

    # -- the pipeline --
    def consider(self, date, head, text):
        """One new mail of INBOX: what it is, as a code (None: an ordinary mail). Never raises."""
        try:
            return self._consider(date, head, text)
        except filekey.Locked:
            self.trace("mail", "MAILRING_KEYS_LOCKED", quiet=True)
            return "MAILRING_KEYS_LOCKED"
        except Exception as e:  # noqa: BLE001 (a mail that breaks the parser is a trace, never the loop's end)
            self.trace("mail", "MAILRING_BAD_MAIL", quiet=True)
            self.last_error = type(e).__name__
            return "MAILRING_BAD_MAIL"

    def _consider(self, date, head, text):
        values = header_values(head, "X-OSYR-Ring")
        if not values:
            return None                                                         # an ordinary mail
        # 1. the tag's pattern (more than ringkey.MAX_TAGS values: none counts)
        parsed = [p for p in (ringkey.ring_tag_parse(v) for v in values) if p] if len(values) <= ringkey.MAX_TAGS else []
        if not parsed:
            return self.refuse("MAILRING_BAD_TAG")
        # 2. its kid among this device's pair keys (made with this device's card)
        keys = ringkey.load()["cards"]
        kids = {e["kid_b"] for ents in keys.values() for e in ringkey._good_entries(ents) if e["me"] == self.my_fp}
        if not any(p[0] in kids for p in parsed):
            return self.refuse("MAILRING_BAD_TAG")
        if self.address in from_addresses(head):
            return self.refuse("MAILRING_OWN")
        # 3. exactly one call link in the plain text
        secret = one_link(head, text, self.page)
        if secret is None:
            return self.refuse("MAILRING_NO_LINK")
        room = cc.derive_link(secret)["room"]
        # 4. the MAC, for this account's address and this device's card
        got = ringkey.ring_tag_check(values, keys, room, self.address, self.my_fp)
        if got is None:
            return self.refuse("MAILRING_BAD_TAG")
        # 5. a verified ring card of a contact, now; the name from the person's contacts
        contact = verified_contact(got["card"])
        if contact is None:
            return self.refuse("MAILRING_NOT_VERIFIED")
        name, card = contact
        now, t = self.clock(), got["t"]
        # 6. time against the provider's receipt and this clock
        if date is None or t > date + AHEAD_S:
            self.note_bad_time(now)
            return self.refuse("MAILRING_BAD_TIME")
        clock_behind = t - now > AHEAD_S       # (the provider received it before the tag's time + 120 s: fine; it is
                                               # this computer's clock that is behind: never a ring, a missed call)
        # 7. seen (persisted), then fresh
        seen = {k: v for k, v in self.state["seen"].items() if now - v <= SEEN_KEEP_S}
        mark = hashlib.sha256(room).hexdigest()
        if mark in seen or t < (self.state.get("closed_before") or 0):
            self.state["seen"] = seen
            return self.refuse("MAILRING_SEEN")
        seen[mark] = int(now)
        self.state["seen"] = seen
        self.save()
        if clock_behind:
            self.state["clock"] = int(now)
            self.note_bad_time(now)
            self.missed(name, "mr_body_link")
            self.trace("mail", "MAILRING_CLOCK")
            return "MAILRING_CLOCK"
        if now - t > FRESH_S:
            if now - t <= MISSED_S:
                self.missed(name, "mr_body_link")
            self.trace("mail", "MAILRING_STALE")
            return "MAILRING_STALE"
        # 8. limits (persisted: a restart never resets them)
        hk = contact_key(name)
        mine = [x for x in self.state["rings"].get(hk, []) if now - x < 3600] + [now]
        every = [x for x in self.state["all"] if now - x < ALL_LIMIT[1]] + [now]
        self.state["rings"] = {k: [x for x in v if now - x < 3600] for k, v in self.state["rings"].items()}
        self.state["rings"][hk] = mine
        self.state["rings"] = {k: v for k, v in self.state["rings"].items() if v}
        self.state["all"] = every
        self.save()
        if any(sum(1 for x in mine if now - x < secs) > n for n, secs in LIMITS) or len(every) > ALL_LIMIT[0]:
            self.missed(name, "mr_body_link", tried=len(mine))
            self.trace("mail", "MAILRING_LIMIT")
            return "MAILRING_LIMIT"
        # 9. mute and quiet hours, unless the contact is on the "always" list
        s = load_settings()
        always = trust._key(name) in s["always"]
        if s["mute_until"] > now and not always:
            self.missed(name, "mr_body_muted")
            self.trace("mail", "MAILRING_SILENT")
            return "MAILRING_SILENT"
        if in_hours(s["hours"], now) and not always:
            self.missed(name, "mr_body_quiet")
            self.trace("mail", "MAILRING_QUIET")
            return "MAILRING_QUIET"
        # 10. only now the network: is the call still waiting?
        if self.peek(secret) == "gone":
            self.trace("mail", "MAILRING_GONE")
            return "MAILRING_GONE"
        # 11. ring
        how = self.ring({"s": secret, "card": card, "name": name, "fp": got["card"], "kind": got["kind"], "t": t,
                         "via": "mail"})
        if how == "busy":
            self.missed(name, "mr_body_busy")
            self.trace("mail", "MAILRING_BUSY")
            return "MAILRING_BUSY"
        self.trace("mail", "MAILRING_RING", f"{how} {got['kind']}" + (" peek-unknown" if self.peek_state != "ok" else ""))
        return "MAILRING_RING"

    def note_bad_time(self, now):
        """A tag whose time does not fit: when it happens again within a day, status says the clock may be wrong."""
        bt = [x for x in self.state.get("bad_time") or [] if now - x < CLOCK_NOTE_S][-20:] + [int(now)]
        self.state["bad_time"] = bt
        if len(bt) >= 2:
            self.state["clock"] = int(now)
        self.save()

    def peek(self, secret):
        """"waiting" | "gone" | "unknown" (cannot tell: then it rings all the same)."""
        now = self.clock()
        peeks = [x for x in self.state["peeks"] if now - x < PEEK_BUDGET[1]]
        if len(peeks) >= PEEK_BUDGET[0]:
            self.peek_state = "budget"
            return "unknown"
        self.state["peeks"] = peeks + [now]
        self.save()
        try:
            r = pv.peek_room(self.server, secret)
        except pv.ServerError as e:
            self.peek_state = "unsupported" if e.kind == "bad" else "unreachable"
            self.trace("peek", "MAILRING_PEEK_UNKNOWN", e.kind, quiet=True)
            return "unknown"
        self.peek_state = "ok"
        return r

    def missed(self, name, body, tried=None):
        """A missed call by mail: the history, and one quiet notice (never a sound)."""
        store.add_history({"t": store.now(), "dir": "in", "peer": "private", "name": name, "answered": False,
                           "seconds": 0, "kind": "private", "via": "mail"})
        title = pv.words("mr_tried", who=name, n=tried) if tried else pv.words("mr_missed", who=name)
        try:
            self.notice(title, pv.words(body), "osyr-mailring-missed")
        except Exception:  # noqa: BLE001 (no notice is no reason to stop watching)
            pass

    # -- the mailbox --
    def check_new(self):
        """The mails above the last one looked at (bounded: the newest CATCHUP_MAX, none older than CATCHUP_AGE; the
        rest skipped unread), each through consider(); the last UID kept after each one."""
        st = self.state
        now = self.clock()
        lo = st["last_uid"] + 1
        uids = self.client.search(lo, now - 2 * 86400)
        if not uids:
            return 0
        skipped, uids = uids[:-CATCHUP_MAX], uids[-CATCHUP_MAX:]
        if skipped:
            st["last_uid"] = max(st["last_uid"], skipped[-1])
            self.trace("catchup", "MAILRING_CATCHUP", f"skipped {len(skipped)}")
        try:
            dates = self.client.dates(uids)
        except TooMuch as e:
            self.skip(max(uids), e)
            raise
        except TRANSPORT:
            raise
        except Exception as e:  # noqa: BLE001 (the server's answer broke the reading: skip these, never the end)
            self.skip(max(uids), e)
            raise
        n = 0
        for u in uids:
            if self.stop.is_set():
                break
            d = dates.get(u)
            if d is not None and now - d <= CATCHUP_AGE:
                try:
                    date, head, text = self.client.fetch(u)
                except TooMuch as e:
                    self.skip(u, e)  # (dropped on purpose: that mail is never asked for again)
                    raise
                except TRANSPORT:
                    raise            # (the network: this mail is looked at again after the reconnection)
                except Exception as e:  # noqa: BLE001 (a hostile or broken answer for this mail: skipped, traced)
                    self.skip(u, e)
                    if isinstance(e, imaplib.IMAP4.error):
                        raise        # (imaplib's state after a protocol error is unknown: a new connection)
                    continue
                self.consider(date, head, text)
                n += 1
            st["last_uid"] = max(st["last_uid"], u)
            self.save()
        return n

    def skip(self, uid, e):
        """A mail (or a batch, up to `uid`) whose answer could not be read: never looked at again."""
        self.state["last_uid"] = max(self.state["last_uid"], int(uid))
        self.save()
        self.trace("mail", "MAILRING_TOO_BIG" if isinstance(e, TooMuch) else "MAILRING_BAD_FETCH", type(e).__name__,
                   quiet=True)

    def session(self):
        """One connection's life: open INBOX read-only, catch up, then wait (IDLE or a look every minute)."""
        validity, _ = self.client.examine()
        self.examined = True
        st = self.state
        if st["uidvalidity"] != validity:
            if st["uidvalidity"]:
                self.trace("mailbox", "MAILRING_UIDVALIDITY")
            st["uidvalidity"], st["last_uid"] = validity, 0      # (the seen-set still stops a second ring)
        idle = self.client.has_idle
        if not idle:
            self.trace("mailbox", "MAILRING_NO_IDLE", quiet=True)
        self.set_status("watching" if idle else "polling")
        self.check_new()
        while not self.stop.is_set():
            if not load_settings()["on"]:
                self.stop.set()
                break
            if self.client.wait(IDLE_S if idle else POLL_S, self.stop):
                self.check_new()
            elif idle and not self.stop.is_set():
                self.check_new()      # (after a quiet IDLE: a look all the same, cheap)
            self.set_status("watching" if idle else "polling")

    def run(self):
        """Until stop(): connect, watch, and connect again after a failure (backoff up to BACKOFF[1])."""
        wait = BACKOFF[0]
        self.trace("start", "MAILRING_START")
        while not self.stop.is_set():
            if not load_settings()["on"]:
                break
            self.set_status("connecting")
            try:
                self.client = self.connect()
                self.address = getattr(self.client, "address", "") or ""
            except Exception as e:  # noqa: BLE001
                if not isinstance(e, MailringError):
                    trace.record(TOOL, "connect", "MAILRING_INTERNAL", None, type(e).__name__)
                    e = MailringError("MAILRING_CONNECT")
                self.trace("connect", e.code, quiet=True)
                self.set_status("not connected", e.code)
                if e.code == "MAILRING_NO_ACCOUNT":
                    break
                self.stop.wait(REFUSED_WAIT if e.code in ("MAILRING_LOGIN", "MAILRING_CERT") else wait)
                wait = min(BACKOFF[1], wait * 2)
                continue
            self.examined = False
            began = self.clock()
            try:
                self.session()
                wait = BACKOFF[0]
            except Exception as e:  # noqa: BLE001 (nothing the server sends may end the watcher)
                if self.examined and self.clock() - began >= SESSION_OK_S:
                    wait = BACKOFF[0]     # (that session worked a while: a drop after it starts the backoff again;
                                          # sessions that keep dying young let it grow)
                if not self.stop.is_set():
                    if isinstance(e, MailringError):
                        code = e.code
                    elif isinstance(e, TooMuch):
                        code = "MAILRING_TOO_BIG"
                    elif isinstance(e, TRANSPORT):
                        code = "MAILRING_CONNECT"
                    else:
                        code = "MAILRING_INTERNAL"
                        # (the type only: a message could carry what the server sent)
                        trace.record(TOOL, "session", code, None, type(e).__name__)
                    self.trace("connect", code, type(e).__name__, quiet=True)
                    self.set_status("not connected", code)
                    self.stop.wait(wait)
                    wait = min(BACKOFF[1], wait * 2)
            finally:
                c, self.client = self.client, None
                if c is not None:
                    c.close()
        self.set_status("off")
        self.trace("stop", "MAILRING_STOP")

    def shutdown(self):
        self.stop.set()
        c = self.client
        if c is not None:
            c.abort()


# --- the program (osyr-mail-ring.service) ---------------------------------------------------------------------------

def single():
    """An exclusive lock for this person's one watcher: the fd, or None when another holds it."""
    store.private_dir(trace.state_dir())
    fd = os.open(os.path.join(trace.state_dir(), "mailring.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def main():
    """The watcher of osyr-mail-ring.service. Exit 0 (no restart) when it is turned off or has nothing to watch with;
    1 only for a crash (systemd starts it again, with its backoff; the limits and seen mails are on disk)."""
    if not load_settings()["on"]:
        trace.record(TOOL, "start", "MAILRING_OFF")
        return 0
    try:
        card = pv.card_load()
    except filekey.Locked:
        trace.record(TOOL, "start", "MAILRING_KEYS_LOCKED")
        return 0
    if card is None:
        trace.record(TOOL, "start", "MAILRING_NO_CARD")
        return 0
    lock = single()
    if lock is None:
        trace.record(TOOL, "start", "MAILRING_ALREADY")
        return 0
    import signal
    srv = pv.Server()
    ringer = Ringer(srv, card, helper=pv.helper_command())
    w = Watcher(mail_connect, srv, card, ringer)

    def term(*_):
        ringer.stop()
        w.shutdown()
    signal.signal(signal.SIGTERM, term)
    try:
        w.run()
    except Exception as e:  # noqa: BLE001
        trace.record(TOOL, "crash", "MAILRING_CRASH", None, trace.crash(e))
        return 1
    finally:
        os.close(lock)
    return 0
