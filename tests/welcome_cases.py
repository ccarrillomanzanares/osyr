#!/usr/bin/env python3
"""OSYR — the chat's start screen (osyr/welcome.py, osyr-chat main; docs/LOOK-PLAN.md "The chat's start screen"):
the setting (osyr ui welcome: default, each value, unknown, per person, traced), display widths, the three screens
at 60/80/100/170 columns in the four looks and without colour, every card present and absent with its real data
source (the agenda's file, the mail's local copy, the battery, the update check's answer), the time budget, a failing
card traced and left out, the seven languages, and the chat itself in a pseudo-terminal against a pretend remote
provider: the first-time usage notice once, the classic look's banner, the plain sentence when the provider cannot be
reached, the footer under the prompt, /help with the notice, and "yes" reading the summary.

Usage: tests/welcome_cases.py     prints the cases that fail; exit code 1 if any.
Nothing leaves this machine: the provider is tests/mock_openai.py on 127.0.0.1.
"""
import fcntl
import io
import json
import os
import pty
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import time
import types
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
from datetime import datetime, timedelta

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-welcome-"))
SYSFS = os.path.join(HOME, "sys")
UPSTATE = os.path.join(HOME, "varlib")
LLAMA_CONF = os.path.join(HOME, "llama.conf")      # (the local model's name: what osyr-llama is told to load)
CHANGES = os.path.join(HOME, "changes.md")         # (the version: the newest entry of the changes)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, ".state"),
                  XDG_RUNTIME_DIR=os.path.join(HOME, "run"), LANG="en_GB.UTF-8", OSYR_SYSFS=SYSFS,
                  OSYR_UPDATE_STATE=UPSTATE, OSYR_LLAMA_CONF=LLAMA_CONF, OSYR_MODELS=os.path.join(HOME, "models"),
                  OSYR_CHANGES=CHANGES)
with open(LLAMA_CONF, "w") as f:
    f.write("MODEL=Qwen3.5-4B-Q4_K_M.gguf\n")
with open(CHANGES, "w") as f:
    f.write("# Changes\n\n## v0.63.0 — 17 Dec 2026\n")
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
CHAT = os.path.join(OVERLAY, "usr", "bin", "osyr-chat")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(ROOT, "bench"))
from osyr import cli, welcome  # noqa: E402

FAILED = []
TOTAL = 0
LANGS = ("en", "es", "fr", "ca", "de", "it", "pt")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
NOW = datetime(2026, 12, 17, 17, 40)
CARDS = {"today": ["19:30 Dinner with Luis", "Tomorrow 9:00 Dentist"], "mail": ["3 new", "Checked 17:32"],
         "computer": ["Battery 82 %", "OSYR 0.62.0"]}
LOCAL = {"name": "local", "local": True}
REMOTE = {"name": "vps", "local": False}
REMOTE_35B = {"name": "vps", "local": False, "model": "Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf"}


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def plain(text):
    return ANSI.sub("", text)


def looks():
    """The four looks and no colour."""
    return {"dark": welcome.Style(True, "dark", "teal", True), "light": welcome.Style(True, "light", "orange", True),
            "contrast": welcome.Style(True, "contrast", "blue", True), "classic": welcome.Style(True, "classic"),
            "none": welcome.Style(False)}


# --- The setting -------------------------------------------------------------------------------------------------

def settings():
    check("default-summary", welcome.load() == "summary", welcome.load())
    os.makedirs(os.path.dirname(welcome.conf_path()), exist_ok=True)
    for v in welcome.SCREENS:
        welcome.save(v)
        check(f"saved-{v}", welcome.load() == v, welcome.load())
    with open(welcome.conf_path(), "w") as f:
        f.write("WELCOME=neon\nWELCOME=brand; rm -rf ~\nwelcome=greeting\n")
    check("unknown-is-default", welcome.load() == "summary", welcome.load())
    with open(welcome.conf_path(), "wb") as f:
        f.write(b"\xff\xfeWELCOME=brand\n")
    check("unreadable-is-default", welcome.load() == "summary", welcome.load())
    # per person: another person's config folder holds another choice
    other = tempfile.mkdtemp(prefix="osyr-welcome-other-")
    welcome.save("greeting")
    saved = os.environ["XDG_CONFIG_HOME"]
    os.environ["XDG_CONFIG_HOME"] = other
    try:
        check("per-person-default", welcome.load() == "summary", welcome.load())
        welcome.save("brand")
        check("per-person-own", welcome.load() == "brand")
    finally:
        os.environ["XDG_CONFIG_HOME"] = saved
    check("per-person-kept", welcome.load() == "greeting", welcome.load())
    # the command: shows, sets, refuses; traced in tools.log
    check("parser", cli.validate(["ui", "welcome", "brand"]) is None and cli.validate(["ui", "welcome"]) is None)
    env = dict(os.environ, PYTHONPATH=LIB, OSYR_LIB=LIB)
    log = os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "tools.log")

    def run(*args):
        r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {LIB!r}); from osyr import cli; "
                            f"sys.exit(cli.main({list(args)!r}))"], env=env, capture_output=True, text=True)
        lines = [json.loads(x) for x in open(log)] if os.path.exists(log) else []
        return r, lines
    r, lines = run("ui", "welcome", "--json")
    got = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    check("cmd-shows", r.returncode == 0 and got.get("data", {}).get("welcome") == "greeting"
          and got["data"].get("screens") == list(welcome.SCREENS), r.stdout + r.stderr)
    r, lines = run("ui", "welcome", "brand")
    hit = [e for e in lines if str(e.get("tool", "")).startswith("ui welcome")]
    check("cmd-sets-traced", r.returncode == 0 and welcome.load() == "brand" and hit
          and "welcome=brand" in json.dumps(hit[-1]), (r.stdout, r.stderr, lines[-1:]))
    r, lines = run("ui", "welcome", "neon")
    check("cmd-unknown-refused-traced", r.returncode == 1 and "summary|greeting|brand" in r.stdout + r.stderr
          and lines and lines[-1].get("code") == "UI_UNKNOWN_WELCOME" and welcome.load() == "brand",
          (r.stdout, r.stderr, lines[-1:]))
    welcome.save("summary")


def carried():
    """The installer carries the start screen with the look (osyr/carry.py): a known name only, else the default."""
    from osyr import carry
    for text, want in (("WELCOME=brand\n", "brand"), ("WELCOME=neon\n", None), ("WELCOME=greeting\nWELCOME=x\n",
                                                                                     "greeting"), (None, None)):
        stick = os.path.realpath(tempfile.mkdtemp(prefix="osyr-welcome-stick-"))
        for rel, t in ((carry.FIRSTBOOT_FLAG, ""), (carry.FILES["look"], "THEME=light\nACCENT=teal\n"),
                       (carry.WELCOME_FILE, text)):
            if t is None:
                continue
            os.makedirs(os.path.dirname(os.path.join(stick, rel)), exist_ok=True)
            open(os.path.join(stick, rel), "w").write(t)
        res = carry.collect(stick)
        files = {rel: t for item, rel, t in carry.files_for(res["values"])}
        tag = f"carry-welcome-{want or 'default'}-{len(text or '')}"
        check(tag, res["refused"] == {} and res["values"]["look"].get("welcome") == want
              and (files.get(carry.WELCOME_FILE, "").endswith(f"WELCOME={want}\n") if want
                   else carry.WELCOME_FILE not in files)
              and "THEME=light" in files[carry.FILES["look"]], (res, files))
    stick = os.path.realpath(tempfile.mkdtemp(prefix="osyr-welcome-stick-"))
    os.makedirs(os.path.join(stick, ".config", "osyr"))
    os.makedirs(os.path.dirname(os.path.join(stick, carry.FIRSTBOOT_FLAG)))
    open(os.path.join(stick, carry.FIRSTBOOT_FLAG), "w").close()
    os.symlink("/etc/passwd", os.path.join(stick, carry.WELCOME_FILE))
    res = carry.collect(stick)
    check("carry-welcome-only-with-the-look", "look" not in res["values"] and res["refused"] == {}, res)
    open(os.path.join(stick, carry.FILES["look"]), "w").write("THEME=dark\n")
    res = carry.collect(stick)
    check("carry-welcome-link-not-followed", res["values"].get("look", {}).get("theme") == "dark"
          and "welcome" not in res["values"]["look"] and res["refused"] == {}, res)


# --- Widths --------------------------------------------------------------------------------------------------------

def widths():
    check("width-ascii", welcome.width("Luis") == 4)
    check("width-accents", welcome.width("José Núñez") == 10)
    check("width-combining", welcome.width("José") == 4)
    check("width-cjk", welcome.width("王小明") == 6)
    check("width-emoji", welcome.width("🎂 Ana") == 6)
    check("cut-cjk", welcome.width(welcome.cut("王小明王小明", 7)) <= 7 and welcome.cut("王小明王小明", 7).endswith("…"))
    check("pad-cjk", welcome.width(welcome.pad("王", 6)) == 6)
    check("safe-drops-escapes", welcome.safe("Din\x1b[2Jner‮ x\n y") == "Din [2Jner x y",
          welcome.safe("Din\x1b[2Jner‮ x\n y"))
    # emoji with a presentation selector (VS16) and joined sequences (ZWJ): one drawn thing, never split
    check("width-vs16", welcome.width("☎️ Call") == 7, welcome.width("☎️ Call"))
    check("width-vs16-narrow-base", welcome.width("☎ Call") == 6)
    family = "👨‍👩‍👧"
    check("width-zwj", welcome.width(family + " Ana") == 6, welcome.width(family + " Ana"))
    check("cut-keeps-zwj-whole", welcome.cut("ab" + family + "cd", 4) == "ab…", welcome.cut("ab" + family + "cd", 4))
    check("cut-zwj-fits", welcome.cut("ab" + family + "cd", 5) == "ab" + family + "…",
          welcome.cut("ab" + family + "cd", 5))
    check("cut-keeps-vs16", welcome.cut("☎️ Call Luis", 6) == "☎️ Ca…",
          welcome.cut("☎️ Call Luis", 6))
    check("safe-keeps-zwj-vs16", welcome.safe(family + " ☎️") == family + " ☎️",
          ascii(welcome.safe(family + " ☎️")))
    check("safe-drops-bidi", welcome.safe("a‮b⁦c") == "a b c", ascii(welcome.safe("a‮b⁦c")))
    check("pad-vs16", welcome.width(welcome.pad("☎️", 5)) == 5 and welcome.pad("☎️", 5) == "☎️   ")


# --- The screens ---------------------------------------------------------------------------------------------------

def all_fit(lines, cols):
    return all(welcome.width(plain(x)) <= cols for x in lines)


