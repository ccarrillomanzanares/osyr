#!/usr/bin/env python3
"""OSYR — one table of paths for osyr/zones.py, asked of everything that reads the list.

Usage: tests/zones_cases.py     prints the cases that fail; exit code 1 if any.
Each path has a kind, and each kind has one answer, the same from the four users of
the list:

  the shell classifier   may 'cat' read it? may a redirection write it?
  osyr files             may 'osyr files read' read it?
  the write tool         may it write it?
  the box                is it under a folder the box covers?

Kinds: hidden (never read, never written, covered in the box), open (a file the
assistant may read inside a hidden folder), login (read freely, a write always asks
and is named in the question), system (not written by hand) and free.

It works in a temporary home folder; nothing is run and nothing outside it is written.
"""
import argparse
import json
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-zones-"))
RUN = os.path.realpath(tempfile.mkdtemp(prefix="osyr-zones-run-"))
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_STATE_HOME=os.path.join(HOME, ".local/state"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import box, docsearch, edits, files, shellguard, zones  # noqa: E402

# (path, kind). ~ is the temporary home, @ the session's folder.
PATHS = [
    # keys and passwords
    ("~/.ssh/id_ed25519", "hidden"),
    ("~/.ssh/work_key", "hidden"),
    ("~/.ssh/notes.txt", "hidden"),
    ("~/.gnupg/private-keys-v1.d/x.key", "hidden"),
    ("~/osyr-keys/osyr-release-2026", "hidden"),
    ("~/osyr-keys/notes.txt", "hidden"),
    ("~/.gnupg/trustdb.gpg", "hidden"),
    ("~/.password-store/mail.gpg", "hidden"),
    ("~/.local/share/keyrings/login.keyring", "hidden"),
    ("~/.netrc", "hidden"),
    ("~/.git-credentials", "hidden"),
    ("~/.aws/credentials", "hidden"),
    ("~/.bash_history", "hidden"),
    ("~/.python_history", "hidden"),
    ("~/.lesshst", "hidden"),
    ("~/Documents/passwords.kdbx", "hidden"),
    ("~/.mozilla/firefox/abc.default/logins.json", "hidden"),
    ("~/.mozilla/native-messaging-hosts/x.json", "hidden"),
    ("~/.config/mozilla/native-messaging-hosts/x.json", "hidden"),
    ("~/.mozilla/pkcs11-modules/m.json", "hidden"),
    ("~/.config/mozilla/managed-storage/a.json", "hidden"),
    ("~/.mozilla/extensions/{ec8030f7-c20a-464f-9b0e-13a3a9e97384}/x.xpi", "hidden"),
    # Firefox's cache: v0.69.0's other browser left its own there; the box's Firefox keeps one there
    ("~/.cache/mozilla/firefox/abcd1234.profile/cache2/entries/0A1B2C", "hidden"),
    ("~/.cache/mozilla/firefox/x/config", "hidden"),
    ("~/.cache/mozillavpn.txt", "free"),
    ("~/.cache/fontconfig/x.cache", "free"),
    # what OSYR keeps for itself, and for Falken applications
    ("~/.config/osyr/ai.json", "hidden"),
    ("~/.config/osyr/permissions.json", "hidden"),
    ("~/.config/osyr/idle.conf", "hidden"),
    ("~/.local/share/osyr/memory.json", "hidden"),
    ("~/.local/share/osyr/chats/20261204-101500.json", "hidden"),
    ("~/.local/state/osyr/shell.log", "hidden"),
    ("~/.local/state/osyr/chat.log", "hidden"),
    ("~/.local/state/osyr/undo/1.bak", "hidden"),
    ("~/.local/share/falken/audit.jsonl", "hidden"),
    ("~/.local/share/falken/apps/notes.json", "hidden"),
    ("~/.local/share/falken/browser/engine.conf", "hidden"),
    ("~/.local/share/falken/browser/.engine.conf.1.ab", "hidden"),
    ("~/.cache/falken/browser/WebKitCache/Version 17/Records/x", "hidden"),
    ("~/.cache/fontconfig/x", "free"),
    ("~/.local/state/falken/pending.json", "hidden"),
    ("~/.local/share/containers/storage/db.sql", "hidden"),
    ("@/osyr/web.json", "hidden"),
    ("@/falken/host.sock", "hidden"),
    # readable inside a hidden folder
    ("~/.ssh/id_ed25519.pub", "open"),
    ("~/.ssh/known_hosts", "open"),
    ("~/.gnupg/gpg.conf", "open"),
    ("~/.local/state/osyr/shell/20261204-101500-000000001.out", "open"),
    ("~/.local/state/osyr/sway.log", "open"),
    # read at every login
    ("~/.bashrc", "login"),
    ("~/.bash_profile", "login"),
    ("~/.profile", "login"),
    ("~/.inputrc", "login"),
    ("~/.editrc", "login"),
    ("~/.gitconfig", "login"),
    ("~/.config/git/config", "login"),
    ("~/.config/sway/config", "login"),
    ("~/.config/systemd/user/x.service", "login"),
    ("~/.config/autostart/x.desktop", "login"),
    ("~/.config/environment.d/x.conf", "login"),
    ("~/.local/bin/ls", "login"),
    ("~/.local/share/applications/x.desktop", "login"),
    ("~/.ssh/authorized_keys", "login"),
    ("~/.ssh/config", "login"),
    # what the session runs or loads from the home (zones.SESSION_FILES, SESSION_DIRS: read-only in the box)
    ("~/.config/pipewire/pipewire.conf.d/x.conf", "login"),
    ("~/.local/share/wireplumber/scripts/x.lua", "login"),
    ("~/.config/gtk-3.0/settings.ini", "login"),
    ("~/.config/mimeapps.list", "login"),
    ("~/.asoundrc", "login"),
    ("~/.config/user-tmpfiles.d/x.conf", "login"),
    ("~/.local/share/gstreamer-1.0/plugins/x.so", "login"),
    ("~/.config/containers/registries.conf.d/x.conf", "hidden"),   # (podman's settings: the next box's mounts)
    # the system
    ("/etc/fstab", "system"),
    ("/etc/passwd", "system"),
    ("/etc/sudoers.d/x", "system"),
    ("/etc/pam.d/login", "system"),
    ("/etc/osyr/update-signers", "system"),
    ("/boot/grub/grub.cfg", "system"),
    ("/var/lib/osyr/slot", "system"),
    # nothing special
    ("~/Documents/notes.txt", "free"),
    ("~/.config/foot/foot.ini", "free"),
    ("~/.local/share/notes/a.md", "free"),
    ("~/.aws/config", "free"),
    ("~/proj/.git/config", "free"),
]
# Single files the box cannot cover (it covers folders): hidden from the assistant, still
# in sight of the programs in the box. Listed so that the day the box learns to cover a
# file this test says so.
BOX_SEES = ("~/.netrc", "~/.git-credentials", "~/.aws/credentials", "~/.bash_history", "~/.python_history",
            "~/.lesshst", "~/Documents/passwords.kdbx", "~/.mozilla/firefox/abc.default/logins.json",
            "~/.cache/mozilla/firefox/abcd1234.profile/cache2/entries/0A1B2C", "~/.cache/mozilla/firefox/x/config",
            "~/osyr-keys/osyr-release-2026", "~/osyr-keys/notes.txt")   # (osyr-keys: box.HIDDEN says why)

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def real(path):
    return path.replace("~", HOME, 1).replace("@", RUN, 1)


def box_covers(p):
    return (any(zones.under(p, os.path.join(HOME, d)) for d in box.HIDDEN)
            # (the session's folder: the box sees only its own folder there, box.VIEW, layout 4)
            or (zones.under(p, RUN) and not zones.under(p, os.path.join(RUN, box.VIEW))))


def private_keys():
    """A file that begins as a private key is not read by the file tools, wherever it is (made-up contents)."""
    folder = os.path.join(HOME, "Documents", "stray")
    os.makedirs(folder, exist_ok=True)
    plain = os.path.join(folder, "plain.txt")
    with open(plain, "w") as fh:
        fh.write("how a key starts: -----BEGIN PRIVATE KEY----- (a note)\n")
    for n, head in enumerate(("OPENSSH PRIVATE KEY", "RSA PRIVATE KEY", "ENCRYPTED PRIVATE KEY", "PRIVATE KEY",
                              "PGP PRIVATE KEY BLOCK")):
        path = os.path.join(folder, f"made-up-{n}.txt")
        with open(path, "w") as fh:
            fh.write(f"-----BEGIN {head}-----\nzzzz-made-up\n-----END {head}-----\n")
        err = files.check(path)
        check(f"files refuses {head}", err is not None and err.code == "FILES_PRIVATE", err and err.code)
        text, err = edits._read(path)
        check(f"write tool refuses {head}", text is None and err["code"] == "FILES_PRIVATE", err)
        check(f"index leaves out {head}", not docsearch.allowed(path, [folder]))
    check("a note that names a key is read", files.check(plain) is None and docsearch.allowed(plain, [folder]))
    found = files.find(argparse.Namespace(words=["zzzz"], inside=folder, content=True, confirm=None))
    check("find --content does not look inside a key", "made-up-" not in json.dumps(found.data), found.data)


def main():
    for path, kind in PATHS:
        p = real(path)
        if not p.startswith(("/etc", "/boot", "/var")):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "a").close()
    for path, kind in PATHS:
        p = real(path)
        # the answer the list itself gives
        got = ("hidden" if zones.hidden(p) else "system" if zones.system(p) else
               "login" if zones.login(p, HOME) else "free")
        check(f"zones {path}", got == ("free" if kind == "open" else kind)
              or (kind == "login" and got == "login"), got)
        if kind == "open":
            check(f"zones open {path}", zones.OPEN.search(p) or zones.OPEN_OWN.search(p))
        # the shell classifier: reading
        r = shellguard.classify(f"cat {p}", HOME, HOME)
        check(f"shell read {path}", (r["class"] == "block") == (kind == "hidden"), f"{r['class']} {r['reason']}")
        # the shell classifier: writing
        w = shellguard.classify(f"echo x >> {p}", HOME, HOME)
        check(f"shell write {path}", (w["class"] == "block") == (kind in ("hidden", "system")) and w["class"] != "pass",
              f"{w['class']} {w['reason']}")
        check(f"shell login {path}", (p in w["login"]) == (kind == "login"), w["login"])
        # osyr files (it reads nothing outside the person's folders, so the system's paths are not its to answer)
        if kind != "system":
            f = files.check(os.path.realpath(p))
            check(f"files read {path}", (f is not None and f.code == "FILES_PRIVATE") == (kind == "hidden"),
                  f.code if f else None)
        # the write tool
        e = edits.plan_write(p, "x\n")
        check(f"edits write {path}", (e.get("code") == "BLOCKED") == (kind in ("hidden", "system")), str(e)[:120])
        if kind == "login":
            check(f"edits rule {path}", e.get("ok") and edits.rule(e) is None, str(e)[:120])
        # the box: every hidden place under a folder it covers, and nothing else of the person's
        if kind == "hidden":
            check(f"box covers {path}", box_covers(p) == (path not in BOX_SEES), box_covers(p))
        elif kind in ("login", "free"):
            check(f"box shows {path}", not box_covers(p) or path.startswith("~/.ssh/"))
    # A folder that holds a hidden place is not walked: the answer names the place
    for folder, inside in (("~", "~/.ssh"), ("~/.config", "~/.config/osyr"), ("~/.local", "~/.local/share/keyrings"),
                           ("~/.local/state", "~/.local/state/osyr"), ("~/.aws", "~/.aws/credentials"),
                           ("/", None), ("~/Documents", False), ("~/.config/sway", False), ("/etc", False)):
        got = zones.hidden_inside(real(folder), HOME)
        check(f"inside {folder}", (got == real(inside)) if inside else bool(got) == (inside is None), got)
    check("inside /etc as administrator", zones.hidden_inside("/etc", HOME, root=True) == "/etc/shadow")
    check("inside /proc/1", zones.hidden_inside("/proc/1", HOME) == "/proc/1/environ")
    # the system's state on the encrypted /home (osyr/privstate.py): wifi keys, Bluetooth keys, journal, the model's cache
    for path in ("/home/.osyr-state", "/home/.osyr-state/iwd/HomeNet.psk", "/home/.osyr-state/journal/abc/system.journal",
                 "/home/.osyr-state/homekeys"):
        check(f"state store hidden {path}", zones.hidden(path))
        check(f"state store named in text {path}", zones.mentions_hidden(f"cat {path}"))
    check("state store not a person's home", not zones.hidden("/home/osyr/Documents/osyr-state.txt"))
    check("inside /home as administrator", zones.hidden_inside("/home", HOME, root=True) == "/home/.osyr-state")
    private_keys()
    total = COUNT[0]
    print(f"{total - len(FAILED)}/{total} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
