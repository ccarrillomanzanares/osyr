#!/usr/bin/env python3
"""OSYR — the people of the computer: `osyr people` and its root side (osyr/people.py, osyr-people-root;
docs/MULTIUSER-PLAN.md 2.1, 2.3.3, 2.3.4, M1).

Usage: python3 -B tests/people_cases.py     prints the cases that fail; exit code 1 if any.
No root: the account tools are a pretend runner that edits passwd/group/shadow files in a temporary folder and
records what it was given; osyr-homekey is tests/doubles/homekey_fake.py. What needs the real thing (useradd, the
encrypted home, logging in) is in M9's QEMU block (tests/vm-checks.sh, "M1").
"""
import contextlib
import io
import json
import os
import shutil
import re
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
sys.path.insert(0, os.path.join(HERE, "doubles"))
from osyr import multiuser as mu  # noqa: E402
from osyr import people  # noqa: E402
import homekey_fake  # noqa: E402

TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-people-"))
FAILED, COUNT = [], [0]
GOOD = "tea kettle river lamp"
GOOD2 = "blue garden under snow"


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {str(detail)[:400]}")


class FakeAccounts:
    """useradd, userdel, chpasswd, chage, gpasswd on the files of a System(prefix=...). Records every call (argv and
    whether it had input). useradd writes ageing fields as shadow's old defaults did (0:99999:7), so only chage
    clears them: a test of "no ageing" can fail."""

    def __init__(self, prefix):
        self.prefix = prefix
        self.calls = []
        self.inputs = []
        self.fail = set()
        self.after = {}     # tool -> exception raised once its change is made (a crash, Ctrl-C right after it)
        self.late_fail = set()   # tools that fail (exit 12) once their change is made (userdel after /etc/passwd)

    def f(self, rel):
        return os.path.join(self.prefix, rel)

    def rows(self, rel):
        with open(self.f(rel)) as fh:
            return [ln.rstrip("\n").split(":") for ln in fh if ln.strip()]

    def save(self, rel, rows):
        with open(self.f(rel), "w") as fh:
            fh.write("".join(":".join(r) + "\n" for r in rows))

    def __call__(self, argv, input=None):
        self.calls.append(list(argv))
        if input is not None:
            self.inputs.append(input)
        tool = os.path.basename(argv[0])
        if tool in self.fail:
            return 1, f"{tool} failed"
        name = argv[-1]
        if tool == "useradd":
            pw = self.rows("etc/passwd")
            if any(r[0] == name for r in pw):
                return 9, "exists"
            uid = int(argv[argv.index("-u") + 1]) if "-u" in argv else 1000
            if "-u" in argv and any(r[2] == str(uid) for r in pw):
                return 4, f"useradd: UID {uid} is not unique"
            while any(r[2] == str(uid) for r in pw):
                uid += 1
            pw.append([name, "x", str(uid), str(uid), "", argv[argv.index("-d") + 1], argv[argv.index("-s") + 1]])
            self.save("etc/passwd", pw)
            gr = self.rows("etc/group")
            gr.append([name, "x", str(uid), ""])
            for g in argv[argv.index("-G") + 1].split(","):
                for r in gr:
                    if r[0] == g:
                        r[3] = ",".join([m for m in r[3].split(",") if m] + [name])
            self.save("etc/group", gr)
            sh = self.rows("etc/shadow")
            sh.append([name, "!", "20000", "0", "99999", "7", "", "", ""])
            self.save("etc/shadow", sh)
        elif tool == "userdel":
            self.save("etc/passwd", [r for r in self.rows("etc/passwd") if r[0] != name])
            self.save("etc/shadow", [r for r in self.rows("etc/shadow") if r[0] != name])
            gr = [r for r in self.rows("etc/group") if r[0] != name]
            for r in gr:
                r[3] = ",".join(m for m in r[3].split(",") if m and m != name)
            self.save("etc/group", gr)
        elif tool == "chpasswd":
            who, _, pw = input.rstrip("\n").partition(":")
            sh = self.rows("etc/shadow")
            for r in sh:
                if r[0] == who:
                    r[1] = "$6$hash-of-" + str(len(pw))
                    r[2] = "20100"
            self.save("etc/shadow", sh)
        elif tool == "chage":
            sh = self.rows("etc/shadow")
            for r in sh:
                if r[0] == name:
                    r[3:8] = ["", "", "", "", ""]
            self.save("etc/shadow", sh)
        elif tool == "gpasswd":
            op, who, grp = argv[1], argv[2], argv[3]
            gr = self.rows("etc/group")
            for r in gr:
                if r[0] == grp:
                    ms = [m for m in r[3].split(",") if m and m != who]
                    r[3] = ",".join(ms + ([who] if op == "-a" else []))
            self.save("etc/group", gr)
        if tool in self.after:
            raise self.after.pop(tool)()
        if tool in self.late_fail:
            return 12, f"{tool} failed after the change"
        return 0, ""


class ScriptIO:
    """The terminal of the root side: passwords from a list; group questions answered from the phrase it showed
    (or with given answers)."""

    def __init__(self, secrets=(), answers=None):
        self.secrets = list(secrets)
        self.answers = answers          # None: answer right
        self.text = []
        self.asked = []

    def say(self, text=""):
        self.text.append(text)

    def secret(self, prompt):
        self.asked.append(prompt)
        if not self.secrets:
            raise EOFError
        return self.secrets.pop(0)

    def ask(self, prompt):
        self.asked.append(prompt)
        if self.answers is not None:
            if not self.answers:
                raise EOFError
            return self.answers.pop(0)
        phrase = re.findall(r"(?:[0-9A-Z]{4}-){13}[0-9A-Z]{4}", "\n".join(self.text))[-1]
        n = int(re.search(r"group number (\d+)", prompt).group(1))
        return phrase.split("-")[n - 1].lower()

    def clear(self):
        self.text.append("<clear>")

    def shown(self):
        found = re.findall(r"(?:[0-9A-Z]{4}-){13}[0-9A-Z]{4}", "\n".join(self.text))
        return found[-1] if found else None


N = [0]


def machine(installed=True, people_=(("osyr", 1000, True),)):
    """A pretend computer: account files, /home, the state folder, a homekey fake; returns (System, FakeAccounts,
    HomekeyFake)."""
    N[0] += 1
    pre = os.path.join(TMP, f"m{N[0]}")
    for d in ("etc/osyr", "home/.osyr-state/homekeys", "var/lib/systemd/linger", "var/spool/cron/crontabs"):
        os.makedirs(os.path.join(pre, d), exist_ok=True)
    pw = ["root:x:0:0::/root:/bin/sh", "osyr-greeter:x:970:970::/:/bin/false"]
    gr = ["root:x:0:", "osyr-greeter:x:970:"]
    sh = ["root:*:::::::"]
    wheel, members = [], []
    for name, uid, admin in people_:
        pw.append(f"{name}:x:{uid}:{uid}::/home/{name}:/bin/bash")
        gr.append(f"{name}:x:{uid}:")
        sh.append(f"{name}:$6$x:20000::::::")
        members.append(name)
        if admin:
            wheel.append(name)
        os.makedirs(os.path.join(pre, "home", name), mode=0o700)
    gr += [f"wheel:x:10:{','.join(wheel)}", f"{mu.GROUP}:x:{mu.GID}:{','.join(members)}", "render:x:105:"]
    for rel, rows in (("etc/passwd", pw), ("etc/group", gr), ("etc/shadow", sh)):
        with open(os.path.join(pre, rel), "w") as f:
            f.write("\n".join(rows) + "\n")
    if installed:
        with open(os.path.join(pre, "etc/osyr/install.conf"), "w") as f:
            f.write("DATE=x\nENCRYPTED=yes\nADMINS=osyr\n")
    acc = FakeAccounts(pre)
    hk = homekey_fake.HomekeyFake(os.path.join(TMP, f"hk{N[0]}"))
    sys_ = people.System(prefix=pre, run=acc, helper=homekey_fake.PATH, helper_env=hk.env())
    return sys_, acc, hk


