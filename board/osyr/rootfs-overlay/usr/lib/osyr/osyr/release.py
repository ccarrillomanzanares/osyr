"""osyr release sign: signs the version that waits, on the maintainer's own computer.

It only runs the script of the repository (scripts/sign-release.sh, installed in the image by post-build.sh), with the
same arguments and environment (OSYR_KEY...): the checks, the questions and the passphrase are the script's own.
The person's alone, at a terminal: a signature is exactly what a misled assistant must not produce. The shell guard
refuses it too (shellguard.signing_run) and osyr-chat does not run it for the assistant. The script runs with the
system's programs first in PATH; its other variables (OSYR_KEY, OSYR_REPO, OSYR_HOST) are this terminal's.
"""
import os
import subprocess
import sys

from .memory import SESSION_ENV
from .result import Result, fail

SCRIPT = "/usr/lib/osyr/sign-release.sh"
USER_ONLY = ("Only the user signs a release, in a terminal of their own (Super+Return): osyr release sign. "
             "Tell them; do not try another way.")


def sign(args):
    if args.json or os.environ.get(SESSION_ENV) or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return fail("USER_ONLY", USER_ONLY)
    if not os.path.isfile(SCRIPT):
        return fail("NOT_IN_THIS_IMAGE", "This system's image does not carry the signing script: update OSYR "
                    "(/update), or run sh sign-release.sh from the repository (scripts/).")
    sys.stdout.flush()
    env = dict(os.environ, PATH=os.pathsep.join(("/usr/bin", "/bin", os.environ.get("PATH") or "/usr/sbin")))
    if subprocess.run(["/bin/sh", SCRIPT, *args.words], env=env).returncode != 0:
        return fail("SIGN_STOPPED", text="The signing did not finish (see above).")
    return Result()


def register(sub):
    # (no help=: the maintainer's own command is in no list; cli.UNLISTED keeps it out of the choices too)
    p = sub.add_parser("release", description="Sign a version, on the computer that holds the release key.")
    p.usage_hint = "Usage: osyr release sign [VERSION COMMIT MANIFEST_SHA256]"
    s = p.add_subparsers(dest="action", required=True)
    g = s.add_parser("sign", help="sign the version that waits (no arguments), or the one named")
    g.add_argument("words", nargs="*", metavar="VERSION COMMIT MANIFEST_SHA256",
                   help="as scripts/publish.sh printed them (or: renew SHA256)")
    g.set_defaults(func=sign)