def summary_layouts():
    for name in ("Marta", "José Núñez", "王小明", ""):
        for cols in (60, 80, 100, 170):
            for look, st in looks().items():
                lines, foot, offered = welcome.screen("summary", "en", name, NOW, cols, st, LOCAL, CARDS)
                tag = f"summary-{cols}-{look}-{name or 'noname'}"
                check(tag + "-fits", all_fit(lines + [foot], cols), [plain(x) for x in lines + [foot]])
                text = plain("\n".join(lines))
                check(tag + "-content", all(x in text for x in ("TODAY", "MAIL", "THIS COMPUTER", "Dinner",
                                                                 "3 new", "Battery 82 %"))
                      and offered and "Shall I read it to you" in text, text)
                if name:
                    check(tag + "-name", f", {name}." in text, text.splitlines()[0])
                if look == "none":
                    check(tag + "-no-colour", "\x1b" not in "".join(lines) + foot)
                else:
                    plain_lines, plain_foot, _ = welcome.screen("summary", "en", name, NOW, cols, looks()["none"],
                                                                LOCAL, CARDS)
                    check(tag + "-same-layout", [plain(x) for x in lines] == plain_lines and plain(foot) == plain_foot)
                boxes = [plain(x) for x in lines if "╭" in x or "│" in x or "╰" in x]
                if cols >= welcome.SIDE_BY_SIDE:
                    check(tag + "-three-boxes", len(boxes) == 6 and plain(boxes[0]).count("╭") == 3
                          and len({welcome.width(b) for b in boxes}) == 1, boxes)
                else:
                    check(tag + "-plain-lines", not boxes and any(x.startswith("TODAY  ") for x in map(plain, lines)),
                          [plain(x) for x in lines])
    # the block never grows past MAX_WIDTH: at 170 columns the cards stay in 120
    lines, foot, _ = welcome.screen("summary", "en", "Ana", NOW, 170, welcome.Style(False), LOCAL, CARDS)
    check("summary-170-capped", max(welcome.width(x) for x in lines + [foot]) == welcome.MAX_WIDTH)
    # wide characters in a card: the right border stays in place
    cards = {"today": ["19:30 王小明的生日聚会在餐厅", "Tomorrow 9:00 Café com a Inês"]}
    lines, _, _ = welcome.screen("summary", "en", "王小明", NOW, 80, welcome.Style(False), LOCAL, cards)
    boxes = [x for x in lines if x.startswith(("╭", "│", "╰"))]
    check("summary-wide-card", boxes and len({welcome.width(b) for b in boxes}) == 1 and all_fit(lines, 80), boxes)


def cards_present_absent():
    st = welcome.Style(False)
    for keep in (("today",), ("mail",), ("computer",), ("today", "mail"), ("mail", "computer")):
        cards = {k: CARDS[k] for k in keep}
        lines, _, offered = welcome.screen("summary", "en", "Ana", NOW, 100, st, LOCAL, cards)
        text = "\n".join(lines)
        labels = {"today": "TODAY", "mail": "MAIL", "computer": "THIS COMPUTER"}
        check("only-" + "-".join(keep), all(labels[k] in text for k in keep)
              and not any(labels[k] in text for k in labels if k not in keep)
              and text.count("╭") == len(keep), text)
        check("offer-" + "-".join(keep), offered == ("today" in keep or "mail" in keep)
              and (("Shall I read it" in text) == offered) and (("What shall we do?" in text) != offered), text)
    lines, _, offered = welcome.screen("summary", "en", "Ana", NOW, 100, st, LOCAL, {})
    text = "\n".join(lines)
    check("no-cards-fallback", "╭" not in text and "Nothing waiting" in text and "Try asking:" in text
          and sum(1 for x in lines if x.startswith("  · ")) == 3 and not offered, text)
    for lang in LANGS:
        lines, _, _ = welcome.screen("summary", lang, "Ana", NOW, 80, st, LOCAL, {})
        check(f"no-cards-fallback-{lang}", sum(1 for x in lines if x.startswith("  · ")) == 3 and all_fit(lines, 80))


def other_screens():
    for kind in ("greeting", "brand"):
        for cols in (40, 60, 80, 100, 170):
            for look, st in looks().items():
                for lang in LANGS:
                    lines, foot, offered = welcome.screen(kind, lang, "José Núñez", NOW, cols, st, LOCAL, {}, True,
                                                          True)
                    tag = f"{kind}-{cols}-{look}-{lang}"
                    if not all_fit(lines + [foot], cols):
                        check(tag + "-fits", False, [plain(x) for x in lines + [foot]])
                    if look == "none" and "\x1b" in "".join(lines) + foot:
                        check(tag + "-no-colour", False)
                    if offered:
                        check(tag + "-no-offer", False)
        check(f"{kind}-fits-all", True)
    st = welcome.Style(False)
    lines, foot, _ = welcome.screen("greeting", "en", "Ana", NOW, 170, st, LOCAL, private=True)
    text = "\n".join(lines)
    check("greeting-content", lines[0] == "Hello, Ana." and "TRY ASKING ME" in text
          and all(c in text for c in welcome.TEXTS["en"]["chips"]) and text.count("╭") == 4, text)
    # the footer in the three situations: strictly local (the claim), local with a second provider or on a
    # fallback (the chat's strictly_local() is False: who answers, no claim), remote (who answers)
    check("greeting-footer-strictly-local", foot.startswith("● Assistant on this computer · conversations stay on "
                                                            "this computer ") and "Super+F1 help" in foot, foot)
    _, foot, _ = welcome.screen("greeting", "en", "Ana", NOW, 170, st, LOCAL, private=False)
    check("greeting-footer-local-not-strict", foot.startswith("● Assistant on this computer ")
          and "stay" not in foot and "Super+F1 help" in foot, foot)
    _, foot, _ = welcome.screen("greeting", "en", "Ana", NOW, 170, st, REMOTE, private=True)
    check("greeting-footer-remote", "stay" not in foot and "Assistant: VPS" in foot, foot)
    for lang in LANGS:
        _, foot, _ = welcome.screen("summary", lang, "Ana", NOW, 170, st, LOCAL, CARDS, private=True)
        check(f"summary-footer-names-only-{lang}", welcome.said("nothing_leaves", lang) not in foot, foot)
    lines, _, _ = welcome.screen("greeting", "en", "Ana", NOW, 25, st, LOCAL)
    check("greeting-narrow-plain", "╭" not in "\n".join(lines) and all_fit(lines, 25), lines)
    # brand: only the claims that are true here
    lines, foot, _ = welcome.screen("brand", "en", "Ana", NOW, 100, st, LOCAL, {}, True, True)
    text = "\n".join(lines)
    check("brand-all-claims", all(c in text for c in ("Local model", "Encrypted disk", "No online account needed",
                                                      "Your conversations stay on this computer.")) and "█" in text
          and "Hello, Ana. What shall we do?" in text, text)
    check("brand-footer-no-claim", "stay" not in foot and foot.startswith("● Assistant on this computer"), foot)
    # not strictly local (a second provider, a fallback, a remote one active): nothing about staying here
    for prov, tag in ((LOCAL, "local-not-strict"), (REMOTE, "remote")):
        lines, _, _ = welcome.screen("brand", "en", "Ana", NOW, 100, st, prov, {}, True, False)
        text = "\n".join(lines)
        check(f"brand-{tag}-no-local-claims", "Encrypted disk" in text and "No online account needed" in text
              and "Local model" not in text and "stay" not in text, text)
    lines, _, _ = welcome.screen("brand", "en", "Ana", NOW, 100, st, REMOTE, {}, False, False)
    text = "\n".join(lines)
    check("brand-fewest-claims", "Encrypted" not in text and "Local model" not in text
          and text.count("●") == 1 and "No online account needed" in text, text)
    for lang in LANGS:
        lines, _, _ = welcome.screen("brand", lang, "Ana", NOW, 100, st, LOCAL, {}, False, False)
        text = "\n".join(lines)
        check(f"brand-not-strict-{lang}", welcome.said("stays", lang) not in text
              and welcome.said("c_local", lang) not in text and welcome.said("c_account", lang) in text, text)
    lines, _, _ = welcome.screen("brand", "en", "", NOW, 100, st, LOCAL, {}, False)
    check("brand-no-name", "Hello. What shall we do?" in "\n".join(lines) and "Encrypted" not in "\n".join(lines))
    lines, _, _ = welcome.screen("brand", "en", "Ana", NOW, 26, st, LOCAL, {}, True)
    check("brand-narrow", "O S Y R" in "\n".join(lines) and "█" not in "\n".join(lines) and all_fit(lines, 26), lines)
    big = [x for x in welcome.screen("brand", "en", "Ana", NOW, 100, looks()["dark"], LOCAL, {}, True)[0] if "█" in x]
    check("brand-accent", len(big) == 5 and all("\x1b[1m\x1b[38;2;" in x for x in big), big[:1])
    check("brand-encrypted-check", welcome.home_encrypted(HOME) in (True, False))


def footers():
    st = welcome.Style(False)
    for lang in LANGS:
        f = welcome.footer(lang, LOCAL, 100, st)
        check(f"footer-{lang}", f.startswith("● " + welcome.said("local", lang)) and "/help" in f
              and f.endswith(welcome.said("k_talk", lang)) and welcome.width(f) == 100, f)
    f = welcome.footer("en", REMOTE, 40, st, ("k_help", "k_talk", "k_f1"))
    check("footer-drops-keys", welcome.width(f) <= 40 and "Assistant: VPS" in f, f)
    f = welcome.footer("en", {"name": "a\x1b[2Jb", "local": False}, 100, st)
    check("footer-name-cleaned", "\x1b" not in f, f)
    dark = welcome.Style(True, "dark", "blue", True)
    f = welcome.footer("en", LOCAL, 100, dark)
    check("footer-green-dot", f.startswith("\x1b[32m●"), f)
    con = welcome.Style(True, "contrast")
    check("contrast-no-dim-no-grey", "\x1b[2m" not in "".join(con.marks.values()) and "\x1b[90m" not in "".join(
        con.marks.values()))
    cla = welcome.Style(True, "classic")
    check("classic-no-truecolour", "38;2" not in "".join(cla.marks.values()))
    check("keep-own-marks", dark.keep(dark("label", "X") + "\x1b[2J" + dark("dim", "y"), lambda t: t.replace("\x1b", "^"))
          == dark("label", "X") + "^[2J" + dark("dim", "y"))
    # colour wanted only on a real terminal, not dumb, without NO_COLOR
    tty = types.SimpleNamespace(isatty=lambda: True)
    check("colour-tty", welcome.colour_wanted(tty, {"TERM": "foot"}))
    check("colour-dumb", not welcome.colour_wanted(tty, {"TERM": "dumb"}))
    check("colour-no-color", not welcome.colour_wanted(tty, {"TERM": "foot", "NO_COLOR": "1"}))
    check("colour-pipe", not welcome.colour_wanted(io.StringIO(), {"TERM": "foot"}))


def languages():
    keys = set(welcome.TEXTS["en"])
    for lang in LANGS:
        t = welcome.TEXTS.get(lang, {})
        check(f"lang-{lang}-keys", set(t) == keys, keys ^ set(t))
        check(f"lang-{lang}-lists", len(t.get("examples", [])) == 3 and len(t.get("chips", [])) == 4)
        for k, v in t.items():
            if isinstance(v, str):
                want = set(re.findall(r"{(\w+)}", welcome.TEXTS["en"][k]))
                if set(re.findall(r"{(\w+)}", v)) != want:
                    check(f"lang-{lang}-{k}-placeholders", False, v)
        if lang != "en":
            same = [k for k in ("morning", "today", "read_offer", "intro", "tagline", "local", "empty")
                    if t.get(k) == welcome.TEXTS["en"][k]]
            check(f"lang-{lang}-own-words", not same, same)
    check("lang-fallback", welcome.lang_of("C.UTF-8") == "en" and welcome.lang_of("es_ES") == "es")
    for lang in LANGS:
        g = welcome.said(welcome.part_of_day(NOW), lang)
        check(f"greet-{lang}", g and welcome.date_text(lang, NOW))
    check("part-of-day", [welcome.part_of_day(NOW.replace(hour=h)) for h in (6, 13, 21, 2)]
          == ["morning", "afternoon", "evening", "evening"])