def groups_of(sys_, name):
    with open(sys_.group) as f:
        return {ln.split(":")[0] for ln in f if name in ln.rstrip("\n").split(":")[3].split(",")}


def shadow_line(sys_, name):
    with open(sys_.shadow) as f:
        return next((ln for ln in f if ln.split(":")[0] == name), "")


def all_argv(acc, hk):
    return [w for c in acc.calls for w in c] + [w for c in hk.calls() for w in c["argv"]]


# --- the password rule, the ageing fields ----------------------------------------------------------------------

def rule_cases():
    for p in ("short", "abcdefghijk", "osyrosyrosyr", "qwertyuiop12"[:10]):
        check(f"password-refused {p!r}", people.password_problem(p, "ana") is not None)
    check("password-refused-the-name", people.password_problem("anaanaanaana", "anaanaanaana") is not None)
    check("password-line-break-refused", people.password_problem("tea kettle\nriver lamp", "ana") is not None)
    check("password-accepted", people.password_problem(GOOD, "ana") is None, people.password_problem(GOOD, "ana"))
    check("password-says-it-locks-files", "files" in people.password_problem("short", "ana"))
    check("min-length-is-the-interfaces", str(mu.PASSWORD_MIN_LEN) in people.password_problem("short"))
    check("ageing-none", people.ageing_fields("ana:$6$x:20100::::::") == [])
    check("ageing-old-defaults", people.ageing_fields("ana:$6$x:20100:0:99999:7:::") == ["min", "max", "warn"])
    check("ageing-forced-change", people.ageing_fields("ana:$6$x:0::::::") == ["lastchg"])
    check("ageing-expire", people.ageing_fields("ana:$6$x:1:::::19000:") == ["expire"])


# --- add ----------------------------------------------------------------------------------------------------------

def add_cases():
    # names refused before anything is asked or run
    for name, why in ((".ana", "BAD_NAME"), ("Ana", "BAD_NAME"), ("ana.b", "BAD_NAME"), ("1ana", "BAD_NAME"),
                      ("root", "SYSTEM_NAME"), ("wheel", "SYSTEM_NAME"), ("osyr-people", "SYSTEM_NAME"),
                      ("systemd-x", "SYSTEM_NAME"), ("osyr-x", "SYSTEM_NAME"), ("osyr", "EXISTS"),
                      ("a" * 33, "BAD_NAME"), ("render", "SYSTEM_NAME")):
        sys_, acc, hk = machine()
        io_ = ScriptIO([GOOD, GOOD])
        res = people.root_add(sys_, io_, name)
        check(f"name-refused {name[:10]!r}", res["code"] == "USAGE" and res.get("reason") == why
              and not acc.calls and not hk.calls() and not io_.asked, res)
    # the USB stick keeps its one person
    sys_, acc, hk = machine(installed=False)
    res = people.root_add(sys_, ScriptIO([GOOD, GOOD]), "ana")
    check("stick-refused", res.get("reason") == "STICK" and not acc.calls, res)

    # a person: account, password from stdin, no ageing, encrypted home made by the helper, phrase confirmed
    sys_, acc, hk = machine()
    io_ = ScriptIO([GOOD, GOOD])
    res = people.root_add(sys_, io_, "ana")
    check("add-ok", res.get("ok") and res.get("user") == "ana" and res.get("admin") is False, res)
    check("add-in-osyr-people-only", groups_of(sys_, "ana") == {mu.GROUP}, groups_of(sys_, "ana"))
    check("add-listed", "ana" in dict(sys_.people()) and "ana" not in sys_.admins())
    ua = next(c for c in acc.calls if c[0].endswith("useradd"))
    check("useradd-no-home-made", "-M" in ua and "-m" not in ua and ua[ua.index("-d") + 1] == "/home/ana"
          and ua[0] == "/usr/sbin/useradd", ua)
    check("no-ageing-fields", people.ageing_fields(shadow_line(sys_, "ana")) == [], shadow_line(sys_, "ana"))
    check("password-on-stdin-only", f"ana:{GOOD}\n" in acc.inputs and GOOD not in " ".join(all_argv(acc, hk)))
    calls = hk.calls()
    check("helper-create-after-account", [c["argv"] for c in calls][:1] == [["create", "ana", "--must-change"]]
          and calls[0]["stdin_lines"] == 1, calls)
    # (the administrator typed the password: the person chooses their own at their first login, 2.3.3)
    check("add-must-change", hk.state()["people"]["ana"]["must_change"] is True, hk.state()["people"]["ana"])
    check("helper-env-has-no-secret", not any(k.startswith(("PASSWORD", "PHRASE")) for c in calls for k in c["env_keys"]))
    phrase = hk.state()["people"]["ana"]["phrase"]
    check("phrase-shown-once-in-the-terminal", sum(phrase in t for t in io_.text) == 1, io_.text)
    check("phrase-two-groups-asked", sum("group number" in a for a in io_.asked) == 2, io_.asked)
    check("phrase-off-screen-after", "<clear>" in io_.text)
    # (the administrator's phrase: it works only until the person's first login, which makes them their own)
    check("add-phrase-said-temporary", any("TEMPORARY" in t and "first login" in t for t in io_.text), io_.text)
    check("phrase-not-in-result", phrase not in json.dumps(res))
    check("phrase-never-in-argv", phrase not in " ".join(all_argv(acc, hk)))
    check("admins-record-follows", "ADMINS=osyr\n" in open(sys_.install_info).read())
    # an administrator
    sys_, acc, hk = machine()
    res = people.root_add(sys_, ScriptIO([GOOD, GOOD]), "luis", admin=True)
    check("add-admin", res.get("ok") and groups_of(sys_, "luis") == {mu.GROUP, "wheel"}
          and sys_.admins() == ["osyr", "luis"], (res, groups_of(sys_, "luis")))
    check("admins-record-updated", "ADMINS=osyr,luis\n" in open(sys_.install_info).read(),
          open(sys_.install_info).read())
    # weak passwords asked again; three weak ones: nobody added
    sys_, acc, hk = machine()
    io_ = ScriptIO(["short", GOOD, "other words here!!"])
    res = people.root_add(sys_, io_, "mar")
    check("mismatch-then-out", res.get("reason") == "NO_PASSWORD" and not acc.calls and not hk.calls(), res)
    sys_, acc, hk = machine()
    res = people.root_add(sys_, ScriptIO(["short", "osyrosyrosyr", "qwertyuiop"]), "mar")
    check("weak-three-times", res.get("reason") == "NO_PASSWORD" and not acc.calls, res)
    sys_, acc, hk = machine()
    io_ = ScriptIO(["short", GOOD, GOOD])
    res = people.root_add(sys_, io_, "mar")
    check("weak-then-good", res.get("ok") and any("files" in t for t in io_.text), (res, io_.text))
    # the phrase not typed back: nothing stays
    for label, answers in (("wrong", ["AAAA", "BBBB"] * 3), ("cancel", ["cancel"]), ("eof", [])):
        sys_, acc, hk = machine()
        res = people.root_add(sys_, ScriptIO([GOOD, GOOD], answers=list(answers)), "nora")
        check(f"phrase-{label}-nothing-kept", res.get("reason") == "PHRASE_NOT_CONFIRMED"
              and "nora" not in open(sys_.passwd).read() and "nora" not in open(sys_.group).read()
              and any(c[0].endswith("userdel") and c[-1] == "nora" for c in acc.calls)
              and ["lock", "nora"] in [c["argv"] for c in hk.calls()], res)
    # Enter shows the phrase again, then the right answers
    sys_, acc, hk = machine()
    io_ = ScriptIO([GOOD, GOOD], answers=[""])
    first = {"n": 0}
    real_ask = io_.ask

    def ask_then_right(prompt):
        first["n"] += 1
        if first["n"] == 1:
            return ""
        io_.answers = None
        return real_ask(prompt)
    io_.ask = ask_then_right
    res = people.root_add(sys_, io_, "pau")
    check("enter-shows-again", res.get("ok") and sum(io_.shown() in t for t in io_.text if io_.shown()) == 2, res)
    # the helper refuses: the account goes again
    sys_, acc, hk = machine()
    sys_.helper_env = hk.env(OSYR_HOMEKEY_FAKE_FORCE="create=WEAK_PASSWORD")
    res = people.root_add(sys_, ScriptIO([GOOD, GOOD]), "rita")
    check("helper-refused-account-undone", res.get("code") == "WEAK_PASSWORD" and "rita" not in open(sys_.passwd).read(), res)
    # the password is set only after the helper made the home (an account that can log in never exists without it);
    # chpasswd fails: the account and the new home go again
    sys_, acc, hk = machine()
    order = []
    real_run, real_hc = sys_.run, sys_.helper_call
    sys_.run = lambda argv, input=None: order.append(os.path.basename(argv[0])) or real_run(argv, input)
    sys_.helper_call = lambda c, a=(), s=(): order.append("helper " + c) or real_hc(c, a, s)
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), "tom", phrase_file=os.path.join(TMP, "tom.phrase"))
    check("password-after-home", order.index("helper create") < order.index("chpasswd")
          and order.index("useradd") < order.index("helper create"), order)
    sys_, acc, hk = machine()
    acc.fail.add("chpasswd")
    res = people.root_add(sys_, ScriptIO([GOOD, GOOD]), "sol")
    check("chpasswd-failed-undone", res.get("code") == "IO" and "sol" not in open(sys_.passwd).read()
          and not os.path.exists(os.path.join(sys_.home, "sol")) and ["lock", "sol"] in [c["argv"] for c in hk.calls()], res)
    # a removed person's uid is never given again; every key file naming them goes with their home
    sys_, acc, hk = machine()
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), "uma", phrase_file=os.path.join(TMP, "uma.phrase"))
    uma = sys_.uid_of("uma")
    junk = os.path.join(sys_.homekeys, "0123456789abcdef0123456789abcdef.json")
    with open(junk, "w") as f:
        f.write('{"v": 99, "uid": %d, "name": "uma"}' % uma)   # (damaged: the helper would refuse it)
    people.root_remove(sys_, ScriptIO([]), "uma", False)
    check("remove-every-keyfile", not os.path.exists(junk), os.listdir(sys_.homekeys))
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), "val", phrase_file=os.path.join(TMP, "val.phrase"))
    check("uid-never-reused", sys_.uid_of("val") == uma + 1
          and any("-u" in c and str(uma + 1) in c for c in acc.calls if c[0].endswith("useradd")), (uma, sys_.uid_of("val")))
    # a computer installed before v0.60: no state folder, a clear message before anything is made
    sys_, acc, hk = machine()
    shutil.rmtree(sys_.path(mu.STATE))
    res = people.root_add(sys_, ScriptIO([GOOD, GOOD]), "wes")
    check("add-old-install-clear-message", res.get("reason") == "NO_ENCRYPTION" and "older than v0.60" in res["detail"]
          and "wes" not in open(sys_.passwd).read() and not hk.calls(), res)
    # scripted: password from a file, phrase to a NEW 0600 file, no typing back
    sys_, acc, hk = machine()
    pwf = os.path.join(TMP, "pw-file")
    with open(pwf, "w") as f:
        f.write(GOOD + "\n")
    phf = os.path.join(TMP, "phrase-file")
    io_ = ScriptIO()
    res = people.root_add(sys_, io_, "teo", phrase_file=phf, password_file=pwf)
    check("scripted-add", res.get("ok") and open(phf).read().strip() == hk.state()["people"]["teo"]["phrase"]
          and stat.S_IMODE(os.stat(phf).st_mode) == 0o600 and not io_.asked, res)
    res = people.root_add(sys_, ScriptIO(), "uma", phrase_file=phf, password_file=pwf)
    check("scripted-phrase-file-must-be-new", res["code"] == "USAGE" and "uma" not in open(sys_.passwd).read(), res)


