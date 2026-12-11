#!/usr/bin/env python3
"""OSYR — private calls: the crypto core (docs/CALLS-PLAN.md P1).

Usage: tests/callcrypto_cases.py     prints the cases that fail; exit code 1 if any.

1. The vendored noble files match vendor/HASHES (and nothing else sits in vendor/).
2. The Python reference (OpenSSL's ML-KEM-768 through ctypes) against the official X-Wing vectors,
   NIST's ACVP ML-KEM-768 subset and tests/call_vectors.json; handshake failures; frames.
3. The JS (callcrypto.js + vendored noble) in a headless Chromium against the same vectors
   (tests/callcrypto_test.mjs): the two implementations give the same bytes. The browser is
   $OSYR_CHROME, or Playwright's chrome-headless-shell, or chromium on PATH; without one the suite
   fails (OSYR_SKIP_BROWSER=1 skips that part on purpose).
"""
import glob
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALL = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "share", "osyr", "call")
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc  # noqa: E402

FAILED = []
TOTAL = 0
V = json.load(open(os.path.join(ROOT, "tests", "call_vectors.json")))


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def raises(name, fn, exc=Exception):
    try:
        fn()
    except exc:
        check(name, True)
        return
    except Exception as e:  # noqa: BLE001
        check(name, False, f"raised {e!r}")
        return
    check(name, False, "did not raise")


H = bytes.fromhex


# --- 1. vendored files ---------------------------------------------------------------------------