# --- A new, empty computer: no agenda, no mail account, no battery (17 Dec 2026: on the owner's laptop the summary fell
# back to plain text there and did not look like the design he chose) -------------------------------------------------

EMPTY = {}   # lang -> the cards the real sources gave on the empty computer (filled by empty_computer)


def empty_gather(lang, connection=("off", "")):
    """The real sources on this suite's empty home, the network as given (osyr/net.py connection stood in for), with
    every way out of this process refused and counted: no network, no model, no other program."""
    import socket as sk
    import urllib.request
    from osyr import net
    used = []

    def refuse(*a, **k):
        used.append(a[:1])
        raise OSError("refused by the test")
    saved = (sk.socket.connect, sk.create_connection, urllib.request.urlopen, subprocess.Popen, net.connection,
             welcome.is_admin)
    sk.socket.connect, sk.create_connection, urllib.request.urlopen, subprocess.Popen = refuse, refuse, refuse, refuse
    net.connection, welcome.is_admin = (lambda **kw: connection), (lambda: False)
    try:
        events = []
        g = welcome.Gather(lang, NOW, lambda e, **kw: events.append((e, kw)), budget=2)
        got = g.take()
        prov_label = welcome.assistant_name(LOCAL), welcome.assistant_name(REMOTE_35B)
    finally:
        (sk.socket.connect, sk.create_connection, urllib.request.urlopen, subprocess.Popen, net.connection,
         welcome.is_admin) = saved
    return got, g, used, events, prov_label


EMPTY_EN_80 = """\
Good afternoon, Marta.                                      Thursday 17 December

╭───────────────────────╮  ╭───────────────────────╮  ╭───────────────────────╮
│ TODAY                 │  │ MAIL                  │  │ THIS COMPUTER         │
│ Free today            │  │ No mail account yet   │  │ Assistant: Qwen3.5 4B │
│ Try: "Put the dentist │  │ Add one:              │  │ Offline               │
│ on Tuesday at five"   │  │ /mail account         │  │ OSYR 0.63.0           │
╰───────────────────────╯  ╰───────────────────────╯  ╰───────────────────────╯

What shall we do?"""

EMPTY_ES_80 = """\
Buenas tardes, Marta.                                    jueves, 17 de diciembre

╭───────────────────────╮  ╭───────────────────────╮  ╭───────────────────────╮
│ HOY                   │  │ CORREO                │  │ ESTE ORDENADOR        │
│ Nada hoy ni mañana    │  │ Sin cuenta de correo  │  │ Asistente: Qwen3.5 4B │
│ "Pon el dentista el   │  │ Añádela:              │  │ Sin red               │
│ martes a las cinco"   │  │ /mail account         │  │ OSYR 0.63.0           │
╰───────────────────────╯  ╰───────────────────────╯  ╰───────────────────────╯

¿Qué hacemos?"""

EMPTY_EN_148 = """\
Good afternoon, Marta.                                                                              Thursday 17 December

╭────────────────────────────────────╮  ╭────────────────────────────────────╮  ╭────────────────────────────────────╮
│ TODAY                              │  │ MAIL                               │  │ THIS COMPUTER                      │
│ Nothing today or tomorrow          │  │ No mail account yet                │  │ Assistant: Qwen3.5 4B              │
│ Try: "Put the dentist on Tuesday   │  │ Add one: /mail account             │  │ Offline                            │
│ at five"                           │  │                                    │  │ OSYR 0.63.0                        │
╰────────────────────────────────────╯  ╰────────────────────────────────────╯  ╰────────────────────────────────────╯

What shall we do?"""

EMPTY_ES_60 = """\
Buenas tardes, Marta.                jueves, 17 de diciembre

HOY  Hoy libre · Prueba: "Pon el dentista el martes a las c…
CORREO  Sin cuenta de correo · Añádela: /mail account
ESTE ORDENADOR  Qwen3.5 4B · Sin red · OSYR 0.63.0

¿Qué hacemos?"""


def empty_computer():
    """Three cards, always: in each language and layout, with honest lines from local data only."""
    st = welcome.Style(False)
    for lang in LANGS:
        got, g, used, events, _ = empty_gather(lang)
        EMPTY[lang] = got
        check(f"empty-{lang}-three-cards", sorted(got) == ["computer", "mail", "today"], (got, events))
        check(f"empty-{lang}-nothing-out", not used, used)
        check(f"empty-{lang}-nothing-to-read", g.read_text(got) == "", g.read_text(got))
        for cols in (40, 60, 69, 70, 80, 100, 148, 170):
            for look, sty in looks().items():
                lines, foot, offered = welcome.screen("summary", lang, "Marta", NOW, cols, sty, LOCAL, got)
                tag = f"empty-{lang}-{cols}-{look}"
                text = plain("\n".join(lines))
                ok = all_fit(lines + [foot], cols) and not offered and welcome.said("what_now", lang) in text
                ok = ok and all(welcome.said(k, lang) in text for k in ("today", "mail", "computer"))
                ok = ok and welcome.said("empty", lang) not in text and welcome.said("read_offer", lang) not in text
                boxes = [plain(x) for x in lines if x and plain(x)[:1] in "╭│╰"]
                if cols >= welcome.SIDE_BY_SIDE:
                    ok = ok and len(boxes) == 6 and boxes[0].count("╭") == 3 and len({welcome.width(b) for b in boxes}) == 1
                else:
                    ok = ok and not boxes and sum(1 for x in lines if plain(x).startswith(
                        tuple(welcome.said(k, lang) + "  " for k in ("today", "mail", "computer")))) == 3
                if not ok:
                    check(tag, False, text + "\n" + plain(foot))
                if look == "none":
                    ok = "\x1b" not in "".join(lines) + foot
                    if not ok:
                        check(tag + "-no-colour", False)
        check(f"empty-{lang}-all-layouts", True)
        # (every card's lines inside the box: at most LINES under the label)
        lines, _, _ = welcome.screen("summary", lang, "Marta", NOW, 80, st, LOCAL, got)
        check(f"empty-{lang}-calm", sum(1 for x in lines if x.startswith("│")) <= 1 + welcome.LINES, lines)
    for lang, cols, want in (("en", 80, EMPTY_EN_80), ("es", 80, EMPTY_ES_80), ("en", 148, EMPTY_EN_148),
                             ("es", 60, EMPTY_ES_60)):
        lines, foot, _ = welcome.screen("summary", lang, "Marta", NOW, cols, st, LOCAL, EMPTY[lang])
        check(f"empty-literal-{lang}-{cols}", "\n".join(lines) == want, "\n" + "\n".join(lines))
    lines, foot, _ = welcome.screen("summary", "en", "Marta", NOW, 80, st, LOCAL, EMPTY["en"])
    check("empty-literal-en-footer", foot == "● Assistant on this computer                 /help everything · "
          "Super+Space talk", foot)
    # the network as the bar shows it: wifi with its name, a cable; unknown leaves the line out
    for conn, en, es in ((("wifi", "Casa 5G"), "Wi-Fi Casa 5G", "Wi-Fi Casa 5G"), (("eth", ""), "Cable", "Cable"),
                         (("?", ""), None, None)):
        for lang, want in (("en", en), ("es", es)):
            got = empty_gather(lang, conn)[0]
            comp = list(got["computer"])
            check(f"empty-network-{conn[0]}-{lang}", (comp[0] == want and len(comp) == 2) if want
                  else comp == ["OSYR 0.63.0"], comp)
    # a battery: beside the network, said short in a narrow card
    bat = os.path.join(SYSFS, "class", "power_supply", "BAT0")
    os.makedirs(bat, exist_ok=True)
    open(os.path.join(bat, "capacity"), "w").write("64\n")
    open(os.path.join(bat, "status"), "w").write("Discharging\n")
    try:
        got = empty_gather("es", ("wifi", "Casa de Marta 5G"))[0]
        check("empty-battery-beside-network", got["computer"] == ["Wi-Fi Casa de Marta 5G · Batería 64 %", "OSYR 0.63.0"]
              and got["computer"][0].short == "Wi-Fi Casa de Marta 5G · Bat 64 %", got["computer"])
        lines, _, _ = welcome.screen("summary", "es", "Marta", NOW, 80, st, LOCAL, got)
        check("empty-battery-narrow", "│ Wi-Fi Cas… · Bat 64 % │" in "\n".join(lines), "\n".join(lines))
    finally:
        os.unlink(os.path.join(bat, "capacity"))
        os.unlink(os.path.join(bat, "status"))


