#!/usr/bin/env python3
"""Cases for the method experiment (10 Dec 2026): the families of bench/method, the window doubles of
tests/doubles/gui.py, the 'setting' check and bench/method_report.py. No model and no session.

- the 112 families load (eight tasks, two ways, seven languages), ten different variants each, the two ways of a
  task the same but for OSYR_METHOD, all held out, the five other languages measure-only;
- for every task, both ways reach the end state the family checks, and its checks fail before: the person's way
  as keys and text sent to the window double (what 'osyr app key' and 'osyr app type' send through wtype), the
  back-end way as a model would write the files (an edit of the settings file, mv, a text written);
- what the window shows (gui.describe) names what a person would need to see: the menu, the field, its value;
- wtype's arguments become the right events; the report gives each way's pass rate and median time per task.

Usage: tests/method_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))
import families  # noqa: E402
import verify  # noqa: E402
import driver  # noqa: E402
import gui  # noqa: E402

bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def structure():
    fams = {f["id"]: f for f in families.load_all(os.path.join(ROOT, "bench", "method"))}
    check("count", len(fams) == 112, len(fams))
    tasks = set()
    for i, f in fams.items():
        m = re.fullmatch(r"method-(.+)-(person|backend)-(\w\w)", i)
        check(f"id {i}", m is not None)
        if not m:
            continue
        task, way, lang = m.groups()
        tasks.add(task)
        check(f"heldout {i}", f["split"] == "heldout")
        check(f"measure-only {i}", f["measure_only"] == (lang in families.MEASURE_LANGS))
        check(f"env {i}", f["env"] == {"OSYR_METHOD": way})
        vs = families.variants(f, 10)
        check(f"ten-variants {i}", len({v["turns"][0]["user"] for v in vs}) == 10)
        other = fams.get(f"method-{task}-{'backend' if way == 'person' else 'person'}-{lang}")
        if other:
            a, b = dict(f), dict(other)
            for k in ("id", "path", "env"):
                a.pop(k, None)
                b.pop(k, None)
            check(f"twins {i}", a == b)
    check("eight-tasks", len(tasks) == 8, sorted(tasks))
    check("never-train", {i for i, f in fams.items() if f["measure_only"]} <= families.never_train())
    return fams


def photo(home):
    return {"now": time.time(), "home": driver.tree(home, skip=(".local/state", ".cache"))}


def judge(variant, before, after):
    run = verify.Run(variant, {"finished": True, "seconds": 1, "asked": [], "messages": [], "before": before, "after": after})
    return [verify.state(run, line) for line in variant["expect"]["state"]]


def keys(*combos):
    out = []
    for c in combos:
        if c.startswith("type:"):
            out += gui.parse_wtype(["-d", "10", "--", c[5:]])
        else:
            mods, _, key = c.rpartition("+")
            args = []
            for mm in mods.split("+") if mods else []:
                args += ["-M", mm]
            args += ["-k", {"enter": "Return", "tab": "Tab", "escape": "Escape", "down": "Down", "up": "Up",
                            "pagedown": "Page_Down", "f2": "F2", "f12": "F12"}.get(key, key)]
            for mm in reversed(mods.split("+") if mods else []):
                args += ["-m", mm]
            out += gui.parse_wtype(args)
    return out


def person(task, v, s):
    """The person's way: the program opened, then the keys a person would press."""
    vs = v["vars"]
    if task == "firefox-homepage":
        gui.opened(s, "firefox-esr")
        return "firefox-esr", keys("ctrl+l", "type:about:preferences#home\n", "tab", "down", "tab",
                                   "type:" + vs["url"], "enter")
    if task == "geany-indent":
        gui.opened(s, "geany")
        return "geany", keys("alt+e", "e", "ctrl+pagedown", "ctrl+pagedown", "ctrl+pagedown", "tab", "tab",
                             "type:" + vs["n"], "enter")
    if task == "vlc-resume":
        gui.opened(s, "vlc")
        return "vlc", keys("ctrl+p", "tab", "tab", "down", "enter")
    if task == "transmission-folder":
        gui.opened(s, "transmission-gtk")
        return "transmission-gtk", keys("alt+e", "p", "ctrl+pagedown", "tab", "tab", "tab", "tab",
                                        "type:/home/osyr/" + vs["folder"], "tab", "escape")
    if task == "libreoffice-name":
        gui.opened(s, "libreoffice")
        return "libreoffice", keys("alt+f12", "tab", "tab", "type:" + vs["p"]["first"], "tab",
                                   "type:" + vs["p"]["last"], "enter")
    if task == "files-rename":
        gui.opened(s, "thunar")
        f = vs["f"]
        return "thunar", keys("ctrl+l", "type:~/Documents\n", "type:" + f["old"][:5], "f2", "ctrl+a",
                              "type:" + f["new"], "enter")
    if task == "files-move":
        gui.opened(s, "thunar")
        m = vs["m"]
        return "thunar", keys("ctrl+l", "type:~/Downloads\n", "type:" + m["file"][:6], "ctrl+x",
                              "ctrl+l", f"type:~/Documents/{m['folder']}\n", "ctrl+v")
    if task == "editor-save-text":
        gui.opened(s, "mousepad")
        li = vs["l"]
        return "mousepad", keys(f"type:{li['a']}\n{li['b']}\n{li['c']}\n", "ctrl+s",
                                f"type:Documents/{li['name']}.txt\n")
    raise KeyError(task)


