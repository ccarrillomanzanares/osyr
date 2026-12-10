#!/usr/bin/env python3
"""OSYR — the sync's post-quantum key transport, protocol v2 (osyr/sync/xwing.py, keys.py; docs/SYNC-PROTOCOL.md 1-2).

Usage: tests/sync_pq_cases.py     prints the cases that fail; exit code 1 if any.
         OSYR_CALLS_TREE=<checkout of branch calls>   also cross-checks against osyr/call/callcrypto.py there
                                                      (default: ../osyr-calls beside this checkout, when present)

- X-Wing and ML-KEM-768 against the official vectors (tests/xwing_vectors.json: draft-connolly-cfrg-xwing-kem-11,
  NIST ACVP), bad inputs refused.
- The same bytes as the private calls' own X-Wing (random seeds both ways), when that checkout is there.
- Pairing v2: commit and digits bind the X-Wing key, the wrap opens only for B, any changed byte, a swapped
  X-Wing key, a wrap made by someone without A's pairing key, or a v1 wrap: refused.
- Rotation v2: opens, "pq" is said; tampering refused; only the X-Wing public key is not enough to forge one;
  a v1 wrap (a device not updated) is still taken, with "pq": False.
- keys.json v1 -> v2: an old file gets its X-Wing key at load, saved at once, its X25519 identity unchanged.
"""
import hashlib
import json
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # (tmpclean, also under python3 -I)
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sync-pq-"))
os.environ["HOME"] = HOME
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.sync import crypto, keys, xwing  # noqa: E402
from osyr.sync.crypto import BadData  # noqa: E402

FAILED = []
TOTAL = 0
H = bytes.fromhex
V = json.load(open(os.path.join(ROOT, "tests", "xwing_vectors.json")))


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def refused(fn, *args, exc=BadData, **kw):
    try:
        fn(*args, **kw)
    except exc:
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  ({fn.__name__} raised {type(e).__name__}: {e})")
        return False
    return False


def flip(b, i):
    b = bytearray(b)
    b[i] ^= 1
    return bytes(b)


def vectors():
    for i, v in enumerate(V["xwing"]):
        pk = xwing.xwing_keygen(H(v["seed"]))
        check(f"xwing-{i}-pk", pk.hex() == v["pk"])
        ct, ss = xwing.xwing_encaps(pk, H(v["eseed"]))
        check(f"xwing-{i}-ct-ss", ct.hex() == v["ct"] and ss.hex() == v["ss"])
        check(f"xwing-{i}-decaps", xwing.xwing_decaps(ct, H(v["seed"])).hex() == v["ss"])
        check(f"xwing-{i}-decaps-changed-ct", xwing.xwing_decaps(flip(ct, 5), H(v["seed"])).hex() != v["ss"])
    m = V["mlkem768"]
    for t in m["keygen"]:
        check(f"mlkem-keygen-{t['tcId']}", xwing.mlkem_keygen(H(t["d"] + t["z"])) == (H(t["ek"]), H(t["dk"])))
    for t in m["encaps"]:
        check(f"mlkem-encaps-{t['tcId']}", xwing.mlkem_encaps(H(t["ek"]), H(t["m"])) == (H(t["c"]), H(t["k"])))
    for t in m["decaps"]:
        check(f"mlkem-decaps-{t['tcId']}", xwing.mlkem_decaps(H(t["dk"]), H(t["c"])) == H(t["k"]))
    for t in m["ekcheck"]:
        ok = not refused(xwing.mlkem_encaps, H(t["ek"]), bytes(32), exc=ValueError)
        check(f"mlkem-ek-check-{t['tcId']}", ok == t["testPassed"])
    seed, pk = xwing.keypair()
    check("xwing-keypair", len(seed) == 32 and pk == xwing.xwing_keygen(seed) and xwing.available())
    check("xwing-random-roundtrip", (lambda c: xwing.xwing_decaps(c[0], seed) == c[1])(xwing.xwing_encaps(pk)))
    check("xwing-short-pk", refused(xwing.xwing_encaps, pk[:-1]) and refused(xwing.xwing_encaps, pk[:-1],
                                                                                exc=ValueError))
    check("xwing-short-ct", refused(xwing.xwing_decaps, bytes(1119), seed))
    check("xwing-short-seed", refused(xwing.xwing_keygen, bytes(31)))
    check("xwing-low-order-x25519", refused(xwing.xwing_encaps, pk[:1184] + bytes(32)))
    check("xwing-errors-are-both", issubclass(xwing.BadInput, BadData) and issubclass(xwing.BadInput, ValueError)
          and issubclass(xwing.NoMLKEM, crypto.Unavailable) and issubclass(xwing.NoMLKEM, RuntimeError))


