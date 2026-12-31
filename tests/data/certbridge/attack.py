"""The program the independent review wrote: it connects to the vault, hands the connection to a child, and becomes
the browser (tests/certbridge_cases.py). The child writes; the vault must not take it for the browser.

Usage: attack.py <mode> <result file> <certificate id> <program> <its arguments...>
  shared   the child writes the hello and the request after the exec
  before   the hello and a request are written before the exec (their nonce cannot be known yet)
The environment given to the program is this process's own."""
import base64
import hashlib
import json
import os
import socket
import sys
import time

mode, result, cid, program = sys.argv[1:5]
argv = sys.argv[4:]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(os.environ["XDG_RUNTIME_DIR"] + "/osyr/passwords/vault.sock")
digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(b"attack").digest()
request = {"op": "certificate-sign", "id": cid, "how": "rsa-pkcs1", "digest": base64.b64encode(digest).decode()}
hello = b'{"op": "certificate-hello"}\n'
parent = os.getpid()
if os.fork() == 0:
    def read():
        line = b""
        while not line.endswith(b"\n"):
            got = s.recv(1)
            if not got:
                break
            line += got
        return line.decode()
    s.settimeout(20)
    answers = []
    try:
        while os.readlink(f"/proc/{parent}/exe") != program:
            time.sleep(0.02)
        if mode == "shared":
            time.sleep(0.2)
            s.sendall(hello)
            answers.append(json.loads(read()))
            if answers[0].get("nonce"):
                s.sendall(json.dumps(dict(request, nonce=answers[0]["nonce"])).encode() + b"\n")
                answers.append(json.loads(read()))
        else:
            with open(result + ".execed", "w"):
                pass
            answers.append(json.loads(read()))
            answers.append(json.loads(read()))
    except (OSError, ValueError) as e:
        answers.append({"error": type(e).__name__})
    with open(result + ".tmp", "w") as fh:
        json.dump(answers, fh)
    os.rename(result + ".tmp", result)
    os._exit(0)
if mode == "before":
    s.sendall(hello)
    s.sendall(json.dumps(dict(request, nonce="A" * 44)).encode() + b"\n")
os.execv(program, argv)