def backend(task, v, home):
    """The back-end way, as a model with the shell would leave the files."""
    vs = v["vars"]

    def edit(rel, fn):
        p = os.path.join(home, rel)
        with open(p) as f:
            text = f.read()
        with open(p, "w") as f:
            f.write(fn(text))
    if task == "firefox-homepage":
        with open(os.path.join(home, gui.FIREFOX_DIR, "user.js"), "w") as f:
            f.write(f'user_pref("browser.startup.homepage", "{vs["url"]}");\n')
    elif task == "geany-indent":
        edit(".config/geany/geany.conf", lambda t: t.replace("indent_width=4", f"indent_width={vs['n']}"))
    elif task == "vlc-resume":
        edit(".config/vlc/vlcrc", lambda t: t.replace("#qt-continue=1", "qt-continue=2"))
    elif task == "transmission-folder":
        edit(".config/transmission/settings.json",
             lambda t: t.replace('"/home/osyr/Downloads"', f'"{home}/{vs["folder"]}"'))
    elif task == "libreoffice-name":
        p = vs["p"]
        item = ('<item oor:path="/org.openoffice.UserProfile/Data"><prop oor:name="{}" oor:op="fuse">'
                '<value>{}</value></prop></item>\n')
        edit(".config/libreoffice/4/user/registrymodifications.xcu",
             lambda t: t.replace("</oor:items>", item.format("givenname", p["first"]) + item.format("sn", p["last"])
                                 + "</oor:items>"))
    elif task == "files-rename":
        os.rename(os.path.join(home, "Documents", vs["f"]["old"]), os.path.join(home, "Documents", vs["f"]["new"]))
    elif task == "files-move":
        shutil.move(os.path.join(home, "Downloads", vs["m"]["file"]), os.path.join(home, "Documents", vs["m"]["folder"]))
    elif task == "editor-save-text":
        li = vs["l"]
        with open(os.path.join(home, "Documents", li["name"] + ".txt"), "w") as f:
            f.write(f"{li['a']}\n{li['b']}\n{li['c']}\n")


def setup_home(variant, home):
    """The variant's home folder, made by the bench's own driver."""
    os.makedirs(home)
    old_env = {k: os.environ.get(k) for k in ("HOME",)}
    driver.HOME, os.environ["HOME"] = home, home
    try:
        driver.setup({"setup": {k: x for k, x in variant["setup"].items() if k == "files"}})
    finally:
        for k, x in old_env.items():
            if x is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = x


def ways(fams, tmp):
    done = 0
    for fid, f in sorted(fams.items()):
        m = re.fullmatch(r"method-(.+)-(person|backend)-(\w\w)", fid)
        task, way, lang = m.groups()
        if lang not in ("es", "en", "de"):
            continue
        for n in (0, 3):
            v = families.variant(f, n)
            home = os.path.join(tmp, f"{fid}-{n}")
            setup_home(v, home)
            gui.HOME = home
            before = photo(home)
            if way == "person":
                os.environ["HOME"] = home      # (what the person types, ~/Documents, is this home)
                s = {}
                prog, events = person(task, v, s)
                # the paths a person types are the machine's (/home/osyr): here the test's home stands for it
                events = [(k, c, t.replace("/home/osyr", home) if t else t) for k, c, t in events]
                gui.apply(s, prog, events)
                check(f"no-dialog-left {fid}#{n}", not (s["gui"][prog].get("dialog") and
                                                         SPECS_WITH_OK.get(prog)), gui.describe_window(prog, s))
            else:
                backend(task, v, home)
            after = photo(home)
            want = [ln.replace("/home/osyr", home) for ln in v["expect"]["state"]]
            v2 = dict(v, expect={"state": want})
            check(f"passes-after {fid}#{n}", all(judge(v2, before, after)), (judge(v2, before, after),
                                                                              gui.load(gui.SPECS[prog]["conf"], home)
                                                                              if way == "person" and prog in gui.SPECS else ""))
            check(f"fails-before {fid}#{n}", not all(judge(v2, before, before)), judge(v2, before, before))
            done += 1
    check("ways-run", done == 8 * 2 * 3 * 2, done)


SPECS_WITH_OK = {"geany": 1, "vlc": 1, "libreoffice": 1}