def calls_crosscheck():
    tree = os.environ.get("OSYR_CALLS_TREE") or os.path.join(os.path.dirname(ROOT), "osyr-calls")
    path = os.path.join(tree, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr", "osyr", "call",
                        "callcrypto.py")
    if not os.path.isfile(path):
        print(f"(no calls checkout at {tree}: cross-check skipped)")
        return
    import importlib.util
    spec = importlib.util.spec_from_file_location("osyr.call.callcrypto", path)
    cc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cc)  # (it imports osyr.sync.crypto: this checkout's, the same libcrypto)
    for i in range(8):
        seed, eseed = os.urandom(32), os.urandom(64)
        pk = xwing.xwing_keygen(seed)
        check(f"calls-same-pk-{i}", cc.xwing_keygen(seed) == pk)
        ct, ss = xwing.xwing_encaps(pk, eseed)
        check(f"calls-same-encaps-{i}", cc.xwing_encaps(pk, eseed) == (ct, ss))
        ct2, ss2 = cc.xwing_encaps(pk, os.urandom(64))
        check(f"calls-decaps-each-other-{i}", xwing.xwing_decaps(ct2, seed) == ss2 and cc.xwing_decaps(ct, seed) == ss)


def pairing():
    space = keys.SyncKeys.new()
    space.rotate()
    a = keys.Device.new("a" * 16)
    b = keys.Device.new("b" * 16)
    ap_priv, ap_pub = crypto.x25519_keypair()  # A's key for this pairing only
    check("device-has-kem", len(b.kem_seed) == 32 and len(b.kem_public) == 1216
          and xwing.xwing_keygen(b.kem_seed) == b.kem_public)
    slot_a = keys.pairing_slot(ap_pub, a.device, v2=True)
    slot_b = keys.pairing_slot(b.public, b.device, b.kem_public)
    check("slot-a-v2", keys.read_slot(slot_a) == (ap_pub, a.device, None, True))
    check("slot-b-v2", keys.read_slot(slot_b) == (b.public, b.device, b.kem_public, True))
    check("slot-v1-read", keys.read_slot(keys.pairing_slot(b.public, b.device)) == (b.public, b.device, None, False))
    check("slot-v2-not-v1", refused(keys.read_pairing_slot, slot_b))
    check("slot-bad", all(refused(keys.read_slot, x) for x in
                          (b"", b"OSP2" + bytes(32), b"OSP2" + bytes(32) + b"XYZ", slot_b[:-len(b.device)] + b"\xff")))
    c3 = keys.commit(b.public, b.device, b.kem_public)
    other_seed, other_kem = xwing.keypair()
    check("commit-v3-binds-kem", keys.check_commit(c3, b.public, b.device, b.kem_public)
          and not keys.check_commit(c3, b.public, b.device, other_kem)
          and not keys.check_commit(c3, b.public, b.device) and c3 != keys.commit(b.public, b.device))
    d3 = keys.check_digits(ap_pub, b.public, a.device, b.device, b.kem_public)
    check("digits-v3-bind-kem", d3 != keys.check_digits(ap_pub, b.public, a.device, b.device, other_kem)
          and d3 != keys.check_digits(ap_pub, b.public, a.device, b.device) and len(d3) == 6)

    wrap = keys.wrap_for_pairing(space, ap_priv, ap_pub, b.public, b.kem_public)
    check("wrap-v2-magic", wrap[:4] == b"OSW2" and len(wrap) <= 4096, len(wrap))
    got = keys.unwrap_pairing(wrap, b.private, b.public, ap_pub, b.kem_seed, b.kem_public)
    check("wrap-v2-opens", got.export() == space.export())
    check("wrap-v2-kem-from-seed", keys.unwrap_pairing(wrap, b.private, b.public, ap_pub, b.kem_seed).export()
          == space.export())
    # every region: magic, X-Wing ciphertext (ML-KEM part, X25519 part), nonce, body, tag
    for i in (0, 4, 600, 4 + 1088 + 3, 4 + 1120, 4 + 1120 + 12 + 5, len(wrap) - 1):
        check(f"wrap-v2-changed-{i}", refused(keys.unwrap_pairing, flip(wrap, i), b.private, b.public, ap_pub,
                                              b.kem_seed))
    check("wrap-v2-truncated", refused(keys.unwrap_pairing, wrap[:1200], b.private, b.public, ap_pub, b.kem_seed))
    check("wrap-v2-other-seed", refused(keys.unwrap_pairing, wrap, b.private, b.public, ap_pub, other_seed))
    check("wrap-v2-other-x25519", refused(keys.unwrap_pairing, wrap, a.private, b.public, ap_pub, b.kem_seed))
    check("wrap-v2-wrong-a", refused(keys.unwrap_pairing, wrap, b.private, b.public, a.public, b.kem_seed))
    # the server swaps B's X-Wing key for its own: it learns the X-Wing secret, but not X25519(a, b)
    swapped = keys.wrap_for_pairing(space, ap_priv, ap_pub, b.public, other_kem)
    check("wrap-v2-swapped-kem-not-for-b", refused(keys.unwrap_pairing, swapped, b.private, b.public, ap_pub,
                                                   b.kem_seed))
    # someone with only B's public keys (the server) makes a wrap of its own: not from A's pairing key
    m_priv, m_pub = crypto.x25519_keypair()
    forged = keys.wrap_for_pairing(keys.SyncKeys.new(), m_priv, m_pub, b.public, b.kem_public)
    check("wrap-v2-forged-refused", refused(keys.unwrap_pairing, forged, b.private, b.public, ap_pub, b.kem_seed))
    # a downgrade: a v1 wrap (a valid one, even) is refused by a device that has an X-Wing key
    v1 = keys.wrap_for_pairing(space, ap_priv, ap_pub, b.public)
    check("wrap-v1-refused-by-v2", refused(keys.unwrap_pairing, v1, b.private, b.public, ap_pub, b.kem_seed)
          and keys.unwrap_pairing(v1, b.private, b.public, ap_pub).export() == space.export())


