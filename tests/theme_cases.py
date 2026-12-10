#!/usr/bin/env python3
"""OSYR — the look (osyr/theme.py, docs/LOOK-PLAN.md): the settings read strictly, the colours checked for contrast,
the system's files equal to what the tables generate (sway, foot, swaylock, osyr-idle's accent table), the classic
look equal to the files of before, the commands (theme, accent, contrast through osyr a11y), their traces, the bar's
words in seven languages and its blocks, the views' framed style, and the bench's look checks.

Usage: tests/theme_cases.py     prints the cases that fail; exit code 1 if any.
Nothing reaches sway, mako or a terminal: each is replaced by a recorder, in a temporary home.
"""
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-theme-"))
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, ".state"),
                  XDG_RUNTIME_DIR=os.path.join(HOME, "run"), LANG="es_ES.UTF-8")
os.environ.pop("SWAYSOCK", None)
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "falken"))
sys.path.insert(0, os.path.join(ROOT, "bench"))
from osyr import a11y, cli, display, theme  # noqa: E402

FAILED = []
TOTAL = 0
LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def overlay(rel):
    return open(os.path.join(OVERLAY, rel), encoding="utf-8").read()


def head(rel):
    return subprocess.run(["git", "-C", ROOT, "show", f"v051:board/osyr/rootfs-overlay/{rel}"], capture_output=True,
                          text=True).stdout


def settings():
    check("default", theme.load() == {"theme": "dark", "accent": "blue"}, theme.load())
    os.makedirs(os.path.dirname(theme.conf_path()), exist_ok=True)
    with open(theme.conf_path(), "w") as f:
        f.write("THEME=contrast\nACCENT=#ff0000\nTHEME=light; rm -rf ~\n")
    check("strict-unknown-values", theme.load() == theme.DEFAULT, theme.load())
    with open(theme.conf_path(), "w") as f:
        f.write("THEME=classic\nACCENT=orange\n")
    check("strict-good", theme.load() == {"theme": "classic", "accent": "orange"}, theme.load())
    theme.save({"theme": "light", "accent": "teal"})
    check("save-load", theme.load() == {"theme": "light", "accent": "teal"})
    os.unlink(theme.conf_path())


def colours():
    for base in ("dark", "light"):
        p = theme.PALETTES[base]
        check(f"ink-{base}", theme.contrast(p["ink"], p["panel"]) >= 7, theme.contrast(p["ink"], p["panel"]))
        check(f"dim-{base}", theme.contrast(p["dim"], p["panel"]) >= 4.5, theme.contrast(p["dim"], p["panel"]))
        check(f"dim-on-bar-{base}", theme.contrast(p["dim"], p["bar"]) >= 4.5)
        for i in range(1, 7):
            for c in (theme.ANSI[base][i], theme.ANSI[base][8 + i]):
                check(f"ansi-{base}-{i}-{c}", theme.contrast(c, p["panel"]) >= 4.5, theme.contrast(c, p["panel"]))
        check(f"ansi-{base}-grey", theme.contrast(theme.ANSI[base][8], p["panel"]) >= 3)
        check(f"selection-{base}", theme.contrast(p["ink"], p["select"]) >= 4.5)
        for name in theme.ACCENTS:
            a = theme.accent_hex(base, name)
            # an accent marks what has the focus: 3:1 against what is around it (WCAG 1.4.11), and its own text 4.5:1
            check(f"accent-{base}-{name}-vs-panel", theme.contrast(a, p["panel"]) >= 4.5, theme.contrast(a, p["panel"]))
            check(f"accent-{base}-{name}-vs-bar", theme.contrast(a, p["bar"]) >= 3)
            check(f"accent-{base}-{name}-text-on-it", theme.contrast(theme.on_accent(base, name), a) >= 4.5,
                  theme.contrast(theme.on_accent(base, name), a))
    check("accents-named", {"blue", "green", "orange", "purple", "red"} <= set(theme.ACCENTS))
    check("light-dim-blends-to-white", theme.foot_palette("light", "blue")["dim-blend-towards"] == "white")


