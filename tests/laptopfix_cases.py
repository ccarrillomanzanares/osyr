#!/usr/bin/env python3
"""OSYR — cases for what the owner's laptop showed on 10 Dec 2026 (docs/TRAINING-LOG.md, 10 Dec; MILESTONE-0).

1. At boot the remote provider did not answer (the wifi was still connecting): the chat fell back to the local
   model at once and read its 4,758-token fixed prompt ahead with a 300 s limit it could never meet (1.4 tokens/s),
   and llama-server went on to the end of its batch after the chat gave up. Now: the chat waits for the remote
   provider while the computer has just started (osyr/warmup.py, wait_remote), a fallback never reads ahead,
   a read-ahead that cannot finish within its limit is not started, its saved state is named by model, llama.cpp
   build and prompt, and an image update carries it to the new system (osyr/image.py, carry_llama_slot).
   Review of 10 Dec: a fallback still restores a saved state, the wait is only for network errors and bounded
   (name lookup included), also after a resume or the login, dictation works during it, the measured speed is
   keyed by model and setup, the update's copy is safe from links, a full disk and a cut copy.
2. 'osyr sys power' on a computer without a battery says so in a field and a hint (read-battery#0 on the laptop
   answered "the level isn't shown").

3. "Update the system" became 'osyr box update' in the shell: hints say /update.

Usage: tests/laptopfix_cases.py     prints the cases that fail; exit code 1 if any. No model, no network.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import subprocess
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
sys.path.insert(0, LIB)
HOME = tempfile.mkdtemp(prefix="osyr-laptopfix-")
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, "state"), XDG_RUNTIME_DIR=HOME,
                  XDG_CONFIG_HOME=os.path.join(HOME, "config"), XDG_DATA_HOME=os.path.join(HOME, "data"),
                  OSYR_FALKEN_APPS="0", LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8", LANGUAGE="en")
from osyr import warmup  # noqa: E402

failed, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {str(detail)[:800]}")


# --- the decisions (osyr/warmup.py) ---------------------------------------------------------------------------

def plan_cases():
    go, need, why = warmup.plan(4758, 1.4)
    check("plan-a8-after-resume-skips", not go and need == 3399 and "over the 900 s limit" in why, (go, need, why))
    check("plan-a8-best-speed-skips", warmup.plan(4758, 3.2)[0] is False, warmup.plan(4758, 3.2))
    check("plan-fast-goes", warmup.plan(4758, 30)[:2] == (True, 159), warmup.plan(4758, 30))
    # 4758 / 5.5 = 865 s: under the limit, but not with the margin (a request that would just miss it)
    check("plan-margin", warmup.plan(4758, 5.5)[0] is False, warmup.plan(4758, 5.5))
    # the i5-1035G1 laptop (22 Dec 2026): 6,156 tokens at the replies' ~12 tokens/s fit the 900 s limit; at 27.8 the old
    # 300 s one "fitted" too, and the read then needed ~430 s
    check("plan-i5-fits-new-limit", warmup.plan(6156, 12)[0] is True and warmup.plan(6156, 27.8, 300)[0] is True
          and warmup.plan(6156, 15, 300)[0] is False)
    check("plan-unmeasured-goes", warmup.plan(4758, None) == (True, None, "speed not measured"))
    check("plan-no-limit-goes", warmup.plan(4758, 1.4, None) == (True, None, "no limit"))


def wait_cases():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s
    answers = iter([(False, "Name or service not known", "network")] * 3 + [(True, None, None)])
    got = warmup.wait_remote(lambda: next(answers), wait=120, every=5, sleep=sleep, clock=lambda: now[0])
    check("wait-reached", got == (True, None, None, 4, 15.0) and slept == [5, 5, 5], (got, slept))
    now[0], slept[:] = 0.0, []
    got = warmup.wait_remote(lambda: (False, "timed out", "network"), wait=12, every=5, sleep=sleep, clock=lambda: now[0])
    check("wait-gives-up-at-its-limit", got == (False, "timed out", "network", 4, 12.0) and slept == [5, 5, 2], (got, slept))
    # a server that answers no (401, 403, 404, 5xx): not waited for, its message kept
    for code in ("HTTP 401", "HTTP 403", "HTTP 404", "HTTP 502"):
        now[0], slept[:] = 0.0, []
        got = warmup.wait_remote(lambda: (False, code, "refused"), wait=120, every=5, sleep=sleep, clock=lambda: now[0])
        check(f"wait-refused-at-once {code}", got[:4] == (False, code, "refused", 1) and slept == [], (got, slept))

    def ctrl_c(_s):
        raise KeyboardInterrupt
    got = warmup.wait_remote(lambda: (False, "x", "network"), wait=120, every=5, sleep=ctrl_c, clock=lambda: 0.0)
    check("wait-ctrl-c-falls-back", got[:3] == (False, "stopped by the user", "stopped"), got)
    # a check that hangs (a name lookup with no answer) is bounded, and the whole wait with it
    t0 = time.monotonic()
    got = warmup.wait_remote(lambda: time.sleep(30), wait=1.5, every=0.2, timeout=0.5)
    took = time.monotonic() - t0
    check("wait-hanging-check-bounded", got[0] is False and got[2] == "network" and "no answer" in got[1]
          and took < 2.5, (got, took))
    check("bounded-error-is-network", warmup.bounded(lambda: 1 / 0, 1)[2] == "network")
    # when the network may still be coming up: after the boot, a resume or the login
    check("starting-boot", warmup.starting(60, None, None) == (True, "boot"))
    check("starting-resume", warmup.starting(86400, 120, None) == (True, "resume"))
    check("starting-login", warmup.starting(86400, None, 30) == (True, "login"))
    check("not-starting", warmup.starting(86400, 7200, 3600)[0] is False)
    stamp = os.path.join(HOME, "resumed")
    with open(stamp, "w") as f:
        f.write("5000.5\n")
    check("since-resume", warmup.since_resume(5300.5, stamp) == 300.0 and warmup.since_resume(100, stamp) is None
          and warmup.since_resume(5300, os.path.join(HOME, "none")) is None)
    sessions = os.path.join(HOME, "sessions")
    os.makedirs(sessions, exist_ok=True)
    with open(os.path.join(sessions, "3"), "w") as f:
        f.write("UID=1000\nREALTIME=1\nMONOTONIC=1000000000\n")
    check("since-login", warmup.since_login("3", sessions, now=1090.0) == 90.0
          and warmup.since_login("../3", sessions) is None and warmup.since_login("", sessions) is None)
    proc = os.path.join(HOME, "proc")
    os.makedirs(proc, exist_ok=True)
    with open(os.path.join(proc, "uptime"), "w") as f:
        f.write("271.43 900.10\n")
    check("uptime-read", warmup.uptime(proc) == 271.43 and warmup.uptime(os.path.join(HOME, "none")) is None)
    hook = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "systemd", "system-sleep", "osyr-resumed")
    check("resume-stamp-hook", os.access(hook, os.X_OK) and "/run/osyr/resumed" in open(hook).read())
    langs = ("en", "es", "fr", "ca", "de", "it", "pt")
    check("wait-text-seven-languages", all(k in warmup.WAITING and k in warmup.REACHED for k in langs)
          and len({warmup.said(warmup.WAITING, k, name="vps", secs=120) for k in langs}) == 7
          and warmup.said(warmup.WAITING, "xx", name="vps", secs=1).startswith("The network"))
    # a bad setting never breaks the import (osyr update image imports this module too)
    for bad in ("abc", "-5", "99999", ""):
        p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from osyr import warmup; "
                            "print(warmup.REMOTE_WAIT)", LIB], capture_output=True, text=True,
                           env=dict(os.environ, OSYR_REMOTE_WAIT=bad))
        check(f"remote-wait-bad-setting {bad!r}", p.returncode == 0 and p.stdout.strip() == "120", p.stderr[-300:])


def speed_cases():
    """The measured speed counts only for the same model and setup, recent, and not right after a resume."""
    setup = {"gpu": "off", "threads": "auto", "threads_batch": "auto", "cap": ""}
    now = 1_800_000_000
    good = {"read_tps": 3.2, "write_tps": 1.2, "model": "Qwen3.5-4B-Q4_K_M", "when": now - 3600, "setup": setup,
            "after_resume_s": None}
    use = lambda s, m="Qwen3.5-4B-Q4_K_M.gguf", st=setup: warmup.usable_speed(s, m, st, now)  # noqa: E731
    check("speed-same", use(good) == (3.2, "measured"), use(good))
    check("speed-other-model", use(good, "Qwen4-9B.gguf")[0] is None)
    check("speed-other-setup", use(good, st=dict(setup, gpu="on"))[0] is None
          and use(good, st=dict(setup, cap="2"))[0] is None)
    check("speed-old-file-without-setup", use({k: v for k, v in good.items() if k != "setup"})[0] is None)
    check("speed-too-old", use(dict(good, when=now - 30 * 86400))[1] == "speed measured too long ago")
    check("speed-after-resume", use(dict(good, after_resume_s=60))[1] == "speed measured right after a resume"
          and use(dict(good, after_resume_s=7200))[0] == 3.2)
    conf = os.path.join(HOME, "llama.conf")
    with open(conf, "w") as f:
        f.write("GPU=on\nTHREADS=4\n# THREADS=9\n")
    old = warmup.LLAMA_CONF
    warmup.LLAMA_CONF = conf
    try:
        check("llama-setup-read", warmup.llama_setup()["gpu"] == "on" and warmup.llama_setup()["threads"] == "4")
    finally:
        warmup.LLAMA_CONF = old


def slot_cases():
    a = warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000000, "b8117-35acaa0", "<|im_start|>system\nX")
    check("slot-name-shape", a.startswith(f"prefix-u{os.getuid()}-") and a.endswith(".bin")
          and len(a) == 27 + len(f"u{os.getuid()}-"), a)
    check("slot-name-per-account", warmup.slot_name("m", 1, "b", "p", uid=1000) != warmup.slot_name("m", 1, "b", "p", uid=1001)
          and warmup.slot_name("m", 1, "b", "p", uid=1000).startswith("prefix-u1000-"))
    others = [warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000000, "b9000-1", "<|im_start|>system\nX"),
              warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000001, "b8117-35acaa0", "<|im_start|>system\nX"),
              warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000000, "b8117-35acaa0", "<|im_start|>system\nY")]
    check("slot-name-keyed-by-build-size-prompt", a not in others and len(set(others)) == 3, others)

    from osyr import image

    def root(name, files=()):
        r = os.path.join(HOME, name)
        folder = os.path.join(r, warmup.SLOTS_DIR)
        os.makedirs(folder)
        for n, when, size in files:
            p = os.path.join(folder, n)
            with open(p, "wb") as f:
                f.write(os.urandom(size))
            os.utime(p, (when, when))
        return r

    def told(fn, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = fn(*args)
        return got, out.getvalue()

    def files_in(r):
        try:
            return sorted(os.listdir(os.path.join(r, warmup.SLOTS_DIR)))
        except OSError:
            return None
    # the newest prefix file goes (not an older one, nor a file of another kind even if newer)
    src = root("old-root", (("prefix-aaaaaaaaaaaaaaaa.bin", 5000, 3000), ("prefix-bbbbbbbbbbbbbbbb.bin", 1000, 10),
                            ("other.bin", 9000, 10)))
    dst = os.path.join(HOME, "new-root")
    os.makedirs(dst)
    got = image.carry_llama_slot(src, dst)
    private = os.path.join(dst, "var", "cache", "private")
    with open(os.path.join(src, warmup.SLOTS_DIR, "prefix-aaaaaaaaaaaaaaaa.bin"), "rb") as f:
        want = f.read()
    with open(os.path.join(dst, warmup.SLOTS_DIR, "prefix-aaaaaaaaaaaaaaaa.bin"), "rb") as f:
        same = f.read() == want
    check("update-carries-newest-slot", got == "prefix-aaaaaaaaaaaaaaaa.bin" and files_in(dst) == [got] and same,
          (got, files_in(dst)))
    # the newest head goes with the newest prefix (warmup.slot_name kind "head", 22 Dec 2026)
    pair = root("pair-root", (("prefix-u1000-aaaaaaaaaaaaaaaa.bin", 5000, 30), ("head-u1000-bbbbbbbbbbbbbbbb.bin", 4990, 20),
                              ("head-u1000-cccccccccccccccc.bin", 10, 20)))
    dstp = os.path.join(HOME, "pair-new-root")
    os.makedirs(dstp)
    got = image.carry_llama_slot(pair, dstp)
    check("update-carries-head-too", got == "prefix-u1000-aaaaaaaaaaaaaaaa.bin" and files_in(dstp) == [
        "head-u1000-bbbbbbbbbbbbbbbb.bin", "prefix-u1000-aaaaaaaaaaaaaaaa.bin"], (got, files_in(dstp)))
    lone = root("lone-head-root", (("head-u1000-dddddddddddddddd.bin", 5000, 20),))
    dstl = os.path.join(HOME, "lone-new-root")
    os.makedirs(dstl)
    # (since v0.73.0 the head goes alone too: the read-ahead saves it first, and a slow computer may not have
    # finished its whole prefix yet)
    check("update-head-alone", image.carry_llama_slot(lone, dstl) is None
          and files_in(dstl) == ["head-u1000-dddddddddddddddd.bin"], files_in(dstl))
    check("update-slot-private-0700", os.stat(private).st_mode & 0o777 == 0o700, oct(os.stat(private).st_mode))
    check("update-nothing-to-carry", image.carry_llama_slot(os.path.join(HOME, "empty-root"), dst) is None)
    # not enough room on the new system (the file and the margin): nothing written, told
    usage = image.shutil.disk_usage
    image.shutil.disk_usage = lambda p: usage(p)._replace(free=image.SLOT_ROOM_MARGIN + 100)
    try:
        dst2 = os.path.join(HOME, "full-root")
        os.makedirs(dst2)
        got, out = told(image.carry_llama_slot, src, dst2)
    finally:
        image.shutil.disk_usage = usage
    check("update-slot-no-room", got is None and files_in(dst2) == [] and "not enough room" in out, (got, out, files_in(dst2)))
    # a copy cut half way by a real write error (the file-size limit of the process: EFBIG after 1 MB written),
    # as a full disk would: nothing left behind, not even the temporary file, and the update goes on
    big = root("big-root", (("prefix-cccccccccccccccc.bin", 5000, 3 * 1024 * 1024),))
    dst3 = os.path.join(HOME, "cut-root")
    os.makedirs(dst3)
    code = ("import resource, signal, sys; sys.path.insert(0, sys.argv[1]); from osyr import image; "
            "signal.signal(signal.SIGXFSZ, signal.SIG_IGN); resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20)); "
            "print(repr(image.carry_llama_slot(sys.argv[2], sys.argv[3])))")
    p = subprocess.run([sys.executable, "-c", code, LIB, big, dst3], capture_output=True, text=True)
    check("update-slot-cut-copy-cleaned", p.returncode == 0 and p.stdout.strip().endswith("None")
          and "not carried over" in p.stdout and files_in(dst3) == [], (p.stdout, p.stderr[-300:], files_in(dst3)))
    # links the model's service user could put in its own folder are never followed by root
    secret = os.path.join(HOME, "root-only.txt")
    with open(secret, "w") as f:
        f.write("not to be copied")
    linked = root("linked-root")
    os.symlink(secret, os.path.join(linked, warmup.SLOTS_DIR, "prefix-dddddddddddddddd.bin"))
    dst4 = os.path.join(HOME, "linked-dst")
    os.makedirs(dst4)
    check("update-slot-file-link-ignored", image.carry_llama_slot(linked, dst4) is None and not files_in(dst4))
    dirlink = os.path.join(HOME, "dirlink-root")
    os.makedirs(os.path.join(dirlink, os.path.dirname(warmup.SLOTS_DIR)))
    os.symlink(os.path.join(src, warmup.SLOTS_DIR), os.path.join(dirlink, warmup.SLOTS_DIR))
    got, out = told(image.carry_llama_slot, dirlink, HOME)
    check("update-slot-folder-link-refused", got is None and "not carried over" in out, (got, out))
    # going back to an older slot (fresh=False): its slots folder may be a link the service made; refused
    target = os.path.join(HOME, "elsewhere")
    os.makedirs(target)
    back = os.path.join(HOME, "back-root")
    os.makedirs(os.path.join(back, os.path.dirname(warmup.SLOTS_DIR)))
    os.symlink(target, os.path.join(back, warmup.SLOTS_DIR))
    got, out = told(image.carry_llama_slot, src, back)
    check("update-slot-dst-link-refused", got is None and os.listdir(target) == [] and "not a folder" in out, (got, out))
    with open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "systemd", "system",
                           "osyr-llama.service")) as f:
        unit = f.read()
    # (the folder carried is the one systemd gives the service: DynamicUser + CacheDirectory)
    check("slots-dir-is-the-services", "DynamicUser=yes" in unit and "CacheDirectory=osyr-llama" in unit
          and warmup.SLOTS_DIR == "var/cache/private/osyr-llama/slots")


# --- osyr-chat with a pretend llama-server ----------------------------------------------------------------------

class Llama(BaseHTTPRequestHandler):
    posts = []
    saved = {}      # file name: the tokens it holds
    held = 0        # the tokens slot 0 holds

    def log_message(self, *a):
        pass

    def j(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/health":
            return self.j(200, {"status": "ok"})
        if self.path == "/props":
            return self.j(200, {"model_path": "/m/q.gguf", "build_info": "b8117-35acaa0",
                                "default_generation_settings": {"n_ctx": 16384}, "n_ctx": 16384})
        if self.path.startswith("/v1/models"):
            return self.j(200, {"data": [{"id": "local"}]})
        self.j(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        Llama.posts.append(self.path)
        if self.path == "/apply-template":
            return self.j(200, {"prompt": "<|im_start|>system\n" + "x" * 4000 + "<|im_end|>\n<|im_start|>user\n@@Q@@"})
        if self.path == "/tokenize":
            return self.j(200, {"tokens": list(range(len(body.get("content", "")) // 4))})
        if self.path.startswith("/slots/0?action=restore"):
            # (as llama-server: how many tokens came back; a file that is not there, 400)
            if body.get("filename") in Llama.saved:
                Llama.held = Llama.saved[body["filename"]]
                return self.j(200, {"n_restored": Llama.held})
            Llama.held = 0
            return self.j(400, {"error": {"code": 400, "message": "Unable to restore slot"}})
        if self.path.startswith("/slots/0?action=save"):
            Llama.saved[body.get("filename")] = Llama.held
            return self.j(200, {"n_saved": Llama.held})
        if self.path == "/completion":
            p = body.get("prompt")
            Llama.held = len(p) if isinstance(p, list) else len(p or "") // 4
            return self.j(200, {"content": ""})
        self.j(404, {})


def load_chat(port):
    os.environ["OSYR_LLAMA_PORT"] = str(port)
    loader = importlib.machinery.SourceFileLoader("osyr_chat_laptopfix", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_laptopfix", loader))
    with contextlib.redirect_stdout(io.StringIO()):
        loader.exec_module(chat)
    return chat


def log_events(chat, event):
    try:
        with open(chat.LOG) as f:
            return [json.loads(x) for x in f if json.loads(x).get("event") == event]
    except OSError:
        return []


def chat_cases():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Llama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        chat = load_chat(server.server_address[1])
        from osyr import advise
        setup = warmup.llama_setup()

        def speed(tps, **kw):
            advise.save_speed(dict({"read_tps": tps, "write_tps": 0.5, "model": "q", "when": int(time.time()),
                                    "setup": setup, "after_resume_s": None}, **kw))
        # 1. slow reading measured (the A8 after a resume; 1.0 tokens/s: this pretend prompt is 1,007 tokens, the A8's was
        # 4,758 at 1.4): the read-ahead is not started, and it says why
        speed(1.0)
        Llama.posts[:] = []
        got = chat.warm_prefix()
        check("warm-slow-skipped", got.get("outcome") == "skipped" and "/completion" not in Llama.posts
              and got.get("tokens") == 1007 and got.get("read_tps") == 1.0, (got, Llama.posts))
        ev = log_events(chat, "warm_local")
        check("warm-slow-traced", ev and ev[-1].get("outcome") == "skipped" and "over the 900 s limit" in ev[-1]["why"], ev)
        # a slow speed measured right after a resume, or for another model, is not believed: it reads (within its limit)
        speed(1.0, after_resume_s=30)
        Llama.posts[:] = []
        got = chat.warm_prefix()
        check("warm-speed-after-resume-ignored", got.get("outcome") == "saved" and got.get("read_tps") is None
              and got.get("speed") == "speed measured right after a resume", got)
        Llama.saved.clear()
        speed(1.0, model="another-model")
        got = chat.warm_prefix()
        check("warm-speed-other-model-ignored", got.get("speed") == "speed measured with another model", got)
        # 2. fast enough: read, saved, and the next time restored without reading
        Llama.saved.clear()
        speed(40)
        Llama.posts[:] = []
        got = chat.warm_prefix()
        check("warm-fast-saved", got.get("outcome") == "saved" and "/completion" in Llama.posts, (got, Llama.posts))
        Llama.posts[:] = []
        again = chat.warm_prefix()
        check("warm-restored", again.get("outcome") == "restored" and again.get("file") == got.get("file")
              and "/completion" not in Llama.posts, (again, Llama.posts))
        # 3. the bench's read-ahead has no limit: it reads even at 1.0 tokens/s
        speed(1.0)
        Llama.saved.clear()
        Llama.posts[:] = []
        got = chat.warm_prefix(limit=None)
        check("warm-no-limit-reads", got.get("outcome") == "saved" and "/completion" in Llama.posts, got)
        # 4. a fallback restores a saved state (milliseconds) but never reads the prompt
        local = {"name": "local", "local": True, "url": f"http://127.0.0.1:{server.server_address[1]}/v1"}
        chat.LOCAL_FALLBACK[0] = True
        speed(40)
        target = chat.AGENT.warmer(local, True)
        Llama.posts[:] = []
        got = target() if target else {}
        check("fallback-restores-saved", got.get("outcome") == "restored" and "/completion" not in Llama.posts,
              (got, Llama.posts))
        Llama.saved.clear()
        Llama.posts[:] = []
        got = target() if target else {}
        check("fallback-never-reads", got.get("outcome") == "skipped" and "fallback" in got.get("why", "")
              and "/slots/0?action=restore" in Llama.posts and "/completion" not in Llama.posts, (got, Llama.posts))
        # 5. 'osyr ai use local' while on a fallback: the local model is chosen now, and it is read ahead
        provider = chat.aiconf.provider
        started = []
        try:
            chat.aiconf.provider = lambda name=None: dict(local)
            sess = types.SimpleNamespace(provider=dict(local), start_warm=lambda: started.append(1))
            chat.Session.follow_active(sess)
            check("local-chosen-clears-fallback", chat.LOCAL_FALLBACK[0] is False and started == [1]
                  and getattr(chat.AGENT.warmer(local, True), "func", None) is chat.warm_prefix, (chat.LOCAL_FALLBACK, started))
        finally:
            chat.aiconf.provider = provider
            chat.LOCAL_FALLBACK[0] = False
        # 6. the wait for the remote provider at start: only on network errors, while the network may be coming up
        remote = {"name": "vps", "local": False, "url": "https://example.invalid/v1", "model": "big"}
        calls = []
        probe = chat.aiconf.probe
        saved = warmup.uptime, warmup.since_resume, warmup.since_login, warmup.REMOTE_EVERY
        try:
            warmup.REMOTE_EVERY = 0.01
            warmup.since_resume = lambda up, path=None: None
            warmup.since_login = lambda *a, **k: None
            chat.aiconf.probe = lambda p, timeout=5: (calls.append(1), (True, None, None) if len(calls) >= 3
                                                      else (False, "down", "network"))[1]
            warmup.uptime = lambda proc="/proc": 200.0
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                got = chat.wait_remote(remote, "down", "network")
            check("start-waits-for-remote", got == (True, None) and len(calls) == 3
                  and "waiting for vps" in out.getvalue() and "vps answers now" in out.getvalue(), (got, out.getvalue()))
            ev = log_events(chat, "remote_wait")
            check("start-wait-traced", ev and ev[-1].get("outcome") == "reached" and ev[-1].get("tries") == 3
                  and ev[-1].get("since") == "boot", ev)
            calls[:] = []
            with contextlib.redirect_stdout(io.StringIO()):
                got = chat.wait_remote(remote, "HTTP 401", "refused")
            check("start-refused-no-wait", got == (False, "HTTP 401") and calls == []
                  and log_events(chat, "remote_wait")[-1].get("why") == "the server refused", got)
            warmup.uptime = lambda proc="/proc": 86400.0
            warmup.since_resume = lambda up, path=None: 90.0
            calls[:] = []
            with contextlib.redirect_stdout(io.StringIO()):
                got = chat.wait_remote(remote, "down", "network")
            check("start-waits-after-resume", got == (True, None) and len(calls) == 3
                  and log_events(chat, "remote_wait")[-1].get("since") == "resume", got)
            warmup.since_resume = lambda up, path=None: 9000.0
            calls[:] = []
            with contextlib.redirect_stdout(io.StringIO()):
                got = chat.wait_remote(remote, "down", "network")
            check("long-running-no-wait", got == (False, "down") and calls == []
                  and log_events(chat, "remote_wait")[-1].get("outcome") == "not waited", got)
            # the first check at start is bounded too, whatever the name lookup does
            chat.aiconf.probe = lambda p, timeout=5: time.sleep(30)
            ct = warmup.CHECK_TIMEOUT
            warmup.CHECK_TIMEOUT = 0.3
            t0 = time.monotonic()
            got = chat.first_check(remote)
            warmup.CHECK_TIMEOUT = ct
            check("first-check-bounded", got[0] is False and got[2] == "network" and time.monotonic() - t0 < 2, got)
        finally:
            chat.aiconf.probe = probe
            warmup.uptime, warmup.since_resume, warmup.since_login, warmup.REMOTE_EVERY = saved
        # 7. dictation works during the wait: the voice pidfile is written before the first check
        with open(os.path.join(OVERLAY, "bin", "osyr-chat")) as f:
            src = f.read()
        body = src[src.index("def main():"):]
        check("voice-before-wait", body.index("voice_ready()") < body.index("first_check(provider)"))
        chat.voice_ready()
        with open(chat.voice.paths()["chat"]) as f:
            check("voice-pidfile-written", f.read() == str(os.getpid()))
        # voice_gone deletes the pidfile only while it names this chat, alive and called osyr-chat (since 242c5fa0:
        # a newer chat's pidfile is not taken away). This test process is not called osyr-chat (procname.own does
        # that in the real one), so voice.alive is told what it would see there: the pid the file names, if it is ours
        alive = chat.voice.alive

        def as_chat(pidfile, name):
            try:
                pid = int(open(pidfile).read())
            except (OSError, ValueError):
                return None
            return pid if name == "osyr-chat" and pid == os.getpid() else None
        chat.voice.alive = as_chat
        try:
            chat.voice_gone()
            check("voice-pidfile-gone", not os.path.exists(chat.voice.paths()["chat"]))
            with open(chat.voice.paths()["chat"], "w") as f:
                f.write(str(os.getppid()))   # another chat's pidfile
            chat.voice_gone()
            check("voice-pidfile-of-another-kept", os.path.exists(chat.voice.paths()["chat"]))
            os.unlink(chat.voice.paths()["chat"])
        finally:
            chat.voice.alive = alive
    finally:
        server.shutdown()


def probe_cases():
    """ai.probe: a refusal of the server is told apart from no network."""
    from osyr import ai

    class Refuse(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(int(self.path.split("/")[1]))
            self.end_headers()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Refuse)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        for code in (401, 403, 404, 502):
            got = ai.probe({"url": f"http://127.0.0.1:{port}/{code}", "name": "x"}, timeout=3)
            check(f"probe-refused {code}", got == (False, f"HTTP {code}", "refused"), got)
    finally:
        server.shutdown()
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # (a port nothing listens on: connection refused, a network error)
    got = ai.probe({"url": f"http://127.0.0.1:{port}/v1", "name": "x"}, timeout=3)
    check("probe-no-server-is-network", got[0] is False and got[2] == "network", got)
    check("reachable-format-kept", ai.reachable({"url": f"http://127.0.0.1:{port}/v1", "name": "x"})[0] is False)


def update_cases():
    """'Update the system' (10 Dec 2026): the box is not the system; OSYR is updated by the person with /update."""
    from osyr import shellguard
    for cmd in ("osyr box update", "sudo osyr update apply", "osyr update image apply"):
        g = shellguard.classify(cmd, HOME, HOME)
        check(f"shell-update-hint {cmd}", g["code"] == "USE_OSYR_TOOL" and "/update" in (g.get("hint") or ""), g)
    check("shell-other-osyr-plain", shellguard.classify("osyr net status", HOME, HOME).get("hint") is None)
    with open(os.path.join(LIB, "osyr", "box.py")) as f:
        box = f.read()
    check("box-update-hint", "hint=UPDATE_HINT" in box and "not OSYR" in shellguard.UPDATE_HINT)
    from osyr import image, update
    old = os.environ.pop("OSYR_UPDATE_ROOT", None)
    try:
        r1, r2 = update.need_root("apply"), image.need_root("apply")
    finally:
        if old is not None:
            os.environ["OSYR_UPDATE_ROOT"] = old
    check("need-root-says-slash-update", (os.geteuid() == 0) or ("/update" in r1.hint and "/update" in r2.hint),
          (r1 and r1.hint, r2 and r2.hint))


# --- the battery that is not there ------------------------------------------------------------------------------

def battery_cases():
    from osyr import power
    sysfs = os.path.join(HOME, "sys")
    old = power.SYSFS
    power.SYSFS = sysfs
    try:
        ac = os.path.join(sysfs, "class", "power_supply", "AC")
        os.makedirs(ac)
        with open(os.path.join(ac, "type"), "w") as f:
            f.write("Mains\n")
        with open(os.path.join(ac, "online"), "w") as f:
            f.write("1\n")
        r = power.show(None).as_dict()
        check("no-battery-field", r["data"]["battery"] is None and r["data"]["has_battery"] is False, r)
        check("no-battery-hint", r["hint"] == power.NO_BATTERY_HINT and "no battery" in r["hint"], r)
        check("no-battery-text", "no battery" in power.show(None).text, power.show(None).text)
        bat = os.path.join(sysfs, "class", "power_supply", "BAT0")
        os.makedirs(bat)
        for name, value in (("type", "Battery"), ("capacity", "76"), ("status", "Charging")):
            with open(os.path.join(bat, name), "w") as f:
                f.write(value + "\n")
        r = power.show(None).as_dict()
        check("battery-field", r["data"]["battery"] == {"percent": 76, "status": "Charging"}
              and r["data"]["has_battery"] is True and r["hint"] is None, r)
    finally:
        power.SYSFS = old


def firmware_cases():
    with open(os.path.join(ROOT, "external.mk")) as f:
        mk = f.read()
    check("rtl8723be-newer-firmware", "LINUX_FIRMWARE_FILES += rtlwifi/rtl8723befw_36.bin" in mk)


def batch_cases():
    """osyr-llama reads in batches of 512 (llama.conf's BATCH): a request given up stops within one batch."""
    with open(os.path.join(OVERLAY, "bin", "osyr-llama")) as f:
        script = f.read()
    check("llama-batch-512", 'batch=${BATCH:-512}' in script and '-b "$batch" -ub "$batch"' in script)
    # BATCH from llama.conf: a number from 32 to 8192, anything else is 512 and said in the journal
    a = script.index("batch=${BATCH:-512}")
    b = script.index("\nfi\n", a) + 4
    snippet = script[a:b] + 'echo "$batch"\n'
    for value, want in (("", "512"), ("1024", "1024"), ("abc", "512"), ("0", "512"), ("99999", "512"),
                        ("-b", "512"), ("2048 --x", "512"), ("99999999999999999999999", "512")):
        p = subprocess.run(["/bin/sh", "-c", snippet], capture_output=True, text=True, env=dict(os.environ, BATCH=value))
        said = "not a number" in p.stderr
        check(f"llama-batch-validated {value!r}", p.stdout.strip() == want and said == (want == "512" and value != ""),
              (p.stdout, p.stderr))


def main():
    plan_cases()
    wait_cases()
    speed_cases()
    probe_cases()
    update_cases()
    slot_cases()
    chat_cases()
    battery_cases()
    firmware_cases()
    batch_cases()
    print(f"laptopfix cases: {len(names) - len(failed)}/{len(names)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
