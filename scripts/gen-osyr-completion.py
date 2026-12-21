#!/usr/bin/env python3
"""Writes the bash completion of the osyr command from its parser (osyr/completion.py).

    python3 scripts/gen-osyr-completion.py            (from the repository's root)
    python3 scripts/gen-osyr-completion.py --check    exit 1 if the shipped file is not what the parser gives now
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
sys.dont_write_bytecode = True
from osyr import cli, completion  # noqa: E402

# the applications of the image (Falken's folders), by name: this machine's own may differ
APPS_DIR = os.path.join(LIB, "..", "falken", "apps")


def apps():
    try:
        return sorted(f[:-5] for f in os.listdir(APPS_DIR) if f.endswith(".json"))
    except OSError:
        return []


def build():
    p = cli.build_parser()
    return completion.script(completion.tree_of(p, cli.HIDDEN_OPTION, cli._hidden_step, apps()))


if __name__ == "__main__":
    text = build()
    path = os.path.join(ROOT, completion.SCRIPT)
    if "--check" in sys.argv:
        sys.exit(0 if os.path.exists(path) and open(path).read() == text else 1)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    print(f"wrote {path} ({text.count(chr(10))} lines)")