def system_files():
    sway = overlay("etc/osyr/theme/sway.conf")
    gen = sway.split("# --- generated: begin\n")[1].split("# --- generated: end\n")[0]
    check("sway-default-generated", gen == theme.sway_text("dark", "blue", rec=False), gen[:200])
    check("sway-bar-id-and-status", "id osyr\n" in sway and "status_command /usr/bin/osyr-status" in sway)
    rec = overlay("etc/sway/config.d/60-osyr-screenrec.conf")
    check("rec-band-font", "font pango:Inter SemiBold 10" in rec and "height 26" in rec and "background #cc0000" in rec)
    main = overlay("etc/sway/config")
    check("sway-config-no-own-colours", "00ff66" not in main and "exec /usr/lib/osyr/osyr-menu --run" in main, main[:300])
    foot = overlay("etc/xdg/foot/foot.ini")
    dark = foot.split("[colors-dark]")[1].split("[colors-light]")[0]
    vals = dict(l.split("=", 1) for l in dark.splitlines() if "=" in l and not l.startswith("#"))
    want = theme.foot_palette("dark", "blue")
    check("foot-default-generated", all(vals.get(k) == v for k, v in want.items()), (vals, want))
    old = head("etc/xdg/foot/foot.ini")
    check("foot-contrast-palette-unchanged", foot.split("[colors-light]")[1] == old.split("[colors-light]")[1])
    old_dark = dict(l.split("=", 1) for l in old.split("[colors-dark]")[1].split("## High")[0].splitlines()
                    if "=" in l and not l.startswith("#") and not l.startswith("alpha"))
    classic = theme.foot_palette("classic", "blue")
    check("classic-foot-is-the-old-one", all(classic[k] == v for k, v in old_dark.items()), old_dark)
    check("classic-foot-pad", theme.FOOT_PAD["classic"] == "8x8" and "pad=8x8" in old)
    old_sway = head("etc/osyr/theme/sway.conf")
    for line in old_sway.splitlines():
        if line.startswith("client.") or re.match(r"\s+(background|statusline|separator|\w+_workspace|binding_mode) ", line) \
                or "font pango" in line or "position" in line:
            check(f"classic-sway-keeps {line.strip()[:40]}", line.strip() in [l.strip() for l in theme.CLASSIC_SWAY.splitlines()])
    check("classic-sway-resets", all(x in theme.CLASSIC_SWAY for x in ("gaps inner 0", "default_border pixel 1",
                                                                     "output * bg #000000", "height 0")))
    check("classic-swaylock-is-the-old-one", overlay("etc/osyr/theme/swaylock-classic.conf").splitlines()[2:]
          == head("etc/swaylock/config").splitlines()[2:])
    check("classic-mako-mode", all(x in overlay("etc/xdg/mako/config") for x in
                                   ("[mode=theme-classic]", "text-color=#00ff66", "width=420", "border-radius=0")))
    mako = overlay("etc/xdg/mako/config")
    order = [mako.index(x) for x in ("[mode=theme-light]\n", "[mode=theme-classic]", "[urgency=critical]",
                                     "[mode=a11y-contrast]")]
    check("mako-order-contrast-last", order == sorted(order), order)
    for base in ("light", "contrast"):
        check(f"swaylock-{base}-file", os.path.exists(os.path.join(OVERLAY, f"etc/osyr/theme/swaylock-{base}.conf")))
    idle = overlay("usr/bin/osyr-idle")
    for base, k in (("light", 1), ("dark", 0)):
        block = idle.split("light) LOCK_CONF=")[1] if base == "light" else idle.split("        *)  case")[1]
        for name, pair in theme.ACCENTS.items():
            check(f"idle-accent-{base}-{name}", f"{name}) a={pair[k]} ;;" in block.split("esac")[0])
    check("idle-uses-look", 'swaylock -C "$LOCK_CONF" $LOCK_ACCENT' in idle)
    check("inter-package", "BR2_PACKAGE_INTER_FONT=y" in open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read()
          and os.path.exists(os.path.join(ROOT, "package", "inter-font", "inter-font.hash")))