# --- remove -------------------------------------------------------------------------------------------------------

def person_with_home(sys_, hk, name, admin=False):
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), name, admin=admin)
    home = os.path.join(sys_.home, name)
    os.makedirs(home, mode=0o700, exist_ok=True)
    with open(os.path.join(home, "notes.txt"), "w") as f:
        f.write("mine")
    home_id = hk.state()["people"][name]["home_id"]
    kf = mu.keyfile_path(home_id, sys_.homekeys)
    with open(kf, "w") as f:
        f.write("{}")
    with open(os.path.join(sys_.crontabs, name), "w") as f:
        f.write("* * * * * true\n")
    open(os.path.join(sys_.linger, name), "w").close()
    return home, kf


def remove_cases():
    sys_, acc, hk = machine()
    home, kf = person_with_home(sys_, hk, "ana")
    res = people.root_remove(sys_, ScriptIO(), "ana", None)
    check("remove-needs-keep-or-delete", res["code"] == "USAGE" and os.path.isdir(home), res)
    check("remove-parser-keep-delete-exclusive", subprocess.run(
        [sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from osyr import people; "
         "people.root_parser().parse_args(['remove', 'ana', '--keep', '--delete'])",
         os.path.join(OVERLAY, "usr/lib/osyr")], capture_output=True).returncode != 0)
    acc.calls.clear()
    res = people.root_remove(sys_, ScriptIO(), "ana", True)
    moved = res.get("moved_to") or ""
    check("remove-keep-ok", res.get("ok") and res.get("kept") is True, res)
    check("remove-keep-in-removed", os.path.dirname(moved) == sys_.removed
          and re.fullmatch(r"ana-\d{8}-\d{6}", os.path.basename(moved)), moved)
    check("remove-home-and-key-together", open(os.path.join(moved, "notes.txt")).read() == "mine"
          and os.path.exists(moved + ".json") and not os.path.exists(kf) and not os.path.exists(home))
    check("removed-folder-closed", stat.S_IMODE(os.stat(sys_.removed).st_mode) == 0o700)
    check("remove-crontab-goes-with-home", os.path.exists(moved + ".crontab")
          and not os.path.exists(os.path.join(sys_.crontabs, "ana")))
    check("remove-linger-gone", not os.path.exists(os.path.join(sys_.linger, "ana")))
    check("remove-account-gone", "ana" not in open(sys_.passwd).read() and "ana" not in dict(sys_.people()))
    hc = [c["argv"] for c in hk.calls()]
    check("remove-locks-before-userdel", ["lock", "ana"] in hc and any(c[0].endswith("userdel") for c in acc.calls), hc)
    # delete
    sys_, acc, hk = machine()
    home, kf = person_with_home(sys_, hk, "bea")
    bea_uid, carried, keep_ac = dict(sys_.people())["bea"], [], (people.accounts_note, people.accounts_carry)
    people.accounts_note = lambda info=None, removed=None, uid=None: carried.append(
        ("note", removed, uid, any(c[0].endswith("userdel") for c in acc.calls))) or ("a", removed, uid)
    people.accounts_carry = lambda info=None, wait=None: carried.append(("carry",))
    try:
        res = people.root_remove(sys_, ScriptIO(), "bea", False)
    finally:
        people.accounts_note, people.accounts_carry = keep_ac
    check("remove-carries-name-and-uid", carried == [("note", "bea", bea_uid, False), ("carry",)], carried)
    check("remove-delete",res.get("ok") and not os.path.exists(home) and not os.path.exists(kf)
          and not os.path.exists(sys_.removed) and not os.path.exists(os.path.join(sys_.crontabs, "bea")), res)
    # the helper could not stop them: nothing removed
    sys_, acc, hk = machine()
    home, kf = person_with_home(sys_, hk, "cai")
    sys_.helper_env = hk.env(OSYR_HOMEKEY_FAKE_FORCE="lock=BUSY")
    res = people.root_remove(sys_, ScriptIO(), "cai", True)
    check("remove-busy-nothing-done", res["code"] == "BUSY" and os.path.isdir(home) and "cai" in open(sys_.passwd).read(), res)
    # not a person; the last administrator; yourself
    sys_, acc, hk = machine()
    check("remove-not-a-person", people.root_remove(sys_, ScriptIO(), "root", True)["code"] == "NOT_A_PERSON")
    res = people.root_remove(sys_, ScriptIO(), "osyr", True)
    check("remove-last-admin-refused", res.get("reason") == "LAST_ADMIN" and "osyr" in open(sys_.passwd).read()
          and not acc.calls, res)
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), "dan", admin=True)
    os.environ["SUDO_UID"] = str(dict(sys_.people())["dan"])
    try:
        res = people.root_remove(sys_, ScriptIO(), "dan", True)
        check("remove-self-refused", res.get("reason") == "SELF", res)
        res = people.root_remove(sys_, ScriptIO(), "osyr", False)
        check("remove-other-admin-when-two", res.get("ok") and sys_.admins() == ["dan"], res)
        check("admins-record-after-remove", "ADMINS=dan\n" in open(sys_.install_info).read())
    finally:
        del os.environ["SUDO_UID"]


