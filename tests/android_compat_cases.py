#!/usr/bin/env python3
"""OSYR — the code the phone app (osyr-mobile) ships runs on python.org's Android build, which lacks some POSIX parts.

Usage: tests/android_compat_cases.py    prints what fails; exit code 1 if any.
A real phone (dev13, Android 15) failed every chat turn on time.tzset(), which that build does not have. This scans
the modules osyr-mobile copies (its scripts/osyr-sync.sh: MODULES and PACKAGES below; keep them in step), plus
clock.py, for uses of what the Android build lacks (from its _sysconfig_vars: HAVE_WORKING_TZSET=0, no setuid, no
grp module...) that are not guarded: inside `if hasattr(mod, "name")`, or a try that catches AttributeError /
ImportError (or broader). It also checks the scanner itself on small examples.
"""
import ast
import os
import sys
import tempfile

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr", "osyr")
# osyr-mobile's scripts/osyr-sync.sh copies these (and clock.py is checked too: it may follow)
MODULES = ("__init__.py ai.py appcall.py appsdiag.py claude.py falkencli.py filekey.py memory.py notify.py result.py "
           "shell.py shellguard.py trace.py yesno.py zones.py clock.py").split()
PACKAGES = ("agent", "sync", "call")

# What python.org's Android build (3.14, aarch64) lacks: from its _sysconfig_vars (HAVE_* = 0) and module list
MISSING_ATTRS = {
    "time": {"tzset"},
    "os": {"setuid", "seteuid", "setreuid", "setresuid", "setgid", "setegid", "setregid", "setresgid", "initgroups",
           "getloadavg", "wait3", "chroot", "posix_spawn", "posix_spawnp", "getrandom", "memfd_create",
           "copy_file_range", "ctermid"},
}
MISSING_MODULES = {"grp", "readline", "curses", "_curses", "dbm.gnu", "_gdbm", "dbm.ndbm", "_dbm", "tkinter", "spwd",
                   "nis", "crypt", "multiprocessing", "_posixshmem", "_uuid"}
GUARD_EXC = {"AttributeError", "ImportError", "ModuleNotFoundError", "Exception", "BaseException", "NotImplementedError"}


def _guarded(stack, name):
    for node, field in stack:
        if isinstance(node, ast.If) and field == "body":
            src = ast.unparse(node.test)
            if "hasattr" in src and name.split(".")[-1] in src:
                return True
        if isinstance(node, ast.Try) and field == "body":
            for h in node.handlers:
                if h.type is None:
                    return True
                names = [ast.unparse(t) for t in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type])]
                if any(n.split(".")[-1] in GUARD_EXC for n in names):
                    return True
    return False


def scan_file(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    found = []

    def visit(node, stack):
        hit = None
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.attr in MISSING_ATTRS.get(node.value.id, ()):
                hit = f"{node.value.id}.{node.attr}"
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name in MISSING_MODULES or a.name.split(".")[0] in MISSING_MODULES:
                    hit = a.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if node.module in MISSING_MODULES or node.module.split(".")[0] in MISSING_MODULES:
                hit = node.module
            elif node.module in MISSING_ATTRS:
                for a in node.names:
                    if a.name in MISSING_ATTRS[node.module]:
                        hit = f"{node.module}.{a.name}"
        if hit and not _guarded(stack, hit):
            found.append(f"{path}:{node.lineno}: {hit}")
        for field, value in ast.iter_fields(node):
            for child in (value if isinstance(value, list) else [value]):
                if isinstance(child, ast.AST):
                    visit(child, stack + [(node, field)])
    visit(tree, [])
    return found


def scan(roots):
    out = []
    for root in roots:
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            for f in sorted(files):
                if f.endswith(".py"):
                    out += scan_file(os.path.join(d, f))
    return out



FAILED = []


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


# --- the scanner on examples ------------------------------------------------------------------------------------
EXAMPLES = {
    "import time\ntime.tzset()\n": 1,
    "import time\nif hasattr(time, 'tzset'):\n    time.tzset()\n": 0,
    "import time\ntry:\n    time.tzset()\nexcept AttributeError:\n    pass\n": 0,
    "import time\ntry:\n    time.tzset()\nexcept OSError:\n    pass\n": 1,
    "import grp\n": 1,
    "try:\n    import grp\nexcept ImportError:\n    grp = None\n": 0,
    "import os\nos.setuid(0)\n": 1,
    "from os import getrandom\n": 1,
    "import os\nos.getuid()\nos.fork\n": 0,
    "import multiprocessing\n": 1,
    "import time\nf = getattr(time, 'tzset', None)\n": 0,
}
tmp = tempfile.mkdtemp(prefix="osyr-andscan-")
for i, (src, n) in enumerate(EXAMPLES.items()):
    p = os.path.join(tmp, f"ex{i}.py")
    with open(p, "w") as f:
        f.write(src)
    got = scan_file(p)
    check(f"example-{i}", len(got) == n, f"{src!r}: {got}")

# --- the shipped modules -----------------------------------------------------------------------------------------
files = [os.path.join(LIB, m) for m in MODULES]
check("modules-exist", all(os.path.isfile(f) for f in files), [f for f in files if not os.path.isfile(f)])
found = []
for f in files:
    if os.path.isfile(f):
        found += scan_file(f)
found += scan([os.path.join(LIB, p) for p in PACKAGES])
check("shipped-code-android-safe", not found, "\n  " + "\n  ".join(found))
# --- the phone's clock: no tzset, so the time the model reads comes from zoneinfo (11 Dec 2026: a phone in
# Europe/Madrid told the model 21:04 at 23:04). The C library's zone is UTC here on purpose; the app's zone file wins.
import subprocess  # noqa: E402

zfile = os.path.join(tmp, "zone")
with open(zfile, "w") as f:
    f.write("Europe/Madrid\n")
CLOCK = ("import time, sys\ndel time.tzset\nsys.path.insert(0, %r)\nfrom osyr.agent import core\n"
         "import calendar, os\nprint(core.sent_stamp(calendar.timegm((2026, 12, 11, 22, 4, 0))))\n"
         "print(core.sent_stamp(calendar.timegm((2026, 7, 1, 21, 4, 0))))\nprint(os.environ['TZ'])\n") % os.path.dirname(LIB)
env = dict(os.environ, TZ="UTC", OSYR_TZ_FILE=zfile)
out = subprocess.run([sys.executable, "-c", CLOCK], env=env, capture_output=True, text=True, timeout=60)
want = ["[sent Fri 11 Dec 2026, 23:04 CET]", "[sent Wed 1 Jul 2026, 23:04 CEST]", "Europe/Madrid"]
check("phone-clock-zoneinfo", out.stdout.split("\n")[:3] == want, f"{out.stdout!r} {out.stderr[-300:]!r}")
env["OSYR_TZ_FILE"] = os.path.join(tmp, "none")
env["TZ"] = "America/New_York"
out = subprocess.run([sys.executable, "-c", CLOCK], env=env, capture_output=True, text=True, timeout=60)
check("phone-clock-tz-env", out.stdout.split("\n")[:2] == ["[sent Fri 11 Dec 2026, 17:04 EST]", "[sent Wed 1 Jul 2026, 17:04 EDT]"],
      f"{out.stdout!r} {out.stderr[-300:]!r}")

print(f"android compat: {'all passed' if not FAILED else str(len(FAILED)) + ' failed'} ({len(EXAMPLES) + 4} checks)")
sys.exit(1 if FAILED else 0)