def idle_look():
    """osyr-idle's lock_look, run alone: which file and which accent options for each setting."""
    idle = overlay("usr/bin/osyr-idle")
    fn = "lock_look() {" + idle.split("lock_look() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
    cfg = os.path.join(HOME, "idle-cfg")
    os.makedirs(cfg, exist_ok=True)

    def run(theme_text, contrast=False):
        with open(os.path.join(cfg, "theme.conf"), "w") as f:
            f.write(theme_text)
        with open(os.path.join(cfg, "a11y.json"), "w") as f:
            f.write(json.dumps({"zoom": 1.0, "contrast": contrast, "font": 11}))
        sh = f'THEME_CONF={cfg}/theme.conf; A11Y_CONF={cfg}/a11y.json\n{fn}lock_look; echo "$LOCK_CONF|$LOCK_ACCENT"'
        return subprocess.run(["sh", "-c", sh], capture_output=True, text=True).stdout.strip()
    check("idle-default", run("") == "/etc/swaylock/config|--key-hl-color 5b8def --ring-ver-color 5b8def "
          "--ring-clear-color 5b8def", run(""))
    check("idle-light-green", run("THEME=light\nACCENT=green\n").startswith("/etc/osyr/theme/swaylock-light.conf|"
                                                                           "--key-hl-color 1f7a4a"))
    check("idle-classic", run("THEME=classic\nACCENT=red\n") == "/etc/osyr/theme/swaylock-classic.conf|")
    check("idle-contrast-wins", run("THEME=light\n", True) == "/etc/osyr/theme/swaylock-contrast.conf|")
    check("idle-junk-is-default", run("THEME=$(id)\nACCENT=;reboot\n").startswith("/etc/swaylock/config|--key-hl-color 5b8def"))


class Sway:
    def __init__(self):
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return True, ""


def commands():
    sway = Sway()
    display.swaymsg = sway
    a11y.in_session = lambda: True
    made = []
    real_run = subprocess.run

    def fake_run(args, *a, **k):
        if args and args[0] in ("makoctl", "foot"):
            made.append(list(args))
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return real_run(args, *a, **k)
    subprocess.run = fake_run
    theme.recolour_terminals = lambda base, accent: made.append(["recolour", base, accent]) or 0
    res = theme.theme_cmd(types.SimpleNamespace(value="light"))
    check("theme-light", res.ok and theme.load()["theme"] == "light" and res.data["applied"], res.as_dict())
    text = open(theme.sway_conf_path()).read()
    check("theme-light-sway-file", "output * bg #e9ecf1 solid_color" in text and "position top" in text, text[:200])
    check("theme-light-reload", ("reload",) in sway.calls and ("gaps", "inner", "all", "set", "8") in sway.calls,
          sway.calls)
    check("theme-light-mako", ["makoctl", "mode", "-r", "theme-light", "-r", "theme-classic", "-a", "theme-light"] in made,
          made)
    check("theme-light-terminals", ["recolour", "light", "blue"] in made)
    check("theme-trace", res.trace == "theme=light accent=blue applied=true", res.trace)
    ov = theme.foot_overrides()
    check("foot-light-overrides", "colors-dark.background=ffffff" in ov and "colors-dark.dim-blend-towards=white" in ov, ov)
    check("osyr-term-gets-look", a11y.foot_overrides()[:len(ov)] == ov)
    res = theme.accent_cmd(types.SimpleNamespace(value="Orange"))
    check("accent-orange", res.ok and theme.load()["accent"] == "orange" and "a85a1a" in open(theme.sway_conf_path()).read())
    check("accent-trace", res.trace == "accent=orange theme=light applied=true", res.trace)
    bad = theme.accent_cmd(types.SimpleNamespace(value="#ff00ff"))
    check("accent-refused", not bad.ok and bad.code == "UI_UNKNOWN_ACCENT" and theme.load()["accent"] == "orange")
    bad = theme.theme_cmd(types.SimpleNamespace(value="neon"))
    check("theme-refused", not bad.ok and bad.code == "UI_UNKNOWN_THEME")
    # high contrast: the accessibility's own switch, over the look
    res = theme.theme_cmd(types.SimpleNamespace(value="contrast"))
    check("theme-contrast-is-a11y", res.ok and a11y.load()["contrast"] and theme.load()["theme"] == "light"
          and theme.effective()["theme"] == "contrast", res.as_dict())
    a11ytext = open(a11y.sway_conf_path()).read()
    check("contrast-after-look", "client.focused          #ffff00" in a11ytext
          and os.path.basename(a11y.sway_conf_path()) > os.path.basename(theme.sway_conf_path()))
    check("contrast-menu", theme.menu_args()[3] == "000000" and "ffff00" in theme.menu_args())
    check("contrast-lock", theme.lock_colours()[:2] == ("000000", "ffff00"))
    res = theme.theme_cmd(types.SimpleNamespace(value="dark"))
    check("theme-dark-ends-contrast", res.ok and not a11y.load()["contrast"] and theme.load()["theme"] == "dark")
    check("dark-orange-file", "#e0823d" in open(theme.sway_conf_path()).read())
    theme.accent_cmd(types.SimpleNamespace(value="blue"))
    check("default-look-no-file", not os.path.exists(theme.sway_conf_path()) and theme.foot_overrides() == [])
    res = theme.theme_cmd(types.SimpleNamespace(value="classic"))
    check("classic-file", theme.CLASSIC_SWAY in open(theme.sway_conf_path()).read())
    check("classic-menu", theme.menu_args() == theme.CLASSIC_MENU)
    check("classic-lock", theme.lock_colours()[:2] == ("000000", "00ff66"))
    check("classic-border-1", ("[all]", "border", "pixel", "1") in sway.calls)
    # a11y's font size follows the look's interface font
    st = dict(a11y.DEFAULTS, font=15)
    check("a11y-font-classic", "bar osyr font pango:DejaVu Sans Mono 12" in a11y.sway_text(st), a11y.sway_text(st))
    theme.theme_cmd(types.SimpleNamespace(value="dark"))
    check("a11y-font-dark-inter", "bar osyr font pango:Inter 14" in a11y.sway_text(st), a11y.sway_text(st))
    # the status of the commands
    res = theme.theme_cmd(types.SimpleNamespace(value=None))
    check("theme-status", res.ok and res.data["theme"] == "dark" and "light" in res.data["themes"], res.as_dict())
    # without a session: saved, said, nothing sent
    a11y.in_session = lambda: False
    sway.calls.clear()
    res = theme.theme_cmd(types.SimpleNamespace(value="light"))
    check("no-session-saved", res.ok and not res.data["applied"] and "next login" in res.text and not sway.calls
          and theme.load()["theme"] == "light")
    subprocess.run = real_run
    theme.save(dict(theme.DEFAULT))
    theme.write_sway(theme.DEFAULT)


def parser_and_trace():
    check("parser-theme", cli.validate(["ui", "theme", "light"]) is None and cli.validate(["ui", "accent", "green"]) is None)
    log = os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "tools.log")
    env = dict(os.environ, PYTHONPATH=LIB, OSYR_LIB=LIB)
    r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {LIB!r}); from osyr import cli; "
                        "sys.exit(cli.main(['ui', 'accent', 'purple']))"], env=env, capture_output=True, text=True)
    lines = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
    hit = [e for e in lines if e.get("tool", "").startswith("ui accent")]
    check("traced-in-tools-log", r.returncode == 0 and hit and "accent=purple" in json.dumps(hit[-1]), (r.stderr[-300:], lines[-2:]))
    r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {LIB!r}); from osyr import cli; "
                        "sys.exit(cli.main(['ui', 'theme', 'neon']))"], env=env, capture_output=True, text=True)
    lines = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
    check("error-shown-and-traced", r.returncode == 1 and "dark|light|contrast|classic" in r.stdout + r.stderr
          and lines and lines[-1].get("code") == "UI_UNKNOWN_THEME", (r.stdout, r.stderr, lines[-1:]))
    theme.save(dict(theme.DEFAULT))


