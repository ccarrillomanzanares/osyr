#!/usr/bin/env python3
"""OSYR — calls against a real baresip (not the fake): what the account line and the configuration make it do.
Needs a baresip built with OSYR's ctrl_tcp patch (OSYR_TEST_BARESIP=<its install prefix>, with bin/baresip and
lib/baresip/modules); skipped without it. Inside the image, tests/vm-checks.sh [call] checks the installed one.

- server-verified: a TLS registrar with a certificate nobody vouches for never receives the REGISTER (the
  handshake is refused), and the same registrar, once its CA is given, does: the check is the certificate.
- tls-srtp-mandatory: the REGISTER and the INVITE go over TLS, and the INVITE's audio offer is encrypted-only
  (RTP/SAVP with a crypto line, never plain RTP/AVP).
- no-listener: nothing listening on TCP."""
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import ctrl, daemon, store  # noqa: E402

FAILED, TOTAL = [], 0
SCRATCH_MODULES = ("uuid.so", "ctrl_tcp.so", "g711.so", "srtp.so", "stun.so", "ice.so")


def check(name, cond, detail=""):
    global TOTAL
    TOTAL += 1
    if not cond:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect(("192.0.2.1", 9))  # (no packet is sent: only the route is looked up)
    return s.getsockname()[0]


class Registrar:
    """A TLS 'registrar' that records each SIP request's first line and body and refuses it (403)."""
    def __init__(self, ip, cert, key):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert, key)
        self.srv = socket.create_server((ip, 0))
        self.port = self.srv.getsockname()[1]
        self.requests, self.handshakes_failed = [], 0
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                raw, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(raw,), daemon=True).start()

    def serve(self, raw):
        try:
            conn = self.ctx.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, OSError):
            self.handshakes_failed += 1
            return
        buf = b""
        conn.settimeout(10)
        try:
            while True:
                data = conn.recv(65536)
                if not data:
                    return
                buf += data
                while b"\r\n\r\n" in buf:
                    head, rest = buf.split(b"\r\n\r\n", 1)
                    m = re.search(rb"(?im)^content-length:\s*(\d+)", head)
                    n = int(m.group(1)) if m else 0
                    if len(rest) < n:
                        break
                    body, buf = rest[:n], rest[n:]
                    text = head.decode(errors="replace")
                    self.requests.append((text.split("\r\n", 1)[0], text, body.decode(errors="replace")))
                    if text.startswith("ACK"):
                        continue
                    keep = [l for l in text.split("\r\n")[1:] if re.match(r"(?i)(via|from|to|call-id|cseq):", l)]
                    keep = [l + (";tag=x1" if l.lower().startswith("to:") and "tag=" not in l else "") for l in keep]
                    conn.sendall(("SIP/2.0 403 Forbidden\r\n" + "\r\n".join(keep) + "\r\nContent-Length: 0\r\n\r\n").encode())
        except (OSError, ssl.SSLError):
            return


def run_baresip(prefix, run, extra_conf=()):
    os.makedirs(run + "/baresip", exist_ok=True)
    conf = daemon.baresip_config(run, [{"transport": "tls"}])
    out = []
    for line in conf.splitlines():
        if line.startswith("module ") and line.split()[1] not in SCRATCH_MODULES:
            continue  # (the test build has no opus or pipewire; the production lines stay otherwise as they are)
        if line.startswith("module_path"):
            line = f"module_path {prefix}/lib/baresip/modules"
        if line.startswith("sip_cafile") and any(x.startswith("sip_cafile") for x in extra_conf):
            continue  # (the test's own CA instead of the system's: baresip reads the first)
        if line.startswith(("audio_player", "audio_source", "audio_alert")):
            line = line.split()[0] + " aufile,/dev/null"
        out.append(line)
    out += ["module_app account.so", *extra_conf]
    with open(run + "/baresip/config", "w") as f:
        f.write("\n".join(out) + "\n")
    open(run + "/baresip/accounts", "w").close()
    p = subprocess.Popen([prefix + "/bin/baresip", "-f", run + "/baresip"], stdout=open(run + "/log", "w"),
                         stderr=subprocess.STDOUT, env=dict(os.environ, LD_LIBRARY_PATH=prefix + "/lib"))
    for _ in range(100):
        if os.path.exists(run + "/ctrl.sock"):
            break
        time.sleep(0.05)
    return p


def wait(cond, s=8.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def main():
    prefix = os.environ.get("OSYR_TEST_BARESIP")
    if not prefix or not os.path.exists(os.path.join(prefix, "bin", "baresip")):
        print("call-real: skipped (OSYR_TEST_BARESIP is not a baresip build)")
        return 0
    tmp = tempfile.mkdtemp(prefix="osyr-call-real-")
    os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "config")
    ip = local_ip()
    cert, key = tmp + "/cert.pem", tmp + "/key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", f"/CN={ip}",
                    "-addext", f"subjectAltName=IP:{ip}", "-keyout", key, "-out", cert],
                   check=True, capture_output=True)
    reg = Registrar(ip, cert, key)
    acc = {"name": "t", "server": ip, "port": reg.port, "user": "osyr-test", "transport": "tls"}

    # 1. Nobody vouches for the registrar's certificate: the handshake is refused, no REGISTER reaches it
    p = run_baresip(prefix, tmp + "/r1")
    evs = []
    c = ctrl.Ctrl(tmp + "/r1/ctrl.sock", on_event=evs.append).connect()
    c.command("uanew", store.account_line(acc, "pw"))
    wait(lambda: reg.handshakes_failed or reg.requests, 6)
    time.sleep(1)
    check("server-verified: unknown certificate refused", reg.handshakes_failed > 0 and not reg.requests,
          (reg.handshakes_failed, reg.requests[:1]))
    lis = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True).stdout
    check("no-listener: nothing listening on TCP", f"pid={p.pid}," not in lis,
          [l for l in lis.splitlines() if f"pid={p.pid}," in l])
    c.close()
    p.terminate()
    p.wait()

    # 2. The same registrar with its CA given: the REGISTER reaches it, over TLS; a call offers encrypted audio only
    p = run_baresip(prefix, tmp + "/r2", [f"sip_cafile {cert}"])
    c = ctrl.Ctrl(tmp + "/r2/ctrl.sock", on_event=evs.append).connect()
    c.command("uanew", store.account_line(acc, "pw"))
    got = wait(lambda: any(r[0].startswith("REGISTER") for r in reg.requests), 8)
    check("server-verified: trusted certificate accepted", got, reg.requests[:1])
    regs = [r for r in reg.requests if r[0].startswith("REGISTER")]
    check("tls: REGISTER over TLS", bool(regs) and re.search(r"(?im)^via:\s*SIP/2\.0/TLS", regs[0][1]) is not None,
          regs[:1])
    c.command("dial", f"sip:echo@{ip}")
    got = wait(lambda: any(r[0].startswith("INVITE") for r in reg.requests), 8)
    inv = [r for r in reg.requests if r[0].startswith("INVITE")]
    body = inv[0][2] if inv else ""
    check("srtp-mandatory: INVITE sent", got, open(tmp + "/r2/log").read()[-800:])
    check("srtp-mandatory: audio offer is RTP/SAVP only", re.search(r"(?m)^m=audio \d+ RTP/SAVP ", body) is not None
          and "RTP/AVP " not in body and "a=crypto:" in body, body)
    c.close()
    p.terminate()
    p.wait()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} call-real cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
