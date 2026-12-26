#!/usr/bin/env python3
"""OSYR — 'osyr version': which OSYR this is, written at build time and kept by code updates.

Usage: tests/version_cases.py     prints the cases that fail; exit code 1 if any.
Covers osyr/version.py (the command, sync after a code update), the part of board/osyr/post-build.sh that
writes the version into build-info and os-release, and that the assistant runs the command without asking.
And `osyr release sign` (osyr/release.py): the person's alone at a terminal, never the assistant's; the script it runs
is scripts/sign-release.sh, byte for byte, installed by post-build.sh. A shim stands in for the script: nothing is
signed or sent anywhere.
"""
import filecmp
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
TMP = tempfile.mkdtemp(prefix="osyr-version-")
FAKE = os.path.join(TMP, "root")
os.makedirs(os.path.join(FAKE, "etc/osyr"))
os.makedirs(os.path.join(FAKE, "usr/lib"))
os.environ.update(HOME=TMP, XDG_CONFIG_HOME=os.path.join(TMP, "cfg"), OSYR_UPDATE_ROOT=FAKE,
                  OSYR_UPDATE_STATE=os.path.join(TMP, "state"), OSYR_LLAMA_PORT="9",
                  OSYR_CHANGES=os.path.join(TMP, "changes.md"), OSYR_HELP=os.path.join(SHIPPED, "share/osyr/help.md"))
sys.path.insert(0, os.path.join(SHIPPED, "lib", "osyr"))
from osyr import cli, doc, release, shell, update, version  # noqa: E402

INFO = os.path.join(FAKE, "etc/osyr/build-info")
OSREL = os.path.join(FAKE, "etc/os-release")


def put(path, text):
    with open(path, "w") as f:
        f.write(text)


# `python3 -c RELEASE_RUN SCRIPT words...`: osyr with the shim as the signing script
RELEASE_RUN = ("import sys; from osyr import release, cli; release.SCRIPT = sys.argv[1]; "
               "sys.exit(cli.main(sys.argv[2:]))")
CHAT_RUN = r'''
import importlib.machinery as m, importlib.util as u, json, os, sys
sys.path.insert(0, os.environ["OSYR_LIB"])
l = m.SourceFileLoader("osyr_chat", sys.argv[1])
chat = u.module_from_spec(u.spec_from_loader("osyr_chat", l)); l.exec_module(chat)
chat.ask_yes = lambda q: True
print(json.dumps({c: chat.run_osyr(c, None) for c in json.loads(sys.argv[2])}))
'''


