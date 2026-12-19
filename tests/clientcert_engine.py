#!/usr/bin/env python3
"""OSYR — client certificates through the real engine, on the build machine (docs/PASSWORDS-PLAN.md, section 6).

Usage: tests/clientcert_engine.py [--output DIR]     DIR: Buildroot's output (default: ~/osyr/build/output)

Needs a built image's tree (DIR/target, DIR/host), cog's source in Buildroot's dl folder, bwrap and openssl. It:
1. builds cog 0.18.5 with OSYR's patches (package/falken-browser-ext/cog/*.patch) with the image's cross compiler,
   in a temporary folder (the Buildroot tree is not touched);
2. runs, inside bubblewrap with the image's own root (WPE WebKit, glib-networking, Python, OpenSSL) and this tree's
   /usr/lib/osyr: a password vault with a test certificate, the real vault process, the patched cog (headless) with
   --client-certificate-helper=/usr/lib/osyr/osyr-vault-cert, a stand-in for the vault's window that presses the
   letter (or Esc), and a local TLS server that requires (or allows) a client certificate;
3. checks what the server saw: the test person's certificate after a yes, none after an Esc, none from cog
   started without the option (upstream: the load is cancelled).

Every certificate is made here (openssl): never a real one. WebKit's own sandbox is off inside bubblewrap (it does
not nest); the vm check [browser-clientcert] runs the same with the sandbox, in the image. Exit code 1 on a failure,
77 when the build machine lacks a piece (skipped).
"""
import argparse
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
PATCHES = os.path.join(ROOT, "package", "falken-browser-ext", "cog")
bad = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {str(detail)[:600]}"))
    if not ok:
        bad.append(name)


def sh(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, **kw)
    if p.returncode:
        raise RuntimeError(f"{cmd[:2]} failed: {p.stdout[-1500:]!r} {p.stderr[-1500:]!r}")
    return p


def build_cog(out, work):
    tarball = os.path.join(os.path.dirname(out), "buildroot", "dl", "cog", "cog-0.18.5.tar.xz")
    if not os.path.exists(tarball):
        tarball = os.path.expanduser("~/osyr/build/buildroot/dl/cog/cog-0.18.5.tar.xz")
    sh(["tar", "xf", tarball, "-C", work])
    src = os.path.join(work, "cog-0.18.5")
    for p in sorted(glob.glob(os.path.join(PATCHES, "*.patch"))):
        with open(p) as fh:
            sh(["patch", "-p1", "-s"], stdin=fh, cwd=src)
    env = dict(os.environ, PATH=os.path.join(out, "host", "bin") + os.pathsep + os.environ["PATH"])
    sh(["meson", "setup", "build", "--cross-file", os.path.join(out, "host", "etc", "meson", "cross-compilation.conf"),
        "-Dplatforms=headless", "-Dwayland_weston_direct_display=false", "-Dlibmanette=disabled", "-Dmanpages=false",
        "-Ddocumentation=false", "-Dprograms=true", "-Dwpe_api=2.0", "-Dcog_dbus_control=user",
        "--buildtype=release"], cwd=src, env=env)
    sh(["ninja", "-C", "build"], cwd=src, env=env)
    lib = glob.glob(os.path.join(src, "build", "core", "libcogcore.so.*.*.*"))[0]
    return os.path.join(src, "build", "launcher", "cog"), lib


