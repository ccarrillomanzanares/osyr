#!/usr/bin/env python3
"""OSYR — the sync's cryptography (osyr/sync/crypto.py, osyr/sync/keys.py; docs/SYNC-PROTOCOL.md 1-2).

Usage: tests/sync_crypto_cases.py     prints the cases that fail; exit code 1 if any.
The primitives against published vectors (NIST GCM, RFC 7748, RFC 5869), then sealed items
that must not open once anything about them changes, the check digits, commit-then-reveal pairing and key
rotation between three devices (and a forgotten one that cannot follow), and keys.json's
permissions. It works in a temporary folder; nothing outside it is written.
"""
import hashlib
import json
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sync-crypto-"))
os.environ["HOME"] = HOME
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.sync import crypto, keys  # noqa: E402
from osyr.sync.crypto import BadData  # noqa: E402

FAILED = []
TOTAL = 0
h = bytes.fromhex


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def refused(fn, *args, exc=BadData, **kw):
    try:
        fn(*args, **kw)
    except exc:
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  (raised {type(e).__name__}: {e}, not {exc.__name__})")
        return False
    return False


def vectors():
    # NIST AES-256-GCM with AAD (The GCM spec, McGrew & Viega, test case 16)
    k = h("feffe9928665731c6d6a8f9467308308feffe9928665731c6d6a8f9467308308")
    iv = h("cafebabefacedbaddecaf888")
    p = h("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a72"
          "1c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39")
    a = h("feedfacedeadbeeffeedfacedeadbeefabaddad2")
    c = h("522dc1f099567d07f47f37a32a84427d643a8cdcbfe5c0c97598a2bd2555d1aa"
          "8cb08e48590dbb3da7b08b1056828838c5f61e6393ba7a0abcc9f662")
    t = h("76fc6ece0f4e1768cddf8853bb2d551b")
    got = crypto._encrypt(k, iv, p, a)
    check("gcm-vector-encrypt", got == c + t, got.hex())
    check("gcm-vector-decrypt", crypto.open_sealed(k, iv + c + t, a) == p)
    check("gcm-vector-wrong-aad", refused(crypto.open_sealed, k, iv + c + t, a[:-1]))
    # RFC 7748, 5.2 (the second u has its top bit set: it must be ignored)
    for i, (s, u, out) in enumerate([
            ("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4",
             "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c",
             "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"),
            ("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d",
             "e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493",
             "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957")], 1):
        got = crypto.x25519(h(s), h(u))
        check(f"x25519-rfc7748-5.2-{i}", got == h(out), got.hex())
    # RFC 7748, 6.1
    a_priv = h("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
    a_pub = h("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
    b_priv = h("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
    b_pub = h("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
    shared = h("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")
    check("x25519-rfc7748-6.1-alice-public", crypto.x25519_public(a_priv) == a_pub)
    check("x25519-rfc7748-6.1-bob-public", crypto.x25519_public(b_priv) == b_pub)
    check("x25519-rfc7748-6.1-alice-shared", crypto.x25519(a_priv, b_pub) == shared)
    check("x25519-rfc7748-6.1-bob-shared", crypto.x25519(b_priv, a_pub) == shared)
    # low-order points give all zeros: refused
    for name, u in (("zero", bytes(32)), ("one", b"\x01" + bytes(31)),
                    ("order8", h("e0eb7a7c3b41b8ae1656e3faf19fc46ada098deb9c32b1fd866205165f49b800"))):
        check(f"x25519-low-order-{name}", refused(crypto.x25519, a_priv, u))
    check("x25519-short-key", refused(crypto.x25519, a_priv, b_pub[:31]))
    # RFC 5869, test case 1
    okm = crypto.hkdf(b"\x0b" * 22, h("f0f1f2f3f4f5f6f7f8f9"), 42, h("000102030405060708090a0b0c"))
    check("hkdf-rfc5869-1", okm == h("3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
                                     "34007208d5b887185865"), okm.hex())
    # RFC 5869, test case 3 (empty salt and info)
    okm = crypto.hkdf(b"\x0b" * 22, b"", 42)
    check("hkdf-rfc5869-3", okm == h("8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d"
                                     "9d201395faa4b61a96c8"), okm.hex())


def sealing():
    k = crypto.random(32)
    blob = crypto.seal(k, b"hello", b"ad")
    check("seal-layout", len(blob) == 12 + 5 + 16)
    check("seal-roundtrip", crypto.open_sealed(k, blob, b"ad") == b"hello")
    check("seal-fresh-nonce", crypto.seal(k, b"hello", b"ad")[:12] != blob[:12])
    check("seal-empty", crypto.open_sealed(k, crypto.seal(k, b""), b"") == b"")
    check("seal-wrong-key", refused(crypto.open_sealed, crypto.random(32), blob, b"ad"))
    check("seal-short", refused(crypto.open_sealed, k, blob[:27], b"ad"))
    big = os.urandom(3 * 1024 * 1024 + 7)
    check("seal-3mib", crypto.open_sealed(k, crypto.seal(k, big, b""), b"") == big)


def items():
    sk = keys.SyncKeys.new()
    name = sk.item_name("note", "shopping.md")
    other = sk.item_name("note", "todo.md")
    check("name-hex32", len(name) == 32 and all(c in "0123456789abcdef" for c in name), name)
    check("name-stable", name == sk.item_name("note", "shopping.md"))
    check("name-kind-matters", name != sk.item_name("doc", "shopping.md"))
    check("name-nul-refused", refused(sk.item_name, "note\0x", "y", exc=ValueError))
    check("name-other-space", name != keys.SyncKeys.new().item_name("note", "shopping.md"))
    plain = json.dumps({"v": 1, "kind": "note", "id": "shopping.md", "data": "YnJlYWQ="}).encode()
    blob = sk.seal_item(name, plain)
    check("item-header", blob[:4] == b"OSY1" and keys.blob_epoch(blob) == 1)
    check("item-roundtrip", sk.open_item(name, blob) == plain)
    # every byte flipped: refused (header, nonce, ciphertext, tag)
    bad = []
    for i in range(len(blob)):
        b = bytearray(blob)
        b[i] ^= 0x01
        try:
            sk.open_item(name, bytes(b))
            bad.append(i)
        except BadData:
            pass
    check("item-every-byte-flipped", not bad, f"opened with byte(s) {bad[:10]} changed")
    check("item-truncated", refused(sk.open_item, name, blob[:-1]))
    check("item-extended", refused(sk.open_item, name, blob + b"\0"))
    check("item-no-header", refused(sk.open_item, name, blob[8:]))
    check("item-wrong-name", refused(sk.open_item, other, blob))
    # two items swapped by the server: neither opens under the other's name
    blob2 = sk.seal_item(other, b"todo")
    check("item-swapped-names", refused(sk.open_item, name, blob2) and refused(sk.open_item, other, blob))
    # header saying another epoch (aad and key differ)
    sk.rotate()
    b = bytearray(blob)
    b[4:8] = (2).to_bytes(4, "big")
    check("item-epoch-relabelled", refused(sk.open_item, name, bytes(b)))
    b[4:8] = (9).to_bytes(4, "big")
    check("item-unknown-epoch", refused(sk.open_item, name, bytes(b)))
    check("item-old-epoch-opens", sk.open_item(name, blob) == plain)
    check("item-min-epoch", refused(sk.open_item, name, blob, min_epoch=2))
    new = sk.seal_item(name, plain)
    check("item-new-epoch", keys.blob_epoch(new) == 2 and sk.open_item(name, new, min_epoch=2) == plain)
    check("item-name-survives-rotation", sk.item_name("note", "shopping.md") == name)
    # another space's keys
    check("item-other-space", refused(keys.SyncKeys.new().open_item, name, blob))
    # the wrong aad, directly: the sealed part opened with a different aad
    k1 = crypto.hkdf(sk.epochs[1], b"osyr-sync item v1")
    check("item-aad-is-header-and-name", crypto.open_sealed(k1, blob[8:], b"OSY1" + blob[4:8] + name.encode()) == plain
          and refused(crypto.open_sealed, k1, blob[8:], b"OSY1" + blob[4:8]))
    check("item-add-epoch-conflict", refused(sk.add_epoch, 2, crypto.random(32)))


def pair(a, space, d):
    """The pairing in the protocol's order, with an honest server. Returns B's keys."""
    slots = {"b_commit": keys.commit(d.public)}           # 1. B: commitment first
    slots["a_pub"] = a.public                              # 2. A: a_pub only after b_commit
    slots["b_pub"] = d.public                              # 3. B: b_pub after reading a_pub
    assert keys.check_commit(slots["b_commit"], slots["b_pub"])  # 4. A checks it
    assert keys.check_digits(slots["a_pub"], d.public) == keys.check_digits(a.public, slots["b_pub"])
    wrap = keys.wrap_for_pairing(space, a.private, a.public, slots["b_pub"])  # 5. after "yes" on A
    return keys.unwrap_pairing(wrap, d.private, d.public, slots["a_pub"]), wrap


def pairing_and_rotation():
    # A makes the space; B and C join; D joins and is later forgotten
    a = keys.Device.new("A")
    space = keys.SyncKeys.new()
    devs = {"A": a}
    held = {"A": space}
    for x in ("B", "C", "D"):
        d = keys.Device.new(x)
        digits = keys.check_digits(a.public, d.public)
        check(f"digits-{x}-format", len(digits) == 6 and digits.isdigit(), digits)
        got, wrap = pair(a, space, d)
        check(f"pair-{x}", got.epochs == space.epochs and got.name_key == space.name_key)
        check(f"pair-{x}-wrong-aad", refused(keys.unwrap_pairing, wrap, d.private, d.public, keys.Device.new().public))
        flipped = bytearray(wrap)
        flipped[20] ^= 1
        check(f"pair-{x}-changed", refused(keys.unwrap_pairing, bytes(flipped), d.private, d.public, a.public))
        devs[x], held[x] = d, got
    # a server that swaps a key gives other digits; the wrap for the server's key does not open for B
    b, mitm = devs["B"], keys.Device.new("M")
    check("digits-swapped-b", keys.check_digits(a.public, mitm.public) != keys.check_digits(a.public, b.public))
    check("digits-swapped-a", keys.check_digits(mitm.public, b.public) != keys.check_digits(a.public, b.public))
    check("digits-order", keys.check_digits(a.public, b.public) != keys.check_digits(b.public, a.public))
    wrap = keys.wrap_for_pairing(space, a.private, a.public, mitm.public)
    check("pair-for-other-key", refused(keys.unwrap_pairing, wrap, b.private, b.public, a.public))
    # commit-then-reveal: B committed before a_pub was shown. A server that picks its key after
    # seeing a_pub (to make the digits match) cannot match B's commitment, nor its own earlier one
    nb = keys.Device.new("N")
    b_commit = keys.commit(nb.public)
    check("commit-honest", keys.check_commit(b_commit, nb.public))
    target = keys.check_digits(a.public, nb.public)  # what B's screen will show
    found = None
    for _ in range(3000):  # the server grinding for a key that gives the same digits on A's screen
        m = keys.Device.new("M")
        if keys.check_digits(a.public, m.public)[:2] == target[:2]:  # (a 1-in-100 match stands in for 1 in 10^6)
            found = m
            break
    check("commit-grinding-found", found is not None, "no key with matching first digits in 3000 tries")
    if found:
        check("commit-refuses-chosen-key", not keys.check_commit(b_commit, found.public))
        pre = keys.Device.new("P")  # the server's key committed before a_pub existed
        check("commit-refuses-other-commitment", not keys.check_commit(keys.commit(pre.public), found.public))
    check("commit-refuses-garbage", not keys.check_commit(b"short", nb.public)
          and not keys.check_commit(bytes(32), nb.public))
    check("commit-domain", keys.commit(nb.public) != hashlib.sha256(nb.public).digest())
    # v2 (review of 7 Dec): the commitment and the digits bind the device ids too; slots carry key and id
    b_id, a_id = "%016x" % 11, "%016x" % 12
    c2 = keys.commit(nb.public, b_id)
    check("commit-v2-binds-id", keys.check_commit(c2, nb.public, b_id) and not keys.check_commit(c2, nb.public, a_id)
          and not keys.check_commit(c2, nb.public) and c2 != keys.commit(nb.public))
    d2 = keys.check_digits(a.public, nb.public, a_id, b_id)
    check("digits-v2-bind-ids", d2 != keys.check_digits(a.public, nb.public, a_id, "%016x" % 13)
          and d2 != keys.check_digits(a.public, nb.public, b_id, a_id) and len(d2) == 6 and d2.isdigit())
    check("pairing-slot-roundtrip", keys.read_pairing_slot(keys.pairing_slot(nb.public, b_id)) == (nb.public, b_id))
    check("pairing-slot-refuses", all(refused(keys.read_pairing_slot, x) for x in
                                      (nb.public, nb.public + b"../x", nb.public + "é".encode(), b"short", nb.public + b"a" * 65)))
    w = keys.wrap_rotation(a.private, "%016x" % 14, nb.public, "A", 5, bytes(32), forgot=["D"])
    got = keys.unwrap_rotation(w, nb.private, "%016x" % 14, {"A": a.public}, details=True)
    check("rotation-names-forgotten", got["forgot"] == ["D"] and got["from"] == "A" and got["epoch"] == 5, got)

    name = space.item_name("note", "n.md")
    old_blob = space.seal_item(name, b"before")
    devname = space.item_name("devices", "all")
    old_devices = space.seal_item(devname, b"[A,B,C,D]")
    check("devices-current-opens", space.open_devices(old_devices) == b"[A,B,C,D]")
    # A forgets D: new K at epoch 2, wrapped for B and C only
    epoch, k2 = space.rotate()
    check("rotate-epoch", epoch == 2 and space.epoch == 2)
    local = {x: d.public for x, d in devs.items() if x != "D"}  # each device's local devices list
    wraps = {x: keys.wrap_rotation(a.private, x, devs[x].public, "A", epoch, k2) for x in ("B", "C")}
    check("rotate-clear-header", wraps["B"][:2] == b"\x00\x01" and wraps["B"][2:3] == b"A"
          and wraps["B"][3:7] == (2).to_bytes(4, "big"))
    new_blob = space.seal_item(name, b"after")
    new_devices = space.seal_item(devname, b"[A,B,C]")
    for x in ("B", "C"):
        e, k, sender = keys.unwrap_rotation(wraps[x], devs[x].private, x, local, min_epoch=2)
        check(f"rotate-{x}-unwraps", (e, k, sender) == (2, k2, "A"))
        held[x].add_epoch(e, k)
        check(f"rotate-{x}-opens-new", held[x].open_item(name, new_blob) == b"after")
        check(f"rotate-{x}-opens-old", held[x].open_item(name, old_blob) == b"before")
        # the devices item: only at the epoch it knows now; the old one (D still has its K) is refused
        check(f"devices-{x}-new", held[x].open_devices(new_devices) == b"[A,B,C]")
        check(f"devices-{x}-old-refused", refused(held[x].open_devices, old_devices))
    # forged by D with the old K: refused as the devices item
    forged = held["D"].seal_item(devname, b"[A,B,C,D,EVIL]")
    check("devices-forged-old-epoch", refused(held["B"].open_devices, forged))
    # a wrap for B does not open as C's; header changed in any way: refused
    check("rotate-wrap-for-other", refused(keys.unwrap_rotation, wraps["B"], devs["C"].private, "C", local))
    check("rotate-wrap-device-renamed", refused(keys.unwrap_rotation, wraps["B"], devs["B"].private, "C", local))
    w = bytearray(wraps["B"])
    w[6] = 3  # epoch 2 -> 3 in the clear header
    check("rotate-header-epoch-changed", refused(keys.unwrap_rotation, bytes(w), b.private, "B", local))
    w = bytearray(wraps["B"])
    w[2:3] = b"C"  # claims to come from C
    check("rotate-header-sender-changed", refused(keys.unwrap_rotation, bytes(w), b.private, "B", local))
    bad = [i for i in range(len(wraps["B"])) if not refused(
        keys.unwrap_rotation, bytes(wraps["B"][:i]) + bytes([wraps["B"][i] ^ 1]) + wraps["B"][i + 1:],
        b.private, "B", local)]
    check("rotate-every-byte-flipped", not bad, bad[:10])
    check("rotate-truncated-header", refused(keys.unwrap_rotation, wraps["B"][:5], b.private, "B", local))
    check("rotate-min-epoch", refused(keys.unwrap_rotation, wraps["B"], b.private, "B", local, min_epoch=3))
    check("rotate-sender-not-local", refused(keys.unwrap_rotation, wraps["B"], b.private, "B", {"C": devs["C"].public}))
    # D, forgotten: no wrap of its own opens, and the new epoch does not open with what it holds
    for x in ("B", "C"):
        check(f"forgotten-no-wrap-{x}", refused(keys.unwrap_rotation, wraps[x], devs["D"].private, "D", local))
    check("forgotten-new-epoch", refused(held["D"].open_item, name, new_blob))
    check("forgotten-old-still", held["D"].open_item(name, old_blob) == b"before")
    # D is not in B's local list after the rotation: its wrap is refused, even claiming to be A
    fake = keys.wrap_rotation(devs["D"].private, "B", b.public, "D", 2, crypto.random(32))
    check("forgotten-cannot-rotate", refused(keys.unwrap_rotation, fake, b.private, "B", local))
    fake = keys.wrap_rotation(devs["D"].private, "B", b.public, "A", 2, crypto.random(32))
    check("forgotten-cannot-pose-as-a", refused(keys.unwrap_rotation, fake, b.private, "B", local))
    # B's next rotation (epoch 3) reaches C, who also skipped nothing
    e3, k3 = held["B"].rotate()
    w = keys.wrap_rotation(b.private, "C", devs["C"].public, "B", e3, k3)
    check("rotate-second", keys.unwrap_rotation(w, devs["C"].private, "C", local, min_epoch=3) == (3, k3, "B"))
    check("rotate-own-wrap-refused", refused(keys.unwrap_rotation, w, devs["C"].private, "B", local))


def android_lookup():
    real, hook = crypto.sys.platform, os.environ.pop("OSYR_TEST_LIBCRYPTO", None)
    try:
        crypto.sys.platform = "android"
        names = crypto._candidates()
        # (the tests' image OpenSSL: an absolute path comes first, anything else is ignored)
        os.environ["OSYR_TEST_LIBCRYPTO"] = "/x/libcrypto.so.3"
        first = crypto._candidates()[0]
        os.environ["OSYR_TEST_LIBCRYPTO"] = "libcrypto.so.3"
        relative = crypto._candidates()
        check("test-libcrypto-first", first == "/x/libcrypto.so.3" and relative[0] == "libcrypto_python.so",
              (first, relative))
    finally:
        crypto.sys.platform = real
        os.environ.pop("OSYR_TEST_LIBCRYPTO", None)
        if hook is not None:
            os.environ["OSYR_TEST_LIBCRYPTO"] = hook
    check("android-own-openssl-first", names[0] == "libcrypto_python.so" and names.count("libcrypto_python.so") == 1,
          names)
    check("linux-order", crypto._candidates()[-2:] == ["libcrypto.so.3", "libcrypto_python.so"], crypto._candidates())


def keyfile():
    sk = keys.SyncKeys.new()
    sk.rotate()
    me = keys.Device.new("dev-1", token="secret-token", server="https://example.org/osyr-sync/")
    check("device-repr-hides-secrets", "secret-token" not in repr(me) and me.private.hex() not in repr(me))
    directory = keys.default_dir()
    check("default-dir", directory == os.path.join(HOME, ".local/share/osyr/sync"), directory)
    old = os.umask(0o022)
    try:
        keys.save_state(sk, me)
    finally:
        os.umask(old)
    path = os.path.join(directory, "keys.json")
    check("dir-0700", os.stat(directory).st_mode & 0o777 == 0o700, oct(os.stat(directory).st_mode))
    check("file-0600", os.stat(path).st_mode & 0o777 == 0o600, oct(os.stat(path).st_mode))
    check("no-temp-left", os.listdir(directory) == ["keys.json"], os.listdir(directory))
    got, dev = keys.load_state()
    check("load-roundtrip", got.epochs == sk.epochs and got.name_key == sk.name_key and dev == me)
    keys.save_state(None, me)
    got, dev = keys.load_state()
    check("load-without-keys", got is None and dev == me)
    keys.save_state(sk, me)
    os.chmod(path, 0o644)
    check("refuse-readable-file", refused(keys.load_state, exc=keys.InsecureFile))
    os.chmod(path, 0o600)
    os.chmod(directory, 0o755)
    check("refuse-open-dir", refused(keys.load_state, exc=keys.InsecureFile))
    keys.save_state(sk, me)
    check("save-closes-dir", os.stat(directory).st_mode & 0o777 == 0o700)
    os.rename(path, path + ".real")
    os.symlink(path + ".real", path)
    check("refuse-symlink", refused(keys.load_state, exc=keys.InsecureFile))
    os.unlink(path)
    os.rename(path + ".real", path)
    other = os.path.join(HOME, "elsewhere")
    check("missing-file", refused(keys.load_state, other, exc=FileNotFoundError))
    with open(path, "w") as f:
        f.write("not json")
    check("bad-file", refused(keys.load_state))


def main():
    if not crypto.available():
        print("FAIL libcrypto: not found (crypto.Unavailable)")
        return 1
    for part in (vectors, sealing, items, pairing_and_rotation, android_lookup, keyfile):
        try:
            part()
        except Exception as e:  # noqa: BLE001
            check(part.__name__, False, f"{type(e).__name__}: {e}")
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
