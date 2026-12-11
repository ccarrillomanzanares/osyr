#!/usr/bin/env python3
"""osyr-call-view as the decoder of the other side's video (docs/VIDEO-CALLS-PLAN.md 8.2): the key-holding helper
passes the opened VP8 frames on still encoded, and this program decodes them inside its sandbox. Its --stats mode
(no window) is fed:

  1. valid VP8 (ffmpeg/libvpx streams): the colour and size come out (camera 640x360, screen 1920x1080)
  2. garbage with valid framing: random bytes, random key frames, truncated and bit-flipped real frames, key frames
     declaring 16383x16383, an inter frame first: all dropped, never a crash or an exit; a later valid key frame
     decodes again (many seeds)
  3. sizes: a picture 1920 wide and 1088 high, or 1922 wide and 1080 high, is dropped (width and height checked
     each against its own limit); an odd size (321x181) is dropped
  4. a stop record (length 0) removes the tile; the track decodes again from its next key frame
  5. framing violations exit 2: a length above 4 MiB, track 0 or 3, a short record at the end; a 4 MiB frame of
     garbage is only dropped
  6. confinement: --selftest-confine (Landlock with no file access: $HOME, /etc/passwd, /dev/null and a new file in
     /tmp refused; no fork; no core; NOFILE and AS bounded; no_new_privs), and a running viewer shows NoNewPrivs 1,
     Seccomp 2

Needs the viewer build (scripts/call-view-hostbuild.sh; built here if missing) and ffmpeg with libvpx for the
streams. Kills only its own children.   python3 tests/call_view_fuzz_cases.py    exit 0 = all passed (77 = cannot run)
"""
import json
import os
import random
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import view_tools as vt  # noqa: E402

fails = 0