def make_certificates(d):
    def o(*args):
        sh(["openssl", *args], cwd=d)
    o("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "5",
      "-subj", "/CN=OSYR Engine Test Root")
    o("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "me.key", "-out", "me.csr", "-subj",
      "/CN=ENGINE TEST PERSON - 99999999R/serialNumber=IDCES-99999999R")
    with open(os.path.join(d, "me.ext"), "w") as fh:
        fh.write("extendedKeyUsage=clientAuth\nkeyUsage=digitalSignature\n")
    o("x509", "-req", "-in", "me.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", "me.pem",
      "-days", "3", "-extfile", "me.ext")
    sh(["openssl", "pkcs12", "-export", "-in", "me.pem", "-inkey", "me.key", "-certfile", "ca.pem", "-out", "me.p12",
        "-passout", "env:P12PW"], cwd=d, env=dict(os.environ, P12PW="engine-test-pw"))
    # The servers: one the test authority vouches for (trusted, below, only inside bubblewrap); one self-signed
    # (not trusted); one the authority vouches for, but for another name
    for name, san in (("srv", "IP:127.0.0.1," + ",".join(f"DNS:h{i}.test" for i in range(1, 7))),
                      ("wrong", "DNS:wrong.example")):
        o("req", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}.key", "-out", f"{name}.csr", "-subj",
          "/CN=" + san.split(",")[0].split(":", 1)[1])
        with open(os.path.join(d, f"{name}.ext"), "w") as fh:
            fh.write(f"subjectAltName={san}\nextendedKeyUsage=serverAuth\n")
        o("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out",
          f"{name}.pem", "-days", "3", "-extfile", f"{name}.ext")
    o("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "self.key", "-out", "self.pem", "-days", "3",
      "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1")


SERVER = r'''
import http.server, json, ssl, sys
mode, port, log, name, extra = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
# /later: a page that asks this server for /one at once and /two after 8 s (each on a new connection)
LATER = b"""<html><head><title>later</title></head><body><script>
fetch("/one").then(r => r.text()).then(t => document.title = "one " + t);
setTimeout(() => fetch("/two").then(r => r.text()).then(t => document.title = "two " + t), 8000);
</script></body></html>"""
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"   # (one request per connection: each one a new handshake)
    def do_GET(self):
        c = self.connection.getpeercert()
        cn = dict(x[0] for x in c["subject"]).get("commonName") if c else None
        with open(log, "a") as fh:
            fh.write(json.dumps({"path": self.path, "cn": cn}) + "\n")
        if self.path == "/ports":   # (pictures from one host on six other ports, each asking)
            body = ("<html><head><title>ports</title></head><body>" + "".join(
                f'<img src="https://127.0.0.1:{p}/pic{p}">' for p in (18951, 18956, 18957, 18958, 18959, 18960))
                + "</body></html>").encode()
        elif self.path == "/many":   # (a page with pictures from six other sites, each asking for a certificate)
            body = ("<html><head><title>many</title></head><body>" + "".join(
                f'<img src="https://h{i}.test:18951/pic{i}">' for i in range(1, 7)) + "</body></html>").encode()
        else:
            body = LATER if self.path == "/later" else \
                f"<html><head><title>hello {cn}</title></head><body>hello {cn}</body></html>".encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
if "tls12" in extra:
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
ctx.options |= ssl.OP_NO_TICKET   # (no session resumption: every connection is a full handshake; a resumed
ctx.num_tickets = 0               # session carries the earlier certificate without asking: SECURITY.md 13b)
ctx.load_cert_chain(name + ".pem", name + ".key")
ctx.verify_mode = ssl.CERT_REQUIRED if mode == "required" else ssl.CERT_OPTIONAL
ctx.load_verify_locations("ca.pem")
class S(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def finish_request(self, request, address):   # (the handshake in each connection's own thread: one that
        try:                                      # waits for a certificate does not hold the others up)
            request.settimeout(60)
            tls = ctx.wrap_socket(request, server_side=True)
        except OSError:
            return
        self.RequestHandlerClass(tls, address, self)
S(("127.0.0.1", port), H).serve_forever()
'''