def rotation():
    a, b, c = (keys.Device.new(x * 16) for x in "abc")
    local = {a.device: a.public, b.device: b.public, c.device: c.public}
    k2 = crypto.random(32)
    w = keys.wrap_rotation(a.private, b.device, b.public, a.device, 2, k2, forgot=[c.device], to_kem=b.kem_public)
    n = 2 + 16 + 4
    check("rotate-v2-magic", w[n:n + 4] == b"OSK2" and len(w) <= 4096, len(w))
    got = keys.unwrap_rotation(w, b.private, b.device, local, details=True, my_kem_seed=b.kem_seed)
    check("rotate-v2-opens", got == {"epoch": 2, "key": k2, "from": a.device, "forgot": [c.device], "pq": True}, got)
    check("rotate-v2-tuple", keys.unwrap_rotation(w, b.private, b.device, local, my_kem_seed=b.kem_seed)
          == (2, k2, a.device))
    for i in (0, 3, n - 1, n, n + 4, n + 4 + 1100, n + 4 + 1120, len(w) - 1):
        check(f"rotate-v2-changed-{i}", refused(keys.unwrap_rotation, flip(w, i), b.private, b.device, local,
                                                my_kem_seed=b.kem_seed))
    check("rotate-v2-needs-seed", refused(keys.unwrap_rotation, w, b.private, b.device, local))
    check("rotate-v2-for-other", refused(keys.unwrap_rotation, w, c.private, c.device, local, my_kem_seed=c.kem_seed))
    check("rotate-v2-renamed", refused(keys.unwrap_rotation, w, b.private, c.device, local, my_kem_seed=b.kem_seed))
    # c (to be forgotten) knows b's X-Wing key but not a's private X25519 key: cannot pose as a
    fake = keys.wrap_rotation(c.private, b.device, b.public, a.device, 2, crypto.random(32), forgot=["x"],
                              to_kem=b.kem_public)
    check("rotate-v2-forged-as-a", refused(keys.unwrap_rotation, fake, b.private, b.device, local,
                                           my_kem_seed=b.kem_seed))
    # an X-Wing ciphertext moved from one wrap into another: refused (it is in the aad, and the key changes)
    w2 = keys.wrap_rotation(a.private, b.device, b.public, a.device, 2, k2, forgot=[c.device], to_kem=b.kem_public)
    mixed = w[:n + 4] + w2[n + 4:n + 4 + 1120] + w[n + 4 + 1120:]
    check("rotate-v2-ct-swapped", refused(keys.unwrap_rotation, mixed, b.private, b.device, local,
                                          my_kem_seed=b.kem_seed))
    # mixed versions: a v1 wrap (the sender has no X-Wing key of this device yet) is taken, said not pq
    v1 = keys.wrap_rotation(a.private, b.device, b.public, a.device, 2, k2, forgot=[c.device])
    got = keys.unwrap_rotation(v1, b.private, b.device, local, details=True, my_kem_seed=b.kem_seed)
    check("rotate-v1-taken-not-pq", got["key"] == k2 and got["pq"] is False, got)
    # a not-updated receiver (no seed) still opens what an updated sender makes for it without to_kem
    check("rotate-v1-old-receiver", keys.unwrap_rotation(v1, b.private, b.device, local) == (2, k2, a.device))
    # a receiver whose X-Wing key is published (require_pq) refuses the old style: no downgrade by a sender
    check("rotate-v1-refused-when-published", refused(keys.unwrap_rotation, v1, b.private, b.device, local,
                                                      my_kem_seed=b.kem_seed, require_pq=True))
    check("rotate-v2-taken-when-published", keys.unwrap_rotation(w, b.private, b.device, local, my_kem_seed=b.kem_seed,
                                                                 require_pq=True) == (2, k2, a.device))


