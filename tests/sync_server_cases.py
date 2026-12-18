#!/usr/bin/env python3
"""OSYR — the sync server (scripts/sync-server.py) driven through the client (sync/client.py)

Usage: tests/sync_server_cases.py     prints the cases that fail; exit code 1 if any.
The server runs in a thread of this process on a random port with a temporary data folder and an injected
clock (no sleeping); nothing is installed and no root is needed. Covers: enrolling (setup code, invite,
one-time codes, expiry, the wrong-code limit per address, X-Forwarded-For), the 600 requests a minute per
token, revoked tokens, space isolation, pairing slot rules, names and sizes (400, 411, 413 before the body,
507), If-Seq races, changes paging and gone entries, the admin commands, files and logs.
"""
import contextlib
import http.client
import importlib.util
import io
import json
import os
import socket
import stat
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.sync import client as C  # noqa: E402

spec = importlib.util.spec_from_file_location("sync_server", os.path.join(ROOT, "scripts", "sync-server.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

TMP = tempfile.mkdtemp(prefix="osyr-sync-test-")
bad = []
total = [0]
T = [1_000_000.0]       # the injected clock


def check(name, ok, detail=""):
    total[0] += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}", file=sys.__stdout__)


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    except Exception as e:  # noqa: BLE001
        print(f"  got {type(e).__name__}: {e}", file=sys.__stdout__)
        return None
    return None


def name_of(i):
    return "%032x" % i


def start(sub, quota="2G"):
    data = os.path.join(TMP, sub)
    app = S.App(data, clock=lambda: T[0])
    srv = S.make_server(app, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return app, srv, f"http://127.0.0.1:{srv.server_address[1]}"


def new_space(app, url, name, quota="2G"):
    code = app.add_space(name, S.parse_quota(quota))
    return C.Client(url).enroll(code, "first"), code


def raw(url, method, path, headers=None, body=None):
    h = http.client.HTTPConnection("127.0.0.1", int(url.rsplit(":", 1)[1]), timeout=10)
    h.request(method, path, body=body, headers=headers or {})
    r = h.getresponse()
    data = r.read()
    h.close()
    return r.status, data


def main_cases():
    log = io.StringIO()
    with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        app, srv, url = start("a")
        run_cases(app, srv, url)
    check("nothing is printed while serving (no names, tokens or codes in logs)", log.getvalue() == "", log.getvalue()[:200])
    srv.shutdown()


def run_cases(app, srv, url):
    # --- enroll, codes, expiry ---------------------------------------------------------------
    code = app.add_space("alice", 10 * 1024 * 1024)
    check("setup code is 16 unambiguous letters", len(code) == 16 and set(code) <= set(S.CODE_CHARS)
          and not set("ILO01") & set(code), code)
    row = app.db().execute("SELECT hash FROM codes").fetchall()
    check("codes stored only as SHA-256", all(len(r[0]) == 64 for r in row) and code not in str(row))
    anon = C.Client(url)
    a = anon.enroll(code[:4] + "-" + code[4:8].lower() + " " + code[8:], "laptop")
    check("enroll with a setup code (dashes, case, spaces tolerated)", a.token and a.space and len(a.device) == 16)
    check("token stored only as SHA-256", a.token not in str(app.db().execute("SELECT * FROM devices").fetchall()))
    check("setup code is one-time", isinstance(raises(C.Refused, anon.enroll, code, "again"), C.Refused))
    T[0] += 1000
    inv, exp = a.invite()
    check("invite is 8 letters, 10 minutes", len(inv) == 8 and exp == int(T[0]) + 600, (inv, exp))
    b = anon.enroll(inv, "phone")
    check("enroll with an invite", b.space == a.space and b.device != a.device)
    # Until its inviter confirms it, a device enrolled with an invite may only pair (review of 7 Dec, 8)
    e = raises(C.Refused, b.changes)
    check("unconfirmed: no changes (403)", isinstance(e, C.Refused) and e.status == 403, e)
    check("unconfirmed: no devices, no items, no invites", all(isinstance(raises(C.Refused, f), C.Refused) for f in
                                                              (b.devices, b.invite, lambda: b.get(name_of(1)))))
    check("unconfirmed: listed as such", [d["confirmed"] for d in a.devices() if d["device"] == b.device] == [False])
    check("confirm: not by the joiner itself", isinstance(raises(C.Refused, b.confirm, b.device), C.Refused))
    check("confirm: an unknown id is 404", isinstance(raises(C.NotFound, a.confirm, "%016x" % 7), C.NotFound))
    a.confirm(b.device)
    check("confirmed: a full member", b.changes()["items"] == [] and isinstance(b.devices(), list))
    check("confirm: only once (404 after)", isinstance(raises(C.NotFound, a.confirm, b.device), C.NotFound))
    # The device makes its own id (re-review A): stored as given; taken, ever forgotten or malformed refused
    inv_id, _ = a.invite()
    mine = C.Client(url).enroll(inv_id, "own-id", "ab" * 8)
    check("enroll: the device's own id kept", mine.device == "ab" * 8)
    inv_id2, _ = a.invite()
    check("enroll: a taken id is 409 (the code stays usable)",
          isinstance(raises(C.Conflict, C.Client(url).enroll, inv_id2, "dup", "ab" * 8), C.Conflict)
          and C.Client(url).enroll(inv_id2, "dup2", "cd" * 8).device == "cd" * 8)
    a.forget("ab" * 8)
    inv_id3, _ = a.invite()
    check("enroll: a forgotten id is never given again",
          isinstance(raises(C.Conflict, C.Client(url).enroll, inv_id3, "again", "ab" * 8), C.Conflict))
    check("enroll: a malformed id is 400",
          isinstance(raises(C.BadRequest, C.Client(url).enroll, inv_id3, "bad", "../x"), C.BadRequest))
    a.forget("cd" * 8)
    inv_x, _ = a.invite()
    stray = anon.enroll(inv_x, "never-confirmed")
    T[0] += 1801
    app.purge()
    check("unconfirmed: dropped 30 minutes after the invite", all(d["device"] != stray.device for d in a.devices())
          and isinstance(raises(C.Refused, stray.pairing_get, "a_pub", inv_x), C.Refused))
    check("names with direction or invisible characters are refused",
          raw(url, "POST", "/v1/enroll", {"Content-Type": "application/json"},
              json.dumps({"code": "ABCDEFGH", "name": "phone\u202egpj"}).encode())[0] == 400)
    # a body nested past the recursion limit, or not UTF-8 (json.loads(bytes) guessed UTF-16): 400, not a dropped
    # connection or a parse of another encoding (review of 18 Dec 2026)
    for label, body in (("4,000 [", b"[" * 4000), ("UTF-16", json.dumps({"code": "ABCDEFGH", "name": "x"}).encode("utf-16")),
                        ("not UTF-8", b'{"code": "\xff", "name": "x"}')):
        st, _ = raw(url, "POST", "/v1/enroll", {"Content-Type": "application/json"}, body)
        check(f"enroll body {label} -> 400", st == 400, st)
    check("invite is one-time", isinstance(raises(C.Refused, anon.enroll, inv, "x"), C.Refused))
    T[0] += 10
    inv2, _ = a.invite()
    T[0] += 601
    check("invite expires after 10 minutes", isinstance(raises(C.Refused, anon.enroll, inv2, "late"), C.Refused))
    old_setup = app.add_space("bob-old", 1000)
    T[0] += 7 * 86400 + 1
    check("setup code expires after 7 days", isinstance(raises(C.Refused, anon.enroll, old_setup, "x"), C.Refused))
    T[0] += 120
    devs = a.devices()
    check("devices lists both", {d["name"] for d in devs} == {"laptop", "phone"}
          and all(set(d) == {"device", "name", "created", "last_seen", "confirmed"} for d in devs), devs)

    # --- wrong codes: 5 a minute per address ----------------------------------------------------
    T[0] += 120
    fresh = app.add_space("carol", 1000)
    errs = [raises(C.Refused, anon.enroll, "ABCDEFGH", "x") for _ in range(5)]
    check("five wrong codes are refused (403)", all(isinstance(e, C.Refused) for e in errs))
    check("the sixth is 429 even with the right code", isinstance(raises(C.RateLimited, anon.enroll, fresh, "x"), C.RateLimited))
    T[0] += 61
    c = anon.enroll(fresh, "ok-again")
    check("after a minute enrolling works again", bool(c.token))
    body = json.dumps({"code": "ABCDEFGH", "name": "x"}).encode()
    for _ in range(5):
        raw(url, "POST", "/v1/enroll", {"X-Forwarded-For": "9.9.9.9, 1.2.3.4", "Content-Length": str(len(body))}, body)
    st1, _ = raw(url, "POST", "/v1/enroll", {"X-Forwarded-For": "1.2.3.4", "Content-Length": str(len(body))}, body)
    st2, _ = raw(url, "POST", "/v1/enroll", {"X-Forwarded-For": "5.6.7.8", "Content-Length": str(len(body))}, body)
    st3, _ = raw(url, "POST", "/v1/enroll", {"X-Forwarded-For": "forged, 1.2.3.4", "Content-Length": str(len(body))}, body)
    check("limit is per address from X-Forwarded-For (the last one, from a local peer)", (st1, st2, st3) == (429, 403, 429), (st1, st2, st3))
    T[0] += 61
    st, _ = raw(url, "POST", "/v1/enroll", {"Content-Length": "5"}, b"{bad}")
    check("enroll with bad JSON is 400", st == 400, st)
    st, _ = raw(url, "POST", "/v1/enroll", {"Content-Length": "99999"})
    check("enroll body over 4 KiB is 413", st == 413, st)

    # --- tokens ---------------------------------------------------------------------------------
    check("no token is refused", isinstance(raises(C.Refused, C.Client(url, "nope").devices), C.Refused))
    st, _ = raw(url, "GET", "/v1/devices")
    check("no Authorization header is 401", st == 401, st)
    a_dev, b_dev = a.device, b.device
    check("a device is forgotten", a.forget(b_dev) is None)
    check("revoked token is refused at once (401)", raises(C.Refused, b.devices).status == 401)
    check("forgetting an unknown device is 404", isinstance(raises(C.NotFound, a.forget, "0" * 16), C.NotFound))
    check("bad device id is 400", isinstance(raises(C.BadRequest, a.forget, "xyz"), C.BadRequest))

    # --- items, seq, conflicts, gone, paging -------------------------------------------------------
    n1, n2, n3 = name_of(1), name_of(2), name_of(3)
    s0 = a.changes(0)["seq"]
    check("changes of a new space start at 0", s0 == 0 and a.changes(0)["items"] == [], a.changes(0))
    s1 = a.put(n1, b"one", 0)
    check("put new item (If-Seq 0) gives seq 1", s1 == 1, s1)
    check("get returns bytes and seq", a.get(n1) == (b"one", 1))
    e = raises(C.Conflict, a.put, n1, b"x", 0)
    check("put with If-Seq 0 on an existing item is 409 with the seq", e and e.seq == 1, e)
    e = raises(C.Conflict, a.put, n1, b"x", 5)
    check("put with a wrong If-Seq is 409", e and e.seq == 1)
    s2 = a.put(n1, b"one-b", 1)
    check("put with the right If-Seq: seq grows by one", s2 == 2 and a.get(n1) == (b"one-b", 2))
    check("seq grows by one per write", a.put(n2, b"two", 0) == 3 and a.put(n3, b"three", 0) == 4)
    st, _ = raw(url, "PUT", "/v1/items/" + n1, {"Authorization": "Bearer " + a.token, "Content-Length": "1"}, b"x")
    check("missing If-Seq is 400", st == 400, st)
    ch = a.changes(0)
    check("changes in seq order, one entry per item, with size", [(i["name"], i["seq"], i["size"], i["gone"]) for i in ch["items"]]
          == [(n1, 2, 5, False), (n2, 3, 3, False), (n3, 4, 5, False)]
          and ch["seq"] == 4 and ch["more"] is False, ch)
    p1 = a.changes(0, 2)
    p2 = a.changes(p1["items"][-1]["seq"], 2)
    check("paging with more", p1["more"] is True and len(p1["items"]) == 2 and p2["more"] is False
          and [i["name"] for i in p1["items"] + p2["items"]] == [n1, n2, n3], (p1, p2))
    check("since skips what was seen", [i["name"] for i in a.changes(3)["items"]] == [n3])
    check("limit above 1000 is accepted (clamped)", a.changes(0, 5000)["more"] is False)
    check("limit 0 is 400", isinstance(raises(C.BadRequest, a.changes, 0, 0), C.BadRequest))
    e = raises(C.Conflict, a.delete, n2, 1)
    check("delete with a wrong If-Seq is 409", e and e.seq == 3)
    sd = a.delete(n2, 3)
    check("delete gives the seq of the mark", sd == 5)
    ch = a.changes(4)
    check("deleted item is a gone entry", ch["items"] == [{"name": n2, "seq": 5, "size": 0, "gone": True}], ch)
    check("get of a deleted item is 404", isinstance(raises(C.NotFound, a.get, n2), C.NotFound))
    check("delete of a deleted item is 404", isinstance(raises(C.NotFound, a.delete, n2, 5), C.NotFound))
    check("deleted item's file is gone", not os.path.exists(os.path.join(app.data, a.space, n2)))
    check("get of an unknown item is 404", isinstance(raises(C.NotFound, a.get, name_of(99)), C.NotFound))
    e = raises(C.Conflict, a.put, n2, b"back", 0)
    check("a deleted name must be put with the seq of its mark", e and e.seq == 5)
    check("...and then it comes back", a.put(n2, b"back", 5) == 6 and a.get(n2) == (b"back", 6))
    big = bytes(range(256)) * 5000
    a.put(name_of(7), big, 0)
    check("a bigger item round-trips", a.get(name_of(7))[0] == big)
    path = os.path.join(app.data, a.space, n1)
    check("item files are 0600 and no temp files stay", stat.S_IMODE(os.stat(path).st_mode) == 0o600
          and not [f for f in os.listdir(os.path.dirname(path)) if f.startswith(".tmp-")])
    check("data folder and database are 0700 / 0600", stat.S_IMODE(os.stat(app.data).st_mode) == 0o700
          and stat.S_IMODE(os.stat(app.dbpath).st_mode) == 0o600)

    # --- races ------------------------------------------------------------------------------------
    wins_all = []
    for rnd in range(15):
        nm = name_of(1000 + rnd)
        res = []
        barrier = threading.Barrier(2)

        def writer(tag, nm=nm, res=res, barrier=barrier):
            barrier.wait()
            try:
                a.put(nm, tag * 100, 0)
                res.append("win")
            except C.Conflict:
                res.append("conflict")
        ts = [threading.Thread(target=writer, args=(t,)) for t in (b"x", b"y")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        wins_all.append(sorted(res))
    check("two writers with the same If-Seq: exactly one wins (15 rounds)", all(r == ["conflict", "win"] for r in wins_all), wins_all)
    cur = a.get(name_of(1000))[1]
    res = []

    def writer2(tag):
        try:
            a.put(name_of(1000), tag, cur)
            res.append("win")
        except C.Conflict:
            res.append("conflict")
    ts = [threading.Thread(target=writer2, args=(t,)) for t in (b"p", b"q", b"r", b"s")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("four writers on an existing item: exactly one wins", sorted(res) == ["conflict"] * 3 + ["win"], res)

    # --- names and sizes ----------------------------------------------------------------------------
    for label, nm in (("short", "ab"), ("upper case", "A" * 32), ("31 chars", "a" * 31), ("33 chars", "a" * 33),
                      ("dots", ".." + "a" * 30), ("not hex", "g" * 32)):
        check(f"bad item name ({label}) is 400", isinstance(raises(C.BadRequest, a.put, nm, b"x", 0), C.BadRequest))
        check(f"bad item name ({label}) on get is 400", isinstance(raises(C.BadRequest, a.get, nm), C.BadRequest))
    st, _ = raw(url, "GET", "/v1/items/..%2f..%2fsync.db", {"Authorization": "Bearer " + a.token})
    check("path tricks are 400/404", st in (400, 404), st)
    check("bad pairing slot is 400", isinstance(raises(C.BadRequest, a.pairing_put, "other", "ABCDEFGH", b"x"), C.BadRequest))
    check("bad keys device is 400", isinstance(raises(C.BadRequest, a.keys_put, "NOPE", b"x"), C.BadRequest))
    auth = {"Authorization": "Bearer " + a.token, "If-Seq": "0"}
    # 413 before reading the body: announce 64 MiB + 1, send nothing, and the answer arrives
    s = socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=5)
    s.sendall(f"PUT /v1/items/{name_of(5000)} HTTP/1.0\r\nAuthorization: Bearer {a.token}\r\nIf-Seq: 0\r\n"
              f"Content-Length: {64 * 1024 * 1024 + 1}\r\n\r\n".encode())
    first = s.recv(100)
    s.close()
    check("413 is sent before the body is read", first.startswith(b"HTTP/1.0 413"), first)
    check("client refuses to send over 64 MiB", isinstance(raises(C.TooLarge, a.put, n1, b"x" * (64 * 1024 * 1024 + 1), 2), C.TooLarge))
    s = socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=5)
    s.sendall(f"PUT /v1/items/{name_of(5001)} HTTP/1.1\r\nAuthorization: Bearer {a.token}\r\nIf-Seq: 0\r\n"
              f"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n".encode())
    first = s.recv(100)
    s.close()
    check("chunked bodies are refused (411)", b" 411 " in first.split(b"\r\n")[0], first)
    s = socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=5)
    s.sendall(f"PUT /v1/items/{name_of(5002)} HTTP/1.0\r\nAuthorization: Bearer {a.token}\r\nIf-Seq: 0\r\n\r\n".encode())
    st = int(s.recv(100).split()[1])
    s.close()
    st2, _ = raw(url, "PUT", "/v1/items/" + name_of(5002), dict(auth, **{"Content-Length": "abc"}))
    check("PUT without Content-Length is 411, with a bad one 400", (st, st2) == (411, 400), (st, st2))
    check("oversize pairing slot is 413", isinstance(raises(C.TooLarge, a.keys_put, a.device, b"x" * 4097), C.TooLarge))
    check("not-found paths", raw(url, "GET", "/v2/items/x", {"Authorization": "Bearer " + a.token})[0] == 404)
    check("the /osyr-sync prefix is accepted", raw(url, "GET", "/osyr-sync/v1/devices", {"Authorization": "Bearer " + a.token})[0] == 200)
    check("wrong method is 405", raw(url, "POST", "/v1/changes", {"Authorization": "Bearer " + a.token, "Content-Length": "0"})[0] == 405)

    # --- 600 requests a minute per token ----------------------------------------------------------------
    T[0] += 120
    codes = []
    t = C.Client(url, a.token)
    for _ in range(S.TOKEN_RATE[0]):
        try:
            t.devices()
            codes.append(200)
        except C.RateLimited:
            codes.append(429)
    e = raises(C.RateLimited, t.devices)
    check("600 requests a minute, then 429 with Retry-After", S.TOKEN_RATE[0] == 600 and codes.count(200) == 600
          and e and e.retry_after == 60, (codes.count(200), e))
    waited = []
    patient = C.Client(url, a.token, sleep=lambda s: (waited.append(s), T.__setitem__(0, T[0] + s)), retries_429=3)
    check("a client that may wait sits out the 429 and goes on", len(patient.devices()) >= 1 and waited == [60], waited)
    T[0] += 61
    check("the limit lifts after the minute", len(t.devices()) >= 1)

    # --- quota -----------------------------------------------------------------------------------------
    qcode = app.add_space("quota", 1000)
    q = C.Client(url).enroll(qcode, "q")
    q.put(name_of(1), b"a" * 600, 0)
    check("quota: a write over it is 507", isinstance(raises(C.QuotaFull, q.put, name_of(2), b"b" * 600, 0), C.QuotaFull))
    check("quota: replacing counts only the difference", q.put(name_of(1), b"a" * 900, 1) == 2)
    check("quota: still full", isinstance(raises(C.QuotaFull, q.put, name_of(2), b"b" * 200, 0), C.QuotaFull))
    q.delete(name_of(1), 2)
    check("quota: a delete frees the space", q.put(name_of(2), b"b" * 900, 0) == 4)
    check("a refused write leaves no file", sorted(os.listdir(os.path.join(app.data, q.space))) == [name_of(2)],
          os.listdir(os.path.join(app.data, q.space)))
    check("a 507 on a body announced over the room comes before reading it",
          raw(url, "PUT", "/v1/items/" + name_of(3), {"Authorization": "Bearer " + q.token, "If-Seq": "0",
                                                      "Content-Length": "5000"})[0] == 507)

    # --- space isolation ---------------------------------------------------------------------------------
    bcode = app.add_space("bob", 1 << 20)
    bob = C.Client(url).enroll(bcode, "bob-pc")
    bob.put(n1, b"bob's", 0)
    check("same item name in two spaces holds two items", bob.get(n1) == (b"bob's", 1) and a.get(n1)[0] == b"one-b")
    check("another space's item name is not found", isinstance(raises(C.NotFound, q.get, n1), C.NotFound))
    check("changes show only the own space", [i["name"] for i in q.changes(0)["items"]] == [name_of(1), name_of(2)]
          and bob.changes(0)["seq"] == 1)
    check("a device cannot forget another space's device", isinstance(raises(C.NotFound, bob.forget, a.device), C.NotFound)
          and any(d["device"] == a.device for d in a.devices()))
    check("a device cannot write another space's keys", isinstance(raises(C.NotFound, bob.keys_put, a.device, b"x"), C.NotFound))
    check("devices list shows only the own space", [d["name"] for d in bob.devices()] == ["bob-pc"])

    # --- keys --------------------------------------------------------------------------------------------
    kcode = app.add_space("keys", 1 << 20)
    k1 = C.Client(url).enroll(kcode, "k1")
    k2inv, _ = k1.invite()
    k2 = C.Client(url).enroll(k2inv, "k2")
    k1.confirm(k2.device)
    k1.keys_put(k2.device, b"wrapped")
    check("keys: the device reads its own", k2.keys_get(k2.device) == b"wrapped")
    check("keys: nothing waiting is 404", isinstance(raises(C.NotFound, k1.keys_get, k1.device), C.NotFound))
    check("keys: not another device's (403)", isinstance(raises(C.Refused, k1.keys_get, k2.device), C.Refused))
    k1.forget(k2.device)
    check("keys: forgetting a device drops its keys", app.db().execute("SELECT COUNT(*) FROM keys WHERE device=?", (k2.device,)).fetchone()[0] == 0)

    # --- pairing slots -------------------------------------------------------------------------------------
    pcode = app.add_space("pair", 1 << 20)
    pa = C.Client(url).enroll(pcode, "A")
    third_inv, _ = pa.invite()
    third = C.Client(url).enroll(third_inv, "C")          # another device of the space, not part of the next pairing
    T[0] += 5
    inv, _ = pa.invite()
    pa.pairing_put("a_pub", inv, b"A-public")
    check("pairing: an empty slot is 404", isinstance(raises(C.NotFound, pa.pairing_get, "b_pub", inv), C.NotFound))
    pb = C.Client(url).enroll(inv, "B")
    check("pairing: the joiner reads a_pub", pb.pairing_get("a_pub", inv) == b"A-public")
    pb.pairing_put("b_pub", inv, b"B-public")
    check("pairing: the inviter reads b_pub", pa.pairing_get("b_pub", inv) == b"B-public")
    pa.pairing_put("wrap", inv, b"wrapped-keys")
    check("pairing: the joiner reads wrap", pb.pairing_get("wrap", inv) == b"wrapped-keys")
    check("pairing: another device of the same space is refused", isinstance(raises(C.Refused, third.pairing_get, "a_pub", inv), C.Refused)
          and isinstance(raises(C.Refused, third.pairing_put, "wrap", inv, b"evil"), C.Refused))
    check("pairing: a device of another space is refused", isinstance(raises(C.Refused, bob.pairing_get, "a_pub", inv), C.Refused))
    check("pairing: the invite of someone else's code does not work with the own code", isinstance(raises(C.Refused, pb.pairing_get, "a_pub", third_inv), C.Refused))
    check("pairing: the joiner of an earlier invite has no part in a later one", isinstance(raises(C.Refused, third.pairing_get, "a_pub", inv), C.Refused))
    check("pairing: over 4 KiB is 413", isinstance(raises(C.TooLarge, pa.pairing_put, "a_pub", inv, b"x" * 5000), C.TooLarge))
    check("pairing: a missing code header is 400", raw(url, "GET", "/v1/pairing/a_pub", {"Authorization": "Bearer " + pa.token})[0] == 400)
    check("pairing: the code in the URL is not accepted", raw(url, "GET", "/v1/pairing/a_pub?code=" + inv, {"Authorization": "Bearer " + pa.token})[0] == 400)
    check("pairing: slots are write-once (409), the first value stays",
          isinstance(raises(C.Conflict, pb.pairing_put, "b_pub", inv, b"B-other"), C.Conflict)
          and isinstance(raises(C.Conflict, pa.pairing_put, "wrap", inv, b"other"), C.Conflict)
          and pa.pairing_get("b_pub", inv) == b"B-public")
    check("pairing roles: the inviter cannot write b_pub or b_commit, the joiner cannot write a_pub or wrap",
          all(isinstance(raises(C.Refused, pa.pairing_put, sl, inv, b"x"), C.Refused) for sl in ("b_pub", "b_commit"))
          and all(isinstance(raises(C.Refused, pb.pairing_put, sl, inv, b"x"), C.Refused) for sl in ("a_pub", "wrap")))
    pb.pairing_put("b_commit", inv, b"c" * 32)
    check("pairing: b_commit is stored and read by the inviter", pa.pairing_get("b_commit", inv) == b"c" * 32)
    check("pairing: b_commit over 64 bytes is 413", isinstance(raises(C.TooLarge, pb.pairing_put, "b_commit", inv, b"c" * 65), C.TooLarge))
    check("pairing: b_commit is refused to another device", isinstance(raises(C.Refused, third.pairing_put, "b_commit", inv, b"x"), C.Refused))
    T[0] += 1800
    check("pairing: gone 30 minutes after the invite", isinstance(raises(C.Refused, pa.pairing_get, "a_pub", inv), C.Refused)
          and isinstance(raises(C.Refused, pb.pairing_get, "a_pub", inv), C.Refused))
    inv3, _ = pa.invite()
    check("pairing: purge removes old slots", app.db().execute("SELECT COUNT(*) FROM pairing").fetchone()[0] == 0)
    for _ in range(S.MAX_ACTIVE_INVITES):
        try:
            pa.invite()
        except C.RateLimited:
            break
    check("invites open at once are capped", isinstance(raises(C.RateLimited, pa.invite), C.RateLimited))

    # --- admin commands ------------------------------------------------------------------------------------
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc1 = S.main(["add-space", "dave", "--quota", "5M", "--data", app.data])
        rc2 = S.main(["list-spaces", "--data", app.data])
    printed = out.getvalue()
    dcode = printed.split("): ")[1].split("\n")[0].strip()
    check("add-space prints the code once; list-spaces does not show it", rc1 == 0 and len(dcode) == 16 and dcode not in printed.split("\n", 1)[1]
          and "dave" in printed and "5242880" in printed, printed)
    with contextlib.redirect_stderr(io.StringIO()):
        rc3 = S.main(["add-space", "dave", "--data", app.data])
        rc4 = S.main(["add-space", "eve", "--quota", "lots", "--data", app.data])
        rc5 = S.main(["remove-space", "nobody", "--data", app.data])
    check("add-space of an existing name, a bad quota, an unknown remove fail", (rc3, rc4, rc5) == (1, 1, 1), (rc3, rc4, rc5))
    d = C.Client(url).enroll(dcode, "d")
    d.put(name_of(1), b"x", 0)
    ddir = os.path.join(app.data, d.space)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = S.main(["remove-space", "dave", "--data", app.data])
    check("remove-space deletes the space, its devices and files", rc == 0 and not os.path.exists(ddir)
          and isinstance(raises(C.Refused, d.devices), C.Refused))


def main():
    try:
        main_cases()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"sync server cases: {'%d failed' % len(bad) if bad else 'all passed'} ({total[0]} checks)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
