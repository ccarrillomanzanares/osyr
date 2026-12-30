#!/usr/bin/env python3
"""The osyr command of a source tree, with the browser looked for where a suite put its fake one (otherbrowser_b_cases
World: a small C program, its host and its link are real). For the suites that run `osyr browser ...` as a program
(browser_cases, browser_sealed_cases). FOX_TREE: the tree (this one by default). OSYR_BROWSER_DIR, _TOP and _UID say
where the fake browser is, to the launcher's module (it reads them in a source tree only) and here to the link's.
The Falken host starts the browser application as a program of its own: apps_folder() makes the FALKEN_APPS folder whose
browser is this file with --app.

The launcher itself never runs: "open the browser" answers as if its window had been shown."""
import json
import os
import sys

sys.dont_write_bytecode = True
TREE = os.environ.get("FOX_TREE") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB = os.path.join(TREE, "board", "osyr", "rootfs-overlay", "usr", "lib")
sys.path[:0] = [os.path.join(LIB, "osyr"), os.path.join(LIB, "falken"), os.path.join(LIB, "falken", "apps", "browser")]


def apps_folder(into):
    """The tree's applications in a folder of its own, the browser started through this file."""
    real = os.path.join(LIB, "falken", "apps")
    os.makedirs(into)
    for name in os.listdir(real):
        if name != "browser.json":
            os.symlink(os.path.join(real, name), os.path.join(into, name))
    with open(os.path.join(into, "browser.json"), "w") as fh:
        json.dump({"name": "browser", "command": [sys.executable, "-B", os.path.abspath(__file__), "--app"]}, fh)
    return into


if __name__ == "__main__":
    import browser_app as B
    import browser_link as L
    L.FIREFOX_BASE = os.environ["OSYR_BROWSER_DIR"]
    L.FIREFOX_TOP = os.environ["OSYR_BROWSER_TOP"]
    L.firefox_uid = lambda: int(os.environ["OSYR_BROWSER_UID"])
    B.show_firefox = lambda stay=False: B.ok({"id": "osyr-browser"})
    B.launch_firefox = lambda args=(), stay=False: (1, "the launcher does not run in the tests")
    if sys.argv[1:] == ["--app"]:
        B.app.run()
        sys.exit(0)
    from osyr import cli
    sys.argv[0] = "osyr"
    sys.exit(cli.main())
