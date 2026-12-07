"""OSYR sync — the HTTP client of the sync server's API (docs/SYNC-PROTOCOL.md, section 3).

Standard library only (urllib). https only, except http://127.0.0.1, http://localhost and http://[::1]
(for tests). The system's CAs are used, or the file named by SSL_CERT_FILE when it is set (as on the phone).
Redirects are never followed. Every failure is a SyncError subclass; nothing else escapes.
"""
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request

MAX_ITEM = 64 * 1024 * 1024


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
    def __init__(self, base_url, token=None, timeout=30):
        u = urllib.parse.urlsplit(base_url)
        local = u.hostname in ("127.0.0.1", "localhost", "::1")
        if u.scheme != "https" and not (u.scheme == "http" and local):
            raise ValueError("sync server URL must be https (http only for 127.0.0.1 or localhost)")
        if not u.hostname or u.query or u.fragment or u.username or u.password:
            raise ValueError("bad sync server URL")
        self.base_url = base_url.rstrip("/")
        self.token, self.timeout = token, timeout
        self.space = self.device = None       # set on the Client that enroll() returns
        handlers = [_NoRedirect()]
        if u.scheme == "https":
            handlers.append(urllib.request.HTTPSHandler(context=_context()))
        self._opener = urllib.request.build_opener(*handlers)

    # -- plumbing --------------------------------------------------------------------------
    def _call(self, method, path, body=None, headers=None, ctype=None, auth=True):
        h = dict(headers or {})
        if auth:
            if not self.token:
                raise Refused("no token: enroll first")
            h["Authorization"] = "Bearer " + self.token
        if body is not None:
            h["Content-Type"] = ctype or "application/octet-stream"
        req = urllib.request.Request(self.base_url + path, data=body, method=method, headers=h)
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                return r.read(), r.headers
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

    def _json(self, method, path, obj=None, auth=True):
        body = json.dumps(obj).encode() if obj is not None else None
        raw, _ = self._call(method, path, body, ctype="application/json", auth=auth)
        try:
            return json.loads(raw)
        except ValueError:
            raise ServerError("unreadable answer", 200) from None

    # -- calls -----------------------------------------------------------------------------
    def enroll(self, code, name):
        """Use a setup code or an invite code; returns a NEW Client holding the token (with .space, .device)."""
        d = self._json("POST", "/v1/enroll", {"code": code, "name": name}, auth=False)
        c = Client(self.base_url, d["token"], self.timeout)
        c.space, c.device = d["space"], d["device"]
        return c

    def invite(self):
        """-> (code, expires): an 8-letter code, valid 10 minutes; `expires` is unix seconds."""
        d = self._json("POST", "/v1/invite")
        return d["code"], d["expires"]

    def pairing_put(self, slot, code, data):
        """Write-once: a second put to a filled slot raises Conflict (seq 0). Slots: a_pub, b_pub, wrap
        (4 KiB) and b_commit (64 bytes)."""
        self._call("PUT", f"/v1/pairing/{slot}", bytes(data), {"X-Pair-Code": code})

    def pairing_get(self, slot, code):
        """-> bytes; NotFound while the slot is empty."""
        return self._call("GET", f"/v1/pairing/{slot}", headers={"X-Pair-Code": code})[0]

    def devices(self):
        """-> [{device, name, created, last_seen}]"""
        return self._json("GET", "/v1/devices")

    def forget(self, device):
        self._call("DELETE", f"/v1/devices/{device}")

    def changes(self, since=0, limit=1000):
        """-> {seq, more, items: [{name, seq, size, gone}]}, in seq order."""
        return self._json("GET", f"/v1/changes?since={int(since)}&limit={int(limit)}")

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
        return json.loads(raw)["seq"]

    def delete(self, name, if_seq):
        """-> the seq of the deletion mark. Conflict(seq) on 409; NotFound if absent or already deleted."""
        raw, _ = self._call("DELETE", f"/v1/items/{name}", headers={"If-Seq": str(int(if_seq))})
        return json.loads(raw)["seq"]

    def keys_put(self, device, data):
        self._call("PUT", f"/v1/keys/{device}", bytes(data))

    def keys_get(self, device):
        """-> bytes; only for the device's own id (Refused otherwise); NotFound when nothing is waiting."""
        return self._call("GET", f"/v1/keys/{device}")[0]
