"""OSYR sync — the HTTP client of the sync server's API (docs/SYNC-PROTOCOL.md, section 3).

Standard library only (urllib). https only, except http://127.0.0.1, http://localhost and http://[::1]
(for tests). The system's CAs are used, or the file named by SSL_CERT_FILE when it is set (as on the phone).
Redirects are never followed. Every failure is a SyncError subclass; nothing else escapes.
"""
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_ITEM = 64 * 1024 * 1024
MAX_ANSWER = MAX_ITEM + 64 * 1024   # bytes read of any answer: an item, or a page of changes
MAX_WAIT_429 = 120                  # seconds: a longer Retry-After is not waited out


USER_AGENT = "osyr-sync/1"


class SyncError(Exception):
    status = 0

    def __init__(self, message="", status=None):
        super().__init__(message)
        if status is not None:
            self.status = status


class Conflict(SyncError):
    """409: the item changed meanwhile. `.seq` is the server's current seq of it."""
    status = 409

    def __init__(self, seq):
        super().__init__(f"changed meanwhile (seq {seq})")
        self.seq = seq


class Refused(SyncError):
    """401 or 403: token unknown or revoked, wrong or expired code, not your slot."""


class NotFound(SyncError):
    """404."""
    status = 404


class BadRequest(SyncError):
    """400 (or 411): a name, id, slot or number the server does not accept."""
    status = 400


class TooLarge(SyncError):
    """413: over 64 MiB (items) or 4 KiB (pairing slots, keys)."""
    status = 413


class QuotaFull(SyncError):
    """507: the space's quota would be passed."""
    status = 507


class RateLimited(SyncError):
    """429. `.retry_after` is seconds (or None)."""
    status = 429
    retry_after = None