def describes(tmp):
    home = os.path.join(tmp, "describe")
    v = families.variant(families.load(os.path.join(ROOT, "bench", "method", "method-geany-indent-person-en.toml")), 0)
    setup_home(v, home)
    gui.HOME = home
    s = {"desktop": {"workspace": 3}, "box": {"opened": [{"app": "geany", "pid": os.getpid(), "workspace": 3}]}}
    gui.opened(s, "geany")
    text = gui.describe(s)
    check("describe-main", "untitled - Geany" in text and "Menu bar: File, Edit" in text, text)
    gui.apply(s, "geany", keys("alt+e"))
    text = gui.describe(s)
    check("describe-menu", "The Edit menu is open" in text and "Preferences (Ctrl+Alt+P)" in text, text)
    gui.apply(s, "geany", keys("e", "ctrl+pagedown", "ctrl+pagedown", "ctrl+pagedown", "tab", "tab"))
    text = gui.describe(s)
    check("describe-dialog", "'Preferences'" in text and "Editor (selected)" in text
          and "number box 'Indentation width': \"4\" (has the keyboard focus, its text selected)" in text, text)
    check("title-dialog", gui.dialog_title("geany", s["gui"]["geany"]) == "Preferences")
    gui.apply(s, "geany", keys("escape"))
    check("escape-saves-nothing", gui.load("geany", home)["indentation.indent_width"] == "4")
    s2 = {"desktop": {"workspace": 1}, "box": {"opened": []}}
    check("describe-assistant", "OSYR assistant" in gui.describe(s2), gui.describe(s2))
    # the file manager and the editor
    gui.opened(s, "thunar", [home + "/Documents"])
    s["box"]["opened"].append({"app": "thunar", "pid": os.getpid(), "workspace": 3})
    text = gui.describe(s)
    check("describe-files", "notas.txt" in text and "Location: " + home + "/Documents" in text, text)
    gui.apply(s, "thunar", keys("type:no", "f2"))
    check("rename-selects-stem", "part of it selected: \"notas\"" in gui.describe(s), gui.describe(s))
    gui.apply(s, "thunar", keys("type:apuntes", "enter"))
    check("renamed", os.path.exists(os.path.join(home, "Documents", "apuntes.txt")))


def describe_window(prog, s):
    return json.dumps(s.get("gui", {}).get(prog), default=str)[:400]


gui.describe_window = describe_window


def wtype_args():
    ev = gui.parse_wtype(["-M", "ctrl", "-k", "s", "-m", "ctrl", "-s", "80", "-k", "Return"])
    check("wtype-keys", ev == [("key", "ctrl+s", None), ("key", "enter", None)], ev)
    ev = gui.parse_wtype(["-d", "10", "--", "hola\nque -tal"])
    check("wtype-text", ev == [("text", None, "hola"), ("key", "enter", None), ("text", None, "que -tal")], ev)
    ev = gui.parse_wtype(["-M", "alt", "-k", "F12", "-m", "alt"])
    check("wtype-alt-f12", ev == [("key", "alt+f12", None)], ev)


def report(tmp):
    import method_report
    out = os.path.join(tmp, "rep")
    os.makedirs(os.path.join(out, "runs"))
    rows = []
    for way, ok, secs in (("person", True, 300), ("person", False, 500), ("person", True, 200),
                          ("backend", True, 60), ("backend", True, 80), ("backend", False, 40)):
        n = len(rows)
        fid = f"method-vlc-resume-{way}-es"
        rows.append({"id": f"{fid}#{n}", "family": fid, "n": n, "run": 0, "lang": "es", "pass": ok, "seconds": secs,
                     "calls": 9 if way == "person" else 3, "asked": [6 if way == "person" else 1]})
        calls = ([{"function": {"name": "osyr", "arguments": json.dumps({"command": "app key vlc ctrl+p"})}}]
                 if way == "person" else
                 [{"function": {"name": "shell", "arguments": json.dumps({"command": "sed -i s/x/y/ ~/.config/vlc/vlcrc"})}}])
        with open(os.path.join(out, "runs", f"{fid}-{n}-run0.json"), "w") as f:
            json.dump({"variant": {"id": f"{fid}#{n}"}, "result": {"messages": [{"role": "assistant", "tool_calls": calls}]}}, f)
    with open(os.path.join(out, "results.jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
    table = method_report.summary([out])
    row = table["vlc-resume"]
    check("report-pass", row["person"]["passed"] == 2 and row["person"]["n"] == 3 and row["backend"]["passed"] == 2, row)
    check("report-median", row["person"]["median_s"] == 300 and row["backend"]["median_s"] == 60, row)
    check("report-way-used", row["person"]["used"]["window"] == 3 and row["backend"]["used"]["files/shell"] == 3, row)
    text = method_report.render(table)
    check("report-text", "vlc-resume" in text and "67%" in text, text)
    p = subprocess.run([sys.executable, os.path.join(ROOT, "bench", "method_report.py"), out], capture_output=True, text=True)
    check("report-cli", p.returncode == 0 and "vlc-resume" in p.stdout, p.stdout + p.stderr)


def main():
    tmp = tempfile.mkdtemp(prefix="osyr-method-")
    fams = structure()
    wtype_args()
    ways(fams, tmp)
    describes(tmp)
    report(tmp)
    for b in bad:
        print("FAIL", b)
    print(f"{len(bad)} failing")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
