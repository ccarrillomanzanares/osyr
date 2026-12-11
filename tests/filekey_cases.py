#!/usr/bin/env python3
"""OSYR — secret files sealed at rest with a file key (osyr/filekey.py; the phone app sets the key, the laptop never).

Usage: tests/filekey_cases.py     prints the cases that fail; exit code 1 if any.
Without a key nothing changes: the call card, the personal link, the verified contacts, a SIP password and the sync's
keys.json are written byte for byte as before (plain JSON/text, 0600) and read as before. With a key they are sealed
(MAGIC, nonce, AES-256-GCM with the file's name in the AAD), read back, refused with another key or without one
(Locked, an OSError, so readers see "none"), refused when moved into another file's place or changed; reseal() turns a
plain file into a sealed one once; files outside the secrets folder (the contacts' public cards) stay plain.
It works in a temporary folder; nothing outside it is written.
"""
import json
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-filekey-"))
os.environ["HOME"] = HOME
for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
    os.environ.pop(v, None)
os.environ["XDG_RUNTIME_DIR"] = os.path.join(HOME, "run")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import filekey  # noqa: E402
from osyr.call import private as pv  # noqa: E402
from osyr.call import store, trust  # noqa: E402
from osyr.sync import keys  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def raises(fn, exc):
    try:
        fn()
    except exc:
        return True
    except Exception as e:  # noqa: BLE001
        print("   (raised %s)" % type(e).__name__)
        return False
    return False


K1, K2 = bytes(range(32)), bytes(range(1, 33))

# --- without a key: as before ------------------------------------------------------------------------------
filekey.set_key(None)
c = {"seed": pv.cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "key": os.urandom(32).hex(), "name": "Ana"}
store.write_private(store.card_file(), json.dumps(c))
check("nokey-card-plain-json", raw(store.card_file()) == json.dumps(c).encode())
check("nokey-card-0600", os.stat(store.card_file()).st_mode & 0o777 == 0o600)
check("nokey-card-load", pv.card_load() == c)
ml = pv.mylink_new("Ana", [9, 21])
pv.mylink_save(ml)
check("nokey-mylink-plain", raw(pv.mylink_file()) == json.dumps(ml).encode() and pv.mylink_load() == ml)
trust.mark("Ana", b"k" * 1216)
check("nokey-trust-plain", json.loads(raw(trust.path())) == trust.load() and trust.state("Ana", b"k" * 1216) == "verified")
store.save_password("acct", "pw-1")
check("nokey-password-plain", raw(store.secret_path("acct")) == b"pw-1" and store.read_password("acct") == "pw-1")
sync_dir = os.path.join(HOME, "sync")
dev = keys.Device("dev1", os.urandom(32), os.urandom(32), "tok", "https://x")
keys.save_state(None, dev, sync_dir)
kj = os.path.join(sync_dir, keys.KEYS_FILE)
check("nokey-sync-plain-json", json.loads(raw(kj))["device"] == "dev1")
check("nokey-sync-load", keys.load_state(sync_dir, migrate=False)[1].private == dev.private)

# --- with a key: sealed -------------------------------------------------------------------------------------
filekey.set_key(K1)
check("reseal-card", filekey.reseal(store.card_file()) and filekey.is_sealed(raw(store.card_file())))
check("reseal-once", not filekey.reseal(store.card_file()))
check("sealed-card-load", pv.card_load() == c)
check("sealed-card-0600", os.stat(store.card_file()).st_mode & 0o777 == 0o600)
check("sealed-no-plain-text", c["seed"].encode() not in raw(store.card_file()) and c["key"].encode() not in raw(store.card_file()))
pv.mylink_save(ml)
check("sealed-mylink-written", filekey.is_sealed(raw(pv.mylink_file())) and pv.mylink_load() == ml)
check("sealed-mylink-no-secret", ml["secret"].encode() not in raw(pv.mylink_file()))
trust.mark("Bea", b"j" * 1216)
check("sealed-trust", filekey.is_sealed(raw(trust.path())) and trust.state("Bea", b"j" * 1216) == "verified"
      and trust.state("Ana", b"k" * 1216) == "verified")
store.save_password("acct", "pw-2")
check("sealed-password", filekey.is_sealed(raw(store.secret_path("acct"))) and store.read_password("acct") == "pw-2")
cards = os.path.join(store.conf_dir(), "cards.json")
store.write_private(cards, json.dumps({"Ana": "osyr-call-card:v1.x"}))
check("public-cards-stay-plain", not filekey.is_sealed(raw(cards)))
keys.save_state(None, dev, sync_dir)
check("sealed-sync", filekey.is_sealed(raw(kj)) and keys.load_state(sync_dir, migrate=False)[1].private == dev.private)
check("sealed-sync-0600", os.stat(kj).st_mode & 0o777 == 0o600)

# --- refused: another key, no key, moved, changed --------------------------------------------------------------
filekey.set_key(K2)
check("other-key-card-none", pv.card_load() is None)
check("other-key-locked", raises(lambda: filekey.read_text(store.card_file()), filekey.Locked))
check("other-key-sync-refused", raises(lambda: keys.load_state(sync_dir, migrate=False), OSError))
check("other-key-password-none", store.read_password("acct") is None)
filekey.set_key(None)
check("no-key-card-none", pv.card_load() is None and pv.mylink_load() is None and trust.load() == {})
check("no-key-sync-refused", raises(lambda: keys.load_state(sync_dir, migrate=False), filekey.Locked))
filekey.set_key(K1)
card_bytes = raw(store.card_file())
with open(pv.mylink_file(), "wb") as f:   # the sealed card put in the personal link's place
    f.write(card_bytes)
check("moved-file-refused", pv.mylink_load() is None and raises(lambda: filekey.read_text(pv.mylink_file()), filekey.Locked))
bad = bytearray(card_bytes)
bad[-1] ^= 1
with open(store.card_file(), "wb") as f:
    f.write(bad)
check("changed-file-refused", pv.card_load() is None)
check("short-file-refused", raises(lambda: filekey.open_bytes(filekey.MAGIC + b"x", "private.json"), filekey.Locked))
check("bad-key-size", raises(lambda: filekey.set_key(b"short"), ValueError))
check("reseal-missing", not filekey.reseal(os.path.join(HOME, "nope")))
filekey.set_key(None)
check("seal-without-key-is-identity", filekey.seal(b"abc", "x") == b"abc")

print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
