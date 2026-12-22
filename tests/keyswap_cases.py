#!/usr/bin/env python3
"""Cases for osyr sys keyboard (osyr/keyswap.py): the list by short names, the swap of Alt and Windows kept in the
person's sway folder, refusals (unknown, ambiguous, a hostile device name), and that the chat lets the bare listing
run and asks for the change.

Usage: tests/keyswap_cases.py     prints the cases that fail; exit code 1 if any. No sway, no root.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
CFG = tempfile.mkdtemp(prefix="osyr-keyswap-")
os.environ["XDG_CONFIG_HOME"] = CFG
os.environ["SWAYSOCK"] = "/nonexistent"
from osyr import cli, keyswap  # noqa: E402

bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


INPUTS = [{"identifier": "1:1:AT_Translated_Set_2_keyboard", "name": "AT Translated Set 2 keyboard", "type": "keyboard"},
          {"identifier": "1118:1917:Microsoft_2.4GHz_Transceiver_v9.0_Keyboard",
           "name": "Microsoft 2.4GHz Transceiver v9.0 Keyboard", "type": "keyboard"},
          {"identifier": "0:0:virtual", "name": "virtual", "type": "keyboard"},
          {"identifier": "2:2:mouse", "name": "Mouse", "type": "pointer"}]
CALLS = []
real_run = subprocess.run


def fake_run(cmd, **kw):
    if cmd[:3] == ["swaymsg", "-t", "get_inputs"]:
        return subprocess.CompletedProcess(cmd, 0, json.dumps(INPUTS), "")
    CALLS.append(cmd)
    return subprocess.CompletedProcess(cmd, 0, "", "")


subprocess.run = fake_run


def run(*words):
    import io
    import contextlib
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(["--json", "sys", "keyboard", *words])
    return rc, json.loads(out.getvalue() or err.getvalue() or "{}")


rc, r = run()
names = [k["name"] for k in r["data"]["keyboards"]]
check("list: two keyboards, virtual and mouse left out", rc == 0 and names == ["AT Translated Set 2 keyboard",
      "Microsoft 2.4GHz Transceiver v9.0 Keyboard"], r)
rc, r = run("swap-alt-win", "on")
check("two keyboards and none named: asks which", rc != 0 and r["code"] == "KEYBOARD_WHICH", r)
rc, r = run("swap-alt-win", "on", "microsoft")
conf = open(keyswap.conf_path()).read()
check("on by a part of the name", rc == 0 and r["data"]["swap_alt_win"] is True and r["data"]["applied"], r)
check("the file has the one line", 'input "1118:1917:Microsoft_2.4GHz_Transceiver_v9.0_Keyboard" xkb_options '
      "altwin:swap_alt_win\n" in conf and conf.count("input ") == 1, conf)
check("swaymsg got it now", CALLS[-1] == ["swaymsg", "input", '"1118:1917:Microsoft_2.4GHz_Transceiver_v9.0_Keyboard"',
                                          "xkb_options", "altwin:swap_alt_win"], CALLS)
rc, r = run()
check("list shows it on", [k["swap_alt_win"] for k in r["data"]["keyboards"]] == [False, True], r)
rc, r = run("swap-alt-win", "on", "AT")
check("a second keyboard adds a line", rc == 0 and open(keyswap.conf_path()).read().count("input ") == 2)
rc, r = run("swap-alt-win", "off", "Microsoft")
check("off removes only that line", rc == 0 and open(keyswap.conf_path()).read().count("input ") == 1
      and CALLS[-1][-1] == '""', CALLS[-1])
rc, r = run("swap-alt-win", "off", "AT")
check("last off removes the file", rc == 0 and not os.path.exists(keyswap.conf_path()))
rc, r = run("swap-alt-win", "on", "nothing")
check("unknown keyboard", rc != 0 and r["code"] == "KEYBOARD_UNKNOWN", r)
rc, r = run("swap-alt-win", "on", "Set")
check("a name part that fits one", rc == 0)
os.remove(keyswap.conf_path())
INPUTS[:] = [{"identifier": '1:1:x"\nexec rm -rf ~', "name": "Evil", "type": "keyboard"}]
rc, r = run("swap-alt-win", "on")
check("a hostile identifier is refused and nothing is written", rc != 0 and r["code"] == "KEYBOARD_ID_REFUSED"
      and not os.path.exists(keyswap.conf_path()), r)
for ident in ('1:1:x;exec rm', '1:1:x\\', "1:1:x'y", "1:1:x y"):
    INPUTS[:] = [{"identifier": ident, "name": "Evil", "type": "keyboard"}]
    rc, r = run("swap-alt-win", "on")
    check(f"refused: {ident!r}", rc != 0 and r["code"] == "KEYBOARD_ID_REFUSED" and not os.path.exists(keyswap.conf_path()), r)
INPUTS[:] = [{"identifier": "1:1:Foo_(Bar),_Baz", "name": "Foo (Bar), Baz", "type": "keyboard"}]
rc, r = run("swap-alt-win", "on")
check("parentheses and commas are quoted, not refused", rc == 0 and open(keyswap.conf_path()).read().count('input "1:1:Foo_(Bar),_Baz" xkb_options') == 1, r)
check("and read back", keyswap.saved() == ["1:1:Foo_(Bar),_Baz"], keyswap.saved())
os.remove(keyswap.conf_path())
INPUTS[:] = [{"identifier": "1:1:A", "name": "Same", "type": "keyboard"}, {"identifier": "1:2:B", "name": "Same", "type": "keyboard"}]
rc, r = run("swap-alt-win", "on", "Sam")
check("two with one name are told apart", rc != 0 and r["code"] == "KEYBOARD_AMBIGUOUS", r)
rc, r = run("swap-alt-win", "on", "Same (2)")
check("... by the second label", rc == 0 and "1:2:B" in open(keyswap.conf_path()).read(), r)
check("short name drops serials", keyswap.short_name("Pad 0123456789AB 00:11:22:33:44:55 X") == "Pad X",
      keyswap.short_name("Pad 0123456789AB 00:11:22:33:44:55 X"))
os.environ.pop("SWAYSOCK")
rc, r = run()
check("no desktop: said", rc != 0 and r["code"] == "KEYBOARD_NO_DESKTOP", r)

chat = open(os.path.join(OVERLAY, "usr", "bin", "osyr-chat")).read()
check("chat: bare 'sys keyboard' runs without a question", '["sys", "keyboard"]' in chat)
check("chat: the command is in the model's list", "sys keyboard swap-alt-win" in chat)

print("\n".join(bad) if bad else "keyswap cases: all passed")
sys.exit(1 if bad else 0)
