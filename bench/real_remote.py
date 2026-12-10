#!/usr/bin/env python3
"""The laptop's side of bench/real.py: one benchmark variant on a real machine.

    real_remote.py state      prints the machine as it stands (JSON)
    real_remote.py run        reads a job (JSON) on its input, prints the result (JSON)
    real_remote.py restore    reads settings (JSON) on its input and puts them back
    real_remote.py warm       the local model's fixed prompt processed and saved, as osyr-chat
                              does when it opens, without its time limit (see warm())

bench/real.py copies this file and bench/driver.py to one folder of the machine
(~/bench-real) and runs it there over ssh, as the user of the graphical session.
A run does everything on the machine itself, so that a connection that drops
does not leave it half way: it notes the settings as they are, sets the ones the
variant starts from, photographs the machine, holds the conversation with the
real osyr-chat (bench/driver.py types the turns and answers the questions, as in
a session), photographs it again and puts every setting back.

The photograph has the shape bench/verify.py reads from the pretend machine:
"machine" is what the doubles' state file holds (tests/doubles/laptop.json),
written from what 'osyr --json' answers here; "sys" is the real /sys, only the
files that stand still (backlight and power supply); "home" is the folder
'home' beside this file, not the user's own. What the conversation writes (the
chat, the shell's log, what it is asked to remember) goes under 'runs/' beside
this file too: nothing of the user's is read or written.

Only the standard library of the image's Python. Nothing here needs root.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SETTINGS = ("brightness", "volume", "muted", "mic_volume", "mic_muted", "bt")


def session_env():
    """What a program needs to reach the graphical session from an ssh login."""
    run = f"/run/user/{os.getuid()}"
    os.environ.setdefault("XDG_RUNTIME_DIR", run)
    os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={run}/bus")
    os.environ.setdefault("WAYLAND_DISPLAY", "wayland-1")
    socks = sorted(glob.glob(f"{run}/sway-ipc.*"))
    if socks:
        os.environ.setdefault("SWAYSOCK", socks[0])


def osyr(*args, timeout=40):
    """The whole answer of 'osyr --json ARGS', or one that says it did not answer."""
    try:
        p = subprocess.run(["osyr", "--json", *args], capture_output=True, text=True, timeout=timeout)
        return json.loads(p.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "code": "NO_ANSWER", "data": {"error": str(e)[:200]}}


def data(*args):
    return osyr(*args).get("data") or {}


# --- the photograph -----------------------------------------------------------------------

def sysfs():
    out = {}
    for pattern in ("class/backlight/*/type", "class/backlight/*/max_brightness", "class/backlight/*/brightness",
                    "class/power_supply/*/type", "class/power_supply/*/online", "class/power_supply/*/status",
                    "class/power_supply/*/capacity"):
        for path in sorted(glob.glob("/sys/" + pattern)):
            try:
                with open(path) as f:
                    out[path[len("/sys/"):]] = f.read().strip()
            except OSError:
                pass
    return out


def machine():
    """The real hardware in the shape of the doubles' state (tests/doubles/laptop.json). Left out:
    what moves by itself (signal strengths, PipeWire's numbers for the devices)."""
    m = {}
    a = data("audio", "status")

    def side(key, listed):
        s = a.get(key)
        if not s:
            return None
        default = next((d for d in a.get(listed, []) if d.get("default")), {})
        return {"device": default.get("name") or s.get("device"), "volume": s.get("volume", 0) / 100,
                "muted": bool(s.get("muted"))}
    m["audio"] = {"running": bool(a.get("output") or a.get("outputs")),
                  "output": side("output", "outputs"), "input": side("input", "inputs"),
                  "outputs": [{"name": d.get("name"), "description": d.get("description")} for d in a.get("outputs", [])],
                  "inputs": [{"name": d.get("name"), "description": d.get("description")} for d in a.get("inputs", [])]}
    n = data("net", "status")
    m["wired"] = []
    for i in n.get("interfaces", []):
        ipv4 = (i.get("ipv4") or [""])[0].split("/")[0] or None
        if i.get("type") == "wifi":
            m["wifi"] = {"present": True, "device": i.get("name"), "mac": i.get("mac"),
                         "powered": bool(i.get("powered")),
                         "connected": i.get("ssid") if i.get("wifi_state") == "connected" else None, "ipv4": ipv4}
        else:
            m["wired"].append({"name": i.get("name"), "mac": i.get("mac"), "cable": i.get("state") == "up",
                               "ipv4": ipv4})
    b = osyr("bt", "status")
    if "powered" in (b.get("data") or {}):
        m["bt"] = {"present": True, "powered": bool(b["data"]["powered"]),
                   "devices": [{"address": d.get("address"), "name": d.get("name"), "icon": d.get("type"),
                                "paired": bool(d.get("paired")), "trusted": bool(d.get("trusted")),
                                "connected": bool(d.get("connected"))} for d in b["data"].get("devices", [])]}
    else:
        m["bt"] = {"present": False}
    m["displays"] = []
    for d in data("ui", "display", "list").get("displays", []):
        mode = re.fullmatch(r"(\d+)x(\d+)@([\d.]+)Hz", d.get("mode") or "")
        pos = d.get("position") or [None, None]
        m["displays"].append({"name": d.get("name"), "active": bool(d.get("enabled")), "scale": d.get("scale"),
                              "x": pos[0], "y": pos[1], "modes": d.get("modes", []),
                              "current_mode": {"width": int(mode.group(1)), "height": int(mode.group(2)),
                                               "refresh": round(float(mode.group(3)) * 1000)} if mode else {}})
    return m


def photo():
    import driver
    items = data("memory", "list").get("items", [])
    return {"home": driver.tree(os.path.join(HERE, "home")), "files": {}, "sys": sysfs(), "machine": machine(),
            "memory": [i.get("text", "") for i in items], "disks": {}, "drives": {}, "jobs": [], "now": time.time()}


# --- the settings a variant may start from, and that are put back ---------------------------

def settings(shot):
    """{"brightness", "volume", "muted", "mic_volume", "mic_muted", "bt"} of a photograph, plus what is
    only looked at: "brightness_raw" and "wifi". A setting the machine does not have is left out."""
    out, sysf, m = {}, shot.get("sys", {}), shot.get("machine", {})
    for key, value in sysf.items():
        top = sysf.get(key[:-len("brightness")] + "max_brightness")
        if key.startswith("class/backlight/") and key.endswith("/brightness") and top and int(top):
            out["brightness"], out["brightness_raw"] = round(int(value) * 100 / int(top)), int(value)
    for side, name in (("output", ""), ("input", "mic_")):
        s = m.get("audio", {}).get(side)
        if s:
            out[name + "volume"], out[name + "muted"] = round(s["volume"] * 100), bool(s["muted"])
    if m.get("bt", {}).get("present"):
        out["bt"] = bool(m["bt"].get("powered"))
    out["wifi"] = m.get("wifi", {}).get("connected")
    return out


def apply(want, have):
    """Sets every setting of 'want' that differs from 'have'. Returns the commands that failed."""
    failed = []

    def do(*args):
        r = osyr(*args)
        if not r.get("ok"):
            failed.append(f"osyr {' '.join(args)}: {r.get('code')}")
    if "brightness" in want and want["brightness"] != have.get("brightness"):
        do("ui", "brightness", str(want["brightness"]))
    for mic, name in ((False, ""), (True, "mic_")):
        flag = ["--mic"] if mic else []
        if name + "volume" in want and want[name + "volume"] != have.get(name + "volume"):
            do("audio", "volume", str(want[name + "volume"]), *flag)
        if name + "muted" in want:      # always said: setting a volume may change it
            do("audio", "mute", "on" if want[name + "muted"] else "off", *flag)
    if "bt" in want and want["bt"] != have.get("bt"):
        do("bt", "on" if want["bt"] else "off")
    return failed


def put_back(start):
    """Every setting as it was in 'start'. Returns (the settings now, what could not be put back)."""
    wrong = []
    for attempt in range(3):
        now = settings(photo())
        wrong = [k for k in SETTINGS if k in start and now.get(k) != start[k]]
        if not wrong:
            break
        apply({k: start[k] for k in SETTINGS if k in start}, now)
        time.sleep(1)
    else:
        now = settings(photo())
        wrong = [k for k in SETTINGS if k in start and now.get(k) != start[k]]
    return now, wrong


# --- one variant ----------------------------------------------------------------------------

def conversation(folder):
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
        with open(os.path.join(folder, names[-1])) as f:
            return json.load(f)
    except (OSError, ValueError, IndexError):
        return []


def conversation_result(work):
    """The result a run left in its folder, if it held a conversation."""
    try:
        with open(os.path.join(work, "result.json")) as f:
            old = json.load(f)
    except (OSError, ValueError):
        return None
    return old if old.get("messages") or old.get("terminal") else None


def work_name(label, variant_id, run=0):
    """runs/LABEL/VARIANT-runN (the same as bench/real.py's work_name: this file runs alone on the machine)."""
    return os.path.join(re.sub(r"[^\w.-]", "-", label or "default"), re.sub(r"[^\w.-]", "-", f"{variant_id}-run{run}"))


def run(job):
    import driver
    variant = job["variant"]
    work = os.path.join(HERE, "runs", work_name(job.get("label"), variant["id"], job.get("run", 0)))
    # A conversation that ended here while nobody was listening (the connection dropped, or the
    # caller stopped) counts: its result is given, not made again. Only under the same label: the folder
    # is the label's (10 Dec 2026: a new label took the results of 1 Dec, kept per variant)
    old = conversation_result(work)
    if old is not None:
        old["reused"] = True
        return old
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)  # (with the label's folder)
    os.makedirs(os.path.join(HERE, "home"), exist_ok=True)
    # What the conversation writes by itself stays in this folder, as osyr-chat and osyr read these
    os.environ.update(XDG_DATA_HOME=os.path.join(work, "data"), XDG_STATE_HOME=os.path.join(work, "state"),
                      OSYR_TEMPERATURE="0", OSYR_SEED=str(job.get("run", 0) + 1),
                      OSYR_SHELL=str(job.get("shell", 1)), OSYR_WRITE=str(job.get("write", 0)))
    start = settings(photo())
    result = {"id": variant["id"], "finished": False, "messages": [], "asked": [], "before": {}, "after": {},
              "start": start}
    try:
        if not start.get("wifi"):
            raise RuntimeError("the wifi is not connected: nothing is run")
        failed = apply(job.get("baseline", {}), start)
        time.sleep(1)
        before = photo()
        got = settings(before)
        off = {k: (v, got.get(k)) for k, v in job.get("baseline", {}).items() if got.get(k) != v}
        if failed or off:
            raise RuntimeError(f"the starting state could not be set: {failed or off}")
        t0 = time.time()
        # (no password is ever typed to sudo on a real machine: an empty line is a "no")
        finished, terminal, asked = driver.converse(variant["turns"], float(job.get("timeout", 300)), "")
        result.update(finished=finished, seconds=round(time.time() - t0, 1), asked=asked,
                      messages=conversation(os.path.join(work, "data", "osyr", "chats")), before=before,
                      terminal=terminal[-6000:])
        time.sleep(1)
        result["after"] = photo()
    except Exception as e:      # the settings are put back whatever happened
        result["error"] = f"{type(e).__name__}: {e}"
    finally:
        result["end"], result["not_restored"] = put_back(start)
    with open(os.path.join(work, "result.json"), "w") as f:
        json.dump(result, f, ensure_ascii=False)
    return result


