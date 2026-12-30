#!/usr/bin/env python3
"""OSYR — accessibility (osyr/a11y.py, docs/ACCESSIBILITY-PLAN.md): the settings read strictly, the zoom on
each screen's own scale, sway's file built only from fixed text and numbers, foot's options only when foot
takes them, which window is read, and what is read going to the voice and never into the answer or the trace.

Usage: tests/a11y_cases.py     prints the cases that fail; exit code 1 if any.
Nothing reaches sway, wtype or a voice: each is replaced by a recorder, in a temporary home.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import nolock  # noqa: E402  (the lock check is this suite's own)
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time
import types

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-a11y-"))
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, ".state"),
                  XDG_RUNTIME_DIR=os.path.join(HOME, "run"), LANG="es_ES.UTF-8")
os.environ.pop("SWAYSOCK", None)
os.environ.pop("OSYR_CHAT_SESSION", None)
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
nolock.pgrep_stand_in(os.path.join(HOME, "lockbin"))
os.environ["PATH"] = os.path.join(HOME, "lockbin") + os.pathsep + os.environ["PATH"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
TAKE = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-a11y-take")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
sys.path.insert(0, os.path.join(ROOT, "bench"))
from osyr import a11y, cli, display, drive, voice  # noqa: E402

FAILED = []
TOTAL = 0
SECRET = "Saldo de la cuenta 4521: 1.234,56 euros"


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def write_conf(obj):
    os.makedirs(os.path.dirname(a11y.conf_path()), exist_ok=True)
    with open(a11y.conf_path(), "w") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj))


def settings():
    write_conf({"zoom": 9, "contrast": "yes", "font": 400})
    check("load-out-of-range", a11y.load() == a11y.DEFAULTS, a11y.load())
    write_conf("not json")
    check("load-broken", a11y.load() == a11y.DEFAULTS, a11y.load())
    write_conf({"zoom": 1.5, "contrast": True, "font": 14, "other": "x"})
    check("load-good", a11y.load() == {"zoom": 1.5, "contrast": True, "font": 14}, a11y.load())
    write_conf({"font": True})
    check("load-font-bool", a11y.load()["font"] == 11, a11y.load())
    os.unlink(a11y.conf_path())
    steps = [a11y.next_zoom(1.0, "in"), a11y.next_zoom(1.25, "in"), a11y.next_zoom(3.0, "in"), a11y.next_zoom(1.0, "out"),
             a11y.next_zoom(2.0, "reset"), a11y.next_zoom(1, "150%"), a11y.next_zoom(1, "2"), a11y.next_zoom(1.3, "in")]
    check("zoom-steps", steps == [1.25, 1.5, 3.0, 1.0, 1.0, 1.5, 2.0, 1.5], steps)
    for bad in ("7", "0.5", "big", "nan", "-1"):
        try:
            a11y.next_zoom(1, bad)
            check(f"zoom-refused-{bad}", False, "accepted")
        except ValueError:
            pass


def sway_file():
    st = dict(a11y.DEFAULTS)
    check("sway-nothing-by-default", a11y.sway_text(st) == "")
    st.update(contrast=True, font=15)
    text = a11y.sway_text(st)
    check("sway-contrast", "client.focused          #ffff00" in text and "bar osyr {" in text and "pixel 3" in text, text)
    # (the bar's and titles' font is the look's: Inter at 10 in the default look, so 15/11 of it; osyr/theme.py)
    check("sway-font", "font pango:Inter 14" in text and "bar osyr font pango:Inter 14" in text, text)
    body = "".join(l for l in text.splitlines(True) if not l.startswith("#"))
    check("sway-no-exec", "exec" not in body and ";" not in body and "," not in body, body)
    check("sway-written", a11y.write_sway(st) and open(a11y.sway_conf_path()).read() == text)
    check("sway-same-not-written", a11y.write_sway(st) is False)
    check("sway-removed", a11y.write_sway(dict(a11y.DEFAULTS)) and not os.path.exists(a11y.sway_conf_path()))
    # the theme's bar is the one this file changes (not a second bar)
    theme = open(os.path.join(OVERLAY, "etc", "osyr", "theme", "sway.conf")).read()
    check("theme-bar-id", "    id osyr\n" in theme, "the bar has no id")


# The default look's terminal font at size 14: JetBrains Mono, DejaVu Sans Mono after it (osyr/theme.py foot_font)
FONT14 = "JetBrains Mono:size=14,DejaVu Sans Mono:size=14"


def foot():
    check("foot-plain", a11y.foot_command(dict(a11y.DEFAULTS)) == ["foot", "-c", a11y.FOOT_INI])
    real = subprocess.run
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return types.SimpleNamespace(returncode=0 if "font=" + FONT14 in cmd else 1)
    subprocess.run = fake
    try:
        a11y._CHECKED.clear()
        c = a11y.foot_command({"zoom": 1, "contrast": True, "font": 14})
        check("foot-options", c == ["foot", "-c", a11y.FOOT_INI, "-o", "initial-color-theme=light", "-o",
                                    "font=" + FONT14] and seen and seen[0][:2] == ["foot", "-C"], (c, seen))
        a11y._CHECKED.clear()
        c = a11y.foot_command({"zoom": 1, "contrast": True, "font": 11})
        check("foot-refused-plain", c == ["foot", "-c", a11y.FOOT_INI], c)
    finally:
        subprocess.run = real
        a11y._CHECKED.clear()
    ini = open(os.path.join(OVERLAY, "etc", "xdg", "foot", "foot.ini")).read()
    check("foot-ini", "[colors-light]" in ini and f"pipe-visible=[/usr/lib/osyr/osyr-a11y-take] {a11y.KEY}" in ini)
    conf = open(os.path.join(OVERLAY, "etc", "sway", "config")).read()
    check("sway-keys", all(k in conf for k in ("bindsym --locked $mod+r exec osyr a11y read", "bindsym $mod+Escape exec osyr a11y stop",
                                                "exec_always osyr a11y apply", "set $term osyr-term")))


def zoom():
    outs = [{"name": "eDP-1", "enabled": True, "scale": 1.0}, {"name": "HDMI-A-1", "enabled": True, "scale": 2.0},
            {"name": "DP-1", "enabled": False, "scale": 1.0}]
    sent = []
    real = display.outputs, display.swaymsg
    display.outputs = lambda: [dict(o) for o in outs]

    frozen = [False]

    def swaymsg(*args):
        if args[:2] == ("-t", "get_outputs"):      # (osyr/outputset.py looks at the scales again after a change)
            return True, json.dumps([{"name": o["name"], "active": o["enabled"], "scale": o["scale"], "power": True,
                                      "make": "M", "model": o["name"], "serial": ""} for o in outs])
        if args[:2] == ("-t", "get_workspaces"):
            return True, "[]"
        sent.append(list(args))
        if args[0] == "output" and args[2] == "scale" and not frozen[0]:
            next(o for o in outs if o["name"] == args[1])["scale"] = float(args[3])
        return True, ""
    display.swaymsg = swaymsg
    from osyr import outputset
    outputset.SLEEP = lambda t: None
    try:
        a11y.apply_zoom(1.5)
        check("zoom-each-base", sent == [["output", "eDP-1", "scale", "1.5"], ["output", "HDMI-A-1", "scale", "3"]], sent)
        sent.clear()
        outs[1]["scale"] = 3.0
        a11y.apply_zoom(2.0)  # from the recorded bases, not from the zoomed scales
        check("zoom-absolute", sent == [["output", "eDP-1", "scale", "2"], ["output", "HDMI-A-1", "scale", "4"]], sent)
        sent.clear()
        write_conf({"zoom": 2.0})
        a11y.base_changed("eDP-1", 1.25)
        check("zoom-new-base", sent == [["output", "eDP-1", "scale", "2.5"]] and a11y.load_bases()["eDP-1"] == 1.25,
              (sent, a11y.load_bases()))
        # sway says yes and the scale does not change (22 Dec 2026, the radeon laptop): the zoom says so
        frozen[0] = True
        sent.clear()
        got = a11y.apply_zoom(1.0)
        check("zoom-not-changed", got == "NOT_CHANGED" and sent.count(["output", "eDP-1", "power", "off"]) == 1
              and sent[-1] == ["output", "eDP-1", "power", "on"], (got, sent))
        frozen[0] = False
    finally:
        display.outputs, display.swaymsg = real
        os.unlink(a11y.conf_path())


def window(i, pid, app_id="foot", focused=False):
    return {"id": i, "type": "con", "pid": pid, "app_id": app_id, "focused": focused, "nodes": [], "floating_nodes": [],
            "rect": {"x": 0, "y": 0, "width": 800, "height": 600}}


def tree(focus_order, focused_id):
    wins = {10: window(10, 100), 11: window(11, 110, "falken-view"), 12: window(12, 120, "falken-browser.t1")}
    for i, w in wins.items():
        w["focused"] = i == focused_id
    ws = {"id": 5, "type": "workspace", "nodes": [wins[10], wins[11]], "floating_nodes": [wins[12]], "focus": focus_order}
    other = {"id": 6, "type": "workspace", "nodes": [window(13, 130)], "floating_nodes": [], "focus": [13]}
    return {"id": 1, "type": "root", "nodes": [
        {"id": 2, "type": "output", "name": "__i3", "nodes": [], "focus": []},
        {"id": 3, "type": "output", "name": "eDP-1", "nodes": [ws, other], "focus": [5, 6]}], "focus": [3]}


def choosing():
    chat = {100, 99}
    t = tree([10, 12, 11], 10)
    win, foc = a11y.choose(t, True, chat)
    check("choose-beside-chat", win["id"] == 12 and foc["id"] == 10, (win and win["id"]))
    win, _ = a11y.choose(t, False, chat)
    check("choose-key-focused", win["id"] == 10)
    t = tree([11, 10, 12], 11)
    win, _ = a11y.choose(t, True, chat)
    check("choose-focused-not-chat", win["id"] == 11)
    alone = {"id": 1, "type": "root", "nodes": [{"id": 3, "type": "output", "name": "eDP-1", "focus": [5], "nodes": [
        {"id": 5, "type": "workspace", "focus": [10], "nodes": [window(10, 100, focused=True)], "floating_nodes": []}]}]}
    win, _ = a11y.choose(alone, True, chat)
    check("choose-chat-alone", win["id"] == 10)
    kinds = [a11y.kind(window(1, 0, a)) for a in ("foot", "falken-view", "falken-browser.t3", "org.gnome.Gedit")]
    check("kinds", kinds == ["terminal", "terminal", "browser", "picture"], kinds)


def hidden():
    """A window read as a picture (OSYR Browser's, any program's): never while the screen is not to be pictured (a
    password shown, a page the vault filled). Neither the reading asked for nor the one that runs after it."""
    from osyr import look
    from osyr.passwords import onscreen
    ran, said = [], []
    browser = {"id": 1, "type": "root", "focus": [3], "nodes": [{"id": 3, "type": "output", "name": "eDP-1", "focus": [5],
               "nodes": [{"id": 5, "type": "workspace", "focus": [20], "floating_nodes": [],
                          "nodes": [window(20, 0, "osyr-browser", focused=True)]}]}]}
    real = (a11y.in_session, display.swaymsg, a11y.vision_ready, subprocess.Popen, subprocess.run, onscreen.reason,
            look.describe, voice.speak, voice.mark_reading, a11y.chat_pids)
    a11y.in_session = lambda: True
    display.swaymsg = lambda *a: (True, json.dumps(browser)) if a == ("-t", "get_tree") else (True, "")
    a11y.vision_ready = lambda: True
    a11y.chat_pids = lambda: set()
    subprocess.Popen = lambda *a, **k: ran.append(("popen", a[0]))

    def run(argv, **k):
        if argv[0] != "grim":   # (is the screen locked? no)
            return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"")
        ran.append(("run", argv))
        return types.SimpleNamespace(returncode=0, stdout=b"png", stderr=b"")
    subprocess.run = run
    look.describe = lambda *a, **k: "the page's words"
    voice.speak = lambda text, lang=None, wait=False, limit=2000, reader=False: said.append(text)
    voice.mark_reading = lambda: None
    try:
        onscreen.reason = lambda apps=None: "browser"
        r = a11y.read(types.SimpleNamespace(selection=False, from_key=False, ocr=None))
        check("hidden: a page the vault filled is not read as a picture", not r.ok and r.code == "A11Y_HIDDEN" and not ran,
              (r.code, ran))
        check("hidden: the answer says why, and not to look another way",
              "password" in (r.hint or "") and "another way" in (r.hint or ""), r.hint)
        r = a11y.read(types.SimpleNamespace(selection=False, from_key=False, ocr="0,0 800x600"))
        check("hidden: the reading in the background takes no picture either",
              not r.ok and r.code == "A11Y_HIDDEN" and not ran and not said, (r.code, ran, said))
        check("hidden: said aloud in the seven languages",
              all("A11Y_HIDDEN" in a11y.SPOKEN[c] for c in ("es", "en", "fr", "ca", "de", "it", "pt")))
        onscreen.reason = lambda apps=None: None
        r = a11y.read(types.SimpleNamespace(selection=False, from_key=False, ocr=None))
        check("hidden: with nothing to hide the reading starts as before",
              r.ok and r.data.get("source") == "vision" and [k for k, _ in ran] == ["popen"], (r.code, ran))
        ran.clear()
        r = a11y.read(types.SimpleNamespace(selection=False, from_key=False, ocr="0,0 800x600"))
        check("hidden: and the picture is taken and read", r.ok and [k for k, _ in ran] == ["run"] and said, (r.code, ran))
    finally:
        (a11y.in_session, display.swaymsg, a11y.vision_ready, subprocess.Popen, subprocess.run, onscreen.reason,
         look.describe, voice.speak, voice.mark_reading, a11y.chat_pids) = real


def cleaning():
    t = a11y.clean("┌──────┐\n│ Hola │\n  ====== \n\x1b[1m3. comprar leche\n_____\n")
    check("clean", t == "Hola\n3. comprar leche", repr(t))
    check("clean-cut", len(a11y.clean("a " * 9000)) <= a11y.READ_MAX)


def reading():
    """A terminal read: foot hands its text over, the voice gets it, the answer and the trace only counts."""
    said, focused, typed = [], [], []
    real = (a11y.in_session, display.swaymsg, drive.focus, drive.wtype, drive.apps.sway, voice.speak, voice.mark_reading,
            a11y.chat_pids)
    t = tree([10, 11, 12], 10)
    a11y.in_session = lambda: True
    display.swaymsg = lambda *a: (True, json.dumps(t)) if a == ("-t", "get_tree") else (True, "")
    drive.focus = lambda con: focused.append(con) or True
    drive.apps.sway = lambda *a: focused.append(a) or ""

    def wtype(args):
        typed.append(args)
        focused.append("key")
        # what foot does on the key: the real osyr-a11y-take, fed the window's text
        subprocess.run([TAKE], input=("─────\n" + SECRET + "\n").encode(), check=True)
    # a late file of an earlier reading is never read as this window's
    os.makedirs(a11y.run_dir(), exist_ok=True)
    with open(os.path.join(a11y.run_dir(), "a11y-take.0123456789abcdef"), "w") as f:
        f.write("old window")
    drive.wtype = wtype
    voice.speak = lambda text, lang=None, wait=False, limit=2000, reader=False: said.append((text, limit, reader))
    voice.mark_reading = lambda: None
    a11y.chat_pids = lambda: {100}
    os.environ["OSYR_CHAT_SESSION"] = os.path.join(HOME, "chat.json")
    try:
        r = a11y.read(types.SimpleNamespace(selection=False, from_key=False, ocr=None))
        out = json.dumps(r.as_dict(), ensure_ascii=False)
        check("read-ok", r.ok and r.data.get("source") == "terminal" and r.data.get("chars") == len(SECRET), out)
        check("read-said", said == [(SECRET, a11y.READ_MAX, True)], said)
        check("read-key", typed == [["-k", a11y.KEY]], typed)
        check("read-focus-back", focused == [11, "key", ("[con_id=10]", "focus")], focused)
        check("read-not-in-answer", "4521" not in out and "Saldo" not in out and "4521" not in (r.text or ""), out)
        check("read-trace-counts", r.trace == f"source=terminal chars={len(SECRET)} lines=1", r.trace)
        check("read-take-deleted", not [n for n in os.listdir(a11y.run_dir()) if n.startswith(("a11y-take", "a11y-want"))],
              os.listdir(a11y.run_dir()))
        # with no reading waiting, foot's text is dropped
        subprocess.run([TAKE], input=b"stray", check=True)
        check("take-without-reading", not [n for n in os.listdir(a11y.run_dir()) if n.startswith("a11y-take")])
        # through the command line: the line of tools.log has the counts, never the text
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["--json", "a11y", "read"])
        log = open(os.path.join(HOME, ".state", "osyr", "tools.log")).read()
        check("read-tools-log", '"tool": "a11y read"' in log and "chars=" in log and "4521" not in log
              and "Saldo" not in log, log[-300:])
        # nothing in the window: said so, nothing spoken
        said.clear()
        drive.wtype = lambda args: None
        r = a11y.read(types.SimpleNamespace(selection=False, from_key=False, ocr=None))
        check("read-no-text", not r.ok and r.code == "A11Y_NO_TEXT" and not said, (r.code, said))
    finally:
        (a11y.in_session, display.swaymsg, drive.focus, drive.wtype, drive.apps.sway, voice.speak, voice.mark_reading,
         a11y.chat_pids) = real
        os.environ.pop("OSYR_CHAT_SESSION", None)


def selection():
    bindir = os.path.join(HOME, "bin")
    os.makedirs(bindir, exist_ok=True)
    with open(os.path.join(bindir, "wl-paste"), "w") as f:
        f.write(f'#!/bin/sh\n[ "$1" = --primary ] && printf "%s" "{SECRET}"\n')
    os.chmod(os.path.join(bindir, "wl-paste"), 0o755)
    path, said = os.environ["PATH"], []
    os.environ["PATH"] = bindir + ":" + path
    real = voice.speak, voice.mark_reading
    voice.speak = lambda text, lang=None, wait=False, limit=2000, reader=False: said.append(text)
    voice.mark_reading = lambda: None
    try:
        r = a11y.read(types.SimpleNamespace(selection=True, from_key=False, ocr=None))
        check("selection", r.ok and said == [SECRET] and r.data["source"] == "selection"
              and SECRET not in json.dumps(r.as_dict()), (r.as_dict(), said))
    finally:
        os.environ["PATH"] = path
        voice.speak, voice.mark_reading = real


def not_cut():
    """While a screen reading is said, the chat's spoken answer does not cut it (a real voice group: a process
    group of its own, named sh, as speak() leaves them)."""
    group = subprocess.Popen(["sh", "-c", "sleep 30"], start_new_session=True)
    try:
        time.sleep(0.2)
        voice._save([group.pid])
        with open(voice.reading_file(), "w") as f:
            f.write(str(group.pid))
        check("reading-seen", voice.reading())
        check("answer-skipped", voice.speak("respuesta") is None and voice._voices() == [group.pid]
              and group.poll() is None, voice._voices())
        log = open(os.path.join(HOME, ".state", "osyr", "tools.log")).read()
        check("answer-skip-traced", "VOICE_A11Y_READING" in log)
    finally:
        group.kill()
        group.wait()
    check("reading-over", not voice.reading())


def speak_done():
    """How a screen reading's voice ended is traced without its errors: the engine may repeat its words."""
    done = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-speak-done")
    log = os.path.join(HOME, ".state", "osyr", "tools.log")
    for reader in ("1", ""):
        err = os.path.join(HOME, "err.txt")
        with open(err, "w") as f:
            f.write("sherpa: cannot read: 4521\n")
        env = dict(os.environ, OSYR_SPEAK_ERR=err, OSYR_SPEAK_ENGINE="piper", OSYR_SPEAK_LANG="es",
                   OSYR_SPEAK_T0=str(time.time()), OSYR_SPOKEN="" if reader else SECRET, OSYR_SPEAK_READER=reader,
                   OSYR_SPEAK_FAILURE=os.path.join(HOME, "failed"))
        subprocess.run([sys.executable, "-I", done, "1"], env=env, check=True)
        last = open(log).read().splitlines()[-1]
        check(f"speak-done-{'reader' if reader else 'answer'}", '"voice speak"' in last and
              ("4521" not in last if reader else "4521" in last), last)


