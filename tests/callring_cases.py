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


def main():
    tag_cases()
    store_cases()
    trust_cases()
    words_cases()
    sources_cases()
    if FAILED:
        print(f"{len(FAILED)} of {TOTAL} callring checks failed: {', '.join(FAILED)}")
        return 1
    print(f"callring: {TOTAL} checks ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