def bar_and_footer_dot():
    """The assistant's dot has one colour in the bar (osyr-status) and the footer: osyr/ai.py dot_tone. Strictly
    local: green; a remote provider: amber, red when it does not answer (the footer does not ask: amber unless told);
    a local model not running: red. The bar's colours come from its theme; the footer's are the terminal's."""
    import runpy
    from osyr import ai, theme
    status = runpy.run_path(os.path.join(OVERLAY, "usr", "bin", "osyr-status"), run_name="osyr_status")
    look = {"theme": "dark", "base": "dark", "accent": "blue", "contrast": False}
    words = theme.bar_words("en")
    bar_hex = {"good": "#4cbc78", "warn": "#d9a520", "bad": "#" + theme.PALETTES["dark"]["urgent"]}
    ansi = {"good": "\x1b[32m", "warn": "\x1b[33m", "bad": "\x1b[31m"}

    def bar_dot(state):
        s = {"ai": state, "net": ("eth", ""), "heat": ("0%", 0, False, False), "clock": "10:00"}
        return [b for b in status["blocks"](look, words, s) if b["name"] == "dot"][0]["color"]
    dark = welcome.Style(True, "dark", "blue", True)
    for name, p, state, up, tone in (("local", LOCAL, ("ready", "", True), None, "good"),
                                     ("remote", REMOTE_35B, ("remote", "VPS QWEN4 35B", True), None, "warn"),
                                     ("remote-down", REMOTE_35B, ("remote", "VPS QWEN4 35B", False), False, "bad")):
        foot = welcome.footer("en", p, 100, dark, up=up)
        check(f"dot-{name}-footer", foot.startswith(ansi[tone] + "\u25cf"), foot)
        check(f"dot-{name}-bar", bar_dot(state) == bar_hex[tone], bar_dot(state))
    for kind, up, tone in (("ready", True, "good"), ("loading", True, "warn"), ("off", True, "bad"),
                           ("remote", True, "warn"), ("remote", False, "bad"), ("remote", None, "warn")):
        check(f"dot-rule-{kind}-{up}", ai.dot_tone(kind, up) == tone and (
            up is None or bar_dot((kind, "X", up)) == bar_hex[tone]), (ai.dot_tone(kind, up), tone))
    con = welcome.Style(True, "contrast")
    check("dot-plain-no-escape", "\x1b" not in welcome.footer("en", REMOTE_35B, 100, welcome.Style(False), up=False))
    # the fallback: a configured provider that did not answer, the chat on the local model: red, as the bar's "(down)"
    foot = welcome.footer("en", LOCAL, 100, dark, up=False)
    check("dot-fallback-footer-red", foot.startswith(ansi["bad"] + "\u25cf") and "on this computer" in foot, foot)
    lines, foot, _ = welcome.screen("summary", "en", "Marta", NOW, 148, dark, LOCAL, CARDS, up=False)
    check("dot-fallback-screen-red", foot.startswith(ansi["bad"] + "\u25cf"), foot)
    # the light look: the bar's light colours, the same tones
    light_look = {"theme": "light", "base": "light", "accent": "blue", "contrast": False}
    lt = welcome.Style(True, "light", "blue", True)
    light_hex = {"good": "#1f7a4a", "warn": "#8a6400", "bad": "#" + theme.PALETTES["light"]["urgent"]}
    for tone, state, up in (("good", ("ready", "", True), None), ("warn", ("remote", "X", True), None),
                            ("bad", ("remote", "X", False), False)):
        s2 = {"ai": state, "net": ("eth", ""), "heat": ("0%", 0, False, False), "clock": "10:00"}
        bar = [b for b in status["blocks"](light_look, words, s2) if b["name"] == "dot"][0]["color"]
        foot = welcome.footer("en", LOCAL if state[0] == "ready" else REMOTE_35B, 100, lt, up=up)
        check(f"dot-light-{tone}", bar == light_hex[tone] and foot.startswith(ansi[tone] + "\u25cf"), (bar, foot))
    # high contrast: one yellow dot in the bar and in the footer, whatever the state
    con_look = {"theme": "contrast", "base": "dark", "accent": "blue", "contrast": True}
    for state in (("ready", "", True), ("remote", "X", True), ("remote", "X", False), ("off", "", True)):
        s2 = {"ai": state, "net": ("eth", ""), "heat": ("0%", 0, False, False), "clock": "10:00"}
        bar = [b for b in status["blocks"](con_look, words, s2) if b["name"] == "dot"][0]["color"]
        check(f"dot-contrast-bar-yellow-{state[0]}-{state[2]}", bar == "#ffff00", bar)
    check("dot-contrast-one-yellow", {con.marks[k] for k in ("dot_good", "dot_warn", "dot_bad")} == {"\x1b[1;33m"})
    cla = welcome.Style(True, "classic")
    check("dot-classic-plain-bold", {cla.marks[k] for k in ("dot_good", "dot_warn", "dot_bad")} == {"\x1b[1m"})
    # the help says what each row means, and the green row does not promise more than it holds
    helpmd = open(os.path.join(OVERLAY, "usr", "share", "osyr", "help.md")).read()
    rows = {r.split("|")[1].strip(): r.split("|")[2].strip().lower() for r in helpmd.splitlines()
            if r.startswith(("| green |", "| amber (orange) |", "| red |"))}
    check("dot-help-rows", set(rows) == {"green", "amber (orange)", "red"}, rows)
    check("dot-help-green-honest", "nothing is set up to send" in rows["green"] and "second" not in rows["green"],
          rows["green"])
    check("dot-help-amber-second", "osyr ai second" in rows["amber (orange)"] and "(+ server)" in rows["amber (orange)"],
          rows["amber (orange)"])
    check("dot-help-amber-red", "outside server" in rows["amber (orange)"] and "does not answer" in rows["red"])
    check("dot-help-fallback-classic", "fell back" in helpmd and "classic look the top bar has no dot" in helpmd)


def bar_and_footer_matrix():
    """Local only (green), local + a second outside provider (amber, "+ server" in both), remote (amber), fallback
    (red), in dark, light, high contrast and classic: the bar's and the footer's dot agree, and the words carry it."""
    import runpy
    from osyr import ai, theme
    status = runpy.run_path(os.path.join(OVERLAY, "usr", "bin", "osyr-status"), run_name="osyr_status")
    ansi = {"good": "\x1b[32m", "warn": "\x1b[33m", "bad": "\x1b[31m"}
    cases = (("only", LOCAL, ("ready", "", True), False, None, "good"),
             ("second", LOCAL, ("ready", "", True), True, None, "warn"),
             ("remote", REMOTE_35B, ("remote", "VPS QWEN4 35B", True), True, None, "warn"),
             ("fallback", LOCAL, ("remote", "VPS QWEN4 35B", False), True, False, "bad"))
    for tname, base, accent in (("dark", "dark", "blue"), ("light", "light", "blue"), ("contrast", "dark", "blue"),
                                ("classic", "dark", "blue")):
        look = {"theme": tname, "base": base, "accent": accent, "contrast": tname == "contrast"}
        st = welcome.Style(True, tname, accent, True)
        for lang in LANGS:
            words = theme.bar_words(lang)
            for name, p, state, second, up, tone in cases:
                s2 = {"ai": state, "second": second, "net": ("eth", ""), "heat": ("0%", 0, False, False),
                      "clock": "10:00"}
                blocks = status["blocks"](look, words, s2)
                bar_dot = [b for b in blocks if b["name"] == "dot"][0]["color"]
                bar_text = [b for b in blocks if b["name"] == "ai"][0]["full_text"]
                foot = welcome.footer(lang, p, 100, st, up=up, second=second and p["local"] and up is None)
                if tname == "contrast":
                    check(f"matrix-{tname}-{lang}-{name}-yellow", bar_dot == "#ffff00" and foot.startswith(
                        st.marks["dot_good"] + "\u25cf"), (bar_dot, foot))
                elif tname == "classic":
                    check(f"matrix-{tname}-{lang}-{name}-same-as-dark", bar_dot == [
                        b for b in status["blocks"](dict(look, theme="dark"), words, s2) if b["name"] == "dot"][0]["color"])
                else:
                    want = {"good": {"dark": "#4cbc78", "light": "#1f7a4a"}[tname],
                            "warn": {"dark": "#d9a520", "light": "#8a6400"}[tname],
                            "bad": "#" + theme.PALETTES[tname]["urgent"]}[tone]
                    check(f"matrix-{tname}-{lang}-{name}", bar_dot == want and foot.startswith(ansi[tone] + "\u25cf"),
                          (bar_dot, foot))
                if name == "second":   # the words carry it: both say there is a server too
                    check(f"matrix-{tname}-{lang}-second-words", bar_text == theme.BAR_WORDS[lang]["ready_out"]
                          and welcome.said("local_second", lang) in foot and "(+" in bar_text, (bar_text, foot))
                if name == "only":
                    check(f"matrix-{tname}-{lang}-only-words", bar_text == theme.BAR_WORDS[lang]["ready"]
                          and welcome.said("local", lang) in foot and welcome.said("local_second", lang) not in foot,
                          (bar_text, foot))
    # one rule: the chat's claim and the dot use ai.local_only()
    check("matrix-rule", ai.dot_tone("ready", True, True) == "good" and ai.dot_tone("ready", True, False) == "warn"
          and ai.dot_tone("loading") == "warn" and ai.dot_tone("off") == "bad")
    for lang in LANGS:
        check(f"matrix-{lang}-words-exist", theme.BAR_WORDS[lang]["ready_out"] and welcome.said("local_second", lang)
              and welcome.said("local_second", lang) != welcome.said("local", lang) or lang == "xx")


def bar_and_footer_names():
    """One name for the assistant: the bar (osyr-status), the footer and the THIS COMPUTER card (osyr/ai.py
    assistant_label). On the owner's laptop the bar said "VPS QWEN4 35B" and the footer "Asistente: vps"."""
    import runpy
    from osyr import ai
    status = runpy.run_path(os.path.join(OVERLAY, "usr", "bin", "osyr-status"), run_name="osyr_status")
    check("names-bar-uses-shared", status["remote_label"] is ai.remote_label and status["short_model"] is ai.short_model)
    st = welcome.Style(False)
    bar = status["remote_label"](REMOTE_35B)
    check("names-bar-label", bar == "VPS QWEN4 35B", bar)
    for lang in LANGS:
        lines, foot, _ = welcome.screen("summary", lang, "Marta", NOW, 148, st, REMOTE_35B, EMPTY.get(lang) or CARDS)
        card = welcome.said("remote", lang, name=bar)
        check(f"names-{lang}-footer-is-bar", foot.startswith("● " + card + " "), foot)
        check(f"names-{lang}-card-is-bar", card in "\n".join(lines), "\n".join(lines))
        bw = __import__("osyr.theme", fromlist=["x"]).bar_words(lang)
        check(f"names-{lang}-same-words-as-bar", bw["remote"].format(name=bar) == card, (bw["remote"], card))
    lines, foot, _ = welcome.screen("summary", "es", "Marta", NOW, 80, st, REMOTE_35B, EMPTY["es"])
    check("names-literal-es-80", foot.startswith("● Asistente: VPS QWEN4 35B ")
          and "│ Asistente: VPS QWEN4… │" not in "\n".join(lines) and "│ VPS QWEN4 35B         │" in "\n".join(lines),
          "\n".join(lines) + "\n" + foot)
    # the local model: its short name from llama.conf (the bar says "Assistant ready" without a name; the footer
    # says "Assistant on this computer", the card names the model)
    check("names-local-label", ai.assistant_label(LOCAL) == "Qwen3.5 4B", ai.assistant_label(LOCAL))
    open(LLAMA_CONF, "w").write("MODEL=/home/.osyr/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf\n")
    check("names-local-downloaded", ai.assistant_label(LOCAL) == "Qwen3.6 35B", ai.assistant_label(LOCAL))
    open(LLAMA_CONF, "w").write("# nothing chosen\n")
    lines, _, _ = welcome.screen("summary", "en", "Marta", NOW, 148, st, LOCAL, EMPTY["en"])
    check("names-local-unknown", "│ Assistant on this computer " in "\n".join(lines), "\n".join(lines))
    open(LLAMA_CONF, "w").write("MODEL=Qwen3.5-4B-Q4_K_M.gguf\n")
    # the name is read, never asked of a server
    src = open(os.path.join(LIB, "osyr", "ai.py"), encoding="utf-8").read()
    body = src[src.index("def local_label():"):src.index("def assistant_label(")]
    check("names-local-no-server", "urlopen" not in body and "get_json" not in body and "local_model_name" not in body)



# --- The review of 17 Dec 2026: every line true, nothing important cut, nothing swallowed ----------------------------