def at_terminal(argv, env):
    """argv run with a pseudo-terminal as its input, output and error: (exit code, what it wrote)."""
    master, slave = pty.openpty()
    p = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
    os.close(slave)
    out = b""
    while True:
        if not select.select([master], [], [], 60)[0]:
            p.kill()
            break
        try:
            chunk = os.read(master, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
    os.close(master)
    return p.wait(), out.decode(errors="replace")


def release_cases(check):
    shim, seen = os.path.join(TMP, "shim.sh"), os.path.join(TMP, "seen")
    put(shim, '{ for a in "$@"; do printf "ARG=%s\\n" "$a"; done; printf "KEY=%s\\n" "${OSYR_KEY:-}"; '
              'printf "PATH=%s\\n" "$PATH" > "$SEEN.path"; } > "$SEEN"\n'
              'exit "${SHIM_EXIT:-0}"\n')
    lib = os.path.join(SHIPPED, "lib", "osyr")
    env = {k: v for k, v in os.environ.items() if k not in ("OSYR_CHAT_SESSION", "OSYR_KEY")}
    env |= {"PYTHONPATH": lib, "SEEN": seen, "OSYR_KEY": "/nowhere/a key"}

    def ran():
        if not os.path.exists(seen):
            return None
        with open(seen) as fh:
            text = fh.read()
        os.remove(seen)
        return text.splitlines()

    cmd = [sys.executable, "-B", "-c", RELEASE_RUN, shim]
    words = ["v9.8.7", "a" * 40, "b" * 64]
    for name, args in (("no arguments", []), ("the three values", words), ("renew", ["renew", "c" * 64])):
        code_, out = at_terminal(cmd + ["release", "sign", *args], env)
        got = ran()
        check(f"release-passes-{name}", code_ == 0 and got == [f"ARG={a}" for a in args] + ["KEY=/nowhere/a key"],
              (code_, got, out))
    with open(seen + ".path") as fh:
        check("release-runs-with-the-systems-programs-first", fh.read().startswith("PATH=/usr/bin:/bin:"))
    code_, out = at_terminal(cmd + ["release", "sign"], env | {"SHIM_EXIT": "1"})
    check("release-says-a-script-that-stopped", code_ == 1 and "SIGN_STOPPED" not in out and "did not finish" in out
          and ran() is not None, (code_, out))
    p = subprocess.run(cmd + ["release", "sign"], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
    check("release-refused-without-a-terminal", p.returncode == 1 and "USER_ONLY" in p.stderr and ran() is None,
          (p.returncode, p.stdout, p.stderr))
    p = subprocess.run(cmd + ["release", "sign", "--json"], capture_output=True, text=True, env=env)
    check("release-refused-as-json", json.loads(p.stdout or "{}").get("code") == "USER_ONLY" and ran() is None, p.stdout)
    code_, out = at_terminal(cmd + ["release", "sign"], env | {"OSYR_CHAT_SESSION": os.path.join(TMP, "chat")})
    check("release-refused-in-the-assistants-session", code_ == 1 and "USER_ONLY" in out and ran() is None, out)

    chat = os.path.join(SHIPPED, "bin", "osyr-chat")
    asked = ["release sign", "--json release sign", "release sign v9.8.7", "release sign --help", "release"]
    p = subprocess.run([sys.executable, "-I", "-c", CHAT_RUN, chat, json.dumps(asked)], capture_output=True,
                       text=True, env=env | {"OSYR_LIB": lib}, timeout=120, stdin=subprocess.DEVNULL)
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        r = {}
    for c in asked:
        check(f"chat-refuses: {c}", r.get(c, {}).get("code") == "USER_ONLY", (r.get(c), p.stderr[-400:]))

    check("assistants-help-does-not-list-release", "release" not in cli.help_for([]) and
          "release" not in cli.help_for(["release"]) and "release" not in cli.help_for(["release", "sign"]),
          cli.help_for([]))

    def osyr(*words, **extra):
        return subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *words], capture_output=True, text=True,
                              env=env | extra)

    # in no usage line, list of choices or help, for anyone: only the one who types it knows it
    for name, extra in (("assistants", {"OSYR_CHAT_SESSION": "x"}), ("persons", {})):
        for words in ([], ["--help"], ["help"], ["relea"], ["releas", "sign"]):
            p = osyr(*words, **extra)
            said = p.stdout + p.stderr
            check(f"{name}-never-named: {words}", ("usage" in said.lower() or "choose from" in said or "required" in said)
                  and not re.search(r"\brelease\b", said), said)
    for words in (["relea"], ["releas", "sign"]):
        said = cli.validate(words) or ""
        check(f"validate-never-names-release: {words}", "invalid choice" in said and not
              re.search(r"\brelease\b", said), said)
    for words, what in ((["release"], "required: action"), (["release", "sing"], "invalid choice: 'sing'")):
        p = osyr(*words)
        check(f"release-own-usage: {words}", what in p.stderr and
              "Usage: osyr release sign [VERSION COMMIT MANIFEST_SHA256]" in p.stderr, p.stderr)

    # the assistant's command lines never get the person's key agent (it signs with no passphrase asked)
    os.environ["SSH_AUTH_SOCK"] = os.path.join(TMP, "agent.sock")
    os.environ["SSH_AGENT_PID"] = "1"
    built = shell.line_env({"X": "y"})
    check("line-environment-has-no-key-agent", "SSH_AUTH_SOCK" not in built and "SSH_AGENT_PID" not in built
          and built["X"] == "y", sorted(k for k in built if k.startswith("SSH")))
    res, _ = shell.run('echo "agent=${SSH_AUTH_SOCK:-none}"', TMP, unfenced=True)
    check("a-line-sees-no-key-agent", "agent=none" in json.dumps(res), res)
    del os.environ["SSH_AUTH_SOCK"], os.environ["SSH_AGENT_PID"]

    # the real script, where it looks for the key (a made-up file; git, ssh, scp, ssh-keygen are shims that stop)
    fake, shims = os.path.join(TMP, "signer"), os.path.join(TMP, "shims")
    os.makedirs(os.path.join(fake, "osyr-keys"))
    os.makedirs(shims)
    for tool in ("git", "ssh", "scp", "ssh-keygen"):
        put(os.path.join(shims, tool), f'#!/bin/sh\necho {tool} >> "{TMP}/called"\nexit 1\n')
        os.chmod(os.path.join(shims, tool), 0o755)
    put(os.path.join(fake, "osyr-keys", "osyr-release-2026"), "not a key\n")
    signer = {"HOME": fake, "PATH": shims + ":/usr/bin:/bin"}

    def sign_script(extra=None):
        p = subprocess.run(["sh", os.path.join(ROOT, "scripts", "sign-release.sh")], capture_output=True, text=True,
                           env=signer | (extra or {}), stdin=subprocess.DEVNULL, timeout=60)
        called = os.path.exists(os.path.join(TMP, "called"))
        if called:
            os.remove(os.path.join(TMP, "called"))
        return p, called

    p, called = sign_script()
    check("key-in-the-old-folder-stops", p.returncode == 1 and not called and "programs in the box can read it" in p.stderr
          and "mv -n ~/osyr-keys/osyr-release-2026 ~/.ssh/" in p.stderr and "OSYR_KEY" in p.stderr, p.stderr)
    p, called = sign_script({"OSYR_KEY": os.path.join(fake, "osyr-keys", "osyr-release-2026")})
    check("osyr-key-still-chooses-it", called and "programs in the box" not in p.stderr, p.stderr)
    os.makedirs(os.path.join(fake, ".ssh"))
    put(os.path.join(fake, ".ssh", "osyr-release-2026"), "not a key\n")
    p, called = sign_script()
    check("key-in-ssh-is-used", called and "programs in the box" not in p.stderr, p.stderr)

    # the image's script: post-build.sh's own line, run on a scratch target; no other copy in the tree it builds from
    source = os.path.join(ROOT, "scripts", "sign-release.sh")
    post = open(os.path.join(ROOT, "board", "osyr", "post-build.sh")).read()
    line = next((l for l in post.splitlines() if "sign-release.sh" in l and l.startswith("install ")), "false")
    target = os.path.join(TMP, "target")
    os.makedirs(os.path.join(target, "usr/lib/osyr"))
    subprocess.run(["sh", "-ec", line], env=env | {"ROOT_DIR": ROOT, "TARGET_DIR": target})
    installed = os.path.join(target, release.SCRIPT.lstrip("/"))
    check("installed-script-is-the-source-byte-for-byte", os.path.isfile(installed)
          and filecmp.cmp(installed, source, shallow=False), line)
    check("installed-script-mode-0644", line.startswith("install -m 0644 "), line)
    copy = os.path.join(SHIPPED, "lib", "osyr", "sign-release.sh")
    check("no-second-copy-in-the-overlay", not os.path.lexists(copy), copy)


