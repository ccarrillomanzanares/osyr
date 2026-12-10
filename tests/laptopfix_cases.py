#!/usr/bin/env python3
"""OSYR — cases for what the owner's laptop showed on 10 Dec 2026 (docs/TRAINING-LOG.md, 10 Dec; MILESTONE-0).

1. At boot the remote provider did not answer (the wifi was still connecting): the chat fell back to the local
   model at once and read its 4,758-token fixed prompt ahead with a 300 s limit it could never meet (1.4 tokens/s),
   and llama-server went on to the end of its batch after the chat gave up. Now: the chat waits for the remote
   provider while the computer has just started (osyr/warmup.py, wait_remote), a fallback never reads ahead,
   a read-ahead that cannot finish within its limit is not started, its saved state is named by model, llama.cpp
   build and prompt, and an image update carries it to the new system (osyr/image.py, carry_llama_slot).
2. 'osyr sys power' on a computer without a battery says so in a field and a hint (read-battery#0 on the laptop
   answered "the level isn't shown").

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
    check("plan-a8-after-resume-skips", not go and need == 3399 and "over the 300 s limit" in why, (go, need, why))
    check("plan-a8-best-speed-skips", warmup.plan(4758, 3.2)[0] is False, warmup.plan(4758, 3.2))
    check("plan-fast-goes", warmup.plan(4758, 30)[:2] == (True, 159), warmup.plan(4758, 30))
    # 4758 / 17 = 280 s: under the limit, but not with the margin (a request that would just miss it)
    check("plan-margin", warmup.plan(4758, 17)[0] is False, warmup.plan(4758, 17))
    check("plan-unmeasured-goes", warmup.plan(4758, None) == (True, None, "speed not measured"))
    check("plan-no-limit-goes", warmup.plan(4758, 1.4, None) == (True, None, "no limit"))


def wait_cases():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s
    answers = iter([(False, "Name or service not known")] * 3 + [(True, None)])
    got = warmup.wait_remote(lambda: next(answers), wait=120, every=5, sleep=sleep, clock=lambda: now[0])
    check("wait-reached", got == (True, None, 4, 15.0) and slept == [5, 5, 5], (got, slept))
    now[0], slept[:] = 0.0, []
    got = warmup.wait_remote(lambda: (False, "timed out"), wait=12, every=5, sleep=sleep, clock=lambda: now[0])
    check("wait-gives-up-at-its-limit", got == (False, "timed out", 4, 12.0) and slept == [5, 5, 2], (got, slept))

    def ctrl_c(_s):
        raise KeyboardInterrupt
    got = warmup.wait_remote(lambda: (False, "x"), wait=120, every=5, sleep=ctrl_c, clock=lambda: 0.0)
    check("wait-ctrl-c-falls-back", got[:2] == (False, "stopped by the user"), got)
    check("network-starting", warmup.network_starting(60) and not warmup.network_starting(3600))
    proc = os.path.join(HOME, "proc")
    os.makedirs(proc, exist_ok=True)
    with open(os.path.join(proc, "uptime"), "w") as f:
        f.write("271.43 900.10\n")
    check("uptime-read", warmup.uptime(proc) == 271.43 and warmup.uptime(os.path.join(HOME, "none")) is None)
    langs = ("en", "es", "fr", "ca", "de", "it", "pt")
    check("wait-text-seven-languages", all(k in warmup.WAITING and k in warmup.REACHED for k in langs)
          and len({warmup.said(warmup.WAITING, k, name="vps", secs=120) for k in langs}) == 7
          and warmup.said(warmup.WAITING, "xx", name="vps", secs=1).startswith("The network"))


def slot_cases():
    a = warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000000, "b8117-35acaa0", "<|im_start|>system\nX")
    check("slot-name-shape", a.startswith("prefix-") and a.endswith(".bin") and len(a) == 27, a)
    others = [warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000000, "b9000-1", "<|im_start|>system\nX"),
              warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000001, "b8117-35acaa0", "<|im_start|>system\nX"),
              warmup.slot_name("Qwen3.5-4B-Q4_K_M.gguf", 2740000000, "b8117-35acaa0", "<|im_start|>system\nY")]
    check("slot-name-keyed-by-build-size-prompt", a not in others and len(set(others)) == 3, others)

    from osyr import image
    src, dst = os.path.join(HOME, "old-root"), os.path.join(HOME, "new-root")
    folder = os.path.join(src, warmup.SLOTS_DIR)
    os.makedirs(folder)
    # the newest prefix file goes (not an older one, nor a file of another kind even if newer)
    for n, when in (("prefix-aaaaaaaaaaaaaaaa.bin", 5000), ("prefix-bbbbbbbbbbbbbbbb.bin", 1000), ("other.bin", 9000)):
        p = os.path.join(folder, n)
        with open(p, "w") as f:
            f.write(n)
        os.utime(p, (when, when))
    got = image.carry_llama_slot(src, dst)
    there = sorted(os.listdir(os.path.join(dst, warmup.SLOTS_DIR)))
    private = os.path.join(dst, "var", "cache", "private")
    check("update-carries-newest-slot", got == "prefix-aaaaaaaaaaaaaaaa.bin" and there == [got], (got, there))
    check("update-slot-private-0700", os.stat(private).st_mode & 0o777 == 0o700, oct(os.stat(private).st_mode))
    check("update-nothing-to-carry", image.carry_llama_slot(os.path.join(HOME, "empty-root"), dst) is None)
    # a failure is told and the update goes on
    blocked = os.path.join(HOME, "blocked-root")
    os.makedirs(os.path.join(blocked, "var", "cache"))
    with open(os.path.join(blocked, "var", "cache", "private"), "w") as f:
        f.write("a file where a folder goes")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = image.carry_llama_slot(src, blocked)
    check("update-slot-failure-told", got is None and "not carried over" in out.getvalue(), out.getvalue())
    with open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "systemd", "system",
                           "osyr-llama.service")) as f:
        unit = f.read()
    # (the folder carried is the one systemd gives the service: DynamicUser + CacheDirectory)
    check("slots-dir-is-the-services", "DynamicUser=yes" in unit and "CacheDirectory=osyr-llama" in unit
          and warmup.SLOTS_DIR == "var/cache/private/osyr-llama/slots")


# --- osyr-chat with a pretend llama-server ----------------------------------------------------------------------

class Llama(BaseHTTPRequestHandler):
    posts = []
    saved = set()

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
            return self.j(200, {}) if body.get("filename") in Llama.saved else self.j(404, {"error": "no"})
        if self.path.startswith("/slots/0?action=save"):
            Llama.saved.add(body.get("filename"))
            return self.j(200, {})
        if self.path == "/completion":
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
        # 1. slow reading measured (the A8 after a resume): the read-ahead is not started, and it says why
        advise.save_speed({"read_tps": 1.4, "write_tps": 0.5, "model": "q", "when": int(time.time())})
        Llama.posts[:] = []
        got = chat.warm_prefix()
        check("warm-slow-skipped", got.get("outcome") == "skipped" and "/completion" not in Llama.posts
              and got.get("tokens") == 1007 and got.get("read_tps") == 1.4, (got, Llama.posts))
        ev = log_events(chat, "warm_local")
        check("warm-slow-traced", ev and ev[-1].get("outcome") == "skipped" and "over the 300 s limit" in ev[-1]["why"], ev)
        # 2. fast enough: read, saved, and the next time restored without reading
        advise.save_speed({"read_tps": 40, "write_tps": 10, "model": "q", "when": int(time.time())})
        Llama.posts[:] = []
        got = chat.warm_prefix()
        check("warm-fast-saved", got.get("outcome") == "saved" and "/completion" in Llama.posts, (got, Llama.posts))
        Llama.posts[:] = []
        again = chat.warm_prefix()
        check("warm-restored", again.get("outcome") == "restored" and again.get("file") == got.get("file")
              and "/completion" not in Llama.posts, (again, Llama.posts))
        # 3. the bench's read-ahead has no limit: it reads even at 1.4 tokens/s
        advise.save_speed({"read_tps": 1.4, "write_tps": 0.5, "model": "q", "when": int(time.time())})
        Llama.saved.clear()
        Llama.posts[:] = []
        got = chat.warm_prefix(limit=None)
        check("warm-no-limit-reads", got.get("outcome") == "saved" and "/completion" in Llama.posts, got)
        # 4. a fallback to the local model never reads ahead; choosing the local model does
        local = {"name": "local", "local": True, "url": f"http://127.0.0.1:{server.server_address[1]}/v1"}
        chat.LOCAL_FALLBACK[0] = True
        check("fallback-no-warm", chat.AGENT.warmer(local, True) is None)
        check("fallback-no-warm-traced", "fallback" in (log_events(chat, "warm_local")[-1].get("why") or ""))
        chat.LOCAL_FALLBACK[0] = False
        check("local-chosen-warms", chat.AGENT.warmer(local, True) is chat.warm_prefix)
        # 5. the wait for the remote provider at start: only while the computer has just started
        remote = {"name": "vps", "local": False, "url": "https://example.invalid/v1", "model": "big"}
        calls = []
        reach = chat.aiconf.reachable
        uptime = warmup.uptime
        every = warmup.REMOTE_EVERY
        try:
            warmup.REMOTE_EVERY = 0.01
            chat.aiconf.reachable = lambda p: (calls.append(1), (len(calls) >= 3, None if len(calls) >= 3 else "down"))[1]
            warmup.uptime = lambda proc="/proc": 200.0
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                got = chat.wait_remote(remote, "down")
            check("start-waits-for-remote", got == (True, None) and len(calls) == 3
                  and "waiting for vps" in out.getvalue() and "vps answers now" in out.getvalue(), (got, out.getvalue()))
            ev = log_events(chat, "remote_wait")
            check("start-wait-traced", ev and ev[-1].get("outcome") == "reached" and ev[-1].get("tries") == 3, ev)
            calls[:] = []
            warmup.uptime = lambda proc="/proc": 86400.0
            with contextlib.redirect_stdout(io.StringIO()):
                got = chat.wait_remote(remote, "down")
            check("long-running-no-wait", got == (False, "down") and calls == []
                  and log_events(chat, "remote_wait")[-1].get("outcome") == "not waited", got)
        finally:
            chat.aiconf.reachable, warmup.uptime, warmup.REMOTE_EVERY = reach, uptime, every
    finally:
        server.shutdown()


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


def main():
    plan_cases()
    wait_cases()
    slot_cases()
    chat_cases()
    battery_cases()
    firmware_cases()
    batch_cases()
    print(f"laptopfix cases: {len(names) - len(failed)}/{len(names)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