def review_fixes():
    st = welcome.Style(False)
    # 1. TODAY reads only today and tomorrow: it says so, never "nothing in your agenda"
    for lang in LANGS:
        got = welcome.empty_agenda(lang)
        check(f"today-says-two-days-{lang}", got[0] == welcome.said("agenda_empty", lang)
              and "agenda" not in got[0].lower().replace("agenda_", ""), got)
    check("today-en-words", list(welcome.empty_agenda("en"))[0] == "Nothing today or tomorrow"
          and welcome.empty_agenda("en")[0].short == "Free today")
    # 8. the short hint keeps the long one's quotation marks
    for lang, q in (("fr", ("« ", " »")), ("de", ("„", "“")), ("en", ('"', '"'))):
        h = welcome.empty_agenda(lang)[1]
        check(f"hint-quotes-{lang}", h.short.startswith(q[0]) and h.short.endswith(q[1]) and q[0] in str(h), h.short)
    check("catalan-short-says-account", "compte" in welcome.TEXTS["ca"]["mail_none_short"])
    # 2. the battery is never cut: a 20-character wifi name, battery at 100 %, at 80 and 120 columns
    from osyr import net
    bat = os.path.join(SYSFS, "class", "power_supply", "BAT0")
    os.makedirs(bat, exist_ok=True)
    wifi = "Red de la casa 5 GHz"   # (20 characters)
    try:
        for status, tail in (("Discharging", ""), ("Charging", " · charging")):
            open(os.path.join(bat, "capacity"), "w").write("100\n")
            open(os.path.join(bat, "status"), "w").write(status + "\n")
            for lang, word in (("en", "Bat 100 %"), ("es", "Bat 100 %"), ("de", "Akku 100 %")):
                got = empty_gather(lang, ("wifi", wifi))[0]
                for cols in (80, 100, 120, 148):
                    lines, _, _ = welcome.screen("summary", lang, "Marta", NOW, cols, st, LOCAL, got)
                    row = next((x for x in lines if "Wi-Fi" in x or "WLAN" in x), "")
                    cell = row.split("│")[-2] if row.count("│") >= 2 else row
                    tag = f"battery-whole-{lang}-{cols}-{status}"
                    check(tag, ("100 %" in cell) and "100 …" not in cell and "1…" not in cell and all_fit(lines, cols),
                          "\n".join(lines))
                for cols in (40, 60, 69):
                    lines, _, _ = welcome.screen("summary", lang, "Marta", NOW, cols, st, LOCAL, got)
                    row = next(x for x in lines if x.startswith(welcome.said("computer", lang)))
                    check(f"battery-whole-{lang}-{cols}-{status}-one-line", word in row and all_fit(lines, cols), row)
        open(os.path.join(bat, "status"), "w").write("Discharging\n")
        got = empty_gather("en", ("wifi", wifi))[0]
        lines, _, _ = welcome.screen("summary", "en", "Marta", NOW, 80, st, LOCAL, got)
        check("battery-literal-80", "│ Wi-Fi Re… · Bat 100 % │" in "\n".join(lines), "\n".join(lines))
        lines, _, _ = welcome.screen("summary", "en", "Marta", NOW, 120, st, LOCAL, got)
        check("battery-literal-120", "│ Wi-Fi Red de la casa… · Bat 100 %  │" in "\n".join(lines), "\n".join(lines))
        # 7. /update is never cut, in a box or in the one-line row
        is_admin = welcome.is_admin
        from osyr import slots
        info = slots.INSTALL_INFO
        os.makedirs(UPSTATE, exist_ok=True)
        open(os.path.join(UPSTATE, "update-notified"), "w").write("new1\n")
        open(os.path.join(UPSTATE, "code-commit"), "w").write("old1\n")
        slots.INSTALL_INFO = os.path.join(HOME, "install.conf")
        open(slots.INSTALL_INFO, "w").write("SLOT=a\n")
        try:
            for lang in LANGS:
                got = empty_gather(lang, ("wifi", wifi))[0]
                welcome.is_admin = lambda: True
                comp = welcome.computer_card(lang, NOW)
                clean = welcome.Card([welcome.cleaned(x) for x in comp])
                clean.battery = comp.battery
                got = dict(got, computer=welcome.with_network(clean, [welcome.Line(f"Wi-Fi {wifi}")]))
                welcome.is_admin = is_admin
                for cols in (40, 50, 60, 69, 70, 80, 100, 120, 148):
                    lines, _, _ = welcome.screen("summary", lang, "Marta", NOW, cols, st, REMOTE_35B, got)
                    text = "\n".join(lines)
                    if not ("/update" in text and "/upd…" not in text and all_fit(lines, cols)):
                        check(f"update-whole-{lang}-{cols}", False, text)
                    if cols < welcome.SIDE_BY_SIDE:
                        row = next(x for x in lines if x.startswith(welcome.said("computer", lang)))
                        if not ("/update" in row and ("100 %" in row or cols < 50)):
                            check(f"update-and-battery-one-line-{lang}-{cols}", False, row)
            check("update-whole-all", True)
            lines, _, _ = welcome.screen("summary", "en", "Marta", NOW, 80, st, REMOTE_35B, got)
        finally:
            welcome.is_admin = is_admin
            slots.INSTALL_INFO = info
            os.unlink(os.path.join(UPSTATE, "update-notified"))
    finally:
        for f in ("capacity", "status"):
            if os.path.exists(os.path.join(bat, f)):
                os.unlink(os.path.join(bat, f))
    # 6. the start screen asks the network with short timeouts; 3. what did not answer is traced, never "Offline"
    calls = []
    real = (net.run, net.iwd_objects)

    def fake_run(answer):
        def run(args, timeout=15):
            calls.append((args[0], timeout))
            return answer
        return run
    wifi_up = json.dumps([{"ifname": "wlan0", "operstate": "UP", "address": "x", "addr_info": [
        {"family": "inet", "local": "192.168.1.5", "prefixlen": 24}]}])
    exists = os.path.exists
    try:
        os.path.exists = lambda p: True if p.startswith("/sys/class/net/wlan0") else exists(p)
        net.run = fake_run((0, wifi_up, ""))
        net.iwd_objects = lambda timeout=15: (calls.append(("busctl", timeout)), None)[1]
        why = []
        check("net-iwd-silent-strict-unknown", net.connection(timeout=1, strict=True, why=why) == ("?", "")
              and why == ["iwd: no answer"], why)
        check("net-iwd-silent-bar-as-before", net.connection() == ("off", ""))
        net.run = fake_run((1, "", "ip: not found"))
        why = []
        check("net-ip-fails-strict", net.connection(strict=True, why=why) == ("?", "") and "ip: not found" in why[0], why)
        check("net-ip-fails-bar-as-before", net.connection() == ("off", ""))
        net.run = fake_run((0, "{not json", ""))
        why = []
        check("net-ip-garbage", net.connection(strict=True, why=why) == ("?", "") and "unreadable" in why[0], why)

        def boom(*a, **k):
            raise RuntimeError("bus on fire")
        net.run = boom
        why = []
        check("net-exception-reason-kept", net.connection(why=why) == ("?", "") and "bus on fire" in why[0], why)
        # the start screen's own call: 1 s each, strict, the reason traced as welcome_card partial
        net.run = fake_run((0, wifi_up, ""))
        calls.clear()
        part = welcome.network_part("en", NOW)
        check("net-start-screen-timeouts", calls and all(t == welcome.NET_TIMEOUT == 1.0 for _, t in calls)
              and {c for c, _ in calls} == {"ip", "busctl"}, calls)
        check("net-start-screen-no-false-offline", list(part) == [] and part.why == "iwd: no answer", (part, part.why))
        events = []
        g = welcome.Gather("en", NOW, lambda e, **kw: events.append((e, kw)), budget=2,
                           cards=(("computer", lambda l, n: welcome.Card(["OSYR 0.63.0"])),
                                  ("network", welcome.network_part)))
        got = g.take()
        check("net-why-traced", ("welcome_card", {"card": "network", "outcome": "partial", "error": "iwd: no answer",
                                                  "seconds": events[0][1].get("seconds") if events else None}) in events
              and got["computer"] == ["OSYR 0.63.0"], events)
    finally:
        net.run, net.iwd_objects = real
        os.path.exists = exists
    # the bar: the same answer, the reason once in its log (stderr), not on every redraw
    import runpy
    import contextlib
    status = runpy.run_path(os.path.join(OVERLAY, "usr", "bin", "osyr-status"), run_name="osyr_status")
    saved = net.connection

    def silent(timeout=15, strict=False, why=None):
        why.append("iwd: no answer")
        return "off", ""
    net.connection = silent
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            a, b = status["network_state"](), status["network_state"]()
    finally:
        net.connection = saved
    check("bar-net-same-answer-reason-logged-once", a == b == ("off", "")
          and err.getvalue().count("osyr-status: network: iwd: no answer") == 1, err.getvalue())
    # 3. an assistant name that cannot be worked out: traced, the provider's own name used
    from osyr import ai
    real_label = ai.assistant_label

    def broken(p):
        raise ValueError("llama.conf unreadable")
    ai.assistant_label = broken
    events = []
    try:
        lines, foot, _ = welcome.screen("summary", "en", "Marta", NOW, 148, st, REMOTE_35B, CARDS,
                                        trace=lambda e, **kw: events.append((e, kw)))
        l2, f2, _ = welcome.screen("summary", "en", "Marta", NOW, 148, st, LOCAL, CARDS)
    finally:
        ai.assistant_label = real_label
    check("name-failure-traced-once", len(events) == 1 and events[0][1].get("outcome") == "no assistant name"
          and "llama.conf unreadable" in events[0][1].get("error", ""), events)
    check("name-failure-falls-back", "Assistant: vps" in foot and "│ Assistant: vps " in "\n".join(lines), foot)
    check("name-failure-local", "│ Assistant on this computer " in "\n".join(l2), l2)
    # 4. mail: never checked, checked, an index that cannot be read
    acc = os.path.join(HOME, "mail-review")
    os.makedirs(os.path.join(acc, "Inbox", "new"), exist_ok=True)
    env = {"MAIL_DIR": acc, "MAIL_ACCOUNT": os.path.join(acc, "account.json"), "FALKEN_STATE": os.path.join(acc, "st")}
    open(env["MAIL_ACCOUNT"], "w").write("{}")
    saved_env = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        check("mail-never-checked", welcome.mail_card("en", datetime.now()) == ["Not checked yet"])
        os.makedirs(os.path.join(acc, "st", "mail"))
        idx = os.path.join(acc, "st", "mail", "index.json")
        open(idx, "w").write('{"version": 1}')
        check("mail-index-without-time", welcome.mail_card("en", datetime.now()) == ["Not checked yet"])
        open(idx, "w").write("{broken")
        check("mail-index-unreadable-not-a-claim", welcome.mail_card("en", datetime.now()) == ["Nothing new"])
        json.dump({"synced": datetime.now().replace(hour=7, minute=5).timestamp()}, open(idx, "w"))
        check("mail-checked-nothing-new", welcome.mail_card("en", datetime.now()) == ["Nothing new", "Checked 7:05"])
        for lang in LANGS:
            if welcome.width(welcome.said("mail_unchecked", lang)) > 21:
                check(f"mail-unchecked-fits-80-{lang}", False, welcome.said("mail_unchecked", lang))
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v



