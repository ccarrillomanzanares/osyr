#!/usr/bin/env python3
"""The start-up window (usr/lib/osyr/osyr-console): leaving the assistant offers it again instead of
leaving a bare shell (Carlos, 8 Dec 2026: osyr-session from there started a second desktop)."""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console")
CONFIG = os.path.join(HERE, "..", "board/osyr/rootfs-overlay/etc/sway/config")


def run(keys, firstboot_done=True):
    with tempfile.TemporaryDirectory() as d:
        b = os.path.join(d, "bin"); os.makedirs(b); os.makedirs(os.path.join(d, "state/osyr"))
        if firstboot_done:
            open(os.path.join(d, "state/osyr/firstboot-done"), "w").close()
        log = os.path.join(d, "log")
        for name, body in (("osyr-chat", f"echo CHAT >> {log}"), ("osyr-firstboot", "true"),
                           ("bash", f"echo BASH >> {log}")):
            p = os.path.join(b, name)
            with open(p, "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(p, 0o755)
        env = dict(os.environ, PATH=b + ":/usr/bin:/bin", XDG_STATE_HOME=os.path.join(d, "state"))
        subprocess.run(["sh", SCRIPT], input=keys, env=env, capture_output=True, text=True, timeout=20)
        return open(log).read().split() if os.path.exists(log) else []


CASES = [
    ("enter-opens-the-assistant-again", lambda: run("\n\nshell\n") == ["CHAT", "CHAT", "CHAT", "BASH"]),
    ("shell-keeps-a-terminal", lambda: run("shell\n") == ["CHAT", "BASH"]),
    ("end-of-input-keeps-a-terminal", lambda: run("") == ["CHAT", "BASH"]),
    ("no-chat-before-the-first-start-is-done", lambda: run("", firstboot_done=False) == ["BASH"]),
    ("sway-starts-the-console", lambda: 'exec $term --title "OSYR" /usr/lib/osyr/osyr-console' in open(CONFIG).read()),
    ("script-is-executable", lambda: os.access(SCRIPT, os.X_OK)),
]

if __name__ == "__main__":
    bad = [n for n, f in CASES if not f()]
    for n in bad:
        print("FAIL", n)
    print(f"{len(CASES) - len(bad)}/{len(CASES)} passed")
    sys.exit(1 if bad else 0)