def damaged_keyfile_cases():
    """A key file that does not read as JSON is never deleted on a loose match: "al" is in another person's damaged
    file (her name "alba", base64 text) and that file stays; one that names al exactly is moved away, not deleted."""
    sys_, acc, hk = machine()
    person_with_home(sys_, hk, "al")
    person_with_home(sys_, hk, "alba")
    hers = os.path.join(sys_.homekeys, "f" * 32 + ".json")
    with open(hers, "wb") as f:   # truncated: alba's, with "al" in her name and in the base64
        f.write(b'{"home_id":"' + b"f" * 32 + b'","name":"alba","protectors":[{"wrapped":"qalQ2alxx')
    other = os.path.join(sys_.homekeys, "e" * 32 + ".json")
    with open(other, "wb") as f:  # unreadable, no name at all, "al" in it
        f.write(b'\x00\xffal garbage "name": "al"')
    his = os.path.join(sys_.homekeys, "d" * 32 + ".json")
    with open(his, "wb") as f:
        f.write(b'{"home_id":"' + b"d" * 32 + b'","name":"al","protec')
    logs, keep_log = [], people.log
    people.log = logs.append
    try:
        theirs, damaged = people.keyfiles_of(sys_, "al", dict(sys_.people())["al"])
        check("keyfiles-damaged-exact-token-only", damaged == [his] and hers not in theirs and other not in theirs,
              (theirs, damaged))
        res = people.root_remove(sys_, ScriptIO(), "al", False)
    finally:
        people.log = keep_log
    check("remove-delete-keeps-others-damaged", res.get("ok") and os.path.exists(hers) and os.path.exists(other), res)
    moved = [n for n in os.listdir(sys_.removed)] if os.path.isdir(sys_.removed) else []
    check("remove-delete-damaged-moved-not-deleted", not os.path.exists(his) and len(moved) == 1
          and re.fullmatch(r"al-\d{8}-\d{6}\.damaged-1\.json", moved[0]) and stat.S_IMODE(
              os.stat(sys_.removed).st_mode) == 0o700, moved)
    check("remove-delete-damaged-logged", any("does not read as a key file" in x and "not deleted" in x for x in logs),
          logs)
    check("remove-delete-alba-untouched", "alba" in dict(sys_.people()) and os.path.isdir(os.path.join(sys_.home, "alba")))


def other_slot_cases():
    """While osyr update image holds the other slot (apply writes it; keep, rollback merge into it), an account change
    does not mount it: it is written down, and carried once the update lets go."""
    from osyr import image, slots
    sys_, acc, hk = machine()
    work = os.path.join(TMP, "slotwork")
    other = os.path.join(TMP, "other-root")
    os.makedirs(os.path.join(other, "etc"), exist_ok=True)
    with open(os.path.join(other, "etc/passwd"), "w") as f:
        f.write("root:x:0:0::/root:/bin/sh\ndan:x:1001:1001::/home/dan:/bin/bash\n")
    with open(os.path.join(other, "etc/group"), "w") as f:
        f.write("root:x:0:\ndan:x:1001:\n")
    mounted = []

    class FakeMounts:
        def mount(self, dev, where, *opts):
            mounted.append(dev)
            return other

        def close(self):
            pass
    keep = (image.LOCK, image.SLOT_LOCK, image.ACCOUNTS_PENDING, image.state, image.Mounts, image.WORK, slots.part,
            people.log, people.INSTALL_INFO)
    logs = []
    people.INSTALL_INFO = sys_.install_info
    image.LOCK, image.SLOT_LOCK = os.path.join(work, "u.lock"), os.path.join(work, "s.lock")
    image.ACCOUNTS_PENDING = os.path.join(work, "run", "accounts-pending")
    os.makedirs(work, exist_ok=True)
    image.state = lambda: (0x1234, "a", "b")
    image.Mounts, image.WORK = FakeMounts, work
    slots.part = lambda sig, n: f"/dev/fake{n}"
    people.log = logs.append
    mark = os.path.join(other, mu.STALE_ACCOUNTS.lstrip("/"))
    try:
        for held in ("slot", "lock"):
            mounted.clear()
            with (image.slot_locked() if held == "slot" else image.locked()):
                r = people.accounts_changed(sys_.install_info, removed="dan" if held == "slot" else None, wait=0)
                check(f"other-slot-{held}-held-not-mounted", r is False and not mounted and not os.path.exists(mark),
                      (r, mounted))
                check(f"other-slot-{held}-held-written-down", os.path.exists(image.ACCOUNTS_PENDING)
                      and any("once the update lets go" in x for x in logs), logs)
            image.accounts_later()      # (what apply, keep and rollback do once they let go)
            check(f"other-slot-{held}-carried-after", mounted == ["/dev/fake3"] and open(mark).read() == "a\n"
                  and not os.path.exists(image.ACCOUNTS_PENDING), (mounted, os.listdir(os.path.dirname(mark))))
            os.unlink(mark)
        check("other-slot-removed-carried-after", "dan" not in open(os.path.join(other, "etc/passwd")).read())
        # free: marked at once; a failed mount keeps the change written down for the next try
        mounted.clear()
        check("other-slot-free-marked-now", people.accounts_changed(sys_.install_info, wait=0) is True
              and mounted and os.path.exists(mark))

        class BadMounts(FakeMounts):
            def mount(self, dev, where, *opts):
                raise OSError("no such slot")
        image.Mounts = BadMounts
        check("other-slot-failed-kept-pending", people.accounts_changed(sys_.install_info, removed="eve", wait=0)
              is False and "a eve -" in open(image.ACCOUNTS_PENDING + ".taking").read())
        # ... and the next change carries it, with its own (a carry cut short is never lost: power cut, SIGKILL)
        image.Mounts = FakeMounts
        with open(os.path.join(other, "etc/passwd"), "a") as f:
            f.write("eve:x:1005:1005::/home/eve:/bin/bash\n")
        mounted.clear()
        r = people.accounts_changed(sys_.install_info, wait=0)
        check("other-slot-leftover-carried-next", r is True and mounted == ["/dev/fake3"]
              and "eve" not in open(os.path.join(other, "etc/passwd")).read() and not image.pending_waiting(),
              (r, mounted, logs[-1:]))
        # what the OTHER system wrote down and never carried waits for this system's next start, untouched
        image.pending_add("b", "zed", 1009)
        os.unlink(mark)
        r = people.accounts_changed(sys_.install_info, wait=0)
        check("other-slot-theirs-left-for-boot", r is True and os.path.exists(mark)
              and image.pending_take() == [("b", "zed", 1009)] and any("next start" in x for x in logs), logs[-1:])
        image.pending_done()
        # the note is on the shared volume, root's folder: a killed command between the note and the carry leaves it
        image.Mounts = BadMounts
        people.accounts_changed(sys_.install_info, wait=0)
        d = os.path.dirname(image.ACCOUNTS_PENDING)
        check("other-slot-note-root-folder", stat.S_IMODE(os.stat(d).st_mode) == 0o700
              and stat.S_IMODE(os.stat(image.ACCOUNTS_PENDING + ".taking").st_mode) == 0o600)
        image.pending_take()
        image.pending_done()
    finally:
        (image.LOCK, image.SLOT_LOCK, image.ACCOUNTS_PENDING, image.state, image.Mounts, image.WORK, slots.part,
         people.log, people.INSTALL_INFO) = keep