# --- The cards' sources ----------------------------------------------------------------------------------------

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VEVENT
UID:a1
DTSTART:20261217T193000
DTEND:20261217T210000
SUMMARY:Dinner with Luis \\x1b[2J
END:VEVENT
BEGIN:VEVENT
UID:a2
DTSTART:20261218T090000
DTEND:20261218T100000
SUMMARY:Dentist
END:VEVENT
BEGIN:VEVENT
UID:a3
DTSTART:20261217T080000
DTEND:20261217T090000
SUMMARY:Already over
END:VEVENT
BEGIN:VEVENT
UID:a4
DTSTART:20261220T090000
DTEND:20261220T100000
SUMMARY:Too far ahead
END:VEVENT
END:VCALENDAR
"""


def sources():
    cal = os.path.join(HOME, "Calendar")
    got = welcome.agenda_card("en", NOW)
    check("agenda-no-file-empty-card", got == ["Nothing today or tomorrow", 'Try: "Put the dentist on Tuesday at five"']
          and got[1].hint and got.read == "", (got, getattr(got, "read", None)))
    os.makedirs(cal, exist_ok=True)
    with open(os.path.join(cal, "agenda.ics"), "w") as f:
        f.write(ICS.replace("\\x1b", "\x1b"))
    got = welcome.agenda_card("en", NOW)
    check("agenda-next-two", got == ["19:30 Dinner with Luis [2J", "Tomorrow 9:00 Dentist"], got)
    check("agenda-read-full", got.read == "Today: 19:30 Dinner with Luis [2J. Tomorrow: 9:00 Dentist.", got.read)
    more = ICS.replace("\\x1b[2J", "").replace("END:VCALENDAR", "".join(
        f"BEGIN:VEVENT\nUID:m{i}\nDTSTART:20261218T1{i}0000\nDTEND:20261218T1{i}3000\nSUMMARY:Call {i}\nEND:VEVENT\n"
        for i in range(3)) + "END:VCALENDAR")
    with open(os.path.join(cal, "agenda.ics"), "w") as f:
        f.write(more)
    got = welcome.agenda_card("es", NOW)
    check("agenda-read-all-entries", len(got) == 5 and got.read == "Hoy: 19:30 Dinner with Luis. Mañana: 9:00 Dentist; "
          "10:00 Call 0; 11:00 Call 1; 12:00 Call 2.", (list(got), got.read))
    g = welcome.Gather("es", NOW, budget=2, cards=(("today", welcome.agenda_card), ("computer", lambda l, n: ["x"])))
    shown = g.take()
    check("gather-shows-two-reads-all", shown["today"] == ["19:30 Dinner with Luis", "Mañana 9:00 Dentist"]
          and g.read_text(shown) == got.read, (shown, g.read_text(shown)))
    check("gather-reads-only-shown", g.read_text({"computer": ["x"]}) == "")
    with open(os.path.join(cal, "agenda.ics"), "w") as f:
        f.write(ICS.replace("\\x1b", "\x1b"))
    check("agenda-spanish", welcome.agenda_card("es", NOW) == ["19:30 Dinner with Luis [2J", "Mañana 9:00 Dentist"])
    check("agenda-late-evening", welcome.agenda_card("en", NOW.replace(hour=22)) == ["Tomorrow 9:00 Dentist"])
    got = welcome.agenda_card("es", NOW + timedelta(days=4))
    check("agenda-nothing-ahead", got == ["Nada hoy ni mañana", 'Prueba: "Pon el dentista el martes a las cinco"']
          and got.read == "", got)
    os.chmod(os.path.join(cal, "agenda.ics"), 0)
    try:
        welcome.agenda_card("en", NOW)
        unreadable = os.geteuid() == 0
    except Exception:  # noqa: BLE001
        unreadable = True
    os.chmod(os.path.join(cal, "agenda.ics"), 0o600)
    check("agenda-unreadable-raises", unreadable)
    # mail: no account, then the copy's unread mails of the last days
    got = welcome.mail_card("en", datetime.now())
    check("mail-no-account", got == ["No mail account yet", "Add one: /mail account"] and got[1].hint
          and got.read == "", got)
    got = welcome.mail_card("es", datetime.now())
    check("mail-no-account-es", got == ["Aún no hay cuenta de correo", "Añádela: /mail account"], got)
    help_md = open(os.path.join(OVERLAY, "usr", "share", "osyr", "help.md"), encoding="utf-8").read()
    check("mail-no-account-real-command", "| `/mail account` |" in help_md)
    acc = os.path.join(HOME, ".config", "osyr", "mail")
    os.makedirs(acc, exist_ok=True)
    open(os.path.join(acc, "account.json"), "w").write("{}")
    now = datetime.now()
    got = welcome.mail_card("en", now)
    check("mail-account-never-checked", got == ["Not checked yet"] and got.read == "", got)
    check("mail-account-never-checked-es", welcome.mail_card("es", now) == ["Aún sin revisar"])
    inbox = os.path.join(HOME, "Mail", "Inbox")
    for sub in ("new", "cur", "tmp"):
        os.makedirs(os.path.join(inbox, sub), exist_ok=True)
    for i in range(3):
        open(os.path.join(inbox, "new", f"m{i}"), "w").write("x")
    open(os.path.join(inbox, "cur", "seen:2,S"), "w").write("x")
    open(os.path.join(inbox, "cur", "flagged:2,F"), "w").write("x")
    old = os.path.join(inbox, "cur", "old:2,")
    open(old, "w").write("x")
    t = time.time() - 10 * 86400
    os.utime(old, (t, t))
    open(os.path.join(inbox, "new", ".hidden"), "w").write("x")
    check("mail-counts-new", welcome.mail_card("en", now) == ["4 new"], welcome.mail_card("en", now))
    check("mail-read-same-count", welcome.mail_card("en", now).read == "You have 4 new mails.",
          welcome.mail_card("en", now).read)
    check("mail-catalan", welcome.mail_card("ca", now) == ["4 nous"], welcome.mail_card("ca", now))
    state = os.path.join(os.environ["XDG_STATE_HOME"], "falken", "mail")
    os.makedirs(state, exist_ok=True)
    synced = now.replace(hour=8, minute=5, second=0, microsecond=0)
    json.dump({"version": 1, "synced": synced.timestamp()}, open(os.path.join(state, "index.json"), "w"))
    check("mail-checked", welcome.mail_card("en", now) == ["4 new", "Checked 8:05"], welcome.mail_card("en", now))
    check("mail-spanish", welcome.mail_card("es", now) == ["4 nuevos", "Revisado 8:05"], welcome.mail_card("es", now))
    json.dump({"version": 1, "synced": (synced - timedelta(days=3)).timestamp()}, open(os.path.join(state, "index.json"), "w"))
    got = welcome.mail_card("en", now)
    check("mail-checked-other-day", got and got[1].startswith("Checked ") and ":" not in got[1], got)
    for bad in ("{not json", "[1, 2]", '{"synced": "soon"}', '{"synced": 1e400}', "\xff"):
        open(os.path.join(state, "index.json"), "w").write(bad)
        check(f"mail-bad-index-keeps-count-{bad[:6]}", welcome.mail_card("en", now) == ["4 new"],
              welcome.mail_card("en", now))
    os.chmod(os.path.join(state, "index.json"), 0)
    check("mail-unreadable-index-keeps-count", welcome.mail_card("en", now) == ["4 new"] or os.geteuid() == 0)
    os.chmod(os.path.join(state, "index.json"), 0o600)
    json.dump({"version": 1, "synced": synced.timestamp()}, open(os.path.join(state, "index.json"), "w"))
    # this computer: no battery and no news, then a battery, then the update check's answer (administrators only)
    check("computer-desktop-version", welcome.computer_card("en", NOW) == ["OSYR 0.63.0"], welcome.computer_card("en", NOW))
    bat = os.path.join(SYSFS, "class", "power_supply", "BAT0")
    os.makedirs(bat, exist_ok=True)
    open(os.path.join(bat, "capacity"), "w").write("82\n")
    open(os.path.join(bat, "status"), "w").write("Discharging\n")
    got = welcome.computer_card("en", NOW)
    check("computer-battery", got and got[0] == "Battery 82 %" and got[1].startswith("OSYR"), got)
    open(os.path.join(bat, "status"), "w").write("Charging\n")
    check("computer-charging", welcome.computer_card("es", NOW)[0] == "Batería 82 % · cargando")
    os.makedirs(UPSTATE, exist_ok=True)
    open(os.path.join(UPSTATE, "update-notified"), "w").write("abc123\n")
    open(os.path.join(UPSTATE, "code-commit"), "w").write("def456\n")
    check("computer-update-not-admin", "/update" not in " ".join(welcome.computer_card("en", NOW)))
    is_admin = welcome.is_admin
    welcome.is_admin = lambda: True
    from osyr import slots
    install_info = slots.INSTALL_INFO
    try:
        # the USB stick (no install.conf): /update is not offered, the new version may need a new image
        slots.INSTALL_INFO = os.path.join(HOME, "no-install.conf")
        check("computer-update-stick", welcome.computer_card("en", NOW) == [
            "Battery 82 % · charging", "OSYR 0.63.0 · New OSYR version available"],
              welcome.computer_card("en", NOW))
        # an installed computer: /update brings the new version (code or image)
        slots.INSTALL_INFO = os.path.join(HOME, "install.conf")
        open(slots.INSTALL_INFO, "w").write("SLOT=a\n")
        check("computer-update-admin", welcome.computer_card("en", NOW) == ["Battery 82 % · charging",
                                                                             "OSYR 0.63.0 · Update available: /update"]
              and welcome.computer_card("en", NOW)[1].short == "Update available: /update",
              welcome.computer_card("en", NOW))
        open(os.path.join(UPSTATE, "code-commit"), "w").write("abc123\n")
        got = welcome.computer_card("en", NOW)
        check("computer-up-to-date", got[1].startswith("OSYR"), got)
        os.unlink(os.path.join(bat, "capacity"))
        check("computer-desktop-no-news", welcome.computer_card("en", NOW) == ["OSYR 0.63.0"])
        open(os.path.join(UPSTATE, "update-notified"), "w").write("zzz\n")
        got = welcome.computer_card("en", NOW)
        check("computer-desktop-update", got == ["OSYR 0.63.0 · Update available: /update"], got)
    finally:
        welcome.is_admin = is_admin
        slots.INSTALL_INFO = install_info
        os.unlink(os.path.join(UPSTATE, "update-notified"))


def gathering():
    events = []

    def trace(event, **kw):
        events.append((event, kw))

    def slow(lang, now):
        time.sleep(2)
        return ["late"]

    def broken(lang, now):
        raise OSError("disk on fire")
    t0 = time.monotonic()
    g = welcome.Gather("en", NOW, trace, budget=0.3, cards=(("today", slow), ("mail", broken),
                                                            ("computer", lambda lang, now: ["Battery 50 %"])))
    got = g.take()
    took = time.monotonic() - t0
    check("budget-kept", took < 0.6, took)
    check("late-left-out", "today" not in got and got.get("computer") == ["Battery 50 %"], got)
    check("late-traced", ("welcome_card", {"card": "today", "outcome": "late", "budget_s": 0.3}) in events, events)
    bad = [kw for e, kw in events if kw.get("card") == "mail"]
    check("failure-traced", bad and bad[0]["outcome"] == "failed" and "disk on fire" in bad[0]["error"], events)
    check("failure-left-out", "mail" not in got)
    g = welcome.Gather("en", NOW, trace, budget=0.3, cards=(("today", lambda lang, now: None),))
    check("empty-card-left-out", g.take() == {})
    # a thread that cannot start: that card is left out and traced, the others go on
    import threading
    real = threading.Thread.start
    calls = []

    def refuse(self):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("can't start new thread")
        return real(self)
    threading.Thread.start = refuse
    try:
        g = welcome.Gather("en", NOW, trace, budget=0.3, cards=(("today", lambda lang, now: ["a"]),
                                                                ("mail", lambda lang, now: ["b"])))
        got = g.take()
    finally:
        threading.Thread.start = real
    check("thread-refused-left-out", got == {"mail": ["b"]}, got)
    check("thread-refused-traced", any(kw.get("outcome") == "not started" and kw.get("card") == "today"
                                       for _, kw in events), events[-2:])
    # the real sources with this suite's data, within the budget
    t0 = time.monotonic()
    got = welcome.Gather("en", datetime.now(), trace).take()
    check("real-sources-in-budget", time.monotonic() - t0 < welcome.BUDGET + 0.2 and "mail" in got, (got, events[-3:]))
    check("budget-default", welcome.BUDGET == 0.5)


def names():
    def e(name, gecos):
        return types.SimpleNamespace(pw_name=name, pw_gecos=gecos)
    check("name-gecos", welcome.display_name(e("jn", "José Núñez,,,")) == "José Núñez")
    check("name-login", welcome.display_name(e("marta", "")) == "Marta")
    check("name-factory", welcome.display_name(e("osyr", "OSYR user")) == "")   # (board/osyr/users.txt's comment)
    check("name-factory-root", welcome.display_name(e("root", "root")) == "")
    users = open(os.path.join(ROOT, "board", "osyr", "users.txt"), encoding="utf-8").read()
    gecos = next(x.split(None, 9)[9] for x in users.splitlines() if x.startswith("osyr "))
    check("name-factory-real-comment", welcome.display_name(e("osyr", gecos)) == "", gecos)
    check("name-cleaned", welcome.display_name(e("x", "Ana\x1b[2J")) == "Ana [2J")


def disclaimer():
    st = os.environ["XDG_STATE_HOME"]
    d = os.path.join(st, "osyr")
    for f in ("firstboot-done", "disclaimer-seen"):
        if os.path.exists(os.path.join(d, f)):
            os.unlink(os.path.join(d, f))
    check("disclaimer-due-new-person", welcome.disclaimer_due())
    welcome.disclaimer_seen()
    check("disclaimer-once", not welcome.disclaimer_due())
    os.unlink(os.path.join(d, "disclaimer-seen"))
    open(os.path.join(d, "firstboot-done"), "w").close()
    check("disclaimer-firstboot-showed-it", not welcome.disclaimer_due())
    os.unlink(os.path.join(d, "firstboot-done"))


def messages():
    proc = os.path.join(HOME, "proc")
    os.makedirs(os.path.join(proc, "net"), exist_ok=True)
    head = "Iface\tDestination\tGateway\n"
    open(os.path.join(proc, "net", "route"), "w").write(head)
    open(os.path.join(proc, "net", "ipv6_route"), "w").write("")
    for lang in LANGS:
        s = welcome.fallback_said(lang, "vps", "network", proc)
        check(f"fallback-no-network-{lang}", s == welcome.said("no_network", lang, name="vps") and "Errno" not in s, s)
    open(os.path.join(proc, "net", "route"), "w").write(head + "wlan0\t00000000\t0101A8C0\n")
    check("fallback-network-up", welcome.fallback_said("en", "vps", "network", proc).startswith("vps is not answering"))
    check("fallback-refused", welcome.fallback_said("es", "vps", "refused", proc).startswith("vps no responde"))


def bench_checks():
    import verify

    class Run:
        def __init__(self, files):
            self.files = files

        def home(self, path, when="after"):
            t = self.files.get(path.removeprefix("~/"))
            return None if t is None else {"text": t}
    empty, greet = Run({}), Run({".config/osyr/welcome.conf": "WELCOME=greeting\n"})
    check("bench-default", verify.state(empty, "welcome summary") and not verify.state(empty, "welcome greeting"))
    check("bench-greeting", verify.state(greet, "welcome greeting") and not verify.state(greet, "welcome summary"))
    check("bench-strict", verify.state(Run({".config/osyr/welcome.conf": "WELCOME=neon\n"}), "welcome summary"))
    try:
        verify.state(empty, "welcome neon")
        check("bench-bad-line", False)
    except verify.BadAssertion:
        pass
    import families
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "wordings")) if f["id"].startswith("welcome-")}
    check("bench-families", len(fams) == 14 and all(len(f["turns"][-1][f["langs"][0]]) == 12 for f in fams.values()),
          sorted(fams))
    check("bench-measure-only", all(f["measure_only"] == (f["langs"][0] not in ("es", "en")) for f in fams.values()))
    for fid, done in (("welcome-greeting", "WELCOME=greeting\n"), ("welcome-summary", "WELCOME=summary\n")):
        for lang in LANGS:
            f = fams.get(f"{fid}-{lang}") or {}
            start = {e["path"].replace("~/", ""): e["text"] for e in f.get("setup", {}).get("files", [])}
            want = f.get("expect", {}).get("state", [])
            check(f"bench-{fid}-{lang}", want and not all(verify.state(Run(start), w) for w in want)
                  and all(verify.state(Run({".config/osyr/welcome.conf": done}), w) for w in want), (start, want))


def prompt_and_model():
    src = open(CHAT, encoding="utf-8").read()
    check("tool-text", '"| ui welcome summary|greeting|brand: the chat\'s start screen\\n"' in src)
    check("asks-nothing", '("ui", "welcome")' in src)
    # nothing of the start screen is in the model's instructions
    system = src[src.index("SYSTEM = ("):src.index("SHELL_TEXT = (")]
    check("model-not-told-the-screen", not any(x in system for x in ("Shall I read", "TODAY", "welcome", "LOGON")))
    check("old-start-text-gone", "LOGON: osyr" not in src and "NOT REACHABLE" not in src and "REMOTE AI:" not in src)
    help_md = open(os.path.join(OVERLAY, "usr", "share", "osyr", "help.md"), encoding="utf-8").read()
    check("help-md", "osyr ui welcome greeting" in help_md and "osyr ui welcome brand" in help_md)


# --- The chat itself, in a pseudo-terminal -----------------------------------------------------------------------------

def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def chat_run(env, script, cols=100, timeout=40):
    """osyr-chat in a pseudo-terminal: script = [(bytes the screen must end with or contain, text to type)].
    (True if every step was reached, what was shown)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.clear()
        os.environ.update(env)
        os.execvp(sys.executable, [sys.executable, "-B", CHAT])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, cols, 0, 0))
    out, ok = b"", True
    end = time.time() + timeout
    for want, send in script:
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                try:
                    out += os.read(fd, 65536)
                except OSError:
                    break
            if re.search(want, out):
                break
        else:
            ok = False
            break
        if not re.search(want, out):
            ok = False
            break
        if send is not None:
            time.sleep(0.2)
            os.write(fd, send.encode() + b"\r")
    deadline = time.time() + 3
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        elif b"END OF LINE" in out:
            break
    try:
        os.kill(pid, signal.SIGKILL)   # (our own child only)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
    return ok, out.decode("utf-8", "replace")


