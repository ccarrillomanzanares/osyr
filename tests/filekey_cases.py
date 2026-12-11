#!/usr/bin/env python3
"""OSYR — secret files sealed at rest with a file key (osyr/filekey.py; the phone app sets the key, the laptop never).

Usage: tests/filekey_cases.py     prints the cases that fail; exit code 1 if any.
Without a key nothing changes: the call card, the personal link, the verified contacts, a SIP password and the sync's
keys.json are written byte for byte as before (plain JSON/text, 0600) and read as before. With a key they are sealed
(MAGIC, nonce, AES-256-GCM with the file's name in the AAD), read back, refused with another key or without one
(Locked, an OSError, which the readers raise: never taken as "no file"), refused when moved into another file's place
or changed, and never replaced by a writer (no new identity, no lost verified contacts, no new sync keys); with a key
a plain file is refused too, except through reseal(), the one-time migration; files outside the secrets folder (the
contacts' public cards) stay plain.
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
check("plain-refused-before-migration", raises(pv.card_load, filekey.Locked))
check("plain-not-replaced-before-migration", raises(lambda: pv.mylink_save(ml), filekey.Locked))
check("reseal-card", filekey.reseal(store.card_file()) and filekey.is_sealed(raw(store.card_file())))
check("reseal-once", not filekey.reseal(store.card_file()))
for p_ in (pv.mylink_file(), trust.path(), store.secret_path("acct"), kj):
    check("reseal-" + os.path.basename(p_), filekey.reseal(p_) and filekey.is_sealed(raw(p_)))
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

# --- refused, and never replaced: another key, no key, moved, changed, a plain file put in place -------------
before = {p_: raw(p_) for p_ in (store.card_file(), pv.mylink_file(), trust.path(), kj)}
filekey.set_key(K2)
check("other-key-card-locked", raises(pv.card_load, filekey.Locked))
check("other-key-mylink-locked", raises(pv.mylink_load, filekey.Locked))
check("other-key-trust-locked", raises(trust.load, filekey.Locked))
check("other-key-sync-refused", raises(lambda: keys.load_state(sync_dir, migrate=False), filekey.Locked))
check("other-key-password-none", store.read_password("acct") is None)
# the reviewer's case: Ana marked with key 1; marking Bea with key 2 fails, Ana stays verified with key 1
check("other-key-mark-refused", raises(lambda: trust.mark("Bea2", b"m" * 1216), filekey.Locked))
check("other-key-card-not-remade", raises(lambda: pv.card_create("X"), filekey.Locked))
check("other-key-mylink-not-remade", raises(lambda: pv.mylink_save(pv.mylink_new("X", None)), filekey.Locked))
check("other-key-sync-not-replaced", raises(lambda: keys.save_state(None, keys.Device("d2", os.urandom(32), os.urandom(32), "t", "https://y"), sync_dir), filekey.Locked))
check("other-key-password-not-replaced", raises(lambda: store.save_password("acct", "pw-3"), filekey.Locked))
check("other-key-nothing-replaced", all(raw(p_) == b for p_, b in before.items()))
filekey.set_key(None)
check("no-key-locked", raises(pv.card_load, filekey.Locked) and raises(pv.mylink_load, filekey.Locked)
      and raises(trust.load, filekey.Locked))
check("no-key-sync-refused", raises(lambda: keys.load_state(sync_dir, migrate=False), filekey.Locked))
check("no-key-mark-refused", raises(lambda: trust.mark("Bea2", b"m" * 1216), filekey.Locked))
check("no-key-nothing-replaced", all(raw(p_) == b for p_, b in before.items()))
filekey.set_key(K1)
check("key1-ana-still-verified", trust.state("Ana", b"k" * 1216) == "verified" and trust.state("Bea2", b"m" * 1216) == "new")
# a plain file put in place of a sealed one (by someone without the key) is refused, and not replaced
fake = dict(c, key="00" * 32)
with open(store.card_file(), "w") as f:
    json.dump(fake, f)
check("plain-swap-refused", raises(pv.card_load, filekey.Locked))
with open(store.card_file(), "wb") as f:
    f.write(before[store.card_file()])
check("card-back", pv.card_load() == c)
card_bytes = raw(store.card_file())
with open(pv.mylink_file(), "wb") as f:   # the sealed card put in the personal link's place
    f.write(card_bytes)
check("moved-file-refused", raises(pv.mylink_load, filekey.Locked))
bad = bytearray(card_bytes)
bad[-1] ^= 1
with open(store.card_file(), "wb") as f:
    f.write(bad)
check("changed-file-refused", raises(pv.card_load, filekey.Locked))
check("short-file-refused", raises(lambda: filekey.open_bytes(filekey.MAGIC + b"x", "private.json"), filekey.Locked))
check("bad-key-size", raises(lambda: filekey.set_key(b"short"), ValueError))
check("reseal-missing", not filekey.reseal(os.path.join(HOME, "nope")))
filekey.set_key(None)
check("seal-without-key-is-identity", filekey.seal(b"abc", "x") == b"abc")

print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
