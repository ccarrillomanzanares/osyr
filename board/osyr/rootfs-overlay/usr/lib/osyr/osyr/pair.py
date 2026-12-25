"""osyr ai pair — add a provider by typing the key on another device.

OSYR has no browser yet, and copying a 100-character key by hand is a pain.
The laptop shows a code (and a QR code); on the phone or PC you open the page,
choose the provider and paste the key. The browser encrypts it with the RSA
public key the laptop has just generated: the pairing server
(scripts/diag-server.py on the VPS) only keeps ciphertext, for a few minutes,
and deletes it once delivered. The private key lives in XDG_RUNTIME_DIR
(memory) and is deleted at the end.
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from . import ai, yesno
from .result import Result, fail

SERVER = os.environ.get("OSYR_PAIR_SERVER", "https://ccmai.org/osyr-diag/pair")
WAIT = 600  # seconds the code is valid


def _post(url, body, token=None):
    h = {"Content-Type": "application/json", "User-Agent": ai.USER_AGENT}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def _poll(url, token):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token,
                                               "User-Agent": ai.USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as r:
        if r.status == 204:
            return None
        return json.load(r)


def _openssl(*args, data=None):
    p = subprocess.run(["openssl", *args], input=data, capture_output=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace").strip()[-300:])
    return p.stdout


def _ask(question, default=""):
    try:
        ans = yesno.typed(question).strip()
    except EOFError:
        return default
    return ans or default


def _free(base, taken):
    name, n = base, 1
    while name in taken or name == "local":
        n += 1
        name = f"{base[:ai.NAME_MAX - 3]}-{n}"
    return name


def _pick_model(p):
    ids = ai.model_ids(p)
    if not ids or len(ids) == 1:
        return ids[0] if ids else p.get("model", "")
    default = p.get("model") if p.get("model") in ids else ids[0]
    shown = ids[:30]
    print("Models on this provider:")
    for i, m in enumerate(shown, 1):
        print(f"  {i:2}. {m}{'  (suggested)' if m == default else ''}")
    if len(ids) > len(shown):
        print(f"  ... and {len(ids) - len(shown)} more (type the name)")
    while True:
        ans = _ask(f"Model [{default}]: ", default)
        if ans.isdigit() and 1 <= int(ans) <= len(shown):
            return shown[int(ans) - 1]
        if ans in ids:
            return ans
        print("Type a number from the list or a model name.")


def pair(args):
    if args.json or not sys.stdin.isatty():
        return fail("AI_PAIR_INTERACTIVE", "Tell the user to type /pair in the OSYR chat.",
                    text="Pairing shows a code and waits: type /pair in the OSYR chat.")
    if not shutil.which("openssl"):
        return fail("AI_PAIR_NO_OPENSSL", "Run: osyr ai add <name> --url <url>",
                    text="openssl is missing on this system.")
    server = (args.server or SERVER).rstrip("/")
    tmp = tempfile.mkdtemp(prefix="osyr-pair-", dir=os.environ.get("XDG_RUNTIME_DIR"))
    try:
        key = os.path.join(tmp, "key.pem")
        _openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072", "-out", key)
        pub = _openssl("pkey", "-in", key, "-pubout").decode()
        try:
            s = _post(server + "/new", {"pubkey": pub})
        except (urllib.error.URLError, OSError, ValueError) as e:
            return fail("AI_PAIR_SERVER", "Check the Internet connection: osyr net status",
                        {"server": server, "error": str(getattr(e, "reason", e))},
                        text=f"Cannot reach the pairing server: {getattr(e, 'reason', e)}")
        print("On your phone or another computer, open:\n")
        print(f"    {s['url']}\n")
        if shutil.which("qrencode"):
            subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "1"], input=s["url"].encode())   # (stdin: the url holds the code)
        print(f"and type the code  {s['code']}  if it asks for it.")
        print("Waiting... (Ctrl+C to cancel)")
        end = time.monotonic() + min(int(s.get("expires", WAIT)), WAIT)
        got = None
        try:
            while time.monotonic() < end:
                try:
                    got = _poll(server + "/poll", s["poll"])
                except urllib.error.HTTPError as e:
                    if e.code == 404:
                        break  # expired
                    raise
                except (urllib.error.URLError, OSError):
                    got = None  # a brief network outage: keep waiting
                if got:
                    break
                time.sleep(2)
        except KeyboardInterrupt:
            print()
            return Result(True, "AI_CANCELLED", text="Pairing cancelled.")
        if not got:
            return fail("AI_PAIR_EXPIRED", "Run: osyr ai pair", text="The code expired. Try again.")

        prov = got.get("provider") or {}
        url = str(prov.get("url", "")).strip()
        if not url.startswith("https://") and not url.startswith("http://"):
            return fail("AI_PAIR_BAD_DATA", "Run: osyr ai pair", text="The pairing data is not valid.")
        refused = ai.bad_url(url)  # (the page checks it too; no request is made with an address of the wrong shape)
        if refused:
            refused.hint = "Run: osyr ai pair again and type the address as https://host[:port]/v1."
            return refused
        api_key = ""
        if got.get("key_enc"):
            try:
                api_key = _openssl("pkeyutl", "-decrypt", "-inkey", key,
                                   "-pkeyopt", "rsa_padding_mode:oaep",
                                   "-pkeyopt", "rsa_oaep_md:sha256", "-pkeyopt", "rsa_mgf1_md:sha256",
                                   data=base64.b64decode(got["key_enc"])).decode().strip()
            except (RuntimeError, ValueError, UnicodeDecodeError):
                return fail("AI_PAIR_BAD_DATA", "Run: osyr ai pair",
                            text="Could not decrypt the API key. Try again.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # What arrives is shown and confirmed: the server does not decide for the user
    label = prov.get("label") or url
    print(f'\nReceived: {label}\n  URL: {url}\n  API key: {"yes" if api_key else "none"}')
    # A preset's name (openai, claude...) is the proposal; "custom" (a server the page does not know) or
    # nothing becomes one from the address (webuillama.ccmai.org -> webuillama); always one not in use
    taken = ai.load()["providers"]
    name = "".join(ch for ch in str(prov.get("name") or "").lower() if ch.isalnum() or ch in "-_")[:ai.NAME_MAX]
    if name in ("", "custom", "remote") or name == "local":
        name = ai.suggest_name(url, taken)
    elif name in taken:
        name = _free(name, taken)
    while True:
        name = _ask(f"Name for this provider [{name}] (you will say it to switch; rename later with: osyr ai rename): ", name)
        if ai.simple_name(name) and name != "local":
            break
        print(f'Use letters, digits, - and _ (at most {ai.NAME_MAX}), and not "local".')
        name = ai.suggest_name(url, taken)
    p = {"url": url.rstrip("/"), "key_header": prov.get("key_header") or "Authorization",
         "model": prov.get("model") or ""}
    if api_key:
        p["api_key"] = api_key
    d = ai.connect(p)
    if not d["ok"]:
        res = ai.unreachable(url, d, "Cannot use")
        res.hint += " Then run: osyr ai pair"
        res.text += "\nThen run: osyr ai pair"
        return res
    p, notes = d["p"], d["notes"]
    for n in notes:
        print(f"Note: {n}.")
    url = p["url"]
    p["model"] = _pick_model(p)
    # The context, if the page sends it (known servers); otherwise add detects it or asks
    ctx = prov.get("context")
    ctx = ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and 1024 <= ctx <= 10_000_000 else None
    res = ai.add(argparse.Namespace(name=name, url=p["url"], model=p["model"], api_key=api_key or None,
                                    no_key=not api_key, key_header=p["key_header"], context=ctx,
                                    insecure=False, json=False))
    if not res.ok:
        return res
    print(res.text)
    fixed = "fixed=" + ",".join("key-header" if "key in" in n else "v1" for n in notes) if notes else None
    if yesno.yes(_ask("Use it now? [Y/n] ", "y"), default=True):
        res = ai.use(argparse.Namespace(name=name, model=None, confirm=None, json=False))
    else:
        res = Result(True, "OK", res.data, f"Run: osyr ai use {name}", text=f'Saved "{name}".')
    res.trace = fixed
    return res