def warm():
    """The local model's fixed prompt, processed and saved the way osyr-chat does it when it opens
    (warm_prefix), only without its five-minute limit (warm_prefix(limit=None)). On a slow computer (the 2014 laptop: about
    12 minutes) that limit is always passed, nothing is saved, and every new conversation starts by
    processing the whole fixed prompt again, which with the first message passes the chat's own
    limit of ten minutes now and then ("ERROR: timed out"). Saved once, every chat restores it.
    Returns whether it is saved now."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat", "/usr/bin/osyr-chat")
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    import inspect
    if "limit" not in inspect.signature(chat.warm_prefix).parameters:
        return warm_older_image(chat)
    # (its own decision: without a limit it always reads it; the file's name and the outcome are its own)
    got = chat.warm_prefix(limit=None)
    return {"saved": got.get("outcome") in ("saved", "restored"), "file": got.get("file"),
            "outcome": got.get("outcome"), "error": got.get("error") or got.get("why"), "seconds": got.get("seconds")}


def warm_older_image(chat):
    """The same on an image whose warm_prefix has no limit to give (v0.51.0 and before) and names its file otherwise."""
    post = chat.local_post
    chat.local_post = lambda path, body, timeout=300: post(path, body, timeout=max(timeout, 3600))
    t0 = time.time()
    chat.warm_prefix()
    # saved if it can be restored now (it takes milliseconds)
    try:
        props = json.load(chat.urllib.request.urlopen(chat.BASE + "/props", timeout=5))
        pr = post("/apply-template", {"messages": [{"role": "system", "content": chat.system_prompt()},
                                                    {"role": "user", "content": "@@Q@@"}],
                                       "tools": chat.tools_now(), "chat_template_kwargs": {"enable_thinking": False}})
        prefix = pr["prompt"][:pr["prompt"].index("@@Q@@")]
        prefix = prefix[:prefix.rindex("<|im_start|>user")]
        name = "prefix-" + chat.hashlib.sha256((os.path.basename(props.get("model_path") or "") + "\0" + prefix)
                                              .encode()).hexdigest()[:16] + ".bin"
        post("/slots/0?action=restore", {"filename": name}, timeout=60)
        return {"saved": True, "file": name, "seconds": round(time.time() - t0, 1)}
    except Exception as e:      # noqa: BLE001 (whatever it was, it is not saved)
        return {"saved": False, "error": f"{type(e).__name__}: {e}"[:300], "seconds": round(time.time() - t0, 1)}


def stop(*_):
    raise KeyboardInterrupt


def main():
    session_env()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)      # the connection may drop: the run goes on and puts things back
    signal.signal(signal.SIGTERM, stop)
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    # never the user's own data: what osyr keeps (what it was asked to remember, the chats) is read
    # and written under this folder, also when only the state is asked for
    os.environ.update(XDG_DATA_HOME=os.path.join(HERE, "data"), XDG_STATE_HOME=os.path.join(HERE, "state"))
    if os.environ.get("OSYR_REAL_LOCAL") == "1":
        # the machine's own model, whatever provider its agent is set to: osyr and osyr-chat are given
        # an empty settings folder here (no provider: the local one). The user's settings are not changed
        os.environ["XDG_CONFIG_HOME"] = os.path.join(HERE, "config")
        os.makedirs(os.environ["XDG_CONFIG_HOME"], exist_ok=True)
    if what == "state":
        shot = photo()
        out = {"photo": shot, "settings": settings(shot), "ai": data("ai", "status"),
               "power": data("sys", "power"), "thermal": data("sys", "thermal")}
    elif what in ("run", "restore", "warm"):
        # One at a time: a run whose caller went away goes on here and puts its own settings
        # back; a 'restore' sent meanwhile waits for it instead of changing the machine under
        # a conversation (it happened once: the brightness jumped back during one)
        with open(os.path.join(HERE, "lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if what == "run":
                out = run(json.load(sys.stdin))
            elif what == "warm":
                out = warm()
            else:
                now, wrong = put_back(json.load(sys.stdin))
                out = {"end": now, "not_restored": wrong}
    else:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(json.dumps(out, ensure_ascii=False))
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