def writeahead_cases():
    """Every account change is written down for the other slot BEFORE it is made (people.accounts_note): killed
    between the change and its carry (SIGKILL, a power cut: no finally runs), the note stays on /home and the next
    carry takes it there; stopped with Ctrl-C, the carry still runs (a finally). A removal whose userdel fails takes
    its note back, so nobody is dropped on the other slot while still here."""
    from osyr import image, slots
    work = os.path.join(TMP, "wa-work")
    other = os.path.join(TMP, "wa-other")
    os.makedirs(work, exist_ok=True)
    mounted = []

    class FakeMounts:
        def mount(self, dev, where, *opts):
            mounted.append(dev)
            return other

        def close(self):
            pass

    class Killed(BaseException):
        """The process killed right after the change: nothing after it runs (a finally neither)."""
    keep = (image.LOCK, image.SLOT_LOCK, image.ACCOUNTS_PENDING, image.state, image.Mounts, image.WORK, slots.part,
            people.log, people.INSTALL_INFO, image.SLOT_WAIT, people.accounts_carry)
    real_carry = people.accounts_carry
    image.LOCK, image.SLOT_LOCK = os.path.join(work, "u.lock"), os.path.join(work, "s.lock")
    image.ACCOUNTS_PENDING = os.path.join(work, "home", ".osyr-accounts", "pending")
    image.state, image.Mounts, image.WORK, image.SLOT_WAIT = (lambda: (0x1234, "a", "b")), FakeMounts, work, 0
    slots.part = lambda sig, n: f"/dev/fake{n}"
    wlogs = []
    people.log = wlogs.append
    mark = os.path.join(other, mu.STALE_ACCOUNTS.lstrip("/"))

    def setup():
        people.INSTALL_INFO = keep[8]    # (machine() puts the record under its own folder)
        sys_, acc, hk = machine(people_=(("osyr", 1000, True), ("dan", 1001, True)))
        people.INSTALL_INFO = sys_.install_info
        shutil.rmtree(other, ignore_errors=True)
        shutil.copytree(os.path.join(sys_.prefix, "etc"), os.path.join(other, "etc"))
        mounted.clear()
        return sys_, acc

    def notes():
        out = ""
        for p in (image.ACCOUNTS_PENDING, image.ACCOUNTS_PENDING + ".taking"):
            if os.path.exists(p):
                out += open(p).read()
        return out

    def in_other(name):
        return any(ln.split(":")[0] == name for ln in open(os.path.join(other, "etc/passwd")))

    def go(sys_, what):
        if what == "remove":
            return people.root_remove(sys_, ScriptIO(), "dan", False)
        if what == "admin-off":
            return people.root_admin(sys_, ScriptIO(), "dan", False)
        return people.root_password(sys_, ScriptIO([GOOD2, GOOD2]), "osyr")
    tool = {"remove": "userdel", "admin-off": "gpasswd", "password": "chpasswd"}
    line = {"remove": "a dan 1001\n", "admin-off": "a -\n", "password": "a -\n"}
    try:
        for what in ("remove", "admin-off", "password"):
            # killed right after the change: the note written ahead stays, nothing reached the other slot yet
            sys_, acc = setup()
            acc.after[tool[what]] = Killed
            people.accounts_carry = lambda *a, **k: None    # (a killed process runs no finally)
            try:
                go(sys_, what)
                killed = False
            except Killed:
                killed = True
            people.accounts_carry = real_carry
            changed = {"remove": lambda: "dan" not in dict(sys_.people()),
                       "admin-off": lambda: "dan" not in sys_.admins(),
                       "password": lambda: "$6$hash-of-" in shadow_line(sys_, "osyr")}[what]()
            check(f"writeahead-{what}-killed-note-stays", killed and changed and notes() == line[what] and not mounted
                  and not os.path.exists(mark), (killed, changed, notes(), mounted))
            # ...and the next carry (another change, update image, the next start) takes it to the other slot
            r = people.accounts_carry(sys_.install_info, wait=0)
            check(f"writeahead-{what}-killed-carried-next", r is True and os.path.exists(mark) and not notes()
                  and (what != "remove" or not in_other("dan")), (r, notes()))
            # Ctrl-C right after the change: the carry runs all the same, and the interrupt goes on
            sys_, acc = setup()
            acc.after[tool[what]] = KeyboardInterrupt
            try:
                go(sys_, what)
                stopped = False
            except KeyboardInterrupt:
                stopped = True
            check(f"writeahead-{what}-ctrl-c-carried", stopped and os.path.exists(mark) and not notes()
                  and mounted == ["/dev/fake3"] and (what != "remove" or not in_other("dan")),
                  (stopped, notes(), mounted, wlogs[-3:]))
        # userdel fails: the removal written ahead is taken back (the stale mark stays), dan is not dropped there
        sys_, acc = setup()
        acc.fail.add("userdel")
        people.accounts_carry = lambda *a, **k: None
        res = people.root_remove(sys_, ScriptIO(), "dan", False)
        check("writeahead-userdel-failed-note-taken-back", res["code"] == "IO" and notes() == "a -\n", (res, notes()))
        people.accounts_carry = real_carry
        people.accounts_carry(sys_.install_info, wait=0)
        check("writeahead-userdel-failed-not-dropped", in_other("dan") and os.path.exists(mark) and not notes())
        # userdel fails AFTER it took the account out of /etc/passwd: the removal stays written down (the other slot
        # drops dan too) and the partial failure is said
        sys_, acc = setup()
        acc.late_fail.add("userdel")
        people.accounts_carry = lambda *a, **k: None
        res = people.root_remove(sys_, ScriptIO(), "dan", False)
        check("writeahead-userdel-partial-note-kept", res["code"] == "IO" and res.get("reason") == "PARTLY_REMOVED"
              and "dan" not in dict(sys_.people()) and notes() == "a dan 1001\n", (res, notes()))
        people.accounts_carry = real_carry
        people.accounts_carry(sys_.install_info, wait=0)
        check("writeahead-userdel-partial-dropped-there", not in_other("dan") and os.path.exists(mark) and not notes())
        # the note cannot be written (/home not mounted, read-only, full): a change that takes something away is
        # refused before it is made; one that adds goes on and is carried from memory (the mark, a removal dropped)
        keep_add = image.pending_add

        def no_note(*a, **k):
            raise OSError(30, "Read-only file system")
        image.pending_add = no_note
        try:
            for what in ("remove", "admin-off"):
                sys_, acc = setup()
                res = go(sys_, what)
                check(f"note-not-written-{what}-refused", not res.get("ok") and res.get("reason") == "NOTE_NOT_WRITTEN"
                      and "dan" in dict(sys_.people()) and "dan" in sys_.admins()
                      and not any(c[0].endswith(tool[what]) for c in acc.calls) and not mounted, (res, acc.calls))
            for what in ("admin-on", "password"):
                sys_, acc = setup()
                if what == "admin-on":   # (dan no longer an administrator first, written straight to the file)
                    gr = acc.rows("etc/group")
                    for r in gr:
                        if r[0] == mu.ADMIN_GROUP:
                            r[3] = "osyr"
                    acc.save("etc/group", gr)
                    res = people.root_admin(sys_, ScriptIO(), "dan", True)
                else:
                    res = go(sys_, what)
                check(f"note-not-written-{what}-carried-from-memory", res.get("ok") and os.path.exists(mark)
                      and mounted == ["/dev/fake3"] and not notes()
                      and any("from memory" in x for x in wlogs), (res, mounted, wlogs[-3:]))
            sys_, acc = setup()
            r = people.accounts_carry(sys_.install_info, wait=0, unwritten=("a", "dan", 1001))
            check("note-not-written-removal-dropped-from-memory", r is True and not in_other("dan")
                  and os.path.exists(mark))
        finally:
            image.pending_add = keep_add
        # taken back from the taken notes too; already carried: a stale mark, so the other slot gets them back
        image.pending_add("a", "dan", 1001)
        image.pending_take()
        image.pending_withdraw("a", "dan", 1001)
        check("writeahead-withdraw-from-taken", notes() == "a -\n", notes())
        image.pending_take()
        image.pending_done()
        check("writeahead-withdraw-already-carried", image.pending_withdraw("a", "dan", 1001) is False
              and notes() == "a -\n", notes())
        image.pending_take()
        image.pending_done()
        # a change refused before it is made (the last administrator) writes nothing
        sys_, acc = setup()
        people.root_admin(sys_, ScriptIO(), "dan", False)
        res = people.root_admin(sys_, ScriptIO(), "osyr", False)
        check("writeahead-refused-nothing-noted", res.get("reason") == "LAST_ADMIN" and not image.pending_waiting(), res)
    finally:
        (image.LOCK, image.SLOT_LOCK, image.ACCOUNTS_PENDING, image.state, image.Mounts, image.WORK, slots.part,
         people.log, people.INSTALL_INFO, image.SLOT_WAIT, people.accounts_carry) = keep