def chat_resize(env, first_cols, then_cols, typed=None):
    """osyr-chat at its first prompt in `first_cols` columns, the window resized to `then_cols` (and, if `typed`, that
    text typed before a second resize back). (the output before the resize, after it, after the second one)"""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.clear()
        os.environ.update(env)
        os.execvp(sys.executable, [sys.executable, "-B", CHAT])

    def drain(secs, until=None):
        got, end = b"", time.time() + secs
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                try:
                    got += os.read(fd, 65536)
                except OSError:
                    break
            if until and re.search(until, got):
                break
        return got
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, first_cols, 0, 0))
    before = drain(30, rb"> $")
    time.sleep(0.3)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, then_cols, 0, 0))
    after = drain(3, rb"\x1b\[1A\r> $")
    again = b""
    if typed:
        os.write(fd, typed.encode())
        drain(1)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, first_cols, 0, 0))
        again = drain(2)
    try:
        os.kill(pid, signal.SIGKILL)   # (our own child only)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
    return before.decode("utf-8", "replace"), after.decode("utf-8", "replace"), again.decode("utf-8", "replace")


def chat_cases():
    port = free_port()
    mock = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "tests", "mock_openai.py"), str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.8)
        home = os.path.realpath(tempfile.mkdtemp(prefix="osyr-welcome-chat-"))
        env = {"HOME": home, "XDG_CONFIG_HOME": f"{home}/.config", "XDG_STATE_HOME": f"{home}/.state",
               "XDG_RUNTIME_DIR": home, "OSYR_LIB": LIB, "LANG": "es_ES.UTF-8", "TERM": "xterm-256color",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OSYR_REMOTE_WAIT": "0", "OSYR_SYSFS": SYSFS,
               "OSYR_UPDATE_STATE": UPSTATE}
        cl = [sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {LIB!r}); from osyr.cli import main; "
              "sys.exit(main())"]
        # (the mock's fixed test key: not a secret)
        subprocess.run(cl + ["ai", "add", "mock", "--url", f"http://127.0.0.1:{port}/v1", "--api-key", "secret123",
                             "--key-header", "X-API-Key"], env=env, capture_output=True)
        subprocess.run(cl + ["ai", "use", "mock", "--confirm", "send-mock"], env=env, capture_output=True)
        os.makedirs(f"{home}/Calendar")
        today = datetime.now()
        soon = today.replace(hour=23, minute=59) if today.hour < 23 else today
        open(f"{home}/Calendar/agenda.ics", "w").write(
            "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:t\nBEGIN:VEVENT\nUID:x1\n"
            f"DTSTART:{(today + timedelta(days=1)):%Y%m%d}T090000\nDTEND:{(today + timedelta(days=1)):%Y%m%d}T100000\n"
            "SUMMARY:Dentista\nEND:VEVENT\nEND:VCALENDAR\n")
        log = f"{home}/.state/osyr/chat.log"
        t0 = time.monotonic()
        ok, out = chat_run(env, [(rb"> $", "/help"), (rb"Super\+F1 \(or osyr-help\)[\s\S]*> $", "/exit")])
        shown = plain(out)
        check("chat-opens", ok, shown[-800:])
        check("chat-opens-in-time", time.monotonic() - t0 < 20)
        check("chat-disclaimer-first-time", shown.count("OSYR is still in development") == 2, shown[:600])
        check("chat-summary", "Mañana 9:00 Dentista" in shown and "HOY" in shown and "¿Te lo leo" in shown, shown)
        check("chat-footer", "● Asistente: MOCK 35B" in shown and "/help todo" in shown and re.search(r"\x1b\[1A\r(\x1b\[\?2004h)*> ", out), out[-600:])
        check("chat-no-banner", "LOGON" not in shown and "OSYR LOCAL TERMINAL" not in shown and "REMOTE AI" not in shown)
        check("chat-footer-cleared", "\x1b[J" in out)
        check("chat-help-has-everything", "/permissions shows" in shown and "/mail account" in shown)
        events = [json.loads(x) for x in open(log)] if os.path.exists(log) else []
        w = [e for e in events if e.get("event") == "welcome"]
        check("chat-welcome-traced", w and w[-1].get("kind") == "summary" and "today" in w[-1].get("cards", ""), w)
        # second start: the notice is not shown again (only in /help)
        ok, out = chat_run(env, [(rb"> $", "/exit")])
        check("chat-disclaimer-once", ok and "still in development" not in plain(out), plain(out)[:400])
        # the window is made narrower while the first prompt waits (a second window opened beside it): the terminal
        # re-wraps the long card lines drawn for the old width and they interleave, so the screen is drawn again for
        # the new width: no line wider than the window, plain lines under SIDE_BY_SIDE, the prompt back, nothing lost
        before, after, again = chat_resize(env, 120, 50, typed="ab")
        check("chat-resize-before-has-boxes", "╭" in before and "HOY" in plain(before), plain(before)[-400:])
        check("chat-resize-redraws-for-new-width", "\x1b[3J" in after and "HOY" in plain(after) and "╭" not in after
              and all(welcome.width(x) <= 50 for x in plain(after.replace("\x1b[1A\r> ", "").replace("\x1b[H\x1b[2J\x1b[3J", "")).splitlines()),
              plain(after)[-600:])
        check("chat-resize-prompt-back", after.endswith("\x1b[1A\r> ") and "¿Te lo leo" in plain(after), repr(after[-120:]))
        check("chat-resize-cards-read-again", "Dentista" in plain(after), plain(after)[-500:])
        check("chat-resize-not-while-typing", "\x1b[3J" not in again, repr(again[-200:]))
        # 'yes' to "Shall I read it to you?": what the cards showed, in full, from the same data; no model (the
        # pretend provider's "Remote answer" never shows), always written (the voice's failure told, as answers tell it)
        for said in ("sí", "Sí, por favor, léemelo", "vale", "claro que sí"):
            ok, out = chat_run(env, [(rb"> $", said), (rb"Dentista\.[\s\S]*> $", "/exit")], timeout=60)
            shown = plain(out)
            events = [json.loads(x) for x in open(log)]
            r = [e for e in events if e.get("event") == "welcome_read"]
            check(f"chat-yes-reads-{said}", ok and "Mañana: 9:00 Dentista." in shown and "Remote answer" not in shown
                  and r and r[-1].get("outcome") == "read", (shown[-600:], r[-1:]))
        # a no is taken quietly (the what-now line), anything else goes to the model
        for said in ("no", "no, gracias", "ahora no"):
            ok, out = chat_run(env, [(rb"> $", said), ("¿Qué hacemos\\?[\\s\\S]*> $".encode(), "/exit")], timeout=60)
            shown = plain(out)
            check(f"chat-no-quiet-{said}", ok and "Remote answer" not in shown and "Mañana: 9:00" not in shown,
                  shown[-500:])
        for said in ("si mañana llueve avísame", "so what is on tomorrow", "ja oder nein"):
            ok, out = chat_run(env, [(rb"> $", said), (rb"Remote answer[\s\S]*> $", "/exit")], timeout=60)
            shown = plain(out)
            check(f"chat-other-to-model-{said}", ok and "Mañana: 9:00" not in shown, shown[-500:])
        events = [json.loads(x) for x in open(log)]
        a = [e.get("answer") for e in events if e.get("event") == "welcome_answer"]
        check("chat-answers-traced", a[-10:] == ["yes"] * 4 + ["no"] * 3 + ["other"] * 3, a[-10:])
        # the greeting, the brand; the classic look keeps its banner, with the real login name
        for kind, mark in (("greeting", "PRUEBA A PEDIRME"), ("brand", "Tu ordenador, con un asistente")):
            subprocess.run(cl + ["ui", "welcome", kind], env=env, capture_output=True)
            ok, out = chat_run(env, [(rb"> $", "/exit")])
            check(f"chat-{kind}", ok and mark in plain(out) and "HOY" not in plain(out), plain(out)[-800:])
        subprocess.run(cl + ["ui", "welcome", "summary"], env=env, capture_output=True)
        os.makedirs(f"{home}/.config/osyr", exist_ok=True)
        open(f"{home}/.config/osyr/theme.conf", "w").write("THEME=classic\nACCENT=blue\n")
        import getpass
        ok, out = chat_run(env, [(rb"> $", "/exit")])
        check("chat-classic-banner", ok and "OSYR LOCAL TERMINAL" in out and f"LOGON: {getpass.getuser()}" in out
              and "HOY" in plain(out), plain(out)[:500])
        os.unlink(f"{home}/.config/osyr/theme.conf")
        # without a terminal that takes colours: no escape at all in the screen, the footer as a plain line
        ok, out = chat_run(dict(env, TERM="dumb"), [(rb"> $", "/exit")])
        screen_part = out[:out.rfind("> ")]
        screen_part = screen_part[screen_part.rfind("\x1b[3J") + 4:] if "\x1b[3J" in screen_part else screen_part
        check("chat-dumb-no-colour", ok and "HOY" in screen_part and "\x1b[" not in screen_part
              and "● Asistente: MOCK 35B" in out, repr(screen_part))
        # a first message that wraps over the footer's row: every row it took is cleared and the line written again
        subprocess.run(cl + ["ui", "welcome", "greeting"], env=env, capture_output=True)
        long = "pon el dentista el martes a las cinco y avisame"   # (2 + 47 columns: two rows of 40)
        ok, out = chat_run(env, [(rb"> $", long), (rb"Remote answer[\s\S]*> $", "/exit")], cols=40, timeout=60)
        check("chat-wrapped-first-message", ok and f"\x1b[2A\r\x1b[J> {long}\r\n" in out
              and out.count("\x1b[2A\r\x1b[J") == 1, repr(out[-900:]))
        ok, out = chat_run(env, [(rb"> $", "hola"), (rb"Remote answer[\s\S]*> $", "/exit")], cols=40, timeout=60)
        check("chat-short-first-message", ok and "\x1b[1A\r\x1b[J> hola\r\n" in out, repr(out[-600:]))
        subprocess.run(cl + ["ui", "welcome", "summary"], env=env, capture_output=True)
        # the remote provider cannot be reached: a plain sentence, the error only in the log
        mock.kill()
        mock.wait()
        ok, out = chat_run(env, [(rb"modelo de este ordenador[\s\S]*", None)], timeout=20)
        shown = plain(out)
        check("chat-unreachable-plain", ok and ("mock no responde" in shown or "Aún no hay red" in shown)
              and "Errno" not in shown and "Connection refused" not in shown, shown[-600:])
        events = [json.loads(x) for x in open(log)]
        u = [e for e in events if e.get("event") == "unreachable"]
        check("chat-unreachable-traced", u and u[-1].get("error"), u[-1:])
        provider_situations(cl, port)
    finally:
        if mock.poll() is None:
            mock.kill()
            mock.wait()