def bar():
    for lang in LANGS:
        w = theme.bar_words(lang + "_XX.UTF-8")
        check(f"bar-words-{lang}", set(w) == set(theme.BAR_WORDS["en"]) and all(v for v in w.values()))
        check(f"bar-words-{lang}-own", lang == "en" or w["ready"] != theme.BAR_WORDS["en"]["ready"], w["ready"])
    check("bar-words-fallback", theme.bar_words("xx") == theme.BAR_WORDS["en"])
    status = runpy.run_path(os.path.join(OVERLAY, "usr", "bin", "osyr-status"), run_name="osyr_status")
    look = {"theme": "dark", "base": "dark", "accent": "blue", "contrast": False}
    s = {"cam": "", "call": "", "mic": "", "ai": ("ready", "", True), "ctx": 40, "net": ("wifi", "Casa <5G> & co"),
         "vol": (60, False), "bat": [("82", "Discharging", " 2:10")], "heat": ("12%", 60.0, False, False), "ram": 3.2,
         "clock": "jue 10 dic 11:42"}
    for lang in LANGS:
        b = status["blocks"](look, theme.bar_words(lang), s)
        text = " ".join(x["full_text"] for x in b)
        check(f"bar-{lang}-assistant", theme.BAR_WORDS[lang]["ready"] in text, text)
        check(f"bar-{lang}-quiet", "CPU" not in text and "RAM" not in text and "chat" not in text.lower(), text)
    b = status["blocks"](look, theme.bar_words("es"), s)
    text = " ".join(x["full_text"] for x in b)
    check("bar-escapes-network-name", "Casa &lt;5G&gt; &amp; co" in text, text)
    check("bar-order", [x["name"] for x in b] == ["dot", "ai", "net", "vol", "bat", "clock"], [x["name"] for x in b])
    check("bar-clock-bold", b[-1]["full_text"] == "<b>jue 10 dic 11:42</b>")
    check("bar-json", all(json.loads(json.dumps(x)) == x for x in b))
    loud = dict(s, cam="● CAM", mic="● TALK", ctx=92, heat=("99%", 95.0, True, True), ram=0.6,
                ai=("remote", "CLAUDE SONNET-5", False), bat=[("7", "Discharging", "")])
    b = status["blocks"](look, theme.bar_words("en"), loud)
    names = [x["name"] for x in b]
    check("bar-privacy-first", names[:2] == ["cam", "mic"] and b[0]["color"] == "#" + theme.PALETTES["dark"]["urgent"], names)
    text = " ".join(x["full_text"] for x in b)
    check("bar-loud", all(x in text for x in ("Assistant: CLAUDE SONNET-5 (not answering)", "chat 92% full",
                                              "CPU slowed by heat", "RAM 0.6 GB free", "Bat 7%")), text)
    hc = dict(look, theme="contrast", contrast=True)
    b = status["blocks"](hc, theme.bar_words("en"), loud)
    check("bar-contrast-no-colours", all("color" not in x for x in b if x["name"] != "dot"), b)
    # classic: the line of before, word for word
    check("bar-classic-line", status["ai"](("ready", "", True)) == "AI ONLINE"
          and status["network"](("wifi", "Casa")) == "WIFI Casa"
          and status["battery"]([("82", "Charging", " 1:00")]) == "BAT 82%+ 1:00"
          and status["sound"]((60, False)) == "VOL 60%" and status["context"](92) == "CTX 92% FULL"
          and status["cpu_heat"](("12%", 71.4, False, False)) == "CPU 12% 71°C"
          and status["mem_free"](3.25) == "RAM 3.2G free")