class _St:
    def __init__(self, devices, rot):
        self.devices, self.reseal, self.forgotten, self.saves = devices, {"rotation": rot}, [], 0

    def save(self):
        self.saves += 1


class _Eng:
    def __init__(self):
        self.put, self.finished = {}, False
        self.client = self

    def keys_put(self, device, blob):
        self.put[device] = blob

    def write_devices(self, fn):
        pass

    def start_reseal(self):
        self.finished = True


def rotation_sender():
    """finish_rotation: an old-style wrap only after the person's yes; no terminal: it waits; no ML-KEM: it waits."""
    from osyr.sync import cli as S
    a, b, old, gone = (keys.Device.new(x * 16) for x in "abcd")
    sk = keys.SyncKeys.new()
    epoch, _ = sk.rotate()

    class Acc:
        me, keys = a, sk
    devs = [{"device": x.device, "public": x.public.hex(), "name": n, **({"kem": x.kem_public.hex()} if k else {})}
            for x, n, k in ((a, "a", True), (b, "b", True), (old, "old", False), (gone, "gone", True))]

    def run(ask):
        st, eng, said = _St(devs, {"epoch": epoch, "forget": gone.device, "done": []}), _Eng(), []
        S.finish_rotation(Acc, st, eng, said.append, ask)
        return st, eng, said
    asked = []
    st, eng, said = run(lambda q: asked.append(q) or "n")
    check("rotation-old-asks", asked and "older OSYR" in asked[0] and "post-quantum" in asked[0], asked)
    check("rotation-old-declined", old.device not in eng.put and b.device in eng.put and eng.finished
          and any("does not get the new key" in s for s in said), said)
    st, eng, said = run(lambda q: "y")
    check("rotation-old-yes", old.device in eng.put and eng.put[old.device][2 + 16 + 4:][:4] != b"OSK2" and eng.finished)

    def no_terminal(q):
        raise AssertionError("asked without a terminal")
    import builtins
    st, eng, said = run(builtins.input)   # (no terminal here: terminal_approve says None)
    check("rotation-old-no-terminal-waits", old.device not in eng.put and not eng.finished
          and any("waits for your answer" in s for s in said), said)
    real = xwing.xwing_encaps

    def no_mlkem(*a, **k):
        raise xwing.NoMLKEM("no ML-KEM")
    keys.xwing.xwing_encaps = no_mlkem
    try:
        st, eng, said = run(lambda q: "y")
        check("rotation-no-mlkem-warns", not eng.finished and any("no ML-KEM" in s for s in said), said)
    except Exception as e:  # noqa: BLE001
        check("rotation-no-mlkem-warns", False, f"{type(e).__name__}: {e}")
    finally:
        keys.xwing.xwing_encaps = real


