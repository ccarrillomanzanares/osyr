#!/usr/bin/env python3
"""OSYR — group calls: the group crypto (docs/GROUP-CALLS-PLAN.md G1, formats in 5.3).

Usage: tests/groupcrypto_cases.py     prints the cases that fail; exit code 1 if any.

1. The Python reference (osyr/call/groupcrypto.py) against tests/group_vectors.json, and its behaviour:
   late joiner, removed member, forged KID, wrong roster, replay, a middle-man in one pair, 25 members.
2. The JS (groupcrypto.js) in a headless Chromium against the same vectors and the same behaviour
   (tests/groupcrypto_test.mjs): the two implementations give the same bytes. Browser as in
   tests/callcrypto_cases.py ($OSYR_CHROME, Playwright's chrome-headless-shell or chromium on PATH;
   OSYR_SKIP_BROWSER=1 skips that part on purpose).
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401
import callcrypto_cases as base  # noqa: E402  (find_browser and the browser runner)

ROOT = base.ROOT
from osyr.call import callcrypto as cc  # noqa: E402
from osyr.call import groupcrypto as g  # noqa: E402
import group_vectors_make as make  # noqa: E402

V = json.load(open(os.path.join(ROOT, "tests", "group_vectors.json")))
H = bytes.fromhex
check, raises = base.check, base.raises


class Net:
    """The in-order network of group_vectors_make.py."""

    def __init__(self, mem):
        self.mem, self.queue, self.log = mem, [], []

    def push(self, frm, outs):
        self.queue.extend((frm, to, json.dumps(b, separators=(",", ":"))) for to, b in outs)

    def flush(self, tamper=None):
        while self.queue:
            frm, to, blob = self.queue.pop(0)
            if tamper:
                blob = tamper(frm, to, blob)
                if blob is None:
                    continue
            self.log.append([frm, to, blob])
            if to in self.mem:
                self.push(to, self.mem[to].receive(frm, json.loads(blob)))


def group(slots, s=None, s_of=None):
    s = s or os.urandom(32)
    mem = {i: g.GroupMember((s_of and s_of(i)) or s, i, caps="codec=opus") for i in slots}
    return mem, Net(mem)


def join(mem, net, slot, peers):
    for p in peers:
        net.push(slot, mem[slot].connect(p))
        net.flush()


def epoch(mem, net, host, roster):
    net.push(host, mem[host].new_epoch(roster))
    net.flush()


def vectors():
    for L in V["links"]:
        s = H(L["s"])
        d = g.derive_group_link(s)
        check("py group link", g.group_link_string(s) == L["link"] and g.parse_group_link("https://x/#" + L["link"]) == s
              and d["room"].hex() == L["room"] and d["join_hash"].hex() == L["join_hash"] and d["psk"].hex() == L["psk"])
    raises("py a 1:1 link is not a group link", lambda: g.parse_group_link("v1." + "A" * 43), ValueError)
    F = V["frames"]
    check("py GROUP_PAD", g.GROUP_PAD == F["pad"])
    for k in F["kids"]:
        check(f"py kid {k['kid']}", g.kid_of(k["slot"], k["epoch"], k["step"]) == k["kid"]
              and g.split_kid(k["kid"]) == (k["slot"], k["epoch"], k["step"])
              and cc.frame_header(k["kid"], k["ctr"]).hex() == k["header"])
    sz = g.GroupSealer(F["slot"])
    for f in F["frames"]:
        sz.set_key(F["epoch"], H(F["K"]), start_counter=f["ctr"])
        check(f"py frame seal {f['ctr']}", sz.seal(H(f["pt"])).hex() == f["frame"])
    op = g.GroupOpener()
    op.add_key(F["slot"], F["epoch"], H(F["K"]))
    for f in F["frames"]:
        if f["ctr"] < 2 * g.STEP:
            check(f"py frame open {f['ctr']}", op.open(H(f["frame"])) == (F["slot"], H(f["pt"])))
    W = V["views"]
    entries = {int(k): (gen, H(th)) for k, (gen, th) in W["entries"].items()}
    v = g.encode_view(W["epoch"], W["host"], W["roster"], W["owner"], entries)
    check("py view", v.hex() == W["view"] and g.parse_view(v) == (W["epoch"], W["host"], W["roster"], W["owner"], entries))
    items = {int(k): (H(a), H(b)) for k, (a, b) in W["items"].items()}
    check("py group code", g.group_code(H(W["room"]), W["epoch"], items) == W["code"])
    # The scenario made again gives the same bytes (the maker is deterministic).
    check("py scenario reproducible", make.run_scenario() == V["scenario"])


def behaviour():
    frame = lambda n=60: os.urandom(n)  # noqa: E731
    mem, net = group([0, 1, 2, 3])
    join(mem, net, 1, [0])
    epoch(mem, net, 0, [0, 1])
    check("py two: same code", mem[0].code == mem[1].code and len(mem[0].code) == 4)
    e1 = mem[1].sealer.seal(frame())
    join(mem, net, 2, [0, 1])
    epoch(mem, net, 0, [0, 1, 2])
    check("py three: same code", mem[0].code == mem[1].code == mem[2].code and mem[0].code != mem[0].codes[1])
    e2 = mem[0].sealer.seal(frame())
    check("py late joiner cannot open the earlier epoch", mem[2].opener.open(e1) is None)
    check("py late joiner opens the new epoch", mem[2].opener.open(e2)[0] == 0)
    sizes = {len(x) - cc.parse_frame_header(x)[2] for x in (mem[1].sealer.seal(frame(n)) for n in range(63))}
    check("py every frame one size after the header (0..62 bytes)", sizes == {80}, str(sizes))
    e2x, e2y = mem[0].sealer.seal(frame()), mem[0].sealer.seal(frame())
    net.push(0, mem[0].peer_gone(1))
    net.push(2, mem[2].peer_gone(1))
    net.flush()
    check("py removal: new epoch", mem[0].epoch == mem[2].epoch == 3 and mem[0].roster == [0, 2]
          and mem[0].code == mem[2].code)
    e3 = mem[0].sealer.seal(frame())
    check("py removed member cannot open later epochs", mem[1].opener.open(e3) is None)
    check("py the others can", mem[2].opener.open(e3) is not None)
    t0 = g._now_ms()
    check("py old epoch: in flight still opens", mem[2].opener.open(e2x, t0) is not None)
    check("py old epoch: wiped after 2 s", mem[2].opener.open(e2y, t0 + 5000) is None)
    check("py a gone slot's messages are dropped", mem[0].receive(1, {"p": 0, "m": {"t": "x"}}) == [])
    f = mem[0].sealer.seal(frame())
    check("py frame replay dropped", mem[2].opener.open(f) is not None and mem[2].opener.open(f) is None)
    f = mem[0].sealer.seal(frame())
    kid, ctr, n = cc.parse_frame_header(f)
    slot, ep, step = g.split_kid(kid)
    re = lambda k, c=ctr: cc.frame_header(k, c) + f[n:]  # noqa: E731
    for name, x in (("another slot", re(g.kid_of(2, ep, 0))), ("a slot outside the roster", re(g.kid_of(9, ep, 0))),
                    ("another epoch", re(g.kid_of(slot, ep - 1, 0))), ("step not matching", re(g.kid_of(slot, ep, 1))),
                    ("longer form", bytes([0x80 | 0x50 | ctr]) + kid.to_bytes(6, "big") + f[n:]),
                    ("one bit", f[:1] + bytes([f[1] ^ 1]) + f[2:])):
        check(f"py forged KID ({name}) dropped", mem[2].opener.open(x) is None)
    check("py the real frame opens", mem[2].opener.open(f) is not None)

    # wrong roster
    mem, net = group([0, 1, 2])
    join(mem, net, 1, [0])
    join(mem, net, 2, [0, 1])
    epoch(mem, net, 0, [0, 1])
    gen, hs = mem[2].ready_pair(1)
    raises("py a key from outside the roster -> not secure",
           lambda: mem[1].receive(2, {"p": gen, "m": hs.seal_signal({"t": "key", "e": 1, "k": cc.b64url(os.urandom(32))})}),
           cc.NotSecure)
    check("py then everything refused", mem[1].failed is not None)
    mem, net = group([0, 1, 2])
    join(mem, net, 1, [0])
    join(mem, net, 2, [0, 1])
    epoch(mem, net, 0, [0, 1, 2])
    gen, hs = mem[2].ready_pair(1)
    raises("py an epoch from a non-host -> not secure",
           lambda: mem[1].receive(2, {"p": gen, "m": hs.seal_signal({"t": "epoch", "e": 2, "host": 2, "roster": [1, 2]})}),
           cc.NotSecure)
    mem, net = group([0, 1, 2])
    mem[2]._make_view = lambda st: g.encode_view(st.e, st.host, [0, 1, 7], 2, {0: st.sent_key[0], 1: st.sent_key[1]})
    join(mem, net, 1, [0])
    join(mem, net, 2, [0, 1])
    raises("py a member that saw another roster -> not secure", lambda: epoch(mem, net, 0, [0, 1, 2]), cc.NotSecure)
    mem, net = group([0, 1])
    join(mem, net, 1, [0])
    raises("py host: a roster with a slot it has no pair with", lambda: mem[0].new_epoch([0, 1, 2]), RuntimeError)
    raises("py host: a roster without itself", lambda: mem[0].new_epoch([1, 2]), ValueError)
    raises("py host: more than MAX_MEMBERS", lambda: mem[0].new_epoch(list(range(g.MAX_MEMBERS + 1))), ValueError)

    # replay of a sealed control message
    mem, net = group([0, 1])
    join(mem, net, 1, [0])
    epoch(mem, net, 0, [0, 1])
    first_sealed = next(json.loads(b) for f, _, b in net.log if f == 0 and json.loads(b)["m"]["t"] == "sealed")
    check("py replay: the host's first sealed message", first_sealed["m"]["n"] == 1)
    raises("py a replayed control message -> not secure", lambda: mem[1].receive(0, first_sealed), cc.NotSecure)
    # a replayed commit of a live pair
    mem2, net2 = group([0, 1])
    net2.push(1, mem2[1].connect(0))
    commit = json.loads(net2.queue[0][2])
    net2.flush()
    epoch(mem2, net2, 0, [0, 1])
    raises("py a replayed handshake commit of a roster member -> not secure", lambda: mem2[0].receive(1, commit),
           cc.NotSecure)

    # strangers: wrong link, wrong slots in the caps; neither ends the call
    mem, net = group([0, 1, 5], s_of=lambda i: bytes([7]) * 32 if i == 5 else None)
    join(mem, net, 1, [0])
    epoch(mem, net, 0, [0, 1])
    net.push(5, mem[5].connect(0))
    net.flush()
    check("py wrong link: only the stranger's pair fails", mem[0].failed is None and len(mem[0].warnings) == 1
          and not mem[0].ready_pair(5))
    mem, net = group([0, 1, 2])
    join(mem, net, 1, [0])
    epoch(mem, net, 0, [0, 1])
    liar = cc.Guest(mem[2].s, "group=0.1.0", link=mem[2].link)    # slot 2 pretending to be pair 0.1
    [(_, hello)] = mem[0].receive(2, {"p": 0, "m": liar.commit_message()})
    reveal, _ = liar.receive(hello["m"])
    check("py caps with other slots: nothing sent back", mem[0].receive(2, {"p": 0, "m": reveal}) == [])
    check("py caps with other slots: that pair fails", mem[0].failed is None and not mem[0].ready_pair(2)
          and mem[0].warnings and "slots" in mem[0].warnings[-1][1])

    # a middle-man on the only pair: the two codes differ
    s = os.urandom(32)
    A, Mb, Ma, B = g.GroupMember(s, 0), g.GroupMember(s, 1), g.GroupMember(s, 0), g.GroupMember(s, 1)
    left, right = Net({0: A, 1: Mb}), Net({0: Ma, 1: B})
    left.push(1, Mb.connect(0))
    left.flush()
    right.push(1, B.connect(0))
    right.flush()
    left.push(0, A.new_epoch([0, 1]))
    left.flush()
    right.push(0, Ma.new_epoch([0, 1]))
    right.flush()
    check("py middle-man: each half matches the middle-man", A.code == Mb.code and B.code == Ma.code)
    check("py middle-man: the members' codes differ", A.code != B.code)

    # a middle-man on one pair of three, relaying everything else: the call stops
    stopped = mitm_relay()
    check("py middle-man on one pair of three: not secure", stopped, str(stopped))

    # host leaves; 25 members
    slots = list(range(25))
    mem, net = group(slots)
    t0 = time.monotonic()
    for i in slots[1:]:
        join(mem, net, i, [x for x in slots if x < i])
    epoch(mem, net, 0, slots)
    took = time.monotonic() - t0
    check("py 25 members: one code", len({tuple(mem[i].code) for i in slots}) == 1, f"{took:.1f} s")
    biggest = max(len(b) for _, _, b in net.log)
    check("py 25 members: every blob under 8 KB", biggest < 8192, str(biggest))
    for i in slots[1:]:
        net.push(i, mem[i].peer_gone(0))
    net.flush()
    check("py host left: lowest slot is host, next epoch", mem[5].host == 1 and mem[5].epoch == 2
          and len({tuple(mem[i].code) for i in slots[1:]}) == 1)
    f = mem[3].sealer.seal(frame())
    check("py 25 members: everyone opens a frame", all(mem[i].opener.open(f) for i in slots[1:] if i != 3))
    check("py the gone host opens nothing new", mem[0].opener.open(f) is None)
    print(f"py: 25-member call keyed in {took:.1f} s; biggest blob {biggest} bytes")


def mitm_relay():
    """M terminates pair (0, 1) and relays its sealed messages; 2 is honest. -> the NotSecure reason, or False."""
    s = os.urandom(32)
    mem = {i: g.GroupMember(s, i) for i in (0, 1, 2)}
    link = mem[0].link
    hs = {}    # M's handshake facing 0 (M plays 1, guest) and facing 1 (M plays 0, caller)
    q = []

    def push(frm, outs, direct=False):
        q.extend((frm, to, b, direct) for to, b in outs)

    def by_m(frm, to, blob):
        m, gen = blob["m"], blob["p"]
        if frm == 1 and m["t"] == "commit":
            hs[1] = cc.Caller(s, "group=0.1.0", link=link)
            push(0, [(1, {"p": gen, "m": r}) for r in hs[1].receive(m)], True)
            hs[0] = cc.Guest(s, "group=0.1.0", link=link)
            push(1, [(0, {"p": gen, "m": hs[0].commit_message()})], True)
        elif m["t"] == "sealed" and hs[frm].ready:
            push(frm, [(to, {"p": gen, "m": hs[to].seal_signal(hs[frm].open_signal(m))})], True)
        else:
            push(to, [(frm, {"p": gen, "m": r}) for r in hs[frm].receive(m)], True)

    def run():
        while q:
            frm, to, blob, direct = q.pop(0)
            if {frm, to} == {0, 1} and not direct:
                by_m(frm, to, blob)
            else:
                push(to, mem[to].receive(frm, blob))

    try:
        push(1, mem[1].connect(0))
        run()
        push(2, mem[2].connect(0))
        push(2, mem[2].connect(1))
        run()
        check("py middle-man on one pair: the pair itself looks fine", mem[0].ready_pair(1) and mem[1].ready_pair(0))
        push(0, mem[0].new_epoch([0, 1, 2]))
        run()
    except cc.NotSecure as e:
        return str(e) or True
    return False


if __name__ == "__main__":
    vectors()
    behaviour()
    base.browser("groupcrypto_test.html", 60)
    print(f"{base.TOTAL - len(base.FAILED)}/{base.TOTAL} passed")
    sys.exit(1 if base.FAILED else 0)
