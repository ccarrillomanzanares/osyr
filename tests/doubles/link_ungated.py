#!/usr/bin/env python3
"""The browser's link with every request served as the person's own, with no grant asked: for the suites about cog and
the plumbing between the application, the link and the vault (browser_cases, passwords_cases). Only a test starts it;
the grants are tests/grant_cases.py."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "board",
                                "osyr", "rootfs-overlay", "usr", "lib", "falken", "apps", "browser"))
import browser_link as L  # noqa: E402

L.requester = lambda pid, uid: "person"
real = L.Link.answer


def answer(self, req, peer=None):
    if isinstance(req, dict):
        req = {k: v for k, v in req.items() if k != "grant"}
    return real(self, req, peer)


L.Link.answer = answer
L.IDLE_END = 3600   # (the application starts the real one when none answers; the suite ends this one by link.pid)
L.main()
