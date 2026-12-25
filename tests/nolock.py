"""The lock check of a suite, apart from the machine's: lockscreen.is_locked() asks pgrep for any swaylock of this
user, and other suites (run at the same time) start programs of that name.

pgrep_stand_in(bindir) puts a pgrep in bindir, for the suite to have first on its PATH: "is swaylock running?" is
the suite's own answer (yes while $HOME/swaylock-up exists); anything else goes to the real pgrep."""
import os
import shlex
import shutil

_PGREP = """#!/bin/sh
for a in "$@"; do last=$a; done
[ "$last" = swaylock ] && { [ -e "$HOME/swaylock-up" ]; exit; }
exec __PGREP__ "$@"
"""
REAL = shutil.which("pgrep") or "/usr/bin/pgrep"   # (found at import, before a suite changes its PATH)


def pgrep_stand_in(bindir):
    os.makedirs(bindir, exist_ok=True)
    path = os.path.join(bindir, "pgrep")
    if os.path.lexists(path):
        os.unlink(path)    # (a link to the real one is replaced, not written through)
    with open(path, "w") as f:
        f.write(_PGREP.replace("__PGREP__", shlex.quote(REAL)))
    os.chmod(path, 0o755)
