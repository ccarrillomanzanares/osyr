"""osyr version — which OSYR this is (read only).

The OSYR version is not the Buildroot one that /etc/os-release used to say. It is written into the
image when it is built (post-build.sh: VERSION in /etc/osyr/build-info and in /etc/os-release) and a code
update writes it again (sync(), from the list of changes the update brings). Shown: the version, the
commit and date of the build, the A/B slot, the code commit if a code update was applied, and the AI model.
"""
import argparse
import os
import re
import sys

from . import ai, doc, slots, update as code
from .result import Result

OS_RELEASE = os.path.join(code.ROOT, "etc/os-release")
SHAPE = re.compile(r"\d+\.\d+\.\d+")


def newest():
    """The version of the code installed (the newest entry of the changes the system carries), or None."""
    for name, _, _ in doc.versions():
        m = SHAPE.fullmatch(name.lstrip("v"))
        if m:
            return m.group(0)
        break
    return None


def installed(info=None):
    info = code.read_kv(code.BUILD_INFO) if info is None else info
    return newest() or info.get("VERSION") or None


def _rewrite(path, changes):
    """Sets KEY=value lines in a KEY=value file (the file a link points at is the one written), keeping the rest.
    Raises OSError if it cannot read or write; the temporary file is never left behind."""
    real = os.path.realpath(path)
    with open(real, encoding="utf-8") as f:
        lines = f.read().splitlines()
    seen = set()
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0]
        if k in changes:
            lines[i] = f"{k}={changes[k]}"
            seen.add(k)
    lines += [f"{k}={v}" for k, v in changes.items() if k not in seen]
    tmp = real + ".osyr-tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sync():
    """build-info and os-release say the version of the code in place (after a code update or its rollback, and at
    every boot, osyr-version-sync.service: 'osyr version --sync'). Raises OSError when a file cannot be read or written; None if no version is known."""
    v = newest()
    if not v:
        return None
    info = code.read_kv(code.BUILD_INFO)
    if info.get("VERSION") != v:
        _rewrite(code.BUILD_INFO, {"VERSION": v})
    cur = code.read_kv(OS_RELEASE)
    want = {"VERSION": f'"{v}"', "VERSION_ID": v, "PRETTY_NAME": f'"OSYR {v}"'}
    if cur.get("VERSION_ID", "").strip('"') != v or cur.get("NAME") != "OSYR":
        if "BUILDROOT_VERSION" not in cur and cur.get("ID") == "buildroot":
            want["BUILDROOT_VERSION"] = cur.get("VERSION_ID", cur.get("VERSION", "")).strip('"')
        want["NAME"] = "OSYR"
        _rewrite(OS_RELEASE, want)
    return v


def model():
    try:
        p = ai.provider()
        name = (ai.local_model_name(p) if p.get("local") else None) or p.get("model")
        return {"provider": p.get("name"), "model": name, "local": bool(p.get("local")), "error": None}
    except (OSError, ValueError, KeyError, AttributeError) as e:  # the version matters more than the model, but say why
        return {"provider": None, "model": None, "local": None, "error": f"{type(e).__name__}: {e}"}


def show(args):
    info = code.read_kv(code.BUILD_INFO)
    slot, slot_error = None, None
    try:
        slot = slots.running(info=slots.INSTALL_INFO)[1]
    except slots.SlotError as e:
        # the plain case (OSYR runs from the USB or a VM, no install.conf) is not a fault
        slot_error = None if not os.path.exists(slots.INSTALL_INFO) else str(e)
    except OSError as e:
        slot_error = f"{type(e).__name__}: {e}"
    try:
        applied = open(code.CURRENT).read().strip() or None
    except OSError:
        applied = None
    commit = info.get("COMMIT")
    data = {"version": installed(info), "commit": None if commit in (None, "unknown") else commit,
            "dirty": info.get("DIRTY") == "yes", "built": info.get("DATE"), "slot": slot, "slot_error": slot_error,
            "code_commit": applied, "ai": model()}
    if not data["version"]:
        return Result(True, "OK", data, "The version is not known on this system: say so, do not guess one.",
                      text="OSYR: the version is not known on this system.")
    lines = [f"OSYR {data['version']}",
             f"Commit: {(data['commit'] or 'unknown')[:10]}{' (modified)' if data['dirty'] else ''}"
             f", built {data['built'] or 'unknown'}",
             f"Slot: {slot.upper() if slot else 'none (' + (slot_error or 'not installed on a disk') + ')'}"]
    if applied:
        lines.append(f"Code updated to commit {applied[:10]}")
    m = data["ai"]
    lines.append(f"AI: {m['model'] or 'unknown'}" + (f" ({m['provider']})" if m["provider"] else "")
                 + (f" [{m['error']}]" if m["error"] else ""))
    return Result(True, "OK", data, text="\n".join(lines))


def sync_command(args):
    """'osyr version --sync' (osyr-version-sync.service, at every boot, as root): sync(), never an exception. Its own
    unit since 9 Dec 2026 (it was an ExecStartPost of osyr-power.service: skipped when the power profile failed, and
    a traceback failed the power unit). A failure is a result with its reason and, under systemd, a warning line in
    the journal (root writes no tools.log: trace.py), which the problem report collects (journal-errors.txt)."""
    try:
        v = sync()
    except Exception as e:  # noqa: BLE001 (the boot goes on; the reason is said)
        error = f"{type(e).__name__}: {e}"[:300]
        if os.environ.get("INVOCATION_ID"):  # (run by systemd: '<4>' is the journal's warning priority)
            print(f"<4>osyr version --sync failed: {error}", file=sys.stderr, flush=True)
        return Result(False, "SYNC_FAILED", {"error": error}, "build-info and os-release were not updated.")
    return Result(True, "OK", {"version": v}, text=f"OSYR {v}" if v else "OSYR: the version is not known.")


def run(args):
    return sync_command(args) if getattr(args, "sync", False) else show(args)


def register(sub):
    p = sub.add_parser("version", help="which OSYR this is: version, commit, build date, slot, AI model")
    p.add_argument("--sync", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=run)
