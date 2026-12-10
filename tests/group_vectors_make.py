#!/usr/bin/env python3
"""Make tests/group_vectors.json: the shared vectors of the group-call crypto (docs/GROUP-CALLS-PLAN.md 5.3).

Usage: tests/group_vectors_make.py

Everything is made by the Python reference (osyr/call/groupcrypto.py over OpenSSL) from fixed inputs; the JS
(groupcrypto.js) must give the same bytes (tests/groupcrypto_cases.py runs it in a browser). The "scenario"
is a whole call run by a small in-order network (the same in tests/groupcrypto_test.mjs): every message
delivered, the check codes and one frame per member and epoch.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc  # noqa: E402
from osyr.call import groupcrypto as g  # noqa: E402

CAPS = "codec=opus"


def det(label, n):
    return hashlib.shake_256(b"osyr-group test " + label.encode()).digest(n)


def member_rng(slot):
    return lambda label, n: det(f"member {slot} {label}", n)


def dumps(x):
    return json.dumps(x, separators=(",", ":"))


# The scenario: steps the JS replays with the same network rules.
STEPS = [
    {"do": "connect", "slot": 1, "peer": 0},
    {"do": "epoch", "slot": 0, "roster": [0, 1]},
    {"do": "connect", "slot": 2, "peer": 0},
    {"do": "connect", "slot": 2, "peer": 1},
    {"do": "epoch", "slot": 0, "roster": [0, 1, 2]},
    {"do": "connect", "slot": 2, "peer": 1},          # a re-handshake: generation 1 of pair 1.2
    {"do": "epoch", "slot": 0, "roster": [0, 1, 2]},
    {"do": "gone", "slot": 1, "tell": [0, 2]},         # 1 leaves: the host announces [0, 2]
    {"do": "connect", "slot": 3, "peer": 0},
    {"do": "connect", "slot": 3, "peer": 2},
    {"do": "epoch", "slot": 0, "roster": [0, 2, 3]},
    {"do": "gone", "slot": 0, "tell": [2, 3]},         # the host leaves: 2 becomes host and announces [2, 3]
]
MEMBERS = [0, 1, 2, 3]


def run_scenario():
    s = det("scenario s", 32)
    mem = {i: g.GroupMember(s, i, caps=CAPS, rng=member_rng(i)) for i in MEMBERS}
    out_steps = []
    for step in STEPS:
        log, queue = [], []

        def push(frm, outs):
            queue.extend((frm, to, dumps(b)) for to, b in outs)

        if step["do"] == "connect":
            push(step["slot"], mem[step["slot"]].connect(step["peer"]))
        elif step["do"] == "epoch":
            push(step["slot"], mem[step["slot"]].new_epoch(step["roster"]))
        elif step["do"] == "gone":
            for t in step["tell"]:
                push(t, mem[t].peer_gone(step["slot"]))
        while queue:
            frm, to, blob = queue.pop(0)
            log.append([frm, to, blob])
            push(to, mem[to].receive(frm, json.loads(blob)))
        rec = {"step": step, "log": log}
        if step["do"] != "connect":
            live = [i for i in MEMBERS if mem[i].cur and i not in mem[i].gone and mem[i].epoch == max(m.epoch for m in mem.values())]
            rec["epoch"] = mem[live[0]].epoch
            rec["codes"] = {str(i): mem[i].code for i in live}
            rec["frames"] = {str(i): mem[i].sealer.seal(f"voice of {i} in {mem[i].epoch}".encode()).hex() for i in live}
        out_steps.append(rec)
    return {"s": s.hex(), "caps": CAPS, "members": MEMBERS, "steps": out_steps}


def frames():
    K, slot, epoch = det("frame K", 32), 5, 3
    base, salt = g.frame_keys(K, slot, epoch)
    sz = g.GroupSealer(slot)
    out = []
    for ctr in (0, 1, 7, 8, 255, 256, 65535, 65536, g.STEP - 1, g.STEP, g.STEP + 1, 2 * g.STEP + 9, 300 * g.STEP + 1):
        sz.set_key(epoch, K, start_counter=ctr)
        pt = det(f"frame pt {ctr}", ctr % 63)
        out.append({"ctr": ctr, "pt": pt.hex(), "frame": sz.seal(pt).hex()})
    kids = []
    for slot_, e, step, ctr in ((0, 0, 0, 0), (0, 1, 0, 0), (1, 1, 0, 9), (7, 2, 1, g.STEP), (255, 65535, 0, 1),
                                (65535, 65535, 65535, g.GCTR_MAX - 1), (300, 12, 2, 2 * g.STEP + 5)):
        kid = g.kid_of(slot_, e, step)
        kids.append({"slot": slot_, "epoch": e, "step": step, "kid": kid, "ctr": ctr,
                     "header": cc.frame_header(kid, ctr).hex()})
    return {"K": K.hex(), "slot": slot, "epoch": epoch, "base": base.hex(), "salt": salt.hex(),
            "pad": g.GROUP_PAD, "ratchet1": g.ratchet(base).hex(), "frames": out, "kids": kids,
            "pads": [{"len": n, "padded": len(g.pad(bytes(n)))} for n in (0, 1, 61, 62, 63, 126, 127, 1000)]}


def views():
    entries = {1: (0, det("th 1", 32)), 4: (2, det("th 4", 32)), 9: (1, det("th 9", 32))}
    v = g.encode_view(7, 1, [0, 1, 4, 9], 0, entries)
    r = det("view r", 32)
    room = det("view room", 16)
    items = {0: (r, v), 1: (det("r1", 32), det("v1", 40)), 4: (det("r4", 32), b""), 9: (det("r9", 32), det("v9", 3))}
    return {"epoch": 7, "host": 1, "roster": [0, 1, 4, 9], "owner": 0,
            "entries": {str(k): [gen, th.hex()] for k, (gen, th) in entries.items()}, "view": v.hex(),
            "r": r.hex(), "commit": g.view_commit(r, v).hex(), "room": room.hex(),
            "items": {str(k): [a.hex(), b.hex()] for k, (a, b) in items.items()},
            "code": g.group_code(room, 7, items)}


def main():
    links = []
    for i in range(2):
        s = det(f"link {i}", 32)
        d = g.derive_group_link(s)
        links.append({"s": s.hex(), "link": g.group_link_string(s), **{k: v.hex() for k, v in d.items()}})
    V = {
        "about": "OSYR group calls (docs/GROUP-CALLS-PLAN.md 5.3). Made by tests/group_vectors_make.py; checked by "
                 "tests/groupcrypto_cases.py (Python/OpenSSL and the JS in a browser).",
        "links": links, "frames": frames(), "views": views(), "scenario": run_scenario(),
    }
    path = os.path.join(ROOT, "tests", "group_vectors.json")
    with open(path, "w") as f:
        json.dump(V, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {path} ({os.path.getsize(path)} bytes)")


if __name__ == "__main__":
    main()
