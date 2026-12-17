#!/usr/bin/env python3
"""OSYR — ring mode, the sender's half (docs/CALLS-PLAN.md 5.10): the pair ring key store, the X-OSYR-Ring tag
(ring_tag_make / ring_tag_check), several verified cards per contact, the video invitation's words.

Usage: tests/callring_cases.py     prints the cases that fail; exit code 1 if any.
Pure and local: no server, no network, no mail. The pair key of a real call (both sides equal), the call server's
room.peek and the invitation path with its tags are in tests/callprivate_cases.py; Mail's side of the header in
tests/mail_cases.py.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import stat
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-callring-"))
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=os.path.join(HOME, "run"),
                  LANG="en_US.UTF-8")
os.makedirs(os.path.join(HOME, "run"), mode=0o700)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc, private as pv, privatecli as pc, ringkey as rk, store, trust  # noqa: E402
from osyr import trace  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def fp():
    return os.urandom(32).hex()


def card():
    """A card dict as card_load() keeps it, and its public card string."""
    c = {"seed": cc.b64url(os.urandom(32)), "box": os.urandom(16).hex(), "key": os.urandom(32).hex(), "name": "x"}
    return c, pv.card_string(c)


def pk_of(card_text):
    return pv.parse_card(card_text)["pk"]


T = 1765432100


def tag_cases():
    P, room, addr = os.urandom(32), os.urandom(16), "Bea@Example.org"
    A, B = fp(), fp()                    # A sends to B
    kid = rk.kid_of(P)
    check("kid = SHA-256(label || P)[:8]", kid == hashlib.sha256(b"osyr-call pair kid v1" + P).digest()[:8])
    tag = rk.ring_tag_make(P, T, "voice", room, addr, A, B)
    check("tag matches the strict pattern", rk.TAG_RE.fullmatch(tag) and len(tag) == 54, tag)
    check("tag is v1.kid.t.kind.mac", tag.split(".")[:4] == ["v1", rk.b64url(kid), str(T), "voice"], tag)
    # the MAC input, byte by byte (the layout the reviewers check against the module text)
    want = (b"osyr-ring mail v1" + kid + T.to_bytes(8, "big") + b"\x01" + room
            + hashlib.sha256(b"bea@example.org").digest() + bytes.fromhex(A) + bytes.fromhex(B))
    got = rk.mac_input(kid, T, "voice", room, addr, A, B)
    check("mac input layout (146 bytes)", got == want and len(got) == 146, len(got))
    check("mac = HMAC-SHA256(P, input)[:16]",
          tag.split(".")[4] == rk.b64url(hmac.new(P, want, hashlib.sha256).digest()[:16]))
    check("video is byte 0x02", rk.mac_input(kid, T, "video", room, addr, A, B)[33:34] == b"\x02")
    # the receiving side: B holds the same P under A's card, made with B's own card
    keys_b = {A: [{"kid": rk.b64url(kid), "key": rk.b64url(P), "me": B, "t": T}]}
    m = rk.ring_tag_check([tag], keys_b, room, addr, B)
    check("check: the right tag -> the sender's card", m == {"card": A, "t": T, "kind": "voice"}, m)
    check("check: one value as a str", rk.ring_tag_check(tag, keys_b, room, addr, B) == m)
    check("check: the address case and spaces do not matter", rk.ring_tag_check(tag, keys_b, room, " bea@EXAMPLE.org ", B) == m)
    check("check: header unfolding spaces forgiven", rk.ring_tag_check(" \t" + tag + " ", keys_b, room, addr, B) == m)
    vt = rk.ring_tag_make(P, T, "video", room, addr, A, B)
    check("check: a video tag says video", rk.ring_tag_check(vt, keys_b, room, addr, B)["kind"] == "video")
    # what must fail
    no = lambda *a, **k: rk.ring_tag_check(*a, **k) is None   # noqa: E731
    check("wrong recipient", no(tag, keys_b, room, "ana@example.org", B))
    check("wrong room", no(tag, keys_b, os.urandom(16), addr, B))
    check("voice -> video flipped", no(tag.replace(".voice.", ".video."), keys_b, room, addr, B))
    check("video -> voice flipped", no(vt.replace(".video.", ".voice."), keys_b, room, addr, B))
    check("another time", no(tag.replace(str(T), str(T + 1)), keys_b, room, addr, B))
    # reflection: a tag B itself could make (B -> A) is never valid at B; nor A's own tag at A
    back = rk.ring_tag_make(P, T, "voice", room, addr, B, A)
    check("reflection: the reversed direction at the receiver", no(back, keys_b, room, addr, B))
    keys_a = {B: [{"kid": rk.b64url(kid), "key": rk.b64url(P), "me": A, "t": T}]}
    check("reflection: the sender's own tag at the sender", no(tag, keys_a, room, addr, A))
    check("the sender's own tag would check the other way only", rk.ring_tag_check(back, keys_a, room, addr, A) is not None)
    check("another me (this device's card changed)", no(tag, {A: [dict(keys_b[A][0], me=fp())]}, room, addr, B))
    check("me given wrong", no(tag, keys_b, room, addr, fp()))
    check("stale kid (not kept)", no(tag, {A: [{"kid": rk.b64url(rk.kid_of(os.urandom(32))), "key": rk.b64url(os.urandom(32)),
                                                "me": B, "t": T}]}, room, addr, B))
    check("kid of another key under the same card", no(tag, {A: [dict(keys_b[A][0], key=rk.b64url(os.urandom(32)))]}, room, addr, B))
    check("no keys at all", no(tag, {}, room, addr, B))
    check("keys of another card fingerprint only", rk.ring_tag_check(tag, {fp(): keys_b[A]}, room, addr, B) is None)
    mac = tag.split(".")[4]
    flip = mac[:5] + ("A" if mac[5] != "A" else "B") + mac[6:]
    check("a changed MAC", no(tag[:-22] + flip, keys_b, room, addr, B))
    kd = tag.split(".")[1]
    check("a changed kid", no(tag.replace(kd, kd[:-2] + ("AA" if kd[-2:] != "AA" else "AE")), keys_b, room, addr, B))
    # malformed and oversized: refused by the pattern before anything else
    bad = [tag.upper(), "V1" + tag[2:], tag + "\n", tag + "\r\n", tag + ".x", tag.replace(".", ":"), tag[:-1],
           tag + "A", tag.replace("v1.", "v2."), tag.replace(str(T), str(T)[:-1]), tag.replace(str(T), str(T) + "0"),
           tag.replace(str(T), "١" * 10), tag.replace(".voice.", ".Voice."), tag.replace(".voice.", ".audio."),
           tag[:3] + kd + "=" + tag[3 + len(kd):], "", "v1....", "x" * 5000, tag + " " * 200, None, 5, b"v1",
           tag.replace(mac, mac[:-1] + "+"), tag.replace(kd, kd[:-1] + "/")]
    for i, v in enumerate(bad):
        check(f"malformed {i} refused", rk.ring_tag_parse(v) is None and no([v] if isinstance(v, str) else v, keys_b, room, addr, B),
              repr(v)[:60])
    # a non-canonical base64url spelling (the last character's spare bits set) is another string for the same bytes
    last = kd[-1]
    alph = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    sib = alph[alph.index(last) ^ 1]
    check("non-canonical kid refused", rk.ring_tag_parse(tag.replace(kd, kd[:-1] + sib)) is None)
    # how many headers
    others = [rk.ring_tag_make(os.urandom(32), T, "voice", room, addr, fp(), B) for _ in range(4)]
    check("4 headers, the right one last -> rings", rk.ring_tag_check(others[:3] + [tag], keys_b, room, addr, B) == m)
    check("5 headers, even with the right one -> nothing", no(others + [tag], keys_b, room, addr, B))
    check("5 copies of the right one -> nothing", no([tag] * 5, keys_b, room, addr, B))
    check("no header -> nothing", no([], keys_b, room, addr, B))
    check("malformed among good -> the good one counts", rk.ring_tag_check(["junk", tag], keys_b, room, addr, B) == m)
    # what the maker refuses
    for args, why in (((os.urandom(31), T, "voice", room, addr, A, B), "key size"),
                      ((P, T, "audio", room, addr, A, B), "kind"),
                      ((P, T, "voice", os.urandom(15), addr, A, B), "room size"),
                      ((P, 99, "voice", room, addr, A, B), "time digits"),
                      ((P, 10 ** 10, "voice", room, addr, A, B), "time 11 digits"),
                      ((P, T, "voice", room, "a@b.c\r\nBcc: x@y.z", A, B), "recipient with a line break"),
                      ((P, T, "voice", room, "", A, B), "empty recipient"),
                      ((P, T, "voice", room, addr, "AB" * 32, B), "fingerprint case"),
                      ((P, T, "voice", room, addr, A, B[:-2]), "fingerprint size")):
        try:
            rk.ring_tag_make(*args)
            got = "made"
        except ValueError:
            got = "refused"
        check("make refuses " + why, got == "refused", got)
    check("check never raises on a bad room", rk.ring_tag_check(tag, keys_b, b"short", addr, B) is None)
    check("check: odd key entries skipped", no(tag, {A: [None, "x", {"kid": 1}, dict(keys_b[A][0], me="z")]}, room, addr, B)
          and rk.ring_tag_check(tag, {A: [None, keys_b[A][0]]}, room, addr, B) == m)


def store_cases():
    P = [os.urandom(32) for _ in range(5)]
    me, peer, other = fp(), fp(), fp()
    for i, p in enumerate(P[:4]):
        rk.remember(peer, me, p, now=T + i)
    path = rk.path()
    check("pairkeys.json in the secrets folder", os.path.dirname(path) == store.secrets_dir())
    check("file 0600", stat.S_IMODE(os.stat(path).st_mode) == 0o600, oct(os.stat(path).st_mode))
    check("folder 0700", stat.S_IMODE(os.stat(store.secrets_dir()).st_mode) == 0o700)
    d = json.load(open(path))
    got = d["cards"][peer]
    check("newest 3 kept, newest first", [e["kid"] for e in got] == [rk.b64url(rk.kid_of(p)) for p in (P[3], P[2], P[1])], got)
    check("entry shape", set(got[0]) == {"kid", "key", "me", "t"} and got[0]["me"] == me and got[0]["t"] == T + 3, got[0])
    check("newest() gives the newest", rk.newest(peer, me) == (P[3], rk.kid_of(P[3])))
    check("newest() for another me: none", rk.newest(peer, fp()) is None)
    rk.remember(peer, me, P[3], now=T + 9)
    check("the same key again is not kept twice", len(json.load(open(path))["cards"][peer]) == 3)
    rk.remember(other, me, P[4])
    check("two cards", set(json.load(open(path))["cards"]) == {peer, other})
    check("forget one card", rk.forget_cards([peer]) == 1 and set(json.load(open(path))["cards"]) == {other})
    check("forget an absent card", rk.forget_cards([peer]) == 0)
    rk.remember(peer, fp(), P[0])
    check("a key made with another card of this device drops the old ones", set(json.load(open(path))["cards"]) == {peer})
    for bad in (("x", me, P[0]), (peer, "y", P[0]), (peer, me, P[0][:31])):
        try:
            rk.remember(*bad)
            got = "kept"
        except ValueError:
            got = "refused"
        check("remember refuses a bad shape", got == "refused")
    with open(path, "w") as f:
        f.write("{broken")
    check("a broken file reads as empty", rk.load() == {"v": 1, "cards": {}})
    os.unlink(path)
    check("no file reads as empty, forget is a no-op", rk.load()["cards"] == {} and rk.forget_cards([peer]) == 0
          and not os.path.exists(path))


def trust_cases():
    """Pair keys go with the mark: unverify, a changed key, another main card. Several cards per contact."""
    main_c, main_t = card()
    me_c, me_t = card()
    my_fp = trust.fingerprint(pk_of(me_t))
    store.private_dir(store.secrets_dir())
    store.write_private(store.card_file(), json.dumps(me_c))
    fmain = trust.fingerprint(pk_of(main_t))
    trust.mark("Bea", pk_of(main_t))
    check("ring cards: the verified main card", trust.ring_cards("Bea") == [fmain])
    check("ring cards: nobody", trust.ring_cards("Nadie") == [] and trust.ring_cards("") == [])
    rk.remember(fmain, my_fp, os.urandom(32))
    room = os.urandom(16)
    tags = pv.ring_tags("Bea", room, "bea@example.org", "voice")
    check("one tag for one keyed card", len(tags) == 1 and rk.TAG_RE.fullmatch(tags[0]), tags)
    check("its receiver accepts it", rk.ring_tag_check(tags, {my_fp: [dict(rk.load()["cards"][fmain][0], me=fmain)]}, room,
                                                       "bea@example.org", fmain)["card"] == my_fp)
    check("no tag for an unverified contact", pv.ring_tags("Nadie", room, "x@example.org") == [])
    trust.forget("Bea")
    check("unverify deletes the card's pair keys", fmain not in rk.load()["cards"])
    check("no tag after unverify", pv.ring_tags("Bea", room, "bea@example.org") == [])
    # a changed key
    trust.mark("Bea", pk_of(main_t))
    rk.remember(fmain, my_fp, os.urandom(32))
    _, new_t = card()
    check("a changed key -> changed", trust.state("Bea", pk_of(new_t)) == "changed")
    check("... and the old card's pair keys are gone", fmain not in rk.load()["cards"])
    check("... and no tag for it", trust.ring_cards("Bea") == [] and pv.ring_tags("Bea", room, "bea@example.org") == [])
    # verifying the new main card, then a new main card saved: keys of the old one go
    trust.mark("Bea", pk_of(new_t))
    fnew = trust.fingerprint(pk_of(new_t))
    rk.remember(fnew, my_fp, os.urandom(32))
    r = pc.card_cmd(argparse.Namespace(words=["card", "save", "Bea", main_t], json=True, device=False))
    check("a new main card saved -> changed, its keys gone", r.ok and r.data.get("verified") == "changed"
          and fnew not in rk.load()["cards"], (r.data, list(rk.load()["cards"])))
    trust.mark("Bea", pk_of(main_t))          # (the person verifies the main card again)
    rk.remember(fmain, my_fp, os.urandom(32))
    # other devices: saved with --device, verified by their own call, each gets a tag; the main card stays the ring card
    dev = [card()[1] for _ in range(4)]
    ns = lambda c: argparse.Namespace(words=["card", "save", "Bea", c], json=True, device=True)   # noqa: E731
    r = pc.card_cmd(ns(dev[0]))
    check("another device: the assistant gets USER_ONLY", r.code == "USER_ONLY" and not os.path.exists(
        os.path.join(store.conf_dir(), "morecards.json")), r.code)
    r = pc.card_cmd(ns(dev[0]), ask=lambda q: False)
    check("another device: the person says no", r.code == "USER_DECLINED" and not os.path.exists(
        os.path.join(store.conf_dir(), "morecards.json")), r.code)
    asked = []
    yes = lambda q: asked.append(q) or True   # noqa: E731
    _card_cmd = pc.card_cmd
    pc.card_cmd = lambda a, **k: _card_cmd(a, ask=yes)   # (the person at a terminal, from here on)
    r = pc.card_cmd(ns(dev[0]))
    check("another device: the question names the contact", asked and "another device of Bea" in asked[0], asked)
    check("save another device", r.ok and r.data == {"saved": True, "device": True}, r.as_dict())
    mf = os.path.join(store.conf_dir(), "morecards.json")
    check("morecards.json 0600", stat.S_IMODE(os.stat(mf).st_mode) == 0o600)
    check("the main card is untouched", json.load(open(store.cards_file()))["Bea"] == main_t)
    check("the result holds no card", dev[0] not in json.dumps(r.as_dict()) + (r.text or ""))
    check("same device again: once", pc.card_cmd(ns(dev[0])).ok and len(json.load(open(mf))["Bea"]) == 1)
    check("another device's call names the contact", pv.name_of_card(dev[0]) == "Bea")
    check("an unverified device is new, the main mark stays", trust.state("Bea", pk_of(dev[0])) == "new"
          and trust.word("Bea") == "verified" and trust.ring_cards("Bea") == [fmain])
    trust.mark("Bea", pk_of(dev[0]))
    fdev = trust.fingerprint(pk_of(dev[0]))
    check("a verified device: verified, listed after the main card", trust.state("Bea", pk_of(dev[0])) == "verified"
          and trust.ring_cards("Bea") == [fmain, fdev] and trust.state("Bea", pk_of(main_t)) == "verified")
    rk.remember(fdev, my_fp, os.urandom(32))
    tags = pv.ring_tags("Bea", room, "bea@example.org", "video")
    check("one tag per keyed card (2)", len(tags) == 2 and all(".video." in t for t in tags), tags)
    each = [rk.ring_tag_check(tags, {my_fp: [dict(rk.load()["cards"][f][0], me=f)]}, room, "bea@example.org", f) for f in (fmain, fdev)]
    check("each device accepts its own tag", [e and e["card"] for e in each] == [my_fp, my_fp], each)
    for c in dev[1:3]:
        pc.card_cmd(ns(c))
        trust.mark("Bea", pk_of(c))
        rk.remember(trust.fingerprint(pk_of(c)), my_fp, os.urandom(32))
    r = pc.card_cmd(ns(dev[3]))
    check("at most 3 other devices", r.code == "CALL_TOO_MANY_CARDS", r.code)
    tags = pv.ring_tags("Bea", room, "bea@example.org")
    check("at most 4 tags (main + 3 devices)", len(tags) == 4 and len(set(tags)) == 4, len(tags))
    check("a stranger's key is not 'another device'", trust.state("Bea", pk_of(card()[1])) == "changed")
    check("... and the devices stay verified meanwhile", trust.state("Bea", pk_of(dev[0])) == "verified")
    check("... but the changed main card has no tag", fmain not in trust.ring_cards("Bea") and len(trust.ring_cards("Bea")) == 3)
    pc.card_cmd = _card_cmd
    fps = [fmain] + [trust.fingerprint(pk_of(c)) for c in dev[:3]]
    trust.forget("Bea")
    check("unverify drops every card's keys", not any(f in rk.load()["cards"] for f in fps), list(rk.load()["cards"]))
    check("unverify: no ring cards, word not verified", trust.ring_cards("Bea") == [] and trust.word("Bea") == "not verified")
    # an entry from before v0.61.0 (no "more") reads the same
    path = trust.path()
    store.write_private(path, json.dumps({"bea": {"fp": fmain, "state": "verified"}}))
    check("an old entry reads the same", trust.state("Bea", pk_of(main_t)) == "verified" and trust.word("Bea") == "verified"
          and trust.ring_cards("Bea") == [fmain])
    # only devices verified, no main mark
    store.write_private(path, json.dumps({}))
    trust.mark("Bea", pk_of(dev[1]))
    check("a device verified alone", trust.word("Bea") == "verified" and trust.ring_cards("Bea") == [trust.fingerprint(pk_of(dev[1]))]
          and trust.state("Bea", pk_of(main_t)) == "new")
    check("saving the main card then is quiet", not trust.card_saved("Bea", pk_of(main_t)))
    trust.forget("Bea")
    raw = open(path).read() + open(rk.path()).read() if os.path.exists(rk.path()) else open(path).read()
    check("no public key in the trust files", not any(cc.b64url(pk_of(c)) in raw for c in dev + [main_t]))


def words_cases():
    link = "https://call.ccmai.org/#v1." + cc.b64url(os.urandom(32))
    for code in pv.WORDS:
        os.environ["LANG"] = code + "_XX.UTF-8"
        try:
            s_voice, b_voice = pv.invitation(link, 3600, who="Bea Soler")
            s_video, b_video = pv.invitation(link, 3600, who="Bea Soler", kind="video")
            check(f"video words {code}", {"subject_video", "lead_video"} <= set(pv.WORDS[code]))
            check(f"video subject {code}", s_video == pv.WORDS[code]["subject_video"].format(who="Bea Soler") and s_video != s_voice
                  and "{" not in s_video, s_video)
            first = b_video.split("\n")[0]
            check(f"video first sentence {code}", first.startswith(pv.WORDS[code]["lead_video"].format(who="Bea Soler") + " ")
                  and "{" not in b_video, first)
            check(f"video body = voice body after the first sentence {code}",
                  b_video.split(". ", 1)[1] == b_voice.split(". ", 1)[1], b_video[:120])
            check(f"video body keeps the link alone {code}", link in b_video.splitlines())
            check(f"voice unchanged {code}", s_voice == pv.WORDS[code]["subject"].format(who="Bea Soler"))
        finally:
            os.environ["LANG"] = "en_US.UTF-8"
    check("video in English", pv.invitation(link, 3600, who="Bea", kind="video")[0] == "Bea invites you to a private video call")


def sources_cases():
    """The labels the code uses are the plan's, one place each; nothing logs a tag or a key."""
    rtc_src = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py")).read()
    check("rtc derives P with the pair ring label", 'b"osyr-call pair ring v1"' in rtc_src and rk.PAIR_INFO == b"osyr-call pair ring v1")
    check("labels", rk.KID_INFO == b"osyr-call pair kid v1" and rk.MAC_INFO == b"osyr-ring mail v1")
    rk_src = open(rk.__file__).read()
    check("ringkey writes no trace and no log", "trace." not in rk_src and "print(" not in rk_src and "logging" not in rk_src)
    tl = trace.log_path() if hasattr(trace, "log_path") else None
    if tl and os.path.exists(tl):
        t = open(tl).read()
        check("traces hold no tag or key", "X-OSYR" not in t and not re.search(r"v1\.[A-Za-z0-9_-]{11}\.", t))