# --- admin, password reset, linger ----------------------------------------------------------------------------------

def admin_cases():
    sys_, acc, hk = machine()
    check("admin-off-last-refused", people.root_admin(sys_, ScriptIO(), "osyr", False).get("reason") == "LAST_ADMIN"
          and "osyr" in sys_.admins())
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), "eva")
    res = people.root_admin(sys_, ScriptIO(), "eva", True)
    check("admin-on", res.get("ok") and res.get("changed") and "eva" in sys_.admins(), res)
    check("admin-on-again-no-change", people.root_admin(sys_, ScriptIO(), "eva", True).get("changed") is False)
    res = people.root_admin(sys_, ScriptIO(), "osyr", False)
    check("admin-off-when-two", res.get("ok") and sys_.admins() == ["eva"], res)
    check("admin-gpasswd-used", any(c[:2] == ["/usr/bin/gpasswd", "-d"] for c in acc.calls))
    check("admin-not-a-person", people.root_admin(sys_, ScriptIO(), "nobody", True)["code"] == "NOT_A_PERSON")


def password_cases():
    sys_, acc, hk = machine()
    people.root_add(sys_, ScriptIO([GOOD, GOOD]), "fer")
    old_phrase = hk.state()["people"]["fer"]["phrase"]
    acc.inputs.clear()
    io_ = ScriptIO([GOOD2, GOOD2])
    res = people.root_password(sys_, io_, "fer")
    st = hk.state()["people"]["fer"]
    check("reset-ok", res.get("ok") and res.get("moved_to", "").startswith(mu.REMOVED) and res.get("phrase_confirmed"), res)
    check("reset-through-helper", ["reset", "fer"] in [c["argv"] for c in hk.calls()] and st["password"] == GOOD2
          and st["must_change"] is True and st["phrase"] != old_phrase)
    check("reset-password-not-in-argv", GOOD2 not in " ".join(all_argv(acc, hk)) and f"fer:{GOOD2}\n" in acc.inputs)
    check("reset-no-ageing", people.ageing_fields(shadow_line(sys_, "fer")) == [])
    check("reset-new-phrase-shown", io_.shown() == st["phrase"])
    check("reset-phrase-said-temporary", any("TEMPORARY" in t for t in io_.text), io_.text)
    sys_.helper_env = hk.env(OSYR_HOMEKEY_FAKE_FORCE="reset=BUSY")
    res = people.root_password(sys_, ScriptIO([GOOD2, GOOD2]), "fer")
    check("reset-logged-in-refused", res["code"] == "BUSY", res)
    sys_.helper_env = hk.env()
    os.environ["SUDO_UID"] = str(dict(sys_.people())["fer"])
    try:
        check("reset-self-refused", people.root_password(sys_, ScriptIO([GOOD2, GOOD2]), "fer").get("reason") == "SELF")
    finally:
        del os.environ["SUDO_UID"]
    # a plain home (no key file: from before 0.60): only the account's password, carried to the other slot too (a
    # rollback must not bring back the old one)
    carried, keep_ac = [], (people.accounts_note, people.accounts_carry)
    n_chpasswd = lambda: sum(c[0].endswith("chpasswd") for c in acc.calls)   # noqa: E731
    before = n_chpasswd()
    people.accounts_note = lambda info=None, removed=None, uid=None: carried.append(("note", n_chpasswd() - before))
    people.accounts_carry = lambda info=None, wait=None: carried.append(("carry", n_chpasswd() - before))
    try:
        res = people.root_password(sys_, ScriptIO([GOOD2, GOOD2]), "osyr")
    finally:
        people.accounts_note, people.accounts_carry = keep_ac
    check("reset-plain-home", res.get("ok") and res.get("encrypted") is False
          and ["reset", "osyr"] not in [c["argv"] for c in hk.calls()], res)
    check("reset-plain-home-carried", carried == [("note", 0), ("carry", 1)], carried)


def linger_cases():
    sys_, acc, hk = machine(people_=(("osyr", 1000, True), ("gil", 1001, False)))
    for n in ("osyr", "gil", "systemd-timesync"):
        open(os.path.join(sys_.linger, n), "w").close()
    done = people.clear_linger(sys_)
    check("linger-people-cleared", sorted(done) == ["gil", "osyr"] and os.listdir(sys_.linger) == ["systemd-timesync"],
          (done, os.listdir(sys_.linger)))
    check("linger-again-nothing", people.clear_linger(sys_) == [])
    unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-linger-clear.service")).read()
    check("linger-unit", "ExecStart=/usr/lib/osyr/osyr-people-root linger-clear" in unit
          and "Before=systemd-logind.service" in unit)
    pb = open(os.path.join(ROOT, "board/osyr/post-build.sh")).read()
    check("linger-unit-enabled", "sysinit.target.wants/osyr-linger-clear.service" in pb)


