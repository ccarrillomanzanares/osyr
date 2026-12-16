#!/usr/bin/env python3
"""A stand-in for /usr/lib/osyr/osyr-homekey (docs/MULTIUSER-PLAN.md section 6), for the native tests of the
packages that call it (M1 osyr-people-root, M2 osyr-getty/osyr-session, M3 the sudoers rule, M6 osyr-firstboot,
M7 osyr security status) before and besides package E's real helper. No root, no kernel keys, no crypto.

It speaks the real interface (osyr/multiuser.py): the same commands and arguments, secrets on stdin one per line,
the person from PAM_USER/PAM_TYPE or SUDO_UID, the recovery phrase on fd 3, one JSON line with the real codes.

State: the folder in $OSYR_HOMEKEY_FAKE (made if missing):
  state.json   {"people": {name: {"uid", "password", "phrase", "must_change", "open", "home_id", "fails"}}}
               "password" and "phrase" are kept in clear: a test double, never shipped
  sessions     names with a logind session, one per line (the test writes it; sweep locks everyone else)
  calls.log    one JSON line per call: argv, PAM_USER, PAM_TYPE, SUDO_UID, the number of stdin lines, the code
               (never the secrets: a test can check no secret reached argv or the environment)
  passwd       optional, an /etc/passwd-like file: create takes the uid from it (else 1001, 1002...)
$OSYR_HOMEKEY_FAKE_FORCE="cmd=CODE,..." makes a command answer that code (after logging the call).

Used from Python: `multiuser.call_helper(cmd, ..., helper=homekey_fake.PATH, env=...)`, or HomekeyFake below.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.abspath(__file__)
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import multiuser as mu  # noqa: E402


class HomekeyFake:
    """Helper for a test: a state folder, its environment, and readers of what the fake saw."""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)

    def env(self, **extra):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("PAM_", "SUDO_", "OSYR_HOMEKEY_FAKE"))}
        e["OSYR_HOMEKEY_FAKE"] = self.folder
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def call(self, command, args=(), secret_lines=(), sudo_uid=None, pam_user=None, pam_type=None, force=None):
        extra = {}
        if sudo_uid is not None:
            extra["SUDO_UID"] = sudo_uid
        if pam_user is not None:
            extra.update(PAM_USER=pam_user, PAM_TYPE=pam_type or mu.COMMANDS[command].pam_type)
        if force:
            extra["OSYR_HOMEKEY_FAKE_FORCE"] = force
        return mu.call_helper(command, args, secret_lines, helper=PATH, env=self.env(**extra))

    def state(self):
        try:
            with open(os.path.join(self.folder, "state.json")) as f:
                return json.load(f)
        except OSError:
            return {"people": {}}

    def calls(self):
        try:
            with open(os.path.join(self.folder, "calls.log")) as f:
                return [json.loads(line) for line in f if line.strip()]
        except OSError:
            return []

    def set_sessions(self, names):
        with open(os.path.join(self.folder, "sessions"), "w") as f:
            f.write("".join(n + "\n" for n in names))


# --- The fake program ------------------------------------------------------------------------------------------

def _load(folder):
    try:
        with open(os.path.join(folder, "state.json")) as f:
            return json.load(f)
    except OSError:
        return {"people": {}}


def _save(folder, st):
    tmp = os.path.join(folder, "state.json.tmp")
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(folder, "state.json"))


def _sessions(folder):
    try:
        with open(os.path.join(folder, "sessions")) as f:
            return {line.strip() for line in f if line.strip()}
    except OSError:
        return set()


def _uid_for(folder, name, st):
    try:
        with open(os.path.join(folder, "passwd")) as f:
            for line in f:
                p = line.split(":")
                if p[0] == name and len(p) > 2 and p[2].isdigit():
                    return int(p[2])
    except OSError:
        pass
    used = {p["uid"] for p in st["people"].values()}
    uid = 1001
    while uid in used:
        uid += 1
    return uid


def _phrase():
    secret = mu.new_phrase_secret()
    phrase = mu.phrase_of(secret)
    try:
        os.write(3, (phrase + "\n").encode())
    except OSError:
        pass
    return phrase


def _weak(password, name):
    return len(password) < mu.PASSWORD_MIN_LEN or password.lower() in (name, "osyr")


def _who(cmd, st):
    """(name, None) or (None, USAGE/NOT_A_PERSON result) for the pam and sudo commands."""
    spec = mu.COMMANDS[cmd]
    if spec.caller == "pam":
        if os.environ.get("PAM_TYPE") != spec.pam_type or not os.environ.get("PAM_USER"):
            return None, mu.result("USAGE", detail="PAM_USER and PAM_TYPE")
        name = os.environ["PAM_USER"]
    elif spec.caller == "sudo":
        uid = os.environ.get("SUDO_UID", "")
        if not uid.isdigit():
            return None, mu.result("USAGE", detail="SUDO_UID")
        name = next((n for n, p in st["people"].items() if p["uid"] == int(uid)), None)
    else:
        return None, None
    if name not in st["people"]:
        # pam: nothing to open (not a person, or a plain home); sudo: a caller with no encrypted home
        return None, mu.result("OK", encrypted=False) if spec.caller == "pam" else mu.result("NO_KEYFILE")
    return name, None


def _try(person, ok):
    if ok:
        person["fails"] = 0
        return None
    person["fails"] = person.get("fails", 0) + 1
    return mu.result("RATE_LIMITED" if person["fails"] > mu.TRIES_FREE else "BAD_SECRET")


def run(argv, lines, folder):
    if not argv or argv[0] not in mu.COMMANDS:
        return mu.result("USAGE")
    cmd = argv[0]
    spec = mu.COMMANDS[cmd]
    flags, args = mu.split_flags(spec, argv[1:])
    need = [a for a in spec.args if not a.startswith("[")]
    if not len(need) <= len(args) <= len(spec.args) or len(lines) < len(spec.stdin) \
            or any(a.startswith("-") for a in args):
        return mu.result("USAGE")
    forced = dict(x.split("=", 1) for x in os.environ.get("OSYR_HOMEKEY_FAKE_FORCE", "").split(",") if "=" in x)
    if cmd in forced:
        return mu.result(forced[cmd])
    st = _load(folder)
    people = st["people"]
    name, refused = _who(cmd, st)
    if refused:
        return refused
    if cmd == "create":
        user, password = args[0], lines[0]
        if user in people:
            return mu.result("EXISTS")
        if mu.name_refusal(user, passwd_file="/nonexistent", group_file="/nonexistent"):
            return mu.result("NOT_A_PERSON")
        if _weak(password, user):
            return mu.result("WEAK_PASSWORD")
        people[user] = {"uid": _uid_for(folder, user, st), "password": password,
                        "must_change": "--must-change" in flags,
                        "open": False, "home_id": mu.new_home_id(), "fails": 0, "phrase": _phrase()}
        _save(folder, st)
        return mu.result("OK", user=user, uid=people[user]["uid"], home_id=people[user]["home_id"])
    if cmd == "open":
        p = people[name]
        bad = _try(p, lines[0] == p["password"])
        if not bad:
            p["open"] = True
        _save(folder, st)
        return bad or mu.result("OK", encrypted=True, must_change=p["must_change"])
    if cmd == "check":
        return mu.result("OK", encrypted=True)
    if cmd in ("close", "lock"):
        name = name or args[0]
        if name not in people:
            return mu.result("NO_KEYFILE")
        people[name]["open"] = False
        _save(folder, st)
        return mu.result("OK")
    if cmd == "sweep":
        live = _sessions(folder)
        locked = [n for n, p in sorted(people.items()) if p["open"] and n not in live]
        for n in locked:
            people[n]["open"] = False
        _save(folder, st)
        return mu.result("OK", locked=locked, busy=[])
    if cmd == "passwd":
        p = people[name]
        bad = _try(p, lines[0] == p["password"])
        if bad:
            _save(folder, st)
            return bad
        if p["must_change"] and lines[1] == lines[0]:
            return mu.result("SAME_PASSWORD")
        if _weak(lines[1], name):
            return mu.result("WEAK_PASSWORD")
        if p["must_change"]:
            # the first change of an administrator's password: a new phrase too, in the same step (the real
            # helper's one write), on fd 3
            p["phrase"] = _phrase()
        p.update(password=lines[1], must_change=False)
        _save(folder, st)
        return mu.result("OK")
    if cmd == "recover":
        user, phrase, new = lines[0], lines[1], lines[2]
        if user not in people:
            return mu.result("NO_KEYFILE")
        p = people[user]
        try:
            ok = mu.secret_of(phrase) == mu.secret_of(p["phrase"])
        except ValueError:
            ok = False
        bad = _try(p, ok)
        if bad:
            _save(folder, st)
            return bad
        if _weak(new, user):
            return mu.result("WEAK_PASSWORD")
        p.update(password=new)      # (must_change stays as it was, as in the real helper)
        _save(folder, st)
        return mu.result("OK")
    if cmd == "recovery":
        p = people[name]
        bad = _try(p, lines[0] == p["password"])
        if not bad:
            p["phrase"] = _phrase()
        _save(folder, st)
        return bad or mu.result("OK")
    if cmd == "reset":
        user = args[0]
        if user not in people:
            return mu.result("NO_KEYFILE")
        if _weak(lines[0], user):
            return mu.result("WEAK_PASSWORD")
        if people[user]["open"]:
            return mu.result("BUSY")
        moved = os.path.join(mu.REMOVED, f"{user}-00000000-000000")
        people[user].update(password=lines[0], must_change=True, home_id=mu.new_home_id(), phrase=_phrase())
        _save(folder, st)
        return mu.result("OK", moved_to=moved)
    if cmd == "status":
        rows = [{"user": n, "uid": p["uid"], "home": "/home/" + n, "home_id": p["home_id"], "encrypted": True,
                 "key_loaded": p["open"], "policy_ok": True, "protectors": ["password", "recovery"],
                 "must_change": p["must_change"], "busy": False}
                for n, p in sorted(people.items()) if not args or n == args[0]]
        if args and not rows:
            return mu.result("NO_KEYFILE")
        return mu.result("OK", people=rows)
    return mu.result("NOT_IMPLEMENTED")


def main():
    folder = os.environ.get("OSYR_HOMEKEY_FAKE")
    if not folder:
        print(json.dumps(mu.result("USAGE", detail="OSYR_HOMEKEY_FAKE not set")))
        return mu.EXIT_USAGE
    os.makedirs(folder, exist_ok=True)
    lines = sys.stdin.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    res = run(sys.argv[1:], lines, folder)
    with open(os.path.join(folder, "calls.log"), "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "PAM_USER": os.environ.get("PAM_USER"),
                            "PAM_TYPE": os.environ.get("PAM_TYPE"), "SUDO_UID": os.environ.get("SUDO_UID"),
                            "stdin_lines": len(lines), "code": res["code"],
                            "env_keys": sorted(os.environ)}) + "\n")
    print(json.dumps(res))
    return mu.exit_code(res)


if __name__ == "__main__":
    sys.exit(main())
