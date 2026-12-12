"""osyr-call-rtc, the desktop media helper of private calls (docs/CALLS-PLAN.md 4.3.1), on the host:

  1. framecrypt-test: frame sealing against tests/call_vectors.json (the same bytes as callcrypto.js/.py); groupframe-test:
     group voice frames against tests/group_vectors.json (groupcrypto.js/.py)
  2. playout-test: the playout buffer (order, FEC, concealment, late/duplicate, trimming, jitter)
  3. the helper's stdin protocol: no keys -> refused; bad input -> error; nothing starts without keys
  4. helper <-> helper through the REAL call server (scripts/call-server.py on a free port) with
     osyr/call/rtc.py doing the handshake: same check code, guard on, each side hears the other's tone
     (440 / 660 Hz), frames sealed and opened, none dropped; hang-up reaches the other side
  5. a broken receiving key: the other side's frames are dropped, silence comes out (never noise)
  6. hostile input (security review of 10 Dec 2026): RTP parsing bounds (rtp-test), malformed SDP from the other
     side fails closed (error, exit 1, never a crash), a flood of candidates and deep JSON survive, a line too
     long is refused, the key text is not left in the helper's memory after the keys line
  7. no RTP audio-level header extension: not in the helper's offer, nor in its answer to an offer that has it; rtc.py
     removes it from the other side's SDP; no packet received carries a header extension (part 4)

The helper is built by scripts/call-rtc-hostbuild.sh (build/host/rtc-build; OSYR_RTC_BUILD to change).
The page <-> helper test is tests/call_page/rtc.js. Kills only its own children.
    python3 tests/call_rtc_cases.py        exit 0 = all passed
"""
import array
import base64
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.environ.get("OSYR_RTC_BUILD", os.path.join(ROOT, "build/host/rtc-build"))
HELPER = os.path.join(BUILD, "osyr-call-rtc")
fails = 0


def ok(cond, msg):
    global fails
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def tone_power(path, hz, skip_s=1.0):
    """Mean power at hz (Goertzel over 20 ms blocks) and the overall RMS of a raw s16le 48 kHz file."""
    a = array.array("h")
    try:
        with open(path, "rb") as f:
            a.frombytes(f.read())
    except FileNotFoundError:   # the helper never ran: a FAIL on the checks, not a traceback
        return 0.0, 0.0
    a = a[int(48000 * skip_s):]
    if len(a) < 4800:
        return 0.0, 0.0
    k = 2 * math.cos(2 * math.pi * hz / 48000)
    tot, blocks = 0.0, 0
    for o in range(0, len(a) - 960, 960):
        s1 = s2 = 0.0
        for x in a[o:o + 960]:
            s1, s2 = x + k * s1 - s2, s1
        tot += (s1 * s1 + s2 * s2 - k * s1 * s2) / 960 ** 2
        blocks += 1
    rms = math.sqrt(sum(x * x for x in a) / len(a))
    return tot / max(blocks, 1), rms


def call_server():
    p = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "scripts/call-server.py"), "serve", "--port", "0",
                          "--pow-bits", "0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for line in p.stdout:
        m = re.search(r"127\.0\.0\.1:(\d+)", line)
        if m:
            threading.Thread(target=lambda: [None for _ in p.stdout], daemon=True).start()
            return p, int(m.group(1))
    raise RuntimeError("call-server did not start")


def peer(side, secret, port, tone, out, seconds=0, extra=()):
    args = [sys.executable, os.path.join(ROOT, "tests/call_rtc_peer.py"), "--side", side, "--secret", secret,
            "--api", f"http://127.0.0.1:{port}/call/api/v1", "--helper", HELPER, "--tone", str(tone),
            "--out", out] + (["--seconds", str(seconds)] if seconds else []) + list(extra)
    return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def wait_room(p):
    """The caller's first line is its room event: start the guest only then (no race with room.create)."""
    first = p.stdout.readline()
    p.first = first
    if '"room"' not in first:   # say why (a dead peer, a refused room): the next lines would only be a pile of FAILs
        print("  (the caller's first line: %r)" % first)
    return '"room"' in first


def events(p, timeout=60):
    try:
        out, _ = p.communicate(timeout=timeout)
        out = getattr(p, "first", "") + out
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
    ev = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
    last = lambda k: next((e["data"] for e in reversed(ev) if e["ev"] == k), None)  # noqa: E731
    return ev, last


def helper_lines(lines, timeout=5):
    p = subprocess.run([HELPER, "--audio", "file"], input="".join(x + "\n" for x in lines), capture_output=True,
                       text=True, timeout=timeout)
    return p.returncode, [json.loads(x) for x in p.stdout.splitlines()]