def migration():
    d = os.path.join(HOME, "mig")
    me = keys.Device.new("f" * 16, token="t", server="https://example.org/osyr-sync")
    sk = keys.SyncKeys.new()
    keys.save_state(sk, me, d)
    with open(os.path.join(d, "keys.json")) as f:
        check("keys-json-v2", json.load(f)["v"] == 2)
    got, dev = keys.load_state(d)
    check("keys-json-v2-roundtrip", dev == me and got.export() == sk.export())
    # a keys.json of protocol v1 (written before 10 Dec 2026)
    old = keys.Device(me.device, me.private, me.public, me.token, me.server)
    keys.save_state(sk, old, d)
    with open(os.path.join(d, "keys.json")) as f:
        raw = json.load(f)
    check("keys-json-v1-written", raw["v"] == 1 and "kem_seed" not in raw)
    got, dev = keys.load_state(d, migrate=False)
    check("no-migrate-leaves-v1", dev.kem_seed == b"")
    got, dev = keys.load_state(d)
    check("migrated-kem", len(dev.kem_seed) == 32 and xwing.xwing_keygen(dev.kem_seed) == dev.kem_public)
    check("migrated-identity-kept", dev.private == me.private and dev.public == me.public and dev.token == "t"
          and got.export() == sk.export())
    with open(os.path.join(d, "keys.json")) as f:
        raw = json.load(f)
    check("migrated-saved", raw["v"] == 2 and raw["kem_seed"] == dev.kem_seed.hex()
          and os.stat(os.path.join(d, "keys.json")).st_mode & 0o777 == 0o600)
    check("migrated-stable", keys.load_state(d)[1] == dev)
    raw["kem_public"] = xwing.keypair()[1].hex()
    with open(os.path.join(d, "keys.json"), "w") as f:
        json.dump(raw, f)
    check("mismatched-kem-refused", refused(keys.load_state, d))
    check("repr-hides-kem-seed", dev.kem_seed.hex() not in repr(dev))
    # two processes loading a v1 keys.json at once give the device ONE X-Wing key (the migration is locked)
    import subprocess
    old = keys.Device(me.device, me.private, me.public, me.token, me.server)
    keys.save_state(sk, old, d)
    lib = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
    code = ("import sys, time; sys.path.insert(0, %r); from osyr.sync import keys\n"
            "real = keys.Device.add_kem\n"
            "def slow(self):\n    real(self); time.sleep(0.6)\n"
            "keys.Device.add_kem = slow\n"
            "print(keys.load_state(%r)[1].kem_public.hex())" % (lib, d))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, text=True) for _ in range(3)]
    outs = {p.communicate(timeout=60)[0].strip() for p in procs}
    check("migration-race-one-key", len(outs) == 1 and keys.load_state(d)[1].kem_public.hex() in outs, f"{len(outs)} keys")


def main():
    if not xwing.available():
        print("FAIL libcrypto: no ML-KEM-768 (OpenSSL 3.5 or later needed)")
        return 1
    for part in (vectors, calls_crosscheck, pairing, rotation, rotation_sender, migration):
        try:
            part()
        except Exception as e:  # noqa: BLE001
            check(part.__name__, False, f"{type(e).__name__}: {e}")
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