def views():
    from falken import view
    v = {"kind": "list", "title": "Notes", "status": "12 notes",
         "items": [{"ref": "1", "text": "Team meeting", "detail": "today 10:30"}, {"ref": "2", "text": "Shopping"}]}
    plain = view.frame(v, 60, 12, plain=True, framed=False).split("\n")
    framed = view.frame(v, 60, 12, plain=True, framed=True).split("\n")
    check("view-body-unmoved", plain[3:9] == framed[3:9])
    check("view-status-in-header", framed[1].startswith("     Notes") and framed[1].endswith("12 notes")
          and "12 notes" not in framed[11], framed[1])
    check("view-rules", set(framed[2].strip()) == {"─"} and set(framed[10].strip()) == {"─"})
    check("view-footer-same-words", framed[11].strip() == "Enter open · Esc close" and plain[11].endswith("Enter open · Esc close"))
    styled = view.frame(v, 60, 12, framed=True)
    check("view-only-attributes", not re.search(r"\x1b\[(?:3\d|4\d|9\d|10\d|38|48)", styled)
          and "\x1b[1mEnter" in styled, repr(styled[-200:]))
    check("view-default-plain", view.FRAMED is False or os.environ.get("FALKEN_VIEW_STYLE") == "framed")
    from osyr import falkencli
    check("views-framed-unless-classic", "FALKEN_VIEW_STYLE" in open(falkencli.__file__).read())