def term():
    """osyr-term opens plain foot when anything goes wrong, and the options only when foot takes them."""
    bindir = os.path.join(HOME, "termbin")
    os.makedirs(bindir, exist_ok=True)
    out = os.path.join(HOME, "foot-argv")
    with open(os.path.join(bindir, "foot"), "w") as f:
        f.write(f'#!/bin/sh\nif [ "$1" = -C ]; then [ -e "{HOME}/foot-ok" ]; exit $?; fi\nprintf "%s\\n" "$@" > "{out}"\n')
    os.chmod(os.path.join(bindir, "foot"), 0o755)
    broken = os.path.join(HOME, "brokenlib", "osyr")
    os.makedirs(broken, exist_ok=True)
    with open(os.path.join(broken, "__init__.py"), "w") as f:
        f.write("raise ImportError('broken')\n")
    term_bin = os.path.join(OVERLAY, "usr", "bin", "osyr-term")
    lib = os.path.join(OVERLAY, "usr", "lib", "osyr")
    write_conf({"zoom": 1, "contrast": True, "font": 14})

    def run(osyr_lib):
        env = dict(os.environ, PATH=bindir + ":" + os.environ["PATH"], OSYR_LIB=osyr_lib)
        subprocess.run([sys.executable, "-I", term_bin, "--title", "T"], env=env, check=True, timeout=20)
        return open(out).read().split("\n")[:-1]
    plain = ["-c", a11y.FOOT_INI, "--title", "T"]
    check("term-broken-lib", run(os.path.dirname(broken)) == plain, run(os.path.dirname(broken)))
    check("term-foot-refuses", run(lib) == plain, run(lib))
    open(os.path.join(HOME, "foot-ok"), "w").close()
    got = run(lib)
    check("term-options", got == ["-c", a11y.FOOT_INI, "-o", "initial-color-theme=light", "-o",
                                  "font=" + FONT14, "--title", "T"], got)
    os.unlink(a11y.conf_path())