# Inside the image's root (bubblewrap): the vault, the vault's process, cog with the helper
INSIDE = r'''
import json, os, subprocess, sys, time
sys.path.insert(0, "/usr/lib/osyr")
from osyr.passwords import cli, daemon, pkcs12, vault
work = "/tmp/work"
answer_file, asked = work + "/answer", work + "/asked.jsonl"
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
s = vault.create(bytearray(b"engine master password 1"))
c = pkcs12.read(open(work + "/me.p12", "rb").read(), bytearray(b"engine-test-pw"))
out = daemon.Vault(s).answer({"op": "certificate-add", "certificate": c.cert_pem, "chain": c.chain_pem,
                              "key": bytes(c.key_pem).decode()})
c.close()
assert out["ok"], out
assert cli.start_daemon(s)
s.close()
os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps([sys.executable, work + "/prompt_fake.py", "{sock}", asked,
                                                       answer_file])   # (read by the vault's process: restart it)
cli.call({"op": "lock"}, timeout=5)
time.sleep(0.5)
s = vault.open_with(bytearray(b"engine master password 1"))
assert cli.start_daemon(s)
s.close()
counts, endings = {}, {}
for name, answer, url, option, lock_after, ignore in json.loads(sys.argv[1]):
    open(answer_file, "w").write(answer)
    before = len(open(asked).read().splitlines()) if os.path.exists(asked) else 0
    tabs_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken", "browser")
    os.makedirs(tabs_dir, mode=0o700, exist_ok=True)
    os.chmod(os.path.dirname(tabs_dir), 0o700)
    args = ["/usr/bin/cog", "-P", "headless"] + (["--ignore-tls-errors"] if ignore else []) + (
        ["--client-certificate-helper=/usr/lib/osyr/osyr-vault-cert"] if option else []) + [url]
    env = dict(os.environ)
    if os.environ.get("CC_ENGINE_DEBUG"):   # (shake out memory errors in cog: criticals fatal, freed memory scribbled)
        env.update(G_DEBUG="fatal-criticals", MALLOC_CHECK_="3", MALLOC_PERTURB_="165")
    p = subprocess.Popen(args, stdout=open(work + f"/cog-{name}.out", "w"), stderr=subprocess.STDOUT, env=env)
    with open(os.path.join(tabs_dir, "tabs.json"), "w") as fh:
        json.dump({"next": 2, "current": "t1", "tabs": [{"id": "t1", "pid": p.pid,
                                                          "start": daemon.start_time(p.pid)}]}, fh)
    if lock_after:
        time.sleep(lock_after)
        cli.call({"op": "lock"}, timeout=5)   # (the vault locks while the tab is open)
        time.sleep(14 - lock_after)
    else:
        time.sleep(30 if name in ("many", "ports") else 12)   # (five windows one after the other take a while)
    p.terminate()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    time.sleep(2)   # (the vault and the helpers of this run settle before the next one)
    endings[name] = p.returncode   # (terminated by the test: -15; a crash would be -11, -6...)
    counts[name] = (len(open(asked).read().splitlines()) if os.path.exists(asked) else 0) - before
    if cli.call({"op": "status"}, timeout=5) is None:   # (locked by the run: open again for the next one)
        s = vault.open_with(bytearray(b"engine master password 1"))
        assert cli.start_daemon(s)
        s.close()
json.dump(counts, open(work + "/counts.json", "w"))
json.dump(endings, open(work + "/endings.json", "w"))
cli.call({"op": "lock"}, timeout=5)
import shutil
shutil.copy("/tmp/home/.local/state/osyr/passwords.log", work + "/state-passwords.log")
print("inside done")
'''

