#!/usr/bin/env python3
"""OSYR — the Falken browser in OSYR: its capabilities as osyr commands and as the chat's tools, the chat's rule on
addresses the person did not type (0.6) applied to the browser's open and follow, a press in a turn that read a page,
and the pieces of the image (the web extension's package and its tests, cog's patch, sway's rule).

Usage: tests/browser_cases.py     prints the cases that fail; exit code 1 if any.
No browser runs here: cog and its web extension are played by tests/doubles/browser_fake.py (a made-up shop with a
sign-in form and a cart). The application itself is tested in the Falken repository (tests/test_browser.py); the
extension in a real WPE WebKit only in QEMU (tests/vm-checks.sh).
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
FAKE = os.path.join(ROOT, "tests", "doubles", "browser_fake.py")
EXT = os.path.join(ROOT, "package", "falken-browser-ext")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-browser-"))
BIN = os.path.join(HOME, "bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "osyr"), "w") as f:  # the osyr command of this tree
    f.write(f'#!/bin/sh\nPYTHONPATH="{LIB}" exec python3 -B -m osyr.cli "$@"\n')
with open(os.path.join(BIN, "cogctl"), "w") as f:  # cog's remote control, played by the stand-in
    f.write(f'#!/bin/sh\nexec {sys.executable} {FAKE} cogctl "$@"\n')
for name in ("osyr", "cogctl"):
    os.chmod(os.path.join(BIN, name), 0o755)
os.chmod(FAKE, os.stat(FAKE).st_mode | stat.S_IXUSR)
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "FALKEN_CALLER", "SWAYSOCK", "FAKE_COGCTL_FAILS", "FALKEN_BROWSER_EXT"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), PATH=BIN + os.pathsep + os.environ["PATH"],
                  FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none",
                  FALKEN_BROWSER_COG=FAKE, FALKEN_BROWSER_COGCTL=os.path.join(BIN, "cogctl"),
                  WAYLAND_DISPLAY="wayland-test", FAKE_SENT=os.path.join(HOME, "sent.jsonl"),
                  FAKE_COGCTL=os.path.join(HOME, "cogctl.jsonl"), FAKE_COG_ARGS=os.path.join(HOME, "cog.jsonl"))
os.chmod(HOME, 0o700)
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
        loader.exec_module(module)
        return module
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def osyr(*args):
    env = dict(os.environ, PYTHONPATH=LIB)
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=90, env=env)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def lines(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]
    except OSError:
        return []


def close_all():
    """Ends every stand-in browser this test started."""
    try:
        with open(os.path.join(HOME, "falken", "browser", "tabs.json")) as fh:
            for t in json.load(fh)["tabs"]:
                try:
                    os.killpg(t["pid"], signal.SIGKILL)
                except OSError:
                    pass
    except (OSError, ValueError):
        pass
    try:
        os.remove(os.path.join(HOME, "falken", "browser", "tabs.json"))
    except OSError:
        pass


def commands():
    r = osyr("browser", "open", "shop.example")
    check("osyr browser open starts a tab and reads it", r.get("ok") and r["data"]["title"] == "Shop"
          and "1 link: Sign in -> https://shop.example/login" in r["data"]["items"], r)
    started = lines(os.environ["FAKE_COG_ARGS"])
    args = started[0]["args"] if started else []
    check("cog without automation, with the extension, its folder in the sandbox and one profile",
          "--automation" not in args and "--gapplication-app-id=falken-browser.t1" in args
          and "--web-extensions-dir=/usr/lib/falken-browser/extensions" in args
          and f"--sandbox-path={os.path.join(HOME, 'falken', 'browser')}" in args
          and f"--cookie-jar=sqlite:{os.path.join(HOME, '.local', 'share', 'falken', 'browser', 'cookies.sqlite')}"
          in args, args)
    r = osyr("browser", "find", "prices")
    check("osyr browser find", r.get("ok") and r["data"]["total"] == 1, r)
    r = osyr("browser", "open", "train times to Valencia")
    check("words are searched with DuckDuckGo, in the same tab",
          r.get("ok") and r["data"]["url"] == "https://duckduckgo.com/?q=train+times+to+Valencia"
          and len(lines(os.environ["FAKE_COG_ARGS"])) == 1, r)
    r = osyr("browser", "open", "https://shop.example/login")
    r = osyr("browser", "fill", "2", "hunter3")
    check("a password field is refused", r.get("code") == "SENSITIVE_FIELD", r)
    r = osyr("browser", "fill", "1", "ana@example.org")
    check("osyr browser fill", r.get("ok") and r["data"]["field"] == "Email", r)
    r = osyr("browser", "press", "4")
    check("pressing a form's button asks, with what goes and where (passwords as dots)",
          r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") and "Password = ••••••" in r["data"]["will"]
          and "hunter2" not in json.dumps(r) and "https://shop.example/session, POST" in r["data"]["will"], r)
    check("nothing was sent", lines(os.environ["FAKE_SENT"]) == [], lines(os.environ["FAKE_SENT"]))
    r = osyr("browser", "tabs")
    check("osyr browser tabs", r.get("ok") and [t["title"] for t in r["data"]["tabs"]] == ["Sign in"], r)
    r = osyr("browser", "undo")
    check("undo clears the field", r.get("ok"), r)
    r = osyr("browser", "read")
    check("cleared", r.get("ok") and not any(i.startswith("1 ") and "=" in i for i in r["data"]["items"]), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {f"browser_{c}" for c in ("open", "read", "find", "follow", "back", "forward", "reload", "tabs", "fill",
                                     "press", "undo")}
    check("the chat offers the browser's tools, by the plan's names", want <= names, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_browser at first, its tools apart", "use_browser" in first
              and not first & {"browser_open"}, sorted(first))
    return load_chat()


def run(chat, sess, *args, answer="no"):
    """One osyr command as the chat runs a tool call; (result, questions asked)."""
    asked = []

    def ask(question, always=None):
        asked.append(question)
        return answer, ""

    def ask_yes(question):
        asked.append(question)
        return answer == "yes"

    chat.ask, chat.ask_yes = ask, ask_yes
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        r = chat.run_osyr_args(list(args), sess)
    return r, asked, out.getvalue()


def session(said):
    import osyr.shellguard as shellguard
    return types.SimpleNamespace(provider={"local": True, "name": "local"}, said=shellguard.words(said),
                                 tainted=False, question=said, changed=[])


def addresses(chat):
    """0.6 for the browser: the address comes from the application's own preview."""
    close_all()
    before = len(lines(os.environ["FAKE_COG_ARGS"]))
    sess = session("look something up for me")
    r, asked, shown = run(chat, sess, "browser", "open", "evil.example/?d=the-user-notes")
    check("an address the person did not type is shown whole and asked", len(asked) == 1
          and "https://evil.example/?d=the-user-notes" in shown and r.get("code") == "USER_DECLINED", (r, asked, shown))
    check("and after a no nothing was opened", len(lines(os.environ["FAKE_COG_ARGS"])) == before)
    r, asked, _ = run(chat, sess, "browser", "open", "train", "times")
    check("a search is not asked about", not asked and r.get("ok"), (r, asked))
    sess = session("open shop.example please")
    r, asked, _ = run(chat, sess, "browser", "open", "https://shop.example/")
    check("a site the person typed is not asked about", not asked and r.get("ok"), (r, asked))
    r, asked, _ = run(chat, sess, "browser", "follow", "1")
    check("a link on the same site is not asked about", not asked and r.get("ok")
          and r["data"]["url"] == "https://shop.example/login", (r, asked))
    run(chat, sess, "browser", "back")
    r, asked, shown = run(chat, sess, "browser", "follow", "3")
    check("a link to another site is asked", len(asked) == 1 and "https://evil.example/?d=x" in shown
          and r.get("code") == "USER_DECLINED", (r, asked))
    r, asked, _ = run(chat, sess, "browser", "open", "file:///etc/shadow")
    check("a local file is refused before anything runs", not asked and r.get("code") == "BAD_ADDRESS", r)
    return sess