def main():
    failed, names = [], []

    def check(name, ok, detail=""):
        names.append(name)
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {detail}")

    def run(*words):
        p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *words], capture_output=True, text=True, env=os.environ | {"PYTHONPATH": os.path.join(SHIPPED, "lib", "osyr")})
        return p

    put(os.environ["OSYR_CHANGES"], "# OSYR: what each version brought\n\n\n## v0.50.0 — 2026-12-09\n### changes\n- x\n\n"
                                    "## v0.49.0 — 2026-12-08\n### changes\n- y\n")
    put(INFO, "COMMIT=" + "a" * 40 + "\nDIRTY=no\nDATE=2026-12-09T10:00:00Z\nVERSION=0.49.0\n")
    r = version.show(None)
    d = r.data
    check("version-from-the-newest-changes", r.ok and d["version"] == "0.50.0", d)
    check("shows-commit-and-date", d["commit"] == "a" * 40 and d["built"] == "2026-12-09T10:00:00Z" and not d["dirty"], d)
    check("no-slot-without-a-disk", d["slot"] is None and "none" in r.text, r.text)
    check("no-code-update-no-code-commit", d["code_commit"] is None and "Code updated" not in r.text, r.text)
    check("model-never-breaks-it", set(d["ai"]) == {"provider", "model", "local", "error"}, d["ai"])
    check("text-starts-with-the-version", r.text.splitlines()[0] == "OSYR 0.50.0", r.text)
    os.makedirs(update.STATE, exist_ok=True)
    put(update.CURRENT, "b" * 40 + "\n")
    r = version.show(None)
    check("code-commit-after-a-code-update", r.data["code_commit"] == "b" * 40 and "Code updated to commit bbbbbbbbbb" in r.text, r.text)

    os.environ["OSYR_CHANGES"] = doc.CHANGES = "/nonexistent"
    r = version.show(None)
    check("falls-back-to-build-info", r.data["version"] == "0.49.0" and r.text.startswith("OSYR 0.49.0"), r.data)
    put(INFO, "COMMIT=unknown\n")
    r = version.show(None)
    check("unknown-version-is-said-not-guessed", r.ok and r.data["version"] is None and r.data["commit"] is None
          and "do not guess" in (r.hint or ""), (r.data, r.hint))

    # sync: a code update writes the version again (build-info, and os-release through its link)
    doc.CHANGES = os.environ["OSYR_CHANGES"] = os.path.join(TMP, "changes.md")
    put(INFO, "COMMIT=" + "a" * 40 + "\nDIRTY=no\nDATE=2026-12-09T10:00:00Z\nVERSION=0.49.0\n")
    put(os.path.join(FAKE, "usr/lib/os-release"),
        'NAME=OSYR\nVERSION="0.49.0"\nID=buildroot\nVERSION_ID=0.49.0\nPRETTY_NAME="OSYR 0.49.0"\nBUILDROOT_VERSION=2026.08.1\n')
    os.symlink("../usr/lib/os-release", OSREL)
    check("sync-says-the-version", version.sync() == "0.50.0")
    check("sync-build-info", update.read_kv(INFO).get("VERSION") == "0.50.0" and update.read_kv(INFO)["COMMIT"] == "a" * 40,
          open(INFO).read())
    rel = update.read_kv(OSREL)
    check("sync-os-release", rel["VERSION_ID"] == "0.50.0" and rel["VERSION"] == '"0.50.0"' and rel["NAME"] == "OSYR"
          and rel["PRETTY_NAME"] == '"OSYR 0.50.0"' and rel["BUILDROOT_VERSION"] == "2026.08.1" and rel["ID"] == "buildroot",
          open(OSREL).read())
    check("sync-keeps-the-link", os.path.islink(OSREL))
    before = open(OSREL).read()
    version.sync()
    check("sync-twice-is-the-same", open(OSREL).read() == before)

    # sync raises when it cannot write (and leaves no temporary file); a code update runs it from the new code
    os.chmod(os.path.join(FAKE, "usr/lib"), 0o500)
    put(INFO, "COMMIT=x\nVERSION=0.1.0\n")
    os.chmod(os.path.join(FAKE, "etc/osyr"), 0o500)
    try:
        raised = False
        try:
            version.sync()
        except OSError:
            raised = True
        check("sync-raises-when-it-cannot-write", raised or os.geteuid() == 0)
        check("sync-leaves-no-temporary-file", not [f for f in os.listdir(os.path.dirname(INFO)) if f.endswith(".osyr-tmp")])
        # at boot (osyr-version-sync.service: 'osyr version --sync') a failure is a result, never a traceback, and
        # under systemd a warning line in the journal
        import contextlib
        import io
        os.environ["INVOCATION_ID"] = "test"
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err_out:
                r = version.sync_command(None)
        finally:
            os.environ.pop("INVOCATION_ID", None)
        check("boot-sync-failure-is-a-result", os.geteuid() == 0 or (not r.ok and r.code == "SYNC_FAILED"
              and "PermissionError" in r.data["error"] and err_out.getvalue().startswith("<4>")), (r.code, err_out.getvalue()))
    finally:
        os.chmod(os.path.join(FAKE, "etc/osyr"), 0o755)
        os.chmod(os.path.join(FAKE, "usr/lib"), 0o755)
    put(INFO, "COMMIT=x\nVERSION=0.1.0\n")
    code_dir = os.path.join(FAKE, "usr/lib/osyr")
    os.makedirs(code_dir, exist_ok=True)
    shutil.rmtree(code_dir)
    shutil.copytree(os.path.join(SHIPPED, "lib", "osyr"), code_dir, ignore=shutil.ignore_patterns("__pycache__"))
    check("update-runs-sync-from-the-new-code", update.sync_version() is None and update.read_kv(INFO)["VERSION"] == "0.50.0",
          open(INFO).read())
    shutil.rmtree(code_dir)
    err = update.sync_version()
    check("update-says-when-sync-fails", err and err.startswith("exit "), err)
    version.slots.INSTALL_INFO = os.path.join(FAKE, "etc/osyr/install.conf")
    r0 = version.show(None)
    check("not-installed-is-not-a-fault", r0.data["slot_error"] is None, r0.data)
    put(version.slots.INSTALL_INFO, "DISK_ID=0x11223344\n")
    r = version.show(None)
    check("slot-fault-is-shown", r.data["slot_error"] and r.data["slot_error"] in r.text, r.data)
    os.unlink(version.slots.INSTALL_INFO)

    # the boot's sync: its own unit (not after the power profile), whose failure never fails it, enabled by the preset
    etc = os.path.join(SHIPPED, "..", "etc", "systemd")
    unit = open(os.path.join(etc, "system", "osyr-version-sync.service")).read()
    power = open(os.path.join(etc, "system", "osyr-power.service")).read()
    check("boot-sync-own-unit", "ExecStart=-/usr/bin/osyr version --sync" in unit and "ExecStartPost" not in power
          and "version.sync" not in power and "Wants=osyr-version-sync.service" in power
          and "enable osyr-version-sync.service" in open(os.path.join(etc, "system-preset", "10-osyr.preset")).read())
    p = run("version", "--sync", "--json")
    j = json.loads(p.stdout or "{}")
    check("sync-command", p.returncode == 0 and j.get("ok") and j["data"].get("version") == "0.50.0", p.stdout + p.stderr)
    # the command through the real parser, with --json
    p = run("version", "--json")
    j = json.loads(p.stdout or "{}")
    check("json-output", p.returncode == 0 and j.get("ok") and j["data"].get("version") == "0.50.0"
          and {"version", "commit", "built", "slot", "code_commit", "ai"} <= set(j["data"]), p.stdout + p.stderr)
    check("valid-command", cli.validate(["version"]) is None)

    # post-build.sh: the part that writes build-info and os-release
    src = open(os.path.join(ROOT, "board/osyr/post-build.sh")).read()
    m = re.search(r"# --- OSYR version of this image.*?(?=# --- osyr-diag: receiver token)", src, re.S)
    check("post-build-has-the-section", bool(m))
    if m:
        t = os.path.join(TMP, "target")
        os.makedirs(os.path.join(t, "usr/lib"))
        os.makedirs(os.path.join(t, "etc/osyr"))
        put(os.path.join(t, "usr/lib/os-release"),
            'NAME=Buildroot\nVERSION=2026.08.1\nID=buildroot\nVERSION_ID=2026.08.1\nPRETTY_NAME="Buildroot 2026.08.1"\n')
        os.symlink("../usr/lib/os-release", os.path.join(t, "etc/os-release"))
        p = subprocess.run(["sh", "-c", "set -e; " + m.group(0)], env={"TARGET_DIR": t, "ROOT_DIR": ROOT, "PATH": os.environ["PATH"]},
                           capture_output=True, text=True)
        page = open(os.path.join(ROOT, "web", "changelog.html"), encoding="utf-8").read()
        want = re.search(r"<h2>v(\d+\.\d+\.\d+) ", page).group(1)
        bi = update.read_kv(os.path.join(t, "etc/osyr/build-info"))
        rel = update.read_kv(os.path.join(t, "etc/os-release"))
        check("post-build-build-info", p.returncode == 0 and bi.get("VERSION") == want and "COMMIT" in bi, p.stdout + p.stderr)
        check("post-build-os-release", rel.get("NAME") == "OSYR" and rel.get("VERSION_ID") == want
              and rel.get("PRETTY_NAME") == f'"OSYR {want}"' and rel.get("BUILDROOT_VERSION") == "2026.08.1", open(os.path.join(t, "etc/os-release")).read())
        saved, doc.CHANGES = doc.CHANGES, os.path.join(SHIPPED, "share/osyr/changes.md")  # the shipped file, not the fixture
        try:
            check("shipped-changes-agree", version.newest() == want, version.newest())
        finally:
            doc.CHANGES = saved

    # the assistant: the command is in its index and is read-only
    chat = open(os.path.join(SHIPPED, "bin", "osyr-chat")).read()
    check("chat-runs-it-without-asking", '("version",)' in chat.split("READ_ONLY = [", 1)[1].split("]\n", 1)[0])
    check("chat-index-has-it", re.search(r"\| version: which OSYR this is", chat) is not None)
    release_cases(check)
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        code_ = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code_)
