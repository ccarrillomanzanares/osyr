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
3. checks what the server saw: the test person's certificate after a yes, none after an Esc, and none from cog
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
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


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
    o("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "srv.key", "-out", "srv.pem", "-days", "3",
      "-subj", "/CN=127.0.0.1")


SERVER = r'''
import http.server, json, ssl, sys
mode, port, log = sys.argv[1], int(sys.argv[2]), sys.argv[3]
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        c = self.connection.getpeercert()
        cn = dict(x[0] for x in c["subject"]).get("commonName") if c else None
        with open(log, "a") as fh:
            fh.write(json.dumps({"path": self.path, "cn": cn}) + "\n")
        body = f"<html><head><title>hello {cn}</title></head><body>hello {cn}</body></html>".encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("srv.pem", "srv.key")
ctx.verify_mode = ssl.CERT_REQUIRED if mode == "required" else ssl.CERT_OPTIONAL
ctx.load_verify_locations("ca.pem")
srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
srv.serve_forever()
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
results = {}
for name, answer, url, option in json.loads(sys.argv[1]):
    open(answer_file, "w").write(answer)
    tabs_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken", "browser")
    os.makedirs(tabs_dir, mode=0o700, exist_ok=True)
    os.chmod(os.path.dirname(tabs_dir), 0o700)
    args = ["/usr/bin/cog", "-P", "headless", "--ignore-tls-errors"] + (
        ["--client-certificate-helper=/usr/lib/osyr/osyr-vault-cert"] if option else []) + [url]
    p = subprocess.Popen(args, stdout=open(work + f"/cog-{name}.out", "w"), stderr=subprocess.STDOUT)
    with open(os.path.join(tabs_dir, "tabs.json"), "w") as fh:
        json.dump({"next": 2, "current": "t1", "tabs": [{"id": "t1", "pid": p.pid,
                                                          "start": daemon.start_time(p.pid)}]}, fh)
    time.sleep(12)
    p.terminate()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
cli.call({"op": "lock"}, timeout=5)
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
        for mode, port in (("required", 18951), ("optional", 18952)):
            logs[mode] = os.path.join(d, f"server-{mode}.jsonl")
            servers.append(subprocess.Popen([sys.executable, "server.py", mode, str(port), logs[mode]], cwd=d))
        time.sleep(1)
        runs = [("yes", "first", "https://127.0.0.1:18951/yes", True),
                ("esc", "cancel", "https://127.0.0.1:18952/esc", True),
                ("upstream", "first", "https://127.0.0.1:18952/upstream", False)]
        cmd = ["bwrap", "--ro-bind", target, "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
               "--tmpfs", "/run", "--bind", d, "/tmp/work", "--ro-bind", LIB, "/usr/lib/osyr",
               "--ro-bind", cog, "/usr/bin/cog", "--ro-bind", libcog, "/usr/lib/" + os.path.basename(libcog),
               "--setenv", "HOME", "/tmp/home", "--setenv", "XDG_RUNTIME_DIR", "/tmp/run",
               "--setenv", "XDG_DATA_HOME", "/tmp/home/.local/share", "--setenv", "XDG_STATE_HOME",
               "/tmp/home/.local/state", "--setenv", "XDG_CONFIG_HOME", "/tmp/home/.config",
               "--setenv", "COG_MODULEDIR", "/usr/lib/cog/modules",
               "--setenv", "WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS", "1", "--setenv", "LIBGL_ALWAYS_SOFTWARE", "1",
               "--setenv", "OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK", "1", "--unsetenv", "WAYLAND_DISPLAY",
               "--unsetenv", "DBUS_SESSION_BUS_ADDRESS", "--unsetenv", "PYTHONPATH",
               "/usr/bin/python3", "-I", "/tmp/work/inside.py", json.dumps(runs)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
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
        check("the vault's window was asked twice, naming 127.0.0.1 and its port",
              [a["site"] for a in asked] == ["127.0.0.1:18951", "127.0.0.1:18952"], asked)
        log = open(os.path.join(d, "..", "w", "asked.jsonl")).read() if asked else ""
        check("the window never got the key", "PRIVATE" not in log)
    finally:
        for s in servers:
            s.send_signal(signal.SIGTERM)
            s.wait()
        shutil.rmtree(work, ignore_errors=True)
    print(f"clientcert engine: {len(bad)} failed" if bad else "clientcert engine: all passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
