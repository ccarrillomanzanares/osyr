"""The test session's sitecustomize (put in the image's site-packages by sandbox/inside.sh, --system sessions only).

On the image an administrator line runs in a control group of its own, made by the person's systemd user manager
(osyr/shell.py: CGROUP_MODE "require" when /etc/osyr/build-info exists; no scope, no administrator line:
CGROUP_UNAVAILABLE). A test session (bwrap: no user manager, no /sys/fs/cgroup, "0::/") can never make one, so since
that rule came in (18-19 Dec 2026) every family that needs `sudo` could not pass in it. This sets osyr.shell's
CGROUP_MODE to "off" (the old route, which says so) once that module is loaded, and only when the session says it is
a --system one (OSYR_SYSTEM_LOCKED=1). The control-group route itself is tested by tests/security_cases.py.
"""
import importlib.abc
import importlib.util
import os
import sys

if os.environ.get("OSYR_SYSTEM_LOCKED") == "1":   # (set only by `sandbox/session --system`; the benchmark sets OSYR_SANDBOX=0)
    class _Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != "osyr.shell":
                return None
            sys.meta_path.remove(self)
            try:
                spec = importlib.util.find_spec(name)
            finally:
                sys.meta_path.insert(0, self)
            if spec is None or spec.loader is None:
                return None
            real = spec.loader.exec_module

            def exec_module(module, _real=real):
                _real(module)
                module.CGROUP_MODE = "off"
            spec.loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, _Finder())