def vendor():
    listed = {}
    for line in open(os.path.join(CALL, "vendor", "HASHES")):
        if line.strip() and not line.startswith("#"):
            parts = line.split()
            if len(parts) == 2 and len(parts[0]) == 64:
                listed[parts[1]] = parts[0]
    check("HASHES lists files", len(listed) > 20, str(len(listed)))
    present = set()
    for d, _, files in os.walk(os.path.join(CALL, "vendor")):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), os.path.join(CALL, "vendor"))
            if rel != "HASHES":
                present.add(rel)
    check("vendor: no file outside HASHES", present == set(listed), str(present ^ set(listed)))
    for rel, h in listed.items():
        p = os.path.join(CALL, "vendor", rel)
        ok = os.path.exists(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() == h
        check(f"vendor hash {rel}", ok)
    js = open(os.path.join(CALL, "callcrypto.js")).read()
    imports = [ln for ln in js.splitlines() if ln.startswith(("import ", "export ")) and " from " in ln]
    check("callcrypto.js imports only the vendored copy",
          imports and all("from './vendor/noble/" in ln for ln in imports), str(imports))


# --- 2. Python reference -------------------------------------------------------------------------

def python():
    for i, v in enumerate(V["xwing"]):
        pk = cc.xwing_keygen(H(v["seed"]))
        check(f"py xwing {i} pk", pk.hex() == v["pk"])
        ct, ss = cc.xwing_encaps(pk, H(v["eseed"]))
        check(f"py xwing {i} ct/ss", ct.hex() == v["ct"] and ss.hex() == v["ss"])
        check(f"py xwing {i} decaps", cc.xwing_decaps(ct, H(v["seed"])).hex() == v["ss"])
    m = V["mlkem768"]
    for t in m["keygen"]:
        check(f"py mlkem keygen {t['tcId']}", cc.mlkem_keygen(H(t["d"] + t["z"])) == (H(t["ek"]), H(t["dk"])))
    for t in m["encaps"]:
        check(f"py mlkem encaps {t['tcId']}", cc.mlkem_encaps(H(t["ek"]), H(t["m"])) == (H(t["c"]), H(t["k"])))
    for t in m["decaps"]:
        check(f"py mlkem decaps {t['tcId']}", cc.mlkem_decaps(H(t["dk"]), H(t["c"])) == H(t["k"]))
    for t in m["ekcheck"]:
        try:
            cc.mlkem_encaps(H(t["ek"]), bytes(32))
            ok = True
        except ValueError:
            ok = False
        check(f"py mlkem ek check {t['tcId']}", ok == t["testPassed"])
    check("py sas list", [e for e, _ in cc.SAS_EMOJI] == V["sas_emoji"] and len(set(V["sas_emoji"])) == 64)
    for t in V["sas"]:
        check("py sas vector", cc.sas_of(H(t["room"]), H(t["pkA"]), H(t["nB"])) == t["sas"])

    for hc in V["handshake"]:
        s = H(hc["s"])
        check("py link", cc.link_string(s) == hc["link"] and cc.parse_link("https://x/call/#" + hc["link"]) == s)
        d = cc.derive_link(s)
        check("py link keys", d["room"].hex() == hc["room"] and d["join_hash"].hex() == hc["join_hash"]
              and d["psk"].hex() == hc["psk"])
        a = cc.Caller(s, hc["capsA"], seed=H(hc["seed"]))
        b = cc.Guest(s, hc["capsB"], nonce=H(hc["nB"]), eseed=H(hc["eseed"]))
        M = hc["messages"]
        check(f"py {hc['name']} commit", b.commit_message() == M["commit"])
        check(f"py {hc['name']} hello", a.receive(M["commit"]) == [M["hello"]])
        check(f"py {hc['name']} reveal", b.receive(M["hello"]) == [M["reveal"], M["confirmB"]])
        check(f"py {hc['name']} confirm", a.receive(M["reveal"]) == [M["confirmA"]])
        a.receive(M["confirmB"])
        b.receive(M["confirmA"])
        check(f"py {hc['name']} sas", a.sas_indexes == b.sas_indexes == hc["sas"])
        check(f"py {hc['name']} sealed", a.seal_signal(hc["payload"]) == hc["sealedA"]
              and json.loads(b.open_signal(hc["sealedA"])) == hc["payload"])

    def pair(psk_b=None):
        s = os.urandom(32)
        a, b = cc.Caller(s, "c"), cc.Guest(s, "c")
        if psk_b:
            b.link["psk"] = psk_b
        return a, b

    def full(a, b, reveal=lambda m: m, hello=lambda m: m):
        [h] = a.receive(b.commit_message())
        r, cb = b.receive(hello(h))
        [ca] = a.receive(reveal(r))
        a.receive(cb)
        b.receive(ca)

    def flip(field, at=0):
        def f(m):
            x = bytearray(cc.from_b64url(m[field]))
            x[at] ^= 1
            return {**m, field: cc.b64url(bytes(x))}
        return f

    a, b = pair()
    full(a, b)
    check("py random handshake", a.ready and b.ready and a.sas_indexes == b.sas_indexes)
    a, b = pair(psk_b=os.urandom(32))
    raises("py wrong link secret -> not secure", lambda: full(a, b), cc.NotSecure)
    check("py wrong link secret: not ready", not a.ready and not b.ready)
    a, b = pair()
    raises("py changed nonce -> not secure", lambda: full(a, b, reveal=flip("n")), cc.NotSecure)
    a, b = pair()
    raises("py changed ciphertext -> not secure", lambda: full(a, b, reveal=flip("ct", 10)), cc.NotSecure)
    a, b = pair()
    raises("py changed public key -> not secure", lambda: full(a, b, hello=flip("pk", 1200)), cc.NotSecure)

    F = V["frames"]
    for h in F["headers"]:
        check(f"py header {h['kid']}/{h['ctr']}", cc.frame_header(h["kid"], h["ctr"]).hex() == h["header"]
              and cc.parse_frame_header(H(h["header"]))[:2] == (h["kid"], h["ctr"]))
    o = cc.FrameOpener(H(F["key"]), H(F["salt"]))
    for f in F["frames"]:
        if f["ctr"] < 2 * cc.FRAME_RATCHET:
            check(f"py frame open {f['ctr']}", o.open(H(f["frame"])) == H(f["pt"]))
    far = [f for f in F["frames"] if f["ctr"] == 9 * cc.FRAME_RATCHET + 3][0]
    check("py frame two epochs ahead dropped", o.open(H(far["frame"])) is None)
    check("py FRAME_PAD as in the vectors", cc.FRAME_PAD == F["pad"])
    for p in F["pads"]:
        check(f"py pad {p['len']}", len(cc.pad_frame(bytes(p["len"]))) == p["padded"])
    key, salt = os.urandom(32), os.urandom(12)
    sz = cc.FrameSealer(key, salt, 1000)
    check("py wire size constant for 0..126-byte frames", {len(sz.seal(os.urandom(n))) for n in range(127)} == {147})
    from osyr.sync import crypto as sc
    for name, pt in (("nonzero padding", cc.pad_frame(b"abc")[:100] + b"\x01" + bytes(27)),
                     ("length past the end", b"\x00\xc8" + cc.pad_frame(b"abc")[2:]),
                     ("padding not minimal", b"\x00\x03abc" + bytes(251)),
                     ("not a multiple of the pad", b"\x00\x03abc")):
        h = cc.frame_header(0, 0)
        check("py frame with " + name + " dropped",
              cc.FrameOpener(key, salt).open(h + sc._encrypt(key, salt, pt, h)) is None)
    s, o = cc.FrameSealer(key, salt), cc.FrameOpener(key, salt)
    fr = [s.seal(os.urandom(40)) for _ in range(200)]
    check("py frames round trip", all(o.open(x) is not None for x in fr[:5]))
    check("py frame replay dropped", o.open(fr[2]) is None)
    t = bytearray(fr[10])
    t[-1] ^= 1
    check("py frame tamper dropped", o.open(bytes(t)) is None and o.open(fr[10]) is not None)
    check("py frame window", o.open(fr[199]) is not None and o.open(fr[100]) is not None and o.open(fr[20]) is None)


# --- 3. the JS in a browser ----------------------------------------------------------------------

def find_browser():
    env = os.environ.get("OSYR_CHROME")
    if env:
        return env
    found = sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))
    if found:
        return found[-1]
    for name in ("chromium", "chromium-browser", "google-chrome"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def browser(page="callcrypto_test.html", min_checks=100):
    if os.environ.get("OSYR_SKIP_BROWSER") == "1":
        print("browser part skipped (OSYR_SKIP_BROWSER=1)")
        return
    exe = find_browser()
    if not exe:
        check("a headless browser for the JS tests", False, "none found (set OSYR_CHROME)")
        return
    result = {}
    done = threading.Event()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=ROOT, **kw)

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_POST(self):
            if self.path == "/result":
                n = int(self.headers.get("Content-Length", 0))
                result.update(json.loads(self.rfile.read(n)))
                done.set()
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    Handler.extensions_map = {**Handler.extensions_map, ".mjs": "text/javascript", ".js": "text/javascript"}
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)  # port 0: a free one
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    profile = tempfile.mkdtemp(prefix="osyr-callcrypto-")
    url = f"http://127.0.0.1:{srv.server_address[1]}/tests/{page}"
    # --no-sandbox: Ubuntu blocks the unprivileged user namespaces Chromium's sandbox needs; the page is
    # this repo's own test code served from 127.0.0.1, nothing from outside.
    args = [exe, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={profile}", "--no-first-run", url]
    errlog = open(os.path.join(profile, "stderr.log"), "w+")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=errlog)
    try:
        for _ in range(360):  # 180 s
            if done.wait(0.5):
                break
            if proc.poll() is not None:
                errlog.seek(0)
                check("JS tests finished in the browser", False, "the browser exited: " + errlog.read()[-400:])
                return
        else:
            check("JS tests finished in the browser", False, "no result in 180 s")
            return
    finally:
        proc.terminate()  # only the browser this suite started
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        srv.shutdown()
    for f in result.get("failed", []):
        check("js " + f, False)
    print(f"js: {result.get('total')} checks, {len(result.get('failed', []))} failed, {result.get('ms')} ms "
          f"({result.get('agent', '?')[:80]})")
    global TOTAL
    TOTAL += result.get("total", 0) - len(result.get("failed", []))
    check("JS ran checks", result.get("total", 0) > min_checks, str(result.get("total")))


if __name__ == "__main__":
    vendor()
    python()
    browser()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    sys.exit(1 if FAILED else 0)