PROMPT_FAKE = r'''
import json, os, socket, sys
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
f = s.makefile("rwb")
f.write(json.dumps({"token": os.environ["OSYR_VAULT_PROMPT_TOKEN"]}).encode() + b"\n"); f.flush()
q = json.loads(f.readline())
open(record, "a").write(json.dumps(q) + "\n")
if open(answer).read().strip() == "silent":
    sys.exit(0)   # (the window closed without a key: SKIP)
key = q["choices"][0]["key"] if open(answer).read().strip() == "first" and q["choices"] else None
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=os.path.expanduser("~/osyr/build/output"))
    args = ap.parse_args()
    out = os.path.realpath(args.output)
    target = os.path.join(out, "target")
    for need in (os.path.join(target, "usr/libexec/wpe-webkit-2.0/WPENetworkProcess"),
                 os.path.join(target, "usr/lib/cog/modules/libcogplatform-headless.so"),
                 os.path.join(out, "host/etc/meson/cross-compilation.conf")):
        if not os.path.exists(need):
            print(f"SKIP: {need} is not there (a built image's output is needed)")
            return 77
    for tool in ("bwrap", "openssl", "patch"):
        if not shutil.which(tool):
            print(f"SKIP: no {tool}")
            return 77
    work = tempfile.mkdtemp(prefix="osyr-ccengine-")
    servers = []
    try:
        cog, libcog = build_cog(out, tempfile.mkdtemp(dir=work))
        check("cog builds with OSYR's patches", os.path.exists(cog))
        d = os.path.join(work, "w")
        os.makedirs(d)
        make_certificates(d)
        for n, text in (("server.py", SERVER), ("inside.py", INSIDE), ("prompt_fake.py", PROMPT_FAKE)):
            with open(os.path.join(d, n), "w") as fh:
                fh.write(text)
        logs = {}
        for mode, port, name, extra, key in (("required", 18951, "srv", "", "required"),
                                             ("optional", 18952, "srv", "", "optional"),
                                             ("required", 18953, "self", "", "self"),
                                             ("required", 18954, "wrong", "", "wrong"),
                                             ("required", 18955, "self", "tls12", "self12"),
                                             ("required", 18956, "srv", "", "lock"),
                                             ("required", 18957, "srv", "", "p57"), ("required", 18958, "srv", "", "p58"),
                                             ("required", 18959, "srv", "", "p59"),
                                             ("required", 18960, "srv", "", "p60")):
            logs[key] = os.path.join(d, f"server-{key}.jsonl")
            servers.append(subprocess.Popen([sys.executable, "server.py", mode, str(port), logs[key], name, extra or "-"],
                                            cwd=d))
        time.sleep(1)
        with open(os.path.join(target, "etc/ssl/certs/ca-certificates.crt")) as a, open(os.path.join(d, "ca.pem")) as b:
            bundle = a.read() + b.read()
        with open(os.path.join(d, "bundle.crt"), "w") as fh:
            fh.write(bundle)
        with open(os.path.join(d, "hosts"), "w") as fh:
            fh.write("127.0.0.1 localhost wrong.example h1.test h2.test h3.test h4.test h5.test h6.test\n")
        # name, the window's answer, address, cog with the helper, lock the vault after N s, --ignore-tls-errors
        runs = [("yes", "first", "https://127.0.0.1:18951/yes", True, 0, False),
                ("esc", "cancel", "https://127.0.0.1:18952/esc", True, 0, False),
                ("upstream", "first", "https://127.0.0.1:18952/upstream", False, 0, False),
                ("self", "first", "https://127.0.0.1:18953/self", True, 0, False),
                ("wrong", "first", "https://127.0.0.1:18954/wrong", True, 0, False),
                ("self12", "first", "https://127.0.0.1:18955/self12", True, 0, False),
                ("ignore", "first", "https://127.0.0.1:18951/ignore", True, 0, True),
                ("lock", "first", "https://127.0.0.1:18956/later", True, 4, False),
                ("skip", "silent", "https://127.0.0.1:18952/later", True, 0, False),
                ("many", "cancel", "https://127.0.0.1:18952/many", True, 0, False),
                ("ports", "cancel", "https://127.0.0.1:18952/ports", True, 0, False),
                ("noagain", "cancel", "https://127.0.0.1:18952/later", True, 0, False)]
        cmd = ["bwrap", "--ro-bind", target, "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
               "--tmpfs", "/run", "--bind", d, "/tmp/work",
               "--ro-bind", os.path.join(d, "bundle.crt"), "/etc/ssl/certs/ca-certificates.crt",
               "--ro-bind", os.path.join(d, "hosts"), "/etc/hosts", "--ro-bind", LIB, "/usr/lib/osyr",
               "--ro-bind", cog, "/usr/bin/cog", "--ro-bind", libcog, "/usr/lib/" + os.path.basename(libcog),
               "--setenv", "HOME", "/tmp/home", "--setenv", "XDG_RUNTIME_DIR", "/tmp/run",
               "--setenv", "XDG_DATA_HOME", "/tmp/home/.local/share", "--setenv", "XDG_STATE_HOME",
               "/tmp/home/.local/state", "--setenv", "XDG_CONFIG_HOME", "/tmp/home/.config",
               "--setenv", "COG_MODULEDIR", "/usr/lib/cog/modules",
               "--setenv", "WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS", "1", "--setenv", "LIBGL_ALWAYS_SOFTWARE", "1",
               "--setenv", "OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK", "1", "--unsetenv", "WAYLAND_DISPLAY",
               "--unsetenv", "DBUS_SESSION_BUS_ADDRESS", "--unsetenv", "PYTHONPATH",
               "--setenv", "CC_ENGINE_DEBUG", os.environ.get("CC_ENGINE_DEBUG", ""),
               "/usr/bin/python3", "-I", "-X", "faulthandler", "/tmp/work/inside.py", json.dumps(runs)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        check("the run inside the image's root ended", p.returncode == 0 and "inside done" in p.stdout,
              (p.returncode, p.stdout[-400:], p.stderr[-800:]))

        def seen(mode):
            try:
                return [json.loads(line) for line in open(logs[mode])]
            except OSError:
                return []
        req = seen("required")
        check("after the person's yes, the server that requires a certificate got the test person's",
              any(r["path"] == "/yes" and r["cn"] == "ENGINE TEST PERSON - 99999999R" for r in req), req)
        opt = seen("optional")
        check("after Esc, the page loads without a certificate (the handshake went on)",
              any(r["path"] == "/esc" and r["cn"] is None for r in opt), opt)
        check("cog without the option: the load is cancelled, as upstream (nothing reached the server)",
              not any(r["path"] == "/upstream" for r in opt), opt)
        asked = [json.loads(line) for line in open(os.path.join(d, "asked.jsonl"))] \
            if os.path.exists(os.path.join(d, "asked.jsonl")) else []
        for key, what in (("self", "a self-signed server (TLS 1.3)"), ("wrong", "a server whose certificate is for another name"),
                          ("self12", "a self-signed server (TLS 1.2)")):
            check(f"{what} that asks for a certificate: the load fails on the server's certificate, nothing reaches it",
                  seen(key) == [], seen(key))
        check("with --ignore-tls-errors no certificate is offered (the server could not be verified)",
              not any(r["path"] == "/ignore" for r in req), req)
        lock = seen("lock")
        check("the vault locks while the tab is open: what came before had the certificate, the request after "
              "it did not get one (the server refused it)", any(r["path"] == "/later" and r["cn"] for r in lock)
              and any(r["path"] == "/one" and r["cn"] for r in lock) and not any(r["path"] == "/two" for r in lock),
              lock)
        endings = json.load(open(os.path.join(d, "endings.json")))
        check("cog never crashed: every run ended by the test's own SIGTERM", all(v in (-15, 0) for v in
              endings.values()), endings)
        counts = json.load(open(os.path.join(d, "counts.json")))
        check("the window asked once for each trusted server; never for the untrusted ones nor with "
              "--ignore-tls-errors (the yes kept while the vault was open; after it locked, not without asking)",
              [counts[k] for k in ("yes", "esc", "upstream", "self", "wrong", "self12", "ignore", "lock")]
              == [1, 1, 0, 0, 0, 0, 0, 1], counts)
        opt2 = seen("optional")
        check("a window closed without a key: not asked again for that site for 10 minutes (the page's own "
              "requests after it went without a certificate)", counts["skip"] == 1 and any(
                  r["path"] == "/two" and r["cn"] is None for r in opt2), (counts["skip"], opt2[-4:]))
        pics = [r for r in req if r["path"].startswith("/pic")]
        check("a page that makes the tab ask for many sites: at most 5 windows in the tab's life, then none sent",
              counts["many"] == 5 and all(r["cn"] is None for r in pics), (counts["many"], pics))
        check("one host on many ports: still 5 windows at most (the cap counts windows, not names)",
              counts["ports"] == 5, counts["ports"])
        check("Esc: not asked again for that site for a while (10 minutes; the page's later requests went without)",
              counts["noagain"] == 1, counts["noagain"])
        st = os.path.join(d, "state-passwords.log")
        log = open(st).read() if os.path.exists(st) else ""
        check("the untrusted servers: the vault's log says UNTRUSTED_SERVER (the helper's own check, before any "
              "window)", '"UNTRUSTED_SERVER"' in log, log[-400:])
        log = open(os.path.join(d, "..", "w", "asked.jsonl")).read() if asked else ""
        check("the window never got the key", "PRIVATE" not in log)
    finally:
        for s in servers:
            s.send_signal(signal.SIGTERM)
            s.wait()
        shutil.rmtree(work, ignore_errors=True) if not os.environ.get("KEEP") else print("kept:", work)
    print(f"clientcert engine: {len(bad)} failed" if bad else "clientcert engine: all passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