def signals():
    """Only a foot that already handles SIGUSR2 is signalled (SigCgt), whatever its age."""
    proc = os.path.join(HOME, "proc")
    me = os.getuid()
    for pid, name, uid, cgt in ((11, "foot", me, f"{1 << 11 | 1 << 9:016x}"), (12, "foot", me, f"{1 << 9:016x}"),
                                (13, "foot", me + 1, f"{1 << 11:016x}"), (14, "python3", me, f"{1 << 11:016x}")):
        os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
        with open(os.path.join(proc, str(pid), "status"), "w") as f:
            f.write(f"Name:\t{name}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nSigCgt:\t{cgt}\n")
    os.makedirs(os.path.join(proc, "self"), exist_ok=True)
    real = a11y.PROC
    a11y.PROC = proc
    try:
        check("signal-only-handled", a11y.foot_pids() == [11], a11y.foot_pids())
    finally:
        a11y.PROC = real
    check("signal-bit", a11y.SIGUSR2_BIT == 1 << 11)


def commands():
    for argv, code in ((["a11y", "zoom", "in"], 0), (["a11y", "contrast", "on"], 0), (["a11y", "font", "40"], 1),
                       (["a11y", "font", "bigger"], 0), (["a11y", "zoom", "huge"], 1)):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["--json", *argv])
        check(f"cmd-{'-'.join(argv[1:])}", rc == code, rc)
    check("cmd-saved", a11y.load() == {"zoom": 1.25, "contrast": True, "font": 13}, a11y.load())
    check("cmd-sway-file", os.path.exists(a11y.sway_conf_path()))
    chat = open(os.path.join(OVERLAY, "usr", "bin", "osyr-chat")).read()
    check("chat-line", "a11y read [--selection]: read aloud the window" in chat and '("a11y",),' in chat)


def bench():
    import verify
    run = types.SimpleNamespace(home=lambda p, when="after": {"text": open(a11y.conf_path()).read()}
                                if os.path.exists(a11y.conf_path()) else None)
    got = [verify.a11y_state(run, x) for x in ("a11y bigger", "a11y contrast on", "a11y contrast off", "a11y zoom > 1",
                                                 "a11y font == 13")]
    check("bench-state", got == [True, True, False, True, True], got)
    try:
        verify.a11y_state(run, "a11y")
        check("bench-bare-line", False, "accepted")
    except verify.BadAssertion:
        pass
    os.unlink(a11y.conf_path())
    check("bench-defaults", verify.a11y_state(run, "a11y bigger") is False and verify.a11y_state(run, "a11y contrast off"))


def main():
    for part in (settings, sway_file, foot, zoom, choosing, cleaning, hidden, reading, selection, not_cut, speak_done, term, signals,
                 commands, bench):
        try:
            part()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(part.__name__, False, f"{type(e).__name__}: {e}")
    print(f"{TOTAL - len(FAILED)} of {TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