def ok(cond, msg):
    global fails
    print(("  ok   " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        fails += 1


def run(data, every=5, timeout=60):
    """Feeds data to a viewer --stats: (exit code, its JSON lines, its stderr events)."""
    p = subprocess.run(vt.viewer_cmd() + ["--stats", str(every)], input=data, capture_output=True, timeout=timeout)
    out = [json.loads(x) for x in p.stdout.decode().splitlines() if x.strip()]
    err = [json.loads(x) for x in p.stderr.decode().splitlines() if x.strip().startswith("{")]
    return p.returncode, out, err


def stream(track, frames):
    return b"".join(vt.record(track, f) for _, f in frames)


def last(lines, track):
    return next((x for x in reversed(lines) if x.get("track") == track), {})


def garbage(rng, real):
    """One hostile frame (valid framing, bad content)."""
    k = rng.randrange(9)
    if k == 0:
        return bytes(rng.randrange(256) for _ in range(rng.randrange(1, 300)))
    if k == 1:                                  # a "key frame": key bit clear, a start code, random size and body
        w, h = rng.randrange(1 << 14), rng.randrange(1 << 14)
        hdr = bytes([rng.randrange(256) & 0xfe, rng.randrange(256), rng.randrange(256), 0x9d, 0x01, 0x2a,
                     w & 255, w >> 8, h & 255, h >> 8])
        return hdr + bytes(rng.randrange(256) for _ in range(rng.randrange(0, 2000)))
    if k == 2:                                  # 16383 x 16383 declared
        return bytes([0x50, 0x42, 0x00, 0x9d, 0x01, 0x2a, 0xff, 0x3f, 0xff, 0x3f]) + os.urandom(500)
    f = bytearray(rng.choice(real)[1])
    if k == 3:                                  # truncated
        return bytes(f[:rng.randrange(1, max(2, len(f)))])
    if k in (4, 5, 6):                          # bits flipped (the key bit kept)
        for _ in range(rng.randrange(1, 20)):
            i = rng.randrange(len(f))
            f[i] ^= 1 << rng.randrange(8) if i else 0x10
        return bytes(f)
    if k == 7:                                  # a real header, the rest random
        n = min(len(f), 10)
        return bytes(f[:n]) + os.urandom(rng.randrange(0, 3000))
    return bytes(f) + os.urandom(rng.randrange(1, 100))      # trailing bytes


def main():
    if vt.viewer_cmd() is None:
        subprocess.run(["sh", os.path.join(vt.ROOT, "scripts/call-view-hostbuild.sh")])
    if vt.viewer_cmd() is None:
        print("no viewer build (scripts/call-view-hostbuild.sh needs the Buildroot output)")
        return 77
    RED, BLUE, GREEN = 0xc81e1e, 0x1e28c8, 0x20d040
    cam = vt.vp8_frames(RED, 640, 360, n=30, key_every=10)
    scr = vt.vp8_frames(BLUE, 1920, 1080, n=10, fps=5, key_every=5)
    if not cam or not scr:
        print("needs ffmpeg with libvpx for the VP8 test streams")
        return 77

    print("1. valid VP8")
    rc, out, err = run(stream(1, cam) + stream(2, scr))
    c, s = last(out, 1), last(out, 2)
    ok(rc == 0 and c.get("end") and s.get("end"), f"exit 0 at the end of the input ({rc})")
    ok(c.get("frames") == 30 and (c.get("w"), c.get("h")) == (640, 360) and vt.near(c.get("yuv"), RED),
       f"camera: 30 pictures, 640x360, red ({c})")
    ok(s.get("frames") == 10 and (s.get("w"), s.get("h")) == (1920, 1080) and vt.near(s.get("yuv"), BLUE),
       f"screen: 10 pictures, 1920x1080, blue ({s})")
    ok(c.get("dropped") == 0 and s.get("dropped") == 0, "nothing dropped")
    ok(any(e.get("ev") == "sandbox" for e in err), f"it says how it is confined ({[e for e in err if e.get('ev') == 'sandbox']})")

    print("2. garbage inside valid framing")
    rc, out, _ = run(stream(1, cam[1:5]) + stream(1, cam))
    c = last(out, 1)
    ok(rc == 0 and c.get("dropped") == 4 and c.get("frames") == 30, f"inter frames before any key frame: dropped ({c})")
    crashes, recovered, dropped, runs = [], 0, 0, 40
    for seed in range(runs):
        rng = random.Random(seed)
        data = b""
        for _ in range(rng.randrange(20, 120)):
            data += vt.record(1, garbage(rng, cam))
            if rng.randrange(6) == 0:                 # now and then a real frame in the middle
                data += vt.record(1, rng.choice(cam)[1])
        data += vt.record(2, garbage(rng, scr)) * 3
        data += stream(1, cam[:10])                   # then a valid key frame and what follows it
        rc, out, _ = run(data, every=1)
        c = last(out, 1)
        if rc != 0:
            crashes.append((seed, rc))
        if c.get("end") and vt.near(c.get("yuv"), RED) and c.get("frames", 0) >= 1:
            recovered += 1
        dropped += c.get("dropped", 0)
    ok(not crashes, f"{runs} hostile streams: no crash, no exit ({crashes[:5]})")
    ok(recovered == runs, f"after the garbage a valid key frame decodes again ({recovered}/{runs}), {dropped} frames dropped")

    print("3. picture sizes")
    for (w, h, why) in ((1920, 1088, "1088 high (above 1080)"), (1922, 1080, "1922 wide (above 1920)"),
                        (321, 181, "odd, 321x181")):
        fr = vt.vp8_frames(GREEN, w, h, n=3, fps=5, key_every=1)
        if not fr:
            ok(False, f"ffmpeg made the {w}x{h} stream")
            continue
        rc, out, _ = run(stream(1, fr) + stream(1, cam[:10]))
        c = last(out, 1)
        ok(rc == 0 and c.get("dropped") == 3 and c.get("frames") == 10 and (c.get("w"), c.get("h")) == (640, 360),
           f"{why}: dropped, and the next stream decodes ({c})")

    print("4. a stop record")
    rc, out, _ = run(stream(1, cam[:10]) + vt.record(1, b"") + stream(1, cam[5:10]) + stream(1, cam[10:20]), every=1)
    stops = [x for x in out if x.get("track") == 1 and x.get("w") == 0 and not x.get("end")]
    c = last(out, 1)
    ok(rc == 0 and stops, "length 0: the tile goes (w 0)")
    ok(c.get("frames") == 20 and c.get("dropped") == 5 and c.get("w") == 640,
       f"after it, inter frames wait for the next key frame ({c})")

    print("5. framing")
    for label, data in (("a length of 4 MiB + 1", b"\x01" + struct.pack("<I", (4 << 20) + 1)),
                        ("a length of 2^32-1", b"\x02" + b"\xff\xff\xff\xff"),
                        ("track 0", vt.record(0, b"abc")), ("track 3", vt.record(3, b"abc")),
                        ("a short record at the end", vt.record(1, cam[0][1])[:-3]),
                        ("a short header at the end", b"\x01\x10")):
        rc, _, err = run(stream(1, cam[:3]) + data)
        ok(rc == 2 and any(e.get("ev") == "error" for e in err), f"{label}: exit 2 ({rc})")
    rc, out, _ = run(vt.record(1, os.urandom(4 << 20)) + stream(1, cam[:10]))
    ok(rc == 0 and last(out, 1).get("frames") == 10, "a 4 MiB frame of garbage: dropped, and the stream goes on")

    print("6. confinement")
    r = subprocess.run(vt.viewer_cmd() + ["--selftest-confine"], capture_output=True, text=True, timeout=10)
    try:
        j = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        j = {}
    print("  " + r.stdout.strip())
    ok(r.returncode == 0 and j.get("seccomp") is True and j.get("no_new_privs") == 1, "the filter and no_new_privs")
    if j.get("landlock", 0) >= 1:
        ok(all(j.get(k) in ("EACCES", "EPERM") for k in ("home", "etc_passwd", "dev_null", "create_tmp")),
           f"Landlock ABI {j.get('landlock')}: $HOME, /etc/passwd, /dev/null and a new file in /tmp refused")
    else:
        print("  (this kernel has no Landlock: the viewer says so and goes on under the rest)")
    ok(j.get("fork") in ("EAGAIN", "root") and j.get("core") == 0 and 0 < j.get("nofile", 0) <= 64
       and 0 < j.get("as", 0) <= 1 << 30, "no fork, no core dump, descriptors and address space bounded")
    v = vt.ViewStats(every=5)
    v.write(stream(1, cam[:10]))
    t0 = time.time()
    while time.time() - t0 < 5 and not v.last(1):
        time.sleep(0.05)
    st = {}
    with open(f"/proc/{v.p.pid}/status") as f:
        for line in f:
            k, _, val = line.partition(":")
            st[k] = val.strip()
    ok(st.get("NoNewPrivs") == "1" and st.get("Seccomp") == "2", f"a running viewer: NoNewPrivs {st.get('NoNewPrivs')}, "
       f"Seccomp {st.get('Seccomp')}")
    v.write(stream(2, scr))
    rc = v.close()
    peak = st.get("VmPeak")
    ok(rc == 0 and vt.near(v.last(2).get("yuv"), BLUE), f"and it decodes 1080p under its address-space limit (VmPeak "
       f"at 640x360: {peak})")

    print("all passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
