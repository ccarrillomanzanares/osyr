#!/usr/bin/env python3
"""Make tests/call_vectors.json: the shared vectors of the private-call crypto (docs/CALLS-PLAN.md P1).

Usage: tests/call_vectors_make.py <xwing-test-vectors.json> <acvp-keyGen.json> <acvp-encapDecap.json>
       tests/call_vectors_make.py --frames-only     remake only "frames" in the existing file (the rest, made
                                                    from the pinned inputs, stays byte for byte)

- X-Wing: the official vectors of draft-connolly-cfrg-xwing-kem-11 (spec/test-vectors.json of
  github.com/dconnolly/draft-connolly-cfrg-xwing-kem at tag draft-connolly-cfrg-xwing-kem-11).
- ML-KEM-768: a subset of NIST's ACVP vectors (github.com/usnistgov/ACVP-Server,
  gen-val/json-files/ML-KEM-*-FIPS203/internalProjection.json), pinned commit in SOURCES.
- The protocol (link, handshake, check code, sealed signalling, frames): made here by the Python
  reference (OpenSSL), with fixed inputs; the JS must give the same bytes.
The input files are checked against the SHA-256 below before use.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc  # noqa: E402

SOURCES = {
    "xwing": {"url": "https://raw.githubusercontent.com/dconnolly/draft-connolly-cfrg-xwing-kem/"
                     "draft-connolly-cfrg-xwing-kem-11/spec/test-vectors.json",
              "sha256": "409efe197550b22985b4a0419418a0c5f2c2b193426c55bd998399ec8d3e614d"},
    "mlkem_keygen": {"url": "https://raw.githubusercontent.com/usnistgov/ACVP-Server/"
                            "c719d09ba78c58c8a2083f0967c23fafb2e088bc/gen-val/json-files/"
                            "ML-KEM-keyGen-FIPS203/internalProjection.json",
                     "sha256": "1708c2d54d17a53577cd56694c002ef7a6687baaf05d567a077fee770a56d713"},
    "mlkem_encapdecap": {"url": "https://raw.githubusercontent.com/usnistgov/ACVP-Server/"
                                "c719d09ba78c58c8a2083f0967c23fafb2e088bc/gen-val/json-files/"
                                "ML-KEM-encapDecap-FIPS203/internalProjection.json",
                         "sha256": "42d4cf0816c9998fd43259ffd28773944be096a94dff2140346fa3f6de75f055"},
}


def load(path, key):
    raw = open(path, "rb").read()
    if hashlib.sha256(raw).hexdigest() != SOURCES[key]["sha256"]:
        sys.exit(f"{path}: not the pinned file for {key}")
    return json.loads(raw)


def det(label, n):
    """Fixed test bytes: SHAKE-256 of a label."""
    return hashlib.shake_256(b"osyr-call test " + label.encode()).digest(n)


def handshake_case(name, caps_a, caps_b, payload):
    s, seed, n_b, eseed = det(name + " s", 32), det(name + " seed", 32), det(name + " nB", 32), det(name + " eseed", 64)
    a = cc.Caller(s, caps_a, seed=seed)
    b = cc.Guest(s, caps_b, nonce=n_b, eseed=eseed)
    commit = b.commit_message()
    [hello] = a.receive(commit)
    reveal, confirm_b = b.receive(hello)
    [confirm_a] = a.receive(reveal)
    assert a.receive(confirm_b) == [] and b.receive(confirm_a) == [] and a.ready and b.ready
    assert a.sas_indexes == b.sas_indexes and a.keys == b.keys
    sealed_a = a.seal_signal(payload)
    sealed_b = b.seal_signal(payload)
    assert b.open_signal(sealed_a) == a.open_signal(sealed_b)
    link = cc.derive_link(s)
    hx = lambda d: {k: v.hex() for k, v in d.items()}  # noqa: E731
    return {
        "name": name, "s": s.hex(), "link": cc.link_string(s), **{k: v.hex() for k, v in link.items()},
        "seed": seed.hex(), "nB": n_b.hex(), "eseed": eseed.hex(), "capsA": caps_a, "capsB": caps_b,
        "messages": {"commit": commit, "hello": hello, "reveal": reveal, "confirmB": confirm_b, "confirmA": confirm_a},
        "th": a.th.hex(), "keys": hx(a.keys), "sas": a.sas_indexes,
        "payload": payload, "sealedA": sealed_a, "sealedB": sealed_b,
    }


def frame_cases():
    key, salt = det("frame key", 32), det("frame salt", 12)
    out = []
    R = cc.FRAME_RATCHET
    sizes = {65600: 0, 65601: 126, 65602: 127, 65603: 200, 65604: 254, 65605: 1000}    # padding edges
    for ctr in (0, 1, 7, 8, 255, 256, 65536, *sizes, R - 1, R, R + 5, 3 * R + 1, 9 * R + 3):
        pt = det(f"frame pt {ctr}", sizes.get(ctr, ctr % 61 + 3))
        out.append({"ctr": ctr, "pt": pt.hex(), "frame": cc.FrameSealer(key, salt, ctr).seal(pt).hex()})
    headers = [{"kid": k, "ctr": c, "header": cc.frame_header(k, c).hex()}
               for k, c in ((0, 0), (0, 7), (0, 8), (1, R), (7, 7 * R + 1), (8, 8 * R), (255, 255 * R),
                            (256, 256 * R + 300), (2 ** 28 - 1, 2 ** 48 - 1))]
    pads = [{"len": n, "padded": len(cc.pad_frame(bytes(n)))} for n in (0, 1, 80, 126, 127, 254, 255, 1000)]
    return {"key": key.hex(), "salt": salt.hex(), "pad": cc.FRAME_PAD, "pads": pads, "frames": out, "headers": headers,
            "ratchet": [cc._key_at(key, e).hex() for e in range(4)]}


def write(out):
    path = os.path.join(ROOT, "tests", "call_vectors.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(path)


def main():
    if sys.argv[1:] == ["--frames-only"]:
        out = json.load(open(os.path.join(ROOT, "tests", "call_vectors.json")))
        out["frames"] = frame_cases()
        return write(out)
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    xw = load(sys.argv[1], "xwing")
    kg = load(sys.argv[2], "mlkem_keygen")
    ed = load(sys.argv[3], "mlkem_encapdecap")
    group = lambda d, fn: [g for g in d["testGroups"] if g["parameterSet"] == "ML-KEM-768" and g.get("function") == fn][0]["tests"]  # noqa: E731
    low = lambda t: {k: (v.lower() if isinstance(v, str) and k not in ("reason",) else v) for k, v in t.items()}  # noqa: E731
    mlkem = {
        "keygen": [low({k: t[k] for k in ("tcId", "d", "z", "ek", "dk")}) for t in group(kg, None)[:5]],
        "encaps": [low({k: t[k] for k in ("tcId", "ek", "m", "c", "k")}) for t in group(ed, "encapsulation")[:5]],
        "decaps": [low({k: t[k] for k in ("tcId", "dk", "c", "k", "reason")}) for t in group(ed, "decapsulation")],
        "ekcheck": [low({k: t[k] for k in ("tcId", "ek", "testPassed", "reason")}) for t in group(ed, "encapsulationKeyCheck")],
    }
    sas = []
    for i in range(6):
        room, pk, n = det(f"sas room {i}", 16), det(f"sas pk {i}", 1216), det(f"sas nB {i}", 32)
        sas.append({"room": room.hex(), "pkA": pk.hex(), "nB": n.hex(), "sas": cc.sas_of(room, pk, n)})
    out = {
        "about": "OSYR private calls (docs/CALLS-PLAN.md P1). Made by tests/call_vectors_make.py; "
                 "checked by tests/callcrypto_cases.py (Python/OpenSSL and the JS in a browser).",
        "sources": SOURCES,
        "xwing": [{k: v[k] for k in ("seed", "pk", "eseed", "ct", "ss")} for v in xw],
        "mlkem768": mlkem,
        "sas_emoji": [e for e, _ in cc.SAS_EMOJI],
        "sas": sas,
        "handshake": [handshake_case("case 1", "codec=opus;transform=script", "codec=opus;transform=streams",
                                     {"sdp": "v=0", "ice": ["candidate:1 1 udp 1 192.0.2.1 5000 typ host"]}),
                      handshake_case("case 2", "", "codec=opus", {"bye": True})],
        "frames": frame_cases(),
    }
    write(out)


if __name__ == "__main__":
    main()