class ServerError(SyncError):
    """5xx, an unreadable answer, or the server not reached (status 0)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _context():
    cafile = os.environ.get("SSL_CERT_FILE")
    if cafile and os.path.isfile(cafile):
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


class Client:
    def __init__(self, base_url, token=None, timeout=30, sleep=time.sleep, retries_429=0):
        u = urllib.parse.urlsplit(base_url)
        local = u.hostname in ("127.0.0.1", "localhost", "::1")
        if u.scheme != "https" and not (u.scheme == "http" and local):
            raise ValueError("sync server URL must be https (http only for 127.0.0.1 or localhost)")
        if not u.hostname or u.query or u.fragment or u.username or u.password:
            raise ValueError("bad sync server URL")
        self.base_url = base_url.rstrip("/")
        self.token, self.timeout, self.sleep, self.retries_429 = token, timeout, sleep, retries_429
        self.space = self.device = None       # set on the Client that enroll() returns
        handlers = [_NoRedirect()]
        if u.scheme == "https":
            handlers.append(urllib.request.HTTPSHandler(context=_context()))
        self._opener = urllib.request.build_opener(*handlers)

    # -- plumbing --------------------------------------------------------------------------
    def _call(self, method, path, body=None, headers=None, ctype=None, auth=True):
        """One call; with retries_429, a 429 is waited out (its Retry-After) and tried again that many times."""
        for attempt in range(self.retries_429 + 1):
            try:
                return self._call_once(method, path, body, headers, ctype, auth)
            except RateLimited as e:
                wait = e.retry_after if e.retry_after is not None else 60
                if attempt == self.retries_429 or wait > MAX_WAIT_429:
                    raise
                self.sleep(wait)

    def _call_once(self, method, path, body=None, headers=None, ctype=None, auth=True):
        h = dict(headers or {})
        # A name of its own: Cloudflare in front of ccmai.org refuses urllib's default agent (error 1010)
        h["User-Agent"] = USER_AGENT
        if auth:
            if not self.token:
                raise Refused("no token: enroll first")
            h["Authorization"] = "Bearer " + self.token
        if body is not None:
            h["Content-Type"] = ctype or "application/octet-stream"
        req = urllib.request.Request(self.base_url + path, data=body, method=method, headers=h)
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                raw = r.read(MAX_ANSWER + 1)
                if len(raw) > MAX_ANSWER:
                    raise ServerError("answer too long", 200)
                return raw, r.headers
        except urllib.error.HTTPError as e:
            try:
                raw = e.read(65536)
            except OSError:
                raw = b""
            raise self._error(e.code, raw, e.headers) from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ServerError(f"server not reached: {type(e).__name__}", 0) from None

    @staticmethod
    def _error(code, raw, headers):
        try:
            d = json.loads(raw)
            if not isinstance(d, dict):
                d = {}
        except ValueError:
            d = {}
        text = str(d.get("error", ""))[:200] or f"HTTP {code}"
        if code == 409:
            seq = d.get("seq")
            return Conflict(seq if isinstance(seq, int) else 0)
        if code in (401, 403):
            return Refused(text, code)
        if code == 404:
            return NotFound(text)
        if code in (400, 411):
            return BadRequest(text, code)
        if code == 413:
            return TooLarge(text)
        if code == 507:
            return QuotaFull(text)
        if code == 429:
            e = RateLimited(text)
            ra = (headers or {}).get("Retry-After", "")
            e.retry_after = int(ra) if ra.isdigit() else None
            return e
        return ServerError(text, code)

    def _json(self, method, path, obj=None, auth=True, shape=None):
        """The answer as JSON; shape(d) checks it (any KeyError, TypeError, ValueError: ServerError)."""
        body = json.dumps(obj).encode() if obj is not None else None
        raw, _ = self._call(method, path, body, ctype="application/json", auth=auth)
        try:
            d = json.loads(raw)
            return shape(d) if shape else d
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise ServerError("unreadable answer", 200) from None

    # -- calls -----------------------------------------------------------------------------
    def enroll(self, code, name, device=None):
        """Use a setup code or an invite code; returns a NEW Client holding the token (with .space, .device).
        device: the id this device made for itself (16 hex); the server refuses one that is taken (Conflict)
        and must give back the same."""
        body = {"code": code, "name": name}
        if device is not None:
            body["device"] = device
        d = self._json("POST", "/v1/enroll", body, auth=False, shape=_enrolled)
        if device is not None and d["device"] != device:
            raise ServerError("the server gave another device id than the one this device chose", 200)
        c = Client(self.base_url, d["token"], self.timeout, self.sleep, self.retries_429)
        c.space, c.device = d["space"], d["device"]
        return c

    def invite(self):
        """-> (code, expires): an 8-letter code, valid 10 minutes; `expires` is unix seconds."""
        d = self._json("POST", "/v1/invite", shape=lambda d: (_str(d["code"]), _int(d["expires"])))
        return d

    def pairing_put(self, slot, code, data):
        """Write-once: a second put to a filled slot raises Conflict (seq 0). Slots: a_pub, b_pub, wrap
        (4 KiB) and b_commit (64 bytes)."""
        self._call("PUT", f"/v1/pairing/{slot}", bytes(data), {"X-Pair-Code": code})

    def pairing_get(self, slot, code):
        """-> bytes; NotFound while the slot is empty."""
        return self._call("GET", f"/v1/pairing/{slot}", headers={"X-Pair-Code": code})[0]

    def devices(self):
        """-> [{device, name, created, last_seen, confirmed}]"""
        return self._json("GET", "/v1/devices", shape=_devices)

    def forget(self, device):
        self._call("DELETE", f"/v1/devices/{device}")

    def confirm(self, device):
        """The inviter: the device that enrolled with its invite becomes a full member (until then it may
        only use the pairing slots). NotFound: no such waiting device; Refused: not its inviter."""
        self._call("POST", f"/v1/devices/{device}/confirm")

    def changes(self, since=0, limit=1000):
        """-> {seq, more, items: [{name, seq, size, gone}]}, in seq order."""
        return self._json("GET", f"/v1/changes?since={int(since)}&limit={int(limit)}", shape=_changes)

    def get(self, name):
        """-> (bytes, seq); NotFound for a missing or deleted item."""
        raw, h = self._call("GET", f"/v1/items/{name}")
        try:
            return raw, int(h["X-Seq"])
        except (KeyError, ValueError):
            raise ServerError("answer without X-Seq", 200) from None

    def put(self, name, data, if_seq):
        """-> the item's new seq. if_seq 0 = must be new. Conflict(seq) on 409."""
        if len(data) > MAX_ITEM:
            raise TooLarge("over 64 MiB")
        raw, _ = self._call("PUT", f"/v1/items/{name}", bytes(data), {"If-Seq": str(int(if_seq))})
        return _seq_of(raw)

    def delete(self, name, if_seq):
        """-> the seq of the deletion mark. Conflict(seq) on 409; NotFound if absent or already deleted."""
        raw, _ = self._call("DELETE", f"/v1/items/{name}", headers={"If-Seq": str(int(if_seq))})
        return _seq_of(raw)

    def keys_put(self, device, data):
        self._call("PUT", f"/v1/keys/{device}", bytes(data))

    def keys_get(self, device):
        """-> bytes; only for the device's own id (Refused otherwise); NotFound when nothing is waiting."""
        return self._call("GET", f"/v1/keys/{device}")[0]


# --- The shapes of the answers (a wrong one is a ServerError, never a KeyError in the caller) --------

def _str(v):
    if not isinstance(v, str):
        raise TypeError("not a string")
    return v


def _int(v):
    if type(v) is not int:
        raise TypeError("not a number")
    return v


def _enrolled(d):
    return {"space": _str(d["space"]), "device": _str(d["device"]), "token": _str(d["token"])}


def _devices(d):
    if not isinstance(d, list):
        raise TypeError("not a list")
    return [{"device": _str(x["device"]), "name": _str(x.get("name", "")), "created": x.get("created"),
             "last_seen": x.get("last_seen"), "confirmed": bool(x.get("confirmed", True))} for x in d]


def _changes(d):
    items = d["items"]
    if not isinstance(items, list):
        raise TypeError("not a list")
    return {"seq": _int(d["seq"]), "more": bool(d.get("more")),
            "items": [{"name": _str(i["name"]), "seq": _int(i["seq"]), "size": i.get("size", 0),
                       "gone": bool(i.get("gone"))} for i in items]}


def _seq_of(raw):
    try:
        return _int(json.loads(raw)["seq"])
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ServerError("unreadable answer", 200) from None