# --- the root side's command line ---------------------------------------------------------------------------------------

def root_main_cases():
    sys_, acc, hk = machine()
    for argv, want in ((["nothing"], 2), (["remove", "osyr"], 2), (["admin", "osyr", "maybe"], 2), ([], 2),
                       (["linger-clear"], 0), (["remove", "osyr", "--keep"], 1)):
        out = io.StringIO()
        real = sys.stdout
        sys.stdout = out
        stderr = sys.stderr
        sys.stderr = io.StringIO()
        try:
            rc = people.root_main(argv, sys_, ScriptIO())
        finally:
            sys.stdout, sys.stderr = real, stderr
        line = out.getvalue().strip().splitlines()
        check(f"root-main {argv}", rc == want and len(line) == 1 and json.loads(line[0])["ok"] == (want == 0),
              (rc, out.getvalue()))
    script = os.path.join(OVERLAY, "usr/lib/osyr/osyr-people-root")
    check("root-script-executable", os.access(script, os.X_OK)
          and open(script).readline().strip() == "#!/usr/bin/python3 -I")
    if os.geteuid() != 0:
        p = subprocess.run([sys.executable, "-I", script, "linger-clear"], capture_output=True, text=True)
        check("root-script-refuses-non-root", p.returncode == 2 and "osyr people" in p.stderr, p.stderr)
    # it makes itself undumpable (no ptrace or core with a new password and a phrase in memory)
    p = subprocess.run([sys.executable, "-I", "-c",
                        "import importlib.machinery, importlib.util, sys, ctypes\n"
                        f"sys.path.insert(0, {os.path.dirname(script)!r})\n"
                        f"l = importlib.machinery.SourceFileLoader('pr', {script!r})\n"
                        "m = importlib.util.module_from_spec(importlib.util.spec_from_loader('pr', l)); l.exec_module(m)\n"
                        "ok = m.undumpable()\n"
                        "print(ok, ctypes.CDLL(None).prctl(3, 0, 0, 0, 0))"], capture_output=True, text=True)
    check("root-script-undumpable", p.stdout.split() == ["True", "0"] and "undumpable()" in open(script).read(),
          (p.stdout, p.stderr[-300:]))


# --- osyr people (the person's side) ------------------------------------------------------------------------------------

def front_cases():
    import argparse
    sub = argparse.ArgumentParser().add_subparsers(dest="space")
    people.register(sub)
    parser = sub.choices["people"]
    keep = (people.ask, people.run_root, people.installed, sys.stdin)
    roots, asked = [], []

    class Tty(io.StringIO):
        def isatty(self):
            return True

    try:
        people.installed = lambda *a: True
        sys.stdin = Tty()
        people.run_root = lambda argv: (roots.append(argv), (0, {"ok": True, "code": "OK", "moved_to": "/x"}))[1]
        old_people = mu.people
        mu.people = lambda *a, **k: [("osyr", 1000), ("ana", 1001)]
        try:
            for answers, want in ((["y", "keep"], "--keep"), (["y", "delete", "y"], "--delete"),
                                  (["y", "k"], "--keep"), (["n"], None), (["y", ""], None), (["y", "delete", "n"], None),
                                  (["y", "maybe"], None)):
                roots.clear()
                asked.clear()
                people.ask = lambda prompt: (asked.append(prompt), answers[len(asked) - 1])[1]
                out = io.StringIO()
                real = sys.stdout
                sys.stdout = out
                try:
                    res = people.remove(parser.parse_args(["remove", "ana"]))
                finally:
                    sys.stdout = real
                got = roots[0][-1] if roots else None
                check(f"front-remove {answers}", got == want and res.ok == (want is not None)
                      and any("keep or delete" in a for a in asked) == (answers[0] == "y"), (roots, asked))
            # asked again the next time: nothing remembered
            asked.clear()
            answers = ["y", "keep"]
            people.ask = lambda prompt: (asked.append(prompt), answers[len(asked) - 1])[1]
            sys.stdout, real = io.StringIO(), sys.stdout
            try:
                people.remove(parser.parse_args(["remove", "ana"]))
            finally:
                sys.stdout = real
            check("front-remove-asks-each-time", len(asked) == 2)
            check("front-remove-no-skip-option", subprocess.run(
                [sys.executable, "-B", "-c", "import argparse,sys; sys.path.insert(0, sys.argv[1]); from osyr import people; "
                 "s = argparse.ArgumentParser().add_subparsers(); people.register(s); "
                 "s.choices['people'].parse_args(['remove', 'ana', '--keep'])", os.path.join(OVERLAY, "usr/lib/osyr")],
                capture_output=True).returncode != 0)
        finally:
            mu.people = old_people
        # add: terminal only (unless both files), the name checked first
        sys.stdin = io.StringIO()
        roots.clear()
        res = people.add(parser.parse_args(["add", "ana2"]))
        check("front-add-needs-terminal", res.code == "NEEDS_TERMINAL" and not roots, res.code)
        res = people.add(parser.parse_args(["add", "ana2", "--password-file", "/p", "--phrase-file", "/q"]))
        check("front-add-scripted", res.ok and roots and roots[-1][:2] == ["add", "ana2"]
              and "--password-file" in roots[-1] and "--phrase-file" in roots[-1], roots)
        sys.stdin = Tty()
        roots.clear()
        res = people.add(parser.parse_args(["add", "Bad.Name"]))
        check("front-add-bad-name", res.code == "BAD_NAME" and not roots)
        res = people.add(parser.parse_args(["add", "zoe", "--admin"]))
        check("front-add-admin-passed", roots == [["add", "zoe", "--admin"]])
        people.run_root = lambda argv: (1, None)
        res = people.add(parser.parse_args(["add", "zoe"]))
        check("front-not-admin", res.code == "NOT_ADMIN" and "chat" in res.hint)
        people.installed = lambda *a: False
        res = people.add(parser.parse_args(["add", "zoe"]))
        check("front-stick-refused", res.code == "STICK")
        # list: names and roles only
        res = people.list_(parser.parse_args(["list"]))
        check("front-list", all(set(r) == {"name", "uid", "admin"} for r in res.data["people"]))
        check("front-password-asks-and-warns", "LOST" in open(people.__file__).read())
        check("front-recovery-registered", "recovery" in parser._subparsers._group_actions[0].choices)
    finally:
        people.ask, people.run_root, people.installed, sys.stdin = keep


# --- the image's files --------------------------------------------------------------------------------------------------