def provider_situations(cl, port):
    """The claims that conversations stay here, with a pretend local model (tests/slow_llama.py, no wait): only
    when strictly local (the local model chosen, no second provider, no fallback)."""
    lport = free_port()
    llama = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "tests", "slow_llama.py"), str(lport), "0"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mock = None
    try:
        time.sleep(0.8)
        home = os.path.realpath(tempfile.mkdtemp(prefix="osyr-welcome-local-"))
        env = {"HOME": home, "XDG_CONFIG_HOME": f"{home}/.config", "XDG_STATE_HOME": f"{home}/.state",
               "XDG_RUNTIME_DIR": home, "OSYR_LIB": LIB, "LANG": "es_ES.UTF-8", "TERM": "xterm-256color",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OSYR_REMOTE_WAIT": "0", "OSYR_SYSFS": SYSFS,
               "OSYR_UPDATE_STATE": UPSTATE, "OSYR_LLAMA_PORT": str(lport)}
        os.makedirs(f"{home}/.state/osyr", exist_ok=True)
        open(f"{home}/.state/osyr/disclaimer-seen", "w").close()
        claim, stays = "las conversaciones se quedan en este ordenador", "Tus conversaciones se quedan"
        runs = {}

        def both(tag):
            for kind in ("greeting", "brand"):
                subprocess.run(cl + ["ui", "welcome", kind], env=env, capture_output=True)
                ok, out = chat_run(env, [(rb"> $", "/exit")], cols=170, timeout=30)
                runs[(tag, kind)] = (ok, plain(out))
        both("strict")
        mock = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "tests", "mock_openai.py"), str(port)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.8)
        # (the mock's fixed test key: not a secret)
        r = subprocess.run(cl + ["ai", "add", "mock", "--url", f"http://127.0.0.1:{port}/v1", "--api-key",
                                 "secret123", "--key-header", "X-API-Key"], env=env, capture_output=True, text=True)
        check("chat-claims-add-mock", r.returncode == 0, r.stdout + r.stderr)
        both("second")   # (the local model active; the only remote one configured is the second: aiconf.second)
        subprocess.run(cl + ["ai", "use", "mock", "--confirm", "send-mock"], env=env, capture_output=True)
        both("remote")
        mock.kill()
        mock.wait()
        both("fallback")   # (the mock is not running: the chat falls back to the local model)
        for (tag, kind), (ok, shown) in runs.items():
            name = f"chat-claims-{tag}-{kind}"
            if not ok:
                check(name + "-opens", False, shown[-600:])
                continue
            strict = tag == "strict"
            if kind == "greeting":
                check(name, (claim in shown) == strict and ("● Asistente: MOCK 35B" in shown) == (tag == "remote")
                      and ("● Asistente en este ordenador" in shown) == (tag != "remote"), shown[-400:])
            else:
                check(name, (stays in shown) == strict and ("Modelo local" in shown) == strict
                      and "Sin cuenta en internet" in shown and claim not in shown, shown[-900:])
        check("chat-fallback-said", "modelo de este ordenador" in runs[("fallback", "greeting")][1],
              runs[("fallback", "greeting")][1][-500:])
        subprocess.run(cl + ["ui", "welcome", "summary"], env=env, capture_output=True)
    finally:
        for p in (llama, mock):
            if p is not None and p.poll() is None:
                p.kill()
                p.wait()


def every_width_every_language():
    """Whatever the window's width at draw time, in every language and screen: nothing wider than the window (a line
    wider is cut in pieces by the terminal's own wrapping, and the pieces of the cards interleave)."""
    st = welcome.Style(False)
    bad = []
    for lang in welcome.LANGS:
        for kind in ("summary", "greeting", "brand"):
            for cols in range(20, 141):
                for cards in (CARDS, {}):
                    lines, foot, _ = welcome.screen(kind, lang, "Marta", NOW, cols, st, LOCAL, cards)
                    if not all_fit(lines + [foot], cols):
                        bad.append((lang, kind, cols))
    check("every-width-every-language-fits", not bad, bad[:10])
    # the cards stack: three side by side from SIDE_BY_SIDE, plain lines (one per card) under it
    lines, _, _ = welcome.screen("summary", "es", "Ana", NOW, 60, st, LOCAL, CARDS)
    check("narrow-cards-are-lines", not any("╭" in x for x in lines)
          and sum(1 for x in lines if x.startswith(("HOY", "CORREO", "ESTE ORDENADOR"))) == 3, lines)
    lines, _, _ = welcome.screen("summary", "es", "Ana", NOW, 120, st, LOCAL, CARDS)
    check("wide-cards-are-boxes", sum(1 for x in lines if x.startswith("╭")) == 1 and lines.count(lines[0]) == 1)
    # the greeting follows the local hour in every language (night is not morning)
    for lang in welcome.LANGS:
        night = welcome.said(welcome.part_of_day(NOW.replace(hour=22, minute=55)), lang)
        morn = welcome.said(welcome.part_of_day(NOW.replace(hour=9)), lang)
        check(f"greeting-{lang}-22h55-is-evening", night == welcome.TEXTS[lang]["evening"] and night != morn, night)
    check("greeting-es-night", welcome.said(welcome.part_of_day(NOW.replace(hour=22, minute=55)), "es")
          == "Buenas noches" and welcome.said(welcome.part_of_day(NOW.replace(hour=15)), "es") == "Buenas tardes"
          and welcome.said(welcome.part_of_day(NOW.replace(hour=5)), "es") == "Buenos días")


def main():
    settings()
    carried()
    widths()
    every_width_every_language()
    summary_layouts()
    cards_present_absent()
    other_screens()
    footers()
    languages()
    empty_computer()
    bar_and_footer_names()
    bar_and_footer_dot()
    bar_and_footer_matrix()
    review_fixes()
    sources()
    gathering()
    names()
    disclaimer()
    messages()
    bench_checks()
    prompt_and_model()
    chat_cases()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