KEYS = '{"op":"keys","send":{"key":"%s","salt":"%s"},"recv":{"key":"%s","salt":"%s"}}' % ("ab" * 32, "cd" * 12, "ef" * 32, "01" * 12)


def key_left_in_memory(key_hex):
    """Starts the helper, gives it keys, then reads its whole memory (/proc/PID/mem of our own child) for the key text."""
    p = subprocess.Popen([HELPER, "--audio", "file"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    p.stdin.write(('{"op":"keys","send":{"key":"%s","salt":"%s"},"recv":{"key":"%s","salt":"%s"}}\n'
                   % (key_hex, "0f" * 12, key_hex[::-1], "1e" * 12)).encode())
    p.stdin.flush()
    p.stdout.readline()
    time.sleep(0.5)
    found = []
    try:
        with open(f"/proc/{p.pid}/maps") as maps, open(f"/proc/{p.pid}/mem", "rb", 0) as mem:
            for line in maps:
                m = re.match(r"([0-9a-f]+)-([0-9a-f]+) (\S+)", line)
                if "r" not in m.group(3):
                    continue
                start, size = int(m.group(1), 16), int(m.group(2), 16) - int(m.group(1), 16)
                if size > (256 << 20):   # (sanitizer shadow maps; the helper's own heap is far smaller)
                    continue
                try:
                    mem.seek(start)
                    data = mem.read(size)
                except (OSError, ValueError, OverflowError, MemoryError):
                    continue
                for needle in (key_hex, key_hex[::-1], key_hex[:24]):
                    if needle.encode() in data:
                        found.append(line.split()[-1])
    finally:
        p.stdin.close()
        p.wait(10)
    return found


def audio_level_cases():
    """The RTP audio-level header extensions (who talks when, in the clear): the helper never offers or answers them,
    and rtc.py removes them from the other side's SDP before the helper reads it."""
    print("7. no audio-level header extension")
    rc, ev = helper_lines([KEYS, '{"op":"start","role":"offer"}'], timeout=10)
    offer = next((e["m"]["d"]["sdp"] for e in ev if e.get("ev") == "signal" and e["m"].get("t") == "sdp"), "")
    ok("m=audio" in offer and "extmap" not in offer, "the helper's offer has no header extension at all")
    level = "a=extmap:1 urn:ietf:params:rtp-hdrext:ssrc-audio-level\r\na=extmap:2/sendrecv urn:ietf:params:rtp-hdrext:csrc-audio-level vad=on\r\n"
    hostile = offer.replace("a=mid:0\r\n", "a=mid:0\r\n" + level, 1)
    ok("audio-level" in hostile, "(an offer with both audio-level extensions, as a browser would send)")
    rc, ev = helper_lines([KEYS, '{"op":"start","role":"answer"}', json.dumps({"op": "signal", "m": {"t": "sdp", "d": {"type": "offer", "sdp": hostile}}})],
                          timeout=10)
    answer = next((e["m"]["d"]["sdp"] for e in ev if e.get("ev") == "signal" and e["m"].get("t") == "sdp"), "")
    ok("m=audio" in answer and "extmap" not in answer, "the helper answers such an offer without any header extension")
    sys.path.insert(0, os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/lib/osyr"))
    from osyr.call import rtc
    cleaned = rtc.clean_signal({"t": "sdp", "d": {"type": "offer", "sdp": hostile}})["d"]["sdp"]
    ok("audio-level" not in cleaned and "a=mid:0" in cleaned, "rtc.py removes the audio-level lines before the helper reads them")


def hostile_cases():
    print("6. hostile input")
    r = subprocess.run([os.path.join(BUILD, "rtp-test")], capture_output=True, text=True, timeout=60)
    print("  " + r.stdout.strip().replace("\n", "\n  "))
    ok(r.returncode == 0, "rtp-test: payload bounds of hostile RTP packets")
    sdps = ["garbage"] * 5 + ["v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=rtpmap:111 opus/48000/2\r\n",
            "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=mid:0\r\na=rtpmap:111 opus/48000/2\r\na=rtpmap:abc\r\n",
            "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111 112\r\na=mid:0\r\na=rtpmap:111 opus/99999999999999/2\r\na=rtpmap:112 opus\r\n",
            "v=0\r\nm=audio\r\nm=\r\nm=video 0 X\r\n", "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 0\r\na=mid:0\r\n",
            "v=0\r\n" + "a=x\r\n" * 20000]
    bad = []
    for sdp in sdps:
        rc, ev = helper_lines([KEYS, '{"op":"start","role":"answer"}',
                               json.dumps({"op": "signal", "m": {"t": "sdp", "d": {"type": "offer", "sdp": sdp}}})], timeout=15)
        if rc != 1 or not any(e.get("why") == "bad_input" for e in ev) or ev[-1].get("ev") != "ended":
            bad.append((sdp[:30], rc))
    ok(not bad, f"malformed or oversized offers: error, exit 1, no crash ({len(sdps)} offers) {bad}")
    rc, ev = helper_lines([KEYS, '{"op":"start","role":"offer"}', '{"op":"start","role":"offer"}'])
    ok(rc == 1 and any(e.get("detail") == "started twice" for e in ev), "a second start is refused")
    rc, ev = helper_lines([KEYS, '{"op":"start","role":"offer"}',
                           json.dumps({"op": "signal", "m": {"t": "sdp", "d": {"type": "offer", "sdp": "v=0"}}})])
    ok(rc == 1 and any(e.get("detail") == "unexpected sdp" for e in ev), "an offer to the offerer is refused")
    cands = [json.dumps({"op": "signal", "m": {"t": "ice", "c": {"candidate": f"candidate:{i} 1 UDP 1 10.{i // 65536 % 256}.{i // 256 % 256}.{i % 256} 9 typ host",
                                                                  "sdpMid": "0"}}}) for i in range(5000)]
    cands += [json.dumps({"op": "signal", "m": {"t": "ice", "c": {"candidate": "x" * 5000, "sdpMid": "0"}}})]
    rc, ev = helper_lines([KEYS, '{"op":"start","role":"offer"}'] + cands, timeout=30)
    ok(rc == 0 and ev[-1].get("why") == "input closed", f"5000 candidates before the answer: kept bounded, no error (exit {rc})")
    rc, ev = helper_lines(['{"op":"mute","x":' + "[" * 200000 + "]" * 200000 + "}"], timeout=30)
    ok(rc == 0 and ev[-1].get("ev") == "ended", "deeply nested JSON: no crash")
    rc, ev = helper_lines(['{"op":"mute","x":"' + "a" * (1 << 21) + '"}'], timeout=30)
    ok(rc == 1 and any(e.get("detail") == "line too long" for e in ev), "a line over 1 MB is refused")
    rc, ev = helper_lines(['{"op":"keys","send":{"key":1,"salt":"00"},"recv":{"key":"00","salt":"00"}}',
                           '{"op":"start","role":"offer"}'])
    ok(rc == 1 and not any(e.get("ev") == "signal" for e in ev), "keys of the wrong type: refused, nothing starts")
    left = key_left_in_memory("a1b2c3d4" * 8)
    ok(not left, f"the key text is not left in the helper's memory after the keys line {left}")


def main():
    if not os.path.exists(HELPER):
        print("skip: no helper at", HELPER, "(run scripts/call-rtc-hostbuild.sh)")
        return 0
    print("1. frame sealing vectors")
    r = subprocess.run([os.path.join(BUILD, "framecrypt-test"), os.path.join(ROOT, "tests/call_vectors.json")],
                       capture_output=True, text=True, timeout=120)
    print("  " + r.stdout.strip().replace("\n", "\n  "))
    ok(r.returncode == 0, "framecrypt-test (callcrypto.js/.py bytes)")
    r = subprocess.run([os.path.join(BUILD, "groupframe-test"), os.path.join(ROOT, "tests/group_vectors.json")],
                       capture_output=True, text=True, timeout=120)
    print("  " + r.stdout.strip().replace("\n", "\n  "))
    ok(r.returncode == 0, "groupframe-test (group voice frames: groupcrypto.js/.py bytes)")
    print("2. playout buffer")
    r = subprocess.run([os.path.join(BUILD, "playout-test")], capture_output=True, text=True, timeout=60)
    print("  " + r.stdout.strip().replace("\n", "\n  "))
    ok(r.returncode == 0, "playout-test")

    print("3. stdin protocol")
    rc, ev = helper_lines(['{"op":"start","role":"offer"}'])
    ok(rc == 1 and any(e.get("why") == "no_keys" for e in ev) and not any(e.get("ev") == "signal" for e in ev),
       "start without keys refused, no SDP")
    rc, ev = helper_lines(["not json"])
    ok(rc == 1 and any(e.get("why") == "bad_input" for e in ev), "bad input: error and exit 1")
    rc, ev = helper_lines(['{"op":"keys","send":{"key":"00","salt":"00"},"recv":{"key":"00","salt":"00"}}'])
    ok(rc == 1 and any(e.get("why") == "bad_input" for e in ev), "short keys refused")
    rc, ev = helper_lines([])
    ok(rc == 0 and ev[0]["ev"] == "hello" and ev[-1]["ev"] == "ended", "end of input: hello ... ended, exit 0")

    hostile_cases()
    audio_level_cases()

    cs, port = call_server()
    tmp = tempfile.mkdtemp(prefix="callrtc-")
    try:
        print("4. helper <-> helper through the real call server")
        s = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        oa, ob = os.path.join(tmp, "a.s16"), os.path.join(tmp, "b.s16")
        A = peer("a", s, port, 440, oa, seconds=5)
        ok(wait_room(A), "caller's room made")
        B = peer("b", s, port, 660, ob)
        ea, la = events(A)
        eb, lb = events(B)
        ok(la("code") is not None and la("code") == lb("code") and len(la("code")) == 4, f"same check code {la('code')}")
        ok(la("guard") and lb("guard"), "guard passed on both sides (frames sealed and arriving)")
        sa, sb = la("stats") or {}, lb("stats") or {}
        print(f"  a: sent {sa.get('sent')} opened {sa.get('opened')} dropped {sa.get('dropped')} playout {sa.get('playout')}")
        print(f"  b: sent {sb.get('sent')} opened {sb.get('opened')} dropped {sb.get('dropped')} playout {sb.get('playout')}")
        ok(sa.get("opened", 0) > 150 and sb.get("opened", 0) > 150 and sa.get("dropped") == 0 and sb.get("dropped") == 0,
           "frames sealed and opened both ways, none dropped")
        ok(sa.get("rtp_ext") == 0 and sb.get("rtp_ext") == 0 and sa.get("ext_ids") == [] and sb.get("ext_ids") == [],
           f"no RTP header extension in any packet received (rtp_ext {sa.get('rtp_ext')} / {sb.get('rtp_ext')}, "
           f"ids {sa.get('ext_ids')} / {sb.get('ext_ids')})")
        ok(sa.get("sealed_body") == [144, 144] and sb.get("sealed_body") == [144, 144],
           f"every sealed frame the same size after its header (CBR + padding): {sa.get('sealed_body')}")
        pa = (sa.get("playout") or {})
        # a stall of the test machine (a busy CPU) trims a handful of frames; a real defect trims or loses far more
        lim = max(3, (pa.get("played") or 0) // 10)
        ok(pa.get("late", 99) <= lim and pa.get("trimmed", 99) <= lim,
           f"playout on a quiet link: few late or trimmed frames (late {pa.get('late')}, trimmed {pa.get('trimmed')}, limit {lim})")
        p440a, rmsa = tone_power(oa, 440)
        p660a, _ = tone_power(oa, 660)
        p660b, rmsb = tone_power(ob, 660)
        p440b, _ = tone_power(ob, 440)
        ok(p660a > 20 * p440a and rmsa > 1000, f"a hears b's 660 Hz (rms {rmsa:.0f}, 660/440 power {p660a / max(p440a, 1e-9):.0f})")
        ok(p440b > 20 * p660b and rmsb > 1000, f"b hears a's 440 Hz (rms {rmsb:.0f}, 440/660 power {p440b / max(p660b, 1e-9):.0f})")
        ok(la("ended") == "hangup" and lb("ended") == "other", f"hang-up: a {la('ended')}, b {lb('ended')}")

        print("5. broken receiving key")
        s = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        oa, ob = os.path.join(tmp, "a2.s16"), os.path.join(tmp, "b2.s16")
        A = peer("a", s, port, 440, oa, seconds=3)
        ok(wait_room(A), "caller's room made")
        B = peer("b", s, port, 660, ob, extra=["--break-key"])
        ea, la = events(A)
        eb, lb = events(B)
        sb = lb("stats") or {}
        ok(sb.get("opened") == 0 and sb.get("dropped", 0) > 50 and sb["drops"]["bad"] == sb["dropped"],
           f"b: every frame dropped as bad ({sb.get('dropped')}), none opened")
        _, rmsb = tone_power(ob, 440, skip_s=0)
        ok(rmsb == 0, "b plays pure silence, never noise")
        ok((la("stats") or {}).get("opened", 0) > 50, "a still opens b's frames (its own keys are right)")
    finally:
        cs.terminate()
        cs.wait()
    print("FAILED: %d" % fails if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