def bench():
    import verify

    class Run:
        def __init__(self, files):
            self.after = {"home": {k: {"text": v} for k, v in files.items()}}

        def home(self, path, when="after"):
            return self.after["home"].get(path.removeprefix("~/"))
    empty = Run({})
    check("bench-default", verify.state(empty, "theme dark") and verify.state(empty, "accent blue")
          and not verify.state(empty, "theme light") and not verify.state(empty, "theme contrast"))
    light = Run({".config/osyr/theme.conf": "THEME=light\nACCENT=green\n"})
    check("bench-light-green", verify.state(light, "theme light") and verify.state(light, "accent green"))
    hc = Run({".config/osyr/theme.conf": "THEME=light\n", ".config/osyr/a11y.json": '{"contrast": true}'})
    check("bench-contrast", verify.state(hc, "theme contrast") and not verify.state(hc, "theme light"))
    try:
        verify.state(empty, "theme neon")
        check("bench-bad-line", False)
    except verify.BadAssertion:
        pass
    import families
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings")) if f["id"].startswith("look-")}
    check("bench-families", len(fams) == 21 and all(len(f["turns"][-1][f["langs"][0]]) == 12 for f in fams.values()),
          sorted(fams))
    check("bench-measure-only", all(f["measure_only"] == (f["langs"][0] not in ("es", "en")) for f in fams.values()))


def prompt():
    chat = overlay("usr/bin/osyr-chat")
    check("prompt-line", "| ui theme dark|light|contrast|classic | ui accent <colour>" in chat)
    check("asks-nothing", '("ui", "theme"), ("ui", "accent")' in chat)
    check("help", "osyr ui theme light" in overlay("usr/share/osyr/help.md"))


def lock_picture():
    from osyr import lockscreen
    try:
        import PIL  # noqa: F401
    except ImportError:
        return
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    if not os.path.exists(font):
        return
    lockscreen.FONT = font
    for look, bg in (("light", (0xe9, 0xec, 0xf1)), ("classic", (0, 0, 0))):
        theme.save({"theme": look, "accent": "blue"})
        path = os.path.join(HOME, f"lock-{look}.png")
        lockscreen.render(path, lang="es", size=(640, 360, 1.0))
        from PIL import Image
        check(f"lock-picture-{look}", Image.open(path).getpixel((2, 2)) == bg, Image.open(path).getpixel((2, 2)))
    theme.save(dict(theme.DEFAULT))


def main():
    settings()
    colours()
    system_files()
    idle_look()
    commands()
    parser_and_trace()
    bar()
    views()
    bench()
    prompt()
    lock_picture()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