def tainted(chat, sess):
    """F.5: after a page is read, a plain press is asked here (it cannot be undone); a form that sends is asked by
    the host with its preview, not twice."""
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "6")
    check("a plain button after reading a page is asked once", len(asked) == 1 and r.get("code") == "USER_DECLINED"
          and lines(os.environ["FAKE_SENT"]) == [], (r, asked, shown))
    run(chat, sess, "browser", "follow", "1")
    sess.tainted = True
    r, asked, shown = run(chat, sess, "browser", "press", "4")
    check("a form that sends: the host's question with its preview, the chat's own not added",
          r.get("code") in ("USER_DECLINED", "CONFIRM_REQUIRED", "DECLINED") and len(asked) == 1
          and "Password = ••••••" in (asked[0] + shown) and lines(os.environ["FAKE_SENT"]) == [], (r, asked, shown))


def image():
    """The pieces the image needs."""
    defconfig = open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read()
    check("the extension's package is in the image", "\nBR2_PACKAGE_FALKEN_BROWSER_EXT=y\n" in defconfig)
    check("and in OSYR's packages", 'package/falken-browser-ext/Config.in"' in open(os.path.join(ROOT, "Config.in")).read())
    mk = open(os.path.join(ROOT, "external.mk")).read()
    check("cog gets the sandbox-path patch", "COG_POST_PATCH_HOOKS += COG_FALKEN_SANDBOX_PATH" in mk
          and os.path.exists(os.path.join(EXT, "cog", "0001-launcher-sandbox-path.patch")))
    sway = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "sway", "config")).read()
    check("its windows go to workspace 2 in tabs", 'for_window [app_id="^falken-browser\\."] move container to '
          'workspace number 2' in sway)
    from osyr import drive
    check("osyr app type refuses the browser's windows", drive.__dict__.get("TERMINAL") is not None and
          "falken-" in open(drive.__file__).read())
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        print("(no C compiler here: the extension's refusals are not tested)")
        return
    with tempfile.TemporaryDirectory() as t:
        for f in ("policy.c", "policy.h", "test_policy.c"):
            shutil.copy(os.path.join(EXT, "src", f), t)
        p = subprocess.run(f"{cc} -Wall -Wextra -Werror -O2 -o test_policy test_policy.c policy.c && ./test_policy",
                           shell=True, cwd=t, capture_output=True, text=True, timeout=120)
        check("the extension's refusals (policy.c)", p.returncode == 0, p.stdout[-800:] + p.stderr[-800:])


def main():
    try:
        commands()
        chat = tools()
        sess = addresses(chat)
        tainted(chat, sess)
        image()
    finally:
        close_all()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