def review_cases():
    """The independent review of 17 Dec 2026: promotion of a device card, the key lifecycle, a bad value ahead of a
    good one, removing a device, names that fold together, an address beyond ASCII."""
    import threading
    me_c, me_t = card()
    store.write_private(store.card_file(), json.dumps(me_c))
    my_fp = trust.fingerprint(pk_of(me_t))
    store.write_private(trust.path(), json.dumps({}))
    for f in (store.cards_file(), store.more_cards_file()):
        if os.path.exists(f):
            os.unlink(f)
    yes = lambda q: True   # noqa: E731
    save = lambda name, c, device=False, ask=None: pc.card_cmd(   # noqa: E731
        argparse.Namespace(words=["card", "save", name, c], json=True, device=device), ask=ask)
    A, D = card()[1], card()[1]
    fA, fD = trust.fingerprint(pk_of(A)), trust.fingerprint(pk_of(D))
    room, addr = os.urandom(16), "bea@example.org"

    def setup(verify_d):
        store.write_private(trust.path(), json.dumps({}))
        for f in (store.cards_file(), store.more_cards_file(), rk.path()):
            if os.path.exists(f):
                os.unlink(f)
        save("Bea", A)
        trust.mark("Bea", pk_of(A))
        check("setup: A kept", trust.remember_pair(pk_of(A), pk_of(me_t), os.urandom(32)))
        check("setup: D saved as a device", save("Bea", D, True, yes).ok)
        if verify_d:
            trust.mark("Bea", pk_of(D))
            check("setup: D kept", trust.remember_pair(pk_of(D), pk_of(me_t), os.urandom(32)))
    # 1. must-fix: the assistant saves the (unverified) device card D as the main card
    setup(False)
    r = save("Bea", D)
    check("promote unverified: says changed", r.ok and r.data.get("verified") == "changed", r.as_dict())
    check("promote unverified: A is no longer verified", trust.state("Bea", pk_of(A)) == "changed"
          and trust.word("Bea") == "changed", trust.load())
    check("promote unverified: A's keys gone", fA not in rk.load()["cards"])
    check("promote unverified: no ring card", trust.ring_cards("Bea") == [] and pv.ring_tags("Bea", room, addr) == [])
    check("promote unverified: D left the other devices", trust.more_cards("Bea") == [] and "more" not in trust.load()["bea"])
    check("promote unverified: D warns as changed", trust.state("Bea", pk_of(D)) == "changed")
    trust.mark("Bea", pk_of(D))
    check("verifying D then marks the main card", trust.load()["bea"] == {"fp": fD, "state": "verified"}
          and trust.ring_cards("Bea") == [fD], trust.load())
    # 1b. a device D verified by its own call, then saved as the main card: promoted, A dropped
    setup(True)
    r = save("Bea", D)
    check("promote verified: says verified", r.ok and r.data.get("verified") == "verified", r.as_dict())
    check("promote verified: D is the verified main card", trust.load()["bea"] == {"fp": fD, "state": "verified"}, trust.load())
    check("promote verified: A's keys gone, D's kept", fA not in rk.load()["cards"] and fD in rk.load()["cards"])
    check("promote verified: D not a device any more", trust.more_cards("Bea") == [] and trust.ring_cards("Bea") == [fD], (trust.more_cards("Bea"), trust.ring_cards("Bea"), fD))
    check("promote verified: a call from the old main card A warns (and drops the mark until compared)",
          trust.state("Bea", pk_of(A)) == "changed")
    # 1c. only a verified device, then the assistant saves a main card X: quiet, X not verified, the device stays
    store.write_private(trust.path(), json.dumps({}))
    for f in (store.cards_file(), store.more_cards_file(), rk.path()):
        if os.path.exists(f):
            os.unlink(f)
    save("Bea", D, True, yes)
    trust.mark("Bea", pk_of(D))
    X = card()[1]
    r = save("Bea", X)
    check("device only + main saved: quiet", r.ok and "verified" not in r.data, r.as_dict())
    check("device only + main saved: X new, device verified", trust.state("Bea", pk_of(X)) == "new"
          and trust.ring_cards("Bea") == [fD] and trust.state("Bea", pk_of(D)) == "verified")
    check("save --device of the main card is refused", save("Bea", X, True, yes).code == "CALL_MAIN_CARD")
    # 2. key lifecycle: a failing forget leaves the mark (never keys without a mark... nor a mark change half-done)
    setup(False)
    real = rk.forget_cards

    def broken(fps):
        raise OSError("disk")
    rk.forget_cards = broken
    try:
        try:
            trust.forget("Bea")
            got = "forgot"
        except OSError:
            got = "raised"
        check("failing forget: raises, mark kept", got == "raised" and trust.ring_cards("Bea") == [fA])
        try:
            trust.state("Bea", pk_of(card()[1]))
            got = "ok"
        except OSError:
            got = "raised"
        check("failing forget in state: raises, mark kept", got == "raised" and trust.load()["bea"]["state"] == "verified")
        r = pc.unverify_cmd(argparse.Namespace(words=["unverify", "Bea"], json=True),
                            lambda w: [{"name": "Bea", "sip": [], "phones": [], "emails": [], "card": ""}])
        check("failing unverify: a code, nothing changed", r.code == "CALL_TRUST_WRITE_FAILED" and trust.ring_cards("Bea") == [fA])
        # the session: an OSError in the trust check is warned as changed, with a fixed trace code
        ident = pv.identity_for(card()[1], me_c)
        sess = pv.Session("a", os.urandom(32), cap="0" * 32, name="Bea", server=pv.Server("http://127.0.0.1:9/x"),
                          helper=None, run=os.path.join(HOME, "run-rev"), notice=lambda *a: None, identity=ident,
                          speak=lambda *a: None)
        sess.peer.pair_ring_key = lambda: None
        sess.on_event("identity", True)
        tl = open(trace.log_path()).read()
        check("session: trust write failure -> changed + trace", sess.trust == "changed" and "CALL_TRUST_WRITE_FAILED" in tl,
              sess.trust)
    finally:
        rk.forget_cards = real
    # orphans: a key for a card nobody verified is not kept, and remembering prunes orphans
    stranger = card()[1]
    check("no key for an unverified card", not trust.remember_pair(pk_of(stranger), pk_of(me_t), os.urandom(32))
          and trust.fingerprint(pk_of(stranger)) not in rk.load()["cards"])
    d = rk.load()
    d["cards"][fp()] = d["cards"][fA]
    rk._save(d)
    trust.remember_pair(pk_of(A), pk_of(me_t), os.urandom(32))
    check("remember prunes orphan cards", set(rk.load()["cards"]) == {fA}, list(rk.load()["cards"]))
    # remember racing unverify: whatever the order, never a key without its mark
    bad = 0
    for _ in range(30):
        trust.mark("Bea", pk_of(A))
        t1 = threading.Thread(target=lambda: trust.remember_pair(pk_of(A), pk_of(me_t), os.urandom(32)))
        t2 = threading.Thread(target=lambda: trust.forget("Bea"))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        if fA in rk.load()["cards"] and fA not in trust.all_ring_cards():
            bad += 1
    check("remember racing unverify: no orphan key", bad == 0, bad)
    check("lock file 0600 in the secrets folder", stat.S_IMODE(os.stat(os.path.join(store.secrets_dir(), "pairkeys.lock")).st_mode) == 0o600)
    # 4. a value that parses but cannot be a tag (time 0000000001) ahead of the right one
    P, B = os.urandom(32), fp()
    good = rk.ring_tag_make(P, T, "voice", room, addr, fA, B)
    early = "v1." + good.split(".")[1] + ".0000000001.voice." + good.split(".")[4]
    keys = {fA: [{"kid": rk.b64url(rk.kid_of(P)), "key": rk.b64url(P), "me": B, "t": T}]}
    check("bad-time value parses", rk.ring_tag_parse(early) is not None)
    check("bad-time value ahead of the good one: still rings", (rk.ring_tag_check([early, good], keys, room, addr, B) or {}).get("card") == fA)
    # 5. card devices / remove
    setup(True)
    lst = pc.card_cmd(argparse.Namespace(words=["card", "devices", "Bea"], json=True, device=False))
    check("devices: listed with numbers, no fingerprint for the assistant", lst.ok and lst.data["devices"] == [{"n": 1, "verified": "verified"}]
          and fD[:12] not in json.dumps(lst.as_dict()) + (lst.text or ""), lst.as_dict())
    rm = lambda w, ask=None: pc.card_cmd(argparse.Namespace(words=["card", "remove", "Bea", w], json=True, device=True), ask=ask)   # noqa: E731
    check("remove: the assistant gets USER_ONLY", rm("1").code == "USER_ONLY" and trust.more_cards("Bea"))
    check("remove: no such device", rm("7", yes).code == "CALL_NO_DEVICE")
    check("remove: needs --device", pc.card_cmd(argparse.Namespace(words=["card", "remove", "Bea", "1"], json=True, device=False)).code == "USAGE")
    r = rm(fD[:10], yes)
    check("remove by fingerprint start", r.ok and trust.more_cards("Bea") == [] and fD not in trust.ring_cards("Bea")
          and fD not in rk.load()["cards"] and trust.ring_cards("Bea") == [fA], (r.as_dict(), trust.load()))
    check("removed device's calls no longer named", pv.name_of_card(D) == "")
    # names that fold to one key: a hand-edited file
    c1, c2 = card()[1], card()[1]
    store.write_private(store.more_cards_file(), json.dumps({"bea": [c1], "Bea": [c2], "Other": [card()[1]]}))
    check("fold: both spellings are Bea's devices", trust.more_cards("BEA") == [c1, c2] and trust.is_more("Bea", pk_of(c2)))
    check("fold: a call from either is Bea's", ct_fold(pv.name_of_card(c1)) == ct_fold(pv.name_of_card(c2)) == "bea")
    save("BEA", card()[1], True, yes)
    mf = json.load(open(store.more_cards_file()))
    check("fold: saving merges into one name", len([k for k in mf if ct_fold(k) == "bea"]) == 1 and len(trust.more_cards("Bea")) == 3
          and "Other" in mf, mf)
    # a short name is resolved like `private` and `mailring always` do (a first name is enough when one contact
    # matches); several matches are refused, never guessed; a name that is no contact stays as typed (17 Dec 2026)
    people = [{"name": "Dora Marín"}, {"name": "Carl Soto"}, {"name": "Carl Pons"}]
    look = lambda t: [p for p in people if all(w in ct_fold(p["name"]).split() for w in ct_fold(t).split())]   # noqa: E731
    store.write_private(store.more_cards_file(), json.dumps({"Dora Marín": [card()[1]], "Carl Soto": [card()[1]]}))
    dev = lambda w, js=True, **kw: pc.card_cmd(argparse.Namespace(words=["card", "devices"] + w, json=js, device=False),   # noqa: E731
                                              lookup=look, **kw)
    d1, d2, d3 = dev(["Dora"]), dev(["Dora", "Marín"]), dev(["Zed"])
    check("devices: a first name finds the contact's devices", d1.ok and d1.data["name"] == "Dora Marín"
          and len(d1.data["devices"]) == 1, d1.as_dict())
    check("devices: the full name still works", d2.ok and d2.data == d1.data, d2.as_dict())
    check("devices: an unknown name stays as typed", d3.ok and d3.data["name"] == "Zed" and d3.data["devices"] == [], d3.as_dict())
    amb = dev(["Carl"])
    check("devices: an ambiguous name is refused, not guessed", amb.code == "CALL_AMBIGUOUS"
          and amb.data["people"] == ["Carl Soto", "Carl Pons"], amb.as_dict())
    rmv = lambda w, **kw: pc.card_cmd(argparse.Namespace(words=["card", "remove"] + w, json=True, device=True), lookup=look, **kw)   # noqa: E731
    check("remove: a first name reaches the user-only answer (not CALL_NO_DEVICE)", rmv(["Dora", "1"]).code == "USER_ONLY"
          and len(trust.more_cards("Dora Marín")) == 1)
    check("remove: an ambiguous name is refused", rmv(["Carl", "1"], ask=yes).code == "CALL_AMBIGUOUS"
          and len(trust.more_cards("Carl Soto")) == 1)
    check("remove: by a first name with a yes removes that contact's device", rmv(["Dora", "1"], ask=yes).ok
          and trust.more_cards("Dora Marín") == [] and len(trust.more_cards("Carl Soto")) == 1)
    sv = lambda n, **kw: pc.card_cmd(argparse.Namespace(words=["card", "save", n, card()[1]], json=True, device=True),   # noqa: E731
                                     lookup=look, **kw)
    check("save --device: an ambiguous name is refused", sv("Carl", ask=yes).code == "CALL_AMBIGUOUS"
          and len(trust.more_cards("Carl Soto")) == 1 and trust.more_cards("Carl Pons") == [])
    check("save --device: a first name saves under the contact's name", sv("Dora", ask=yes).ok
          and len(trust.more_cards("Dora Marín")) == 1 and trust.more_cards("Dora") == [])
    # what is stored under the name as typed stays reachable by it; the contact is resolved only otherwise; a
    # device card goes under the key its person's main card has; nothing is renamed or merged (17 Dec 2026)
    ann = [{"name": "Ann Smith"}]
    look_a = lambda t: [p for p in ann if all(w in ct_fold(p["name"]).split() for w in ct_fold(t).split())]   # noqa: E731
    dv = lambda w, **kw: pc.card_cmd(argparse.Namespace(words=["card", "devices"] + w, json=True, device=False), lookup=look_a, **kw)   # noqa: E731
    rm2 = lambda w, **kw: pc.card_cmd(argparse.Namespace(words=["card", "remove"] + w, json=True, device=True), lookup=look_a, **kw)   # noqa: E731
    sv2 = lambda n, c, **kw: pc.card_cmd(argparse.Namespace(words=["card", "save", n, c], json=True, device=True), lookup=look_a, **kw)   # noqa: E731
    ca, cb = card()[1], card()[1]
    store.write_private(store.more_cards_file(), json.dumps({"ann": [ca]}))   # legacy: saved under the typed first name
    check("legacy key: typing the first name still lists it", dv(["Ann"]).data["name"] == "Ann" and len(dv(["Ann"]).data["devices"]) == 1, dv(["Ann"]).as_dict())
    check("legacy key: the full name does not reach it (no silent merge)", dv(["Ann", "Smith"]).data["devices"] == [])
    check("legacy key: still removable by the first name", rm2(["Ann", "1"], ask=yes).ok and trust.more_cards("ann") == [])
    store.write_private(store.more_cards_file(), json.dumps({"Ann Smith": [ca]}))
    check("full-name key: reachable by the first name", dv(["Ann"]).data["name"] == "Ann Smith" and len(dv(["Ann"]).data["devices"]) == 1)
    check("full-name key: reachable by the full name", dv(["Ann", "Smith"]).data["name"] == "Ann Smith" and len(dv(["Ann", "Smith"]).data["devices"]) == 1)
    store.write_private(store.cards_file(), json.dumps({"Ann": card()[1]}))
    store.write_private(store.more_cards_file(), "{}")
    check("save --device with a main card under the typed name: same key", sv2("Ann", cb, ask=yes).ok
          and len(trust.more_cards("Ann")) == 1 and trust.more_cards("Ann Smith") == [], json.load(open(store.more_cards_file())))
    store.write_private(store.more_cards_file(), json.dumps({"ann": [ca], "ann smith": [cb]}))
    check("both keys present: the typed one wins (first name)", dv(["Ann"]).data["name"] == "Ann" and len(dv(["Ann"]).data["devices"]) == 1)
    check("both keys present: the typed one wins (full name)", dv(["Ann", "Smith"]).data["name"] == "Ann Smith" and len(dv(["Ann", "Smith"]).data["devices"]) == 1)
    check("both keys: remove under the first name touches only that key", rm2(["Ann", "1"], ask=yes).ok
          and trust.more_cards("ann") == [] and len(trust.more_cards("ann smith")) == 1)
    store.write_private(store.cards_file(), "{}")
    store.write_private(store.more_cards_file(), "{}")
    ann.append({"name": "Ann Jones"})
    check("ambiguous and not stored: still refused", dv(["Ann"]).code == "CALL_AMBIGUOUS")
    ann.pop()
    check("unknown name: unchanged", dv(["Zed"]).data["name"] == "Zed")
    # an address beyond ASCII fails closed: no tag is made, none checks
    for a in ("josé@ejemplo.es", "ana@exämple.org", "ana@xn--exmple-cua.org\u200b"):
        try:
            rk.ring_tag_make(P, T, "voice", room, a, fA, B)
            got = "made"
        except ValueError:
            got = "refused"
        check("non-ASCII address: no tag " + a[:12], got == "refused")
        check("non-ASCII address: nothing checks " + a[:12], rk.ring_tag_check(good, keys, room, a, B) is None)
    trust.mark("Bea", pk_of(A))
    trust.remember_pair(pk_of(A), pk_of(me_t), os.urandom(32))
    check("non-ASCII address: the invitation has no tag", pv.ring_tags("Bea", room, "josé@ejemplo.es") == []
          and pv.ring_tags("Bea", room, addr) != [])


def ct_fold(x):
    from osyr.call import contacts as ct
    return ct.fold(x)


def main():
    tag_cases()
    store_cases()
    trust_cases()
    words_cases()
    sources_cases()
    review_cases()
    if FAILED:
        print(f"{len(FAILED)} of {TOTAL} callring checks failed: {', '.join(FAILED)}")
        return 1
    print(f"callring: {TOTAL} checks ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