def files_cases():
    users = open(os.path.join(ROOT, "board/osyr/users.txt")).read()
    check("users-group-line", re.search(rf"^- -1 {mu.GROUP} {mu.GID} ", users, re.M) is not None)
    osyr = next(ln.split() for ln in users.splitlines() if ln.startswith("osyr "))
    check("users-osyr-in-people", mu.GROUP in osyr[7].split(","), osyr)
    check("users-no-device-groups", not {"audio", "video", "render"} & set(osyr[7].split(",")), osyr)
    defs = open(os.path.join(OVERLAY, "etc/login.defs")).read()
    live = {ln.split()[0]: ln.split()[1] for ln in defs.splitlines() if ln.strip() and not ln.startswith("#")}
    check("login-defs-home-mode", live.get("HOME_MODE") == "0700")
    check("login-defs-no-ageing", not {"PASS_MAX_DAYS", "PASS_MIN_DAYS", "PASS_WARN_AGE"} & set(live))
    check("login-defs-uid-range", int(live["UID_MIN"]) == mu.FIRST_UID and int(live["UID_MAX"]) == mu.LAST_UID)
    check("login-defs-subids", live.get("SUB_UID_COUNT") == "65536" and live.get("SUB_GID_COUNT") == "65536")
    tmpf = open(os.path.join(OVERLAY, "etc/tmpfiles.d/osyr-greeter.conf")).read()
    check("tmpfiles-every-home", "z /home/* 0700 - - -" in tmpf and "z /home/osyr 0700 - - -" in tmpf)
    check("tmpfiles-notices", "d /var/lib/osyr/notices 0770 root wheel -" in tmpf)
    pb = open(os.path.join(ROOT, "board/osyr/post-build.sh")).read()
    check("skel-made-by-post-build", '"$TARGET_DIR/etc/skel/$(basename "$f")"' in pb
          and "usr/share/osyr/skel/.[!.]*" in pb)
    skel = open(os.path.join(OVERLAY, "usr/share/osyr/skel/.bash_profile")).read()
    check("skel-starts-the-desktop", "osyr-session" in skel)
    perm = open(os.path.join(ROOT, "board/osyr/permissions.txt")).read()
    check("passwd-not-setuid", re.search(r"^/usr/bin/passwd\s+f\s+755\s+0\s+0\s", perm, re.M) is not None)
    check("diag-token-people", re.search(rf"^/etc/osyr/diag.token\s+f\s+640\s+0\s+{mu.GID}\s", perm, re.M) is not None)
    check("accounts-changed-not-on-stick", people.accounts_changed(os.path.join(TMP, "no-record")) is False)


def own_phrase_cases():
    """The person's own phrase at the end of a first password change (people.own_phrase_step) and its reminder."""
    home = os.path.join(TMP, "own-home")
    os.makedirs(home, exist_ok=True)
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = home
    try:
        due = os.path.join(home, people.PHRASE_DUE)
        check("due-marked", people.mark_phrase_due() and people.phrase_is_due()
              and stat.S_IMODE(os.stat(due).st_mode) == 0o600
              and stat.S_IMODE(os.stat(os.path.dirname(due)).st_mode) == 0o700)
        phrase = mu.phrase_of(mu.new_phrase_secret())
        io_ = ScriptIO()
        io_.say(phrase)     # (ScriptIO answers from the last phrase shown)
        check("own-phrase-given-typed-back", people.own_phrase_step(io_, "ana", phrase=phrase) == "OK"
              and not people.phrase_is_due() and "<clear>" in io_.text, io_.text)
        check("own-phrase-not-temporary-text", not any("TEMPORARY" in t for t in io_.text))
        people.mark_phrase_due()
        io_ = ScriptIO(answers=[])
        check("own-phrase-ctrl-d-stays-owed", people.own_phrase_step(io_, "ana", phrase=phrase) == "PHRASE_NOT_CONFIRMED"
              and people.phrase_is_due() and sum(phrase in t for t in io_.text) == 1, io_.text)
        check("confirm-phrase-eof-is-none", people.confirm_phrase(ScriptIO(answers=[]), phrase, "ana") is None)
        made = []

        def call(pw):
            made.append(pw)
            return mu.result("OK"), phrase
        io_ = ScriptIO()
        check("own-phrase-owed-made-from-password", people.own_phrase_step(io_, "ana", password="pw here 123456",
                                                                           call=call) == "OK"
              and made == ["pw here 123456"] and not people.phrase_is_due())
        people.mark_phrase_due()
        check("own-phrase-bad-password", people.own_phrase_step(ScriptIO(), "ana", password="x",
                                                                call=lambda pw: (mu.result("BAD_SECRET"), None))
              == "BAD_SECRET" and people.phrase_is_due())
        check("own-phrase-plain-home-nothing-owed", people.own_phrase_step(
            ScriptIO(), "ana", password="x", call=lambda pw: (mu.result("NO_KEYFILE"), None)) == "OK"
            and not people.phrase_is_due())
        check("own-phrase-no-password-no-call", people.own_phrase_step(ScriptIO(), "ana") == "USAGE")
        # the person's own `osyr people recovery` pays a phrase still owed too
        check("recovery-clears-owed", "phrase_done()" in open(people.__file__).read().split("def recovery(")[1]
              .split("def call_recovery(")[0])
        passwd_wrapper_cases(home, due)
    finally:
        os.environ["HOME"] = old_home


def passwd_wrapper_cases(home, due):
    """/usr/bin/passwd (the person's own change): a first change of an administrator's password shows the new phrase
    the helper made; the reminder is written before the helper only then; SAME_PASSWORD said."""
    import getpass
    import importlib.machinery
    import importlib.util
    path = os.path.join(OVERLAY, "usr/bin/passwd")
    loader = importlib.machinery.SourceFileLoader("osyr_passwd_wrapper", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    pw = importlib.util.module_from_spec(spec)
    loader.exec_module(pw)
    phrase = mu.phrase_of(mu.new_phrase_secret())
    seen = []
    answers = {}

    def fake_call(command, args=(), lines=(), **kw):
        seen.append((command, people.phrase_is_due()))
        return answers[command]
    keep = (mu.call_helper, getpass.getpass, people.TermIO, sys.stdout)
    ios = []

    def term(out=None):
        ios.append(ScriptIO())
        return ios[-1]
    try:
        mu.call_helper, people.TermIO = fake_call, term
        getpass.getpass = lambda prompt="": "new long password 1" if "New" in prompt or "again" in prompt else "old one"
        with contextlib.suppress(FileNotFoundError):
            os.unlink(due)
        me = os.getuid()
        # (an administrator's `status` lists everybody: only the caller's own row counts, 16 Dec 2026)
        others = [{"user": "newbie", "uid": me + 1, "must_change": True}]
        for must, code, ph in ((True, "OK", phrase), (False, "OK", None), (True, "SAME_PASSWORD", None)):
            seen.clear()
            ios.clear()
            answers.update(status=(mu.result("OK", people=[{"user": "ana", "uid": me, "must_change": must}] + others),
                                   None),
                           passwd=(mu.result(code), ph))
            sys.stdout = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = pw.main([])
            out = sys.stdout.getvalue() + err.getvalue()
            sys.stdout = keep[3]
            if must and code == "OK":
                # ScriptIO answers from what was shown: typed back right, the reminder gone again
                check("passwd-first-marks-before-helper", ("passwd", True) in seen, seen)
                check("passwd-first-shows-phrase", rc == 0 and ios and any(phrase in t for t in ios[0].text)
                      and not people.phrase_is_due(), (rc, out))
            elif code == "OK":
                check("passwd-voluntary-no-reminder-no-phrase", rc == 0 and ("passwd", False) in seen and not ios
                      and not people.phrase_is_due(), (seen, out))
                check("passwd-others-must-change-not-mine", pw.first_change() is False, seen)
            else:
                check("passwd-same-said", rc == 1 and "your current password" in out, out)
    finally:
        mu.call_helper, getpass.getpass, people.TermIO, sys.stdout = keep
        with contextlib.suppress(FileNotFoundError):
            os.unlink(due)


def main():
    rule_cases()
    own_phrase_cases()
    add_cases()
    remove_cases()
    damaged_keyfile_cases()
    other_slot_cases()
    writeahead_cases()
    admin_cases()
    password_cases()
    linger_cases()
    root_main_cases()
    front_cases()
    files_cases()
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
