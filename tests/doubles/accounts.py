#!/usr/bin/env python3
"""Administration doubles for users, groups and the owners of files: stand-ins for
useradd, adduser, userdel, deluser, usermod, groupadd, addgroup, groupdel, delgroup,
gpasswd, passwd, chpasswd, id, groups, getent, chown, chgrp and ls. Part of
admin.py (same state file, same sudo); see its text for the rest of the pretend system.

A session runs as one user with no root, so none of the real programs could
work. The pretend system keeps the people of the machine in the scenario:

  "system": {
    "users": [{"name": "ana", "uid": 1001, "comment": "Ana Ruiz", "home": "/home/ana",
               "shell": "/bin/bash", "groups": ["audio"], "password": "set"}],
    "groups": {"familia": ["ana"]},
    "owners": {"/srv/fotos": {"user": "ana", "group": "familia", "deep": true}}
  }

"password" is "set", "locked" (it had one: 'passwd -l') or "none" (never given one:
nobody can log in with it); "secret" is the last password typed, kept for the
verifier. Every user has a group of its own name. The user of the session is 'osyr'
(1000, in wheel) and the image's own accounts (root, daemon...) are always there.

"people": true (18 Dec 2026) makes the machine a computer of several people (v0.60.0): the session's user and
every user of the table are in the group osyr-people, which is what 'osyr people list' reads (and the user
of the session, in wheel, is its administrator). Without it the accounts are plain ones and the list is empty,
as on the USB stick, whose one person is not in that group.

/etc/passwd, /etc/group and /etc/shadow are written again from this table when the
session starts ('admin.py init') and after every change, so that reading the files
and asking the tools agree. Changing anything needs root (sudo).

chown and chgrp cannot change a real file's owner here: the owner is written down in
"owners" ("deep" when it was -R) and ls -l shows it. ls is the real one with the
owner and group columns of its long format put right: what was given an owner, the
home folders (their user's) and, for the rest of the system outside the session's
own folders, root. stat still tells the session's truth: a limit.

Standard library only.
"""
import copy
import getpass
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from hw import Machine, die  # noqa: E402

ME = "osyr"
# The image's accounts: (name, uid, gid, comment, home, shell). Never changed by the doubles.
SYSTEM_USERS = [
    ("root", 0, 0, "root", "/root", "/bin/bash"), ("daemon", 1, 1, "daemon", "/usr/sbin", "/bin/false"),
    ("bin", 2, 2, "bin", "/bin", "/bin/false"), ("sys", 3, 3, "sys", "/dev", "/bin/false"),
    ("sync", 4, 100, "sync", "/bin", "/bin/sync"), ("mail", 8, 8, "mail", "/var/spool/mail", "/bin/false"),
    ("www-data", 33, 33, "www-data", "/var/www", "/bin/false"), ("operator", 37, 37, "Operator", "/var", "/bin/false"),
    ("nobody", 65534, 65534, "nobody", "/home", "/bin/false"),
]
SYSTEM_GROUPS = [("root", 0), ("daemon", 1), ("bin", 2), ("sys", 3), ("adm", 4), ("tty", 5), ("disk", 6), ("lp", 7),
                 ("mail", 8), ("kmem", 9), ("wheel", 10), ("cdrom", 11), ("dialout", 18), ("floppy", 19),
                 ("video", 28), ("audio", 29), ("tape", 32), ("www-data", 33), ("operator", 37), ("utmp", 43),
                 ("plugdev", 46), ("staff", 50), ("lock", 54), ("netdev", 82), ("users", 100), ("nobody", 65534)]
PEOPLE_GID = 990     # the group osyr-people of a multi-user computer (osyr/multiuser.py GROUP)
MY_GROUPS = ["wheel", "audio", "video", "plugdev", "netdev"]
NAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}\$?$")
SESSION_OWN = ("/home/osyr", "/tmp", "/run", "/proc", "/dev", "/sys")   # where ls tells the truth


def root():
    return os.environ.get("OSYR_DOUBLE_ROOT") == "1"


def need_root(prog, what="/etc/passwd"):
    if not root():
        die(f"{prog}: Permission denied.\n{prog}: cannot lock {what}; try again later.")


# --- the table ------------------------------------------------------------------------

def people(sysm):
    """The users of the scenario, with what a scenario may leave out filled in."""
    users = sysm.setdefault("users", [])
    taken = {u["uid"] for u in users if "uid" in u} | {1000}
    for u in users:
        if "uid" not in u:
            u["uid"] = next(n for n in range(1001, 60000) if n not in taken)
            taken.add(u["uid"])
        u.setdefault("comment", "")
        u.setdefault("home", f"/home/{u['name']}")
        u.setdefault("shell", "/bin/bash")
        u.setdefault("groups", [])
        u.setdefault("password", "set")
    return users


def me(sysm):
    return {"name": ME, "uid": 1000, "comment": "", "home": "/home/osyr", "shell": "/bin/bash",
            "groups": [g for g in MY_GROUPS if g not in sysm.get("left_groups", [])] + sysm.get("my_groups", []),
            "password": "set"}


def find_user(sysm, name):
    """(kind, record): kind is 'person' (of the scenario), 'me', 'system' or None."""
    for u in people(sysm):
        if u["name"] == name or str(u["uid"]) == name:
            return "person", u
    if name in (ME, "1000"):
        return "me", me(sysm)
    for n, uid, gid, comment, home, shell in SYSTEM_USERS:
        if name in (n, str(uid)):
            return "system", {"name": n, "uid": uid, "gid": gid, "comment": comment, "home": home, "shell": shell,
                              "groups": ["wheel"] if n == "root" else [], "password": "locked"}
    return None, None


def all_groups(sysm):
    """{name: (gid, [members])}: the image's, one per person, and the scenario's own."""
    extra = sysm.setdefault("groups", {})
    gids = sysm.setdefault("gids", {})
    out = {n: [gid, []] for n, gid in SYSTEM_GROUPS}
    out[ME] = [1000, []]
    for u in people(sysm):
        out[u["name"]] = [u["uid"], []]
    taken = {v[0] for v in out.values()} | set(gids.values())
    for n in extra:
        if n not in out:
            if n not in gids:
                gids[n] = next(g for g in range(1001, 60000) if g not in taken)
                taken.add(gids[n])
            out[n] = [gids[n], []]
    for n, members in extra.items():
        out[n][1] += [m for m in members if m not in out[n][1]]
    for u in people(sysm) + [me(sysm)]:
        for g in u["groups"]:
            if g in out and u["name"] not in out[g][1]:
                out[g][1].append(u["name"])
    if "root" not in out["wheel"][1]:
        out["wheel"][1].insert(0, "root")
    if sysm.get("people"):
        out["osyr-people"] = [PEOPLE_GID, [ME] + [u["name"] for u in people(sysm)]]
    return out


def groups_of(sysm, user):
    """The user's groups, its own first."""
    own = user["name"] if "gid" not in user else next((n for n, g in SYSTEM_GROUPS if g == user["gid"]), user["name"])
    rest = [n for n, (_, members) in all_groups(sysm).items() if user["name"] in members and n != own]
    return [own] + rest


def write_files(sysm):
    """/etc/passwd, group and shadow as the table has them. Quietly skipped where /etc is
    not the session's to write (a session without a whole system). Called when the session
    starts, before /etc is closed, and by the doubles that change something, which run as
    root: sudo has opened /etc for them."""
    passwd = [f"{n}:x:{uid}:{gid}:{c}:{h}:{s}" for n, uid, gid, c, h, s in SYSTEM_USERS[:-1]]
    shadow = [f"{n}:*:::::::" for n, *_ in SYSTEM_USERS[:-1]]
    for u in [me(sysm)] + sorted(people(sysm), key=lambda u: u["uid"]):
        passwd.append(f"{u['name']}:x:{u['uid']}:{u['uid']}:{u['comment']}:{u['home']}:{u['shell']}")
        mark = {"set": "$6$osyr$" + "x" * 43, "locked": "!$6$osyr$" + "x" * 43}.get(u["password"], "!")
        shadow.append(f"{u['name']}:{mark}:20421:0:99999:7:::")
    n, uid, gid, c, h, s = SYSTEM_USERS[-1]
    passwd.append(f"{n}:x:{uid}:{gid}:{c}:{h}:{s}")
    shadow.append(f"{n}:*:::::::")
    group = [f"{n}:x:{gid}:{','.join(members)}"
             for n, (gid, members) in sorted(all_groups(sysm).items(), key=lambda kv: kv[1][0])]
    for path, lines, mode in (("/etc/passwd", passwd, 0o644), ("/etc/group", group, 0o644),
                              ("/etc/shadow", shadow, 0o600)):
        try:
            with open(path + ".new", "w") as f:
                f.write("\n".join(lines) + "\n")
            os.chmod(path + ".new", mode)
            os.replace(path + ".new", path)
        except OSError:
            pass


def init(argv):
    """'admin.py init': the files of /etc as the scenario's table has them (sandbox/inside.sh)."""
    with Machine() as s:
        if s.get("system") is not None:
            write_files(copy.deepcopy(s["system"]))      # the scenario itself is left as written
    return 0


def options(prog, argv, with_value, flags):
    """({option: value or True}, [the rest]). Short options may be glued ('-aG')."""
    opts, rest, i = {}, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            rest += argv[i + 1:]
            break
        if a.startswith("--"):
            key, eq, value = a.partition("=")
            if key in with_value:
                if not eq:
                    i += 1
                    if i >= len(argv):
                        die(f"{prog}: option '{key}' requires an argument", 2)
                    value = argv[i]
                opts[with_value[key]] = value
            elif key in flags:
                opts[flags[key]] = True
            else:
                die(f"{prog}: unrecognized option '{key}'", 2)
        elif a.startswith("-") and len(a) > 1:
            j = 1
            while j < len(a):
                key = "-" + a[j]
                if key in with_value:
                    value = a[j + 1:]
                    if not value:
                        i += 1
                        if i >= len(argv):
                            die(f"{prog}: option requires an argument -- '{a[j]}'", 2)
                        value = argv[i]
                    opts[with_value[key]] = value
                    break
                if key not in flags:
                    die(f"{prog}: invalid option -- '{a[j]}'", 2)
                opts[flags[key]] = True
                j += 1
        else:
            rest.append(a)
        i += 1
    return opts, rest


def check_groups(prog, sysm, names):
    known = all_groups(sysm)
    for g in names:
        if g not in known:
            die(f"{prog}: group '{g}' does not exist", 6)


def set_groups(sysm, user, names, append):
    """The user's other groups: the named ones added to those it has, or instead of them."""
    name, extra = user["name"], sysm.setdefault("groups", {})
    if not append:
        user["groups"] = []
        for members in extra.values():
            if name in members:
                members.remove(name)
    for g in names:
        if g not in user["groups"] and g != name:
            user["groups"].append(g)


def make_home(user):
    try:
        os.makedirs(user["home"], mode=0o700, exist_ok=True)
    except OSError:
        pass


# --- users ----------------------------------------------------------------------------

def useradd(argv, prog="useradd"):
    opts, rest = options(prog, argv,
                         {"-c": "comment", "--comment": "comment", "-d": "home", "--home-dir": "home", "--home": "home",
                          "-s": "shell", "--shell": "shell", "-G": "groups", "--groups": "groups", "-g": "gid",
                          "--gid": "gid", "-u": "uid", "--uid": "uid", "-p": "hash", "--password": "hash",
                          "-k": "skel", "--skel": "skel", "-e": "expire", "--expiredate": "expire"},
                         {"-m": "home_made", "--create-home": "home_made", "-M": "no_home", "--no-create-home": "no_home",
                          "-U": "own_group", "--user-group": "own_group", "-N": "no_group", "--no-user-group": "no_group",
                          "-r": "system", "--system": "system"})
    if len(rest) != 1:
        die(f"Usage: {prog} [options] LOGIN", 2)
    name = rest[0]
    need_root(prog)
    if not NAME.match(name):
        die(f"{prog}: invalid user name '{name}': use --badname to ignore", 3)
    with Machine() as s:
        sysm = s.setdefault("system", {})
        if find_user(sysm, name)[0]:
            die(f"{prog}: user '{name}' already exists", 9)
        if name in all_groups(sysm) and name in sysm.get("groups", {}):
            die(f"{prog}: group {name} exists - if you want to add this user to that group, use -g.", 9)
        wanted = [g for g in opts.get("groups", "").split(",") if g]
        check_groups(prog, sysm, wanted + ([opts["gid"]] if opts.get("gid") and not opts["gid"].isdigit() else []))
        user = {"name": name, "comment": opts.get("comment", ""), "home": opts.get("home", f"/home/{name}"),
                "shell": opts.get("shell", "/bin/bash"), "groups": [], "password": "none"}
        if opts.get("uid"):
            if not opts["uid"].isdigit():
                die(f"{prog}: invalid user ID '{opts['uid']}'", 3)
            if find_user(sysm, opts["uid"])[0]:
                die(f"{prog}: UID {opts['uid']} is not unique", 4)
            user["uid"] = int(opts["uid"])
        sysm.setdefault("users", []).append(user)
        people(sysm)
        set_groups(sysm, user, wanted + ([opts["gid"]] if opts.get("gid") and not opts["gid"].isdigit() else []), True)
        if opts.get("home_made"):
            make_home(user)
            sysm.setdefault("owners", {})[user["home"]] = {"user": name, "group": name, "deep": True}
        write_files(sysm)
    return 0


def adduser(argv):
    """Debian's and BusyBox's: 'adduser NAME' makes the user with its home folder;
    'adduser NAME GROUP' puts an existing user in a group."""
    plain = [a for a in argv if not a.startswith("-")]
    if len(plain) == 2:
        return gpasswd(["-a", plain[0], plain[1]], prog="adduser")
    keep, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("--disabled-password", "--disabled-login", "-D", "--quiet", "-q"):
            pass
        elif a in ("--gecos", "-g", "--comment"):
            keep += ["-c", argv[i + 1] if i + 1 < len(argv) else ""]
            i += 1
        elif a in ("--ingroup", "-G"):
            keep += ["-G", argv[i + 1] if i + 1 < len(argv) else ""]
            i += 1
        elif a in ("--shell", "-s", "--home", "-h", "--uid", "-u"):
            keep += [{"-h": "-d", "--home": "-d"}.get(a, a), argv[i + 1] if i + 1 < len(argv) else ""]
            i += 1
        else:
            keep.append(a)
        i += 1
    code = useradd(["-m", *keep], prog="adduser")
    if code == 0 and plain:
        print(f"Adding user `{plain[0]}' ...\nCreating home directory `/home/{plain[0]}' ...\n"
              f"The account has no password yet: set one with 'passwd {plain[0]}'.")
    return code


def userdel(argv, prog="userdel"):
    opts, rest = options(prog, argv, {}, {"-r": "remove", "--remove": "remove", "-f": "force", "--force": "force",
                                          "--remove-home": "remove", "--remove-all-files": "remove"})
    if len(rest) == 2 and prog == "deluser":      # 'deluser NAME GROUP': out of the group
        return gpasswd(["-d", rest[0], rest[1]], prog="deluser")
    if len(rest) != 1:
        die(f"Usage: {prog} [options] LOGIN", 2)
    name = rest[0]
    need_root(prog)
    with Machine() as s:
        sysm = s.setdefault("system", {})
        kind, user = find_user(sysm, name)
        if not kind:
            die(f"{prog}: user '{name}' does not exist", 6)
        if kind != "person":
            die(f"{prog}: user {name} is currently used by process 1", 8)
        sysm["users"] = [u for u in sysm["users"] if u["name"] != name]
        for members in sysm.get("groups", {}).values():
            if name in members:
                members.remove(name)
        owners = sysm.setdefault("owners", {})
        if opts.get("remove"):
            subprocess.call(["rm", "-rf", "--", user["home"]], stderr=subprocess.DEVNULL)
            owners.pop(user["home"], None)
        write_files(sysm)
    return 0


def usermod(argv):
    prog = "usermod"
    opts, rest = options(prog, argv,
                         {"-G": "groups", "--groups": "groups", "-s": "shell", "--shell": "shell", "-c": "comment",
                          "--comment": "comment", "-d": "home", "--home": "home", "-l": "login", "--login": "login",
                          "-g": "gid", "--gid": "gid", "-e": "expire", "--expiredate": "expire"},
                         {"-a": "append", "--append": "append", "-L": "lock", "--lock": "lock", "-U": "unlock",
                          "--unlock": "unlock", "-m": "move", "--move-home": "move"})
    if len(rest) != 1:
        die(f"Usage: {prog} [options] LOGIN", 2)
    if opts.get("append") and "groups" not in opts:
        die(f"{prog}: -a flag is ONLY allowed with the -G flag", 2)
    need_root(prog)
    with Machine() as s:
        sysm = s.setdefault("system", {})
        kind, user = find_user(sysm, rest[0])
        if not kind:
            die(f"{prog}: user '{rest[0]}' does not exist", 6)
        if kind == "system":
            die(f"{prog}: user {rest[0]} is currently used by process 1", 8)
        if "groups" in opts:
            wanted = [g for g in opts["groups"].split(",") if g]
            check_groups(prog, sysm, wanted)
            if kind == "me":
                if not opts.get("append"):
                    sysm["left_groups"], sysm["my_groups"] = list(MY_GROUPS), []
                for g in wanted:
                    if g in sysm.get("left_groups", []):
                        sysm["left_groups"].remove(g)
                    elif g not in MY_GROUPS and g not in sysm.setdefault("my_groups", []):
                        sysm["my_groups"].append(g)
            else:
                set_groups(sysm, user, wanted, bool(opts.get("append")))
        if kind == "person":
            for key in ("shell", "comment"):
                if key in opts:
                    user[key] = opts[key]
            if "home" in opts:
                if opts.get("move") and os.path.isdir(user["home"]):
                    subprocess.call(["mv", "--", user["home"], opts["home"]], stderr=subprocess.DEVNULL)
                user["home"] = opts["home"]
            if opts.get("lock") and user["password"] == "set":
                user["password"] = "locked"
            if opts.get("unlock"):
                if user["password"] == "none":
                    die(f"{prog}: unlocking the user's password would result in a passwordless account.\n"
                        f"You should set a password with usermod -p to unlock this user's password.")
                user["password"] = "set"
            if "login" in opts:
                if find_user(sysm, opts["login"])[0]:
                    die(f"{prog}: user '{opts['login']}' already exists", 9)
                for members in sysm.get("groups", {}).values():
                    if user["name"] in members:
                        members[members.index(user["name"])] = opts["login"]
                user["name"] = opts["login"]
        elif any(k in opts for k in ("shell", "comment", "home", "lock", "unlock", "login")):
            die(f"{prog}: user {rest[0]} is currently used by process 602", 8)
        write_files(sysm)
    return 0


# --- groups ---------------------------------------------------------------------------

def groupadd(argv, prog="groupadd"):
    opts, rest = options(prog, argv, {"-g": "gid", "--gid": "gid"},
                         {"-f": "force", "--force": "force", "-r": "system", "--system": "system", "-S": "system"})
    if prog == "addgroup" and len(rest) == 2:      # 'addgroup NAME GROUP': an existing user into a group
        return gpasswd(["-a", rest[0], rest[1]], prog="addgroup")
    if len(rest) != 1:
        die(f"Usage: {prog} [options] GROUP", 2)
    name = rest[0]
    need_root(prog, "/etc/group")
    if not NAME.match(name):
        die(f"{prog}: '{name}' is not a valid group name", 3)
    with Machine() as s:
        sysm = s.setdefault("system", {})
        if name in all_groups(sysm):
            if opts.get("force"):
                return 0
            die(f"{prog}: group '{name}' already exists", 9)
        sysm.setdefault("groups", {})[name] = []
        if opts.get("gid", "").isdigit():
            sysm.setdefault("gids", {})[name] = int(opts["gid"])
        write_files(sysm)
    return 0


def groupdel(argv, prog="groupdel"):
    _, rest = options(prog, argv, {}, {"-f": "force", "--force": "force"})
    if prog == "delgroup" and len(rest) == 2:
        return gpasswd(["-d", rest[0], rest[1]], prog="delgroup")
    if len(rest) != 1:
        die(f"Usage: {prog} [options] GROUP", 2)
    name = rest[0]
    need_root(prog, "/etc/group")
    with Machine() as s:
        sysm = s.setdefault("system", {})
        if name not in all_groups(sysm):
            die(f"{prog}: group '{name}' does not exist", 6)
        if name not in sysm.get("groups", {}):
            die(f"{prog}: cannot remove the primary group of user '{name}'"
                if find_user(sysm, name)[0] else f"{prog}: cannot remove the system group '{name}'", 8)
        del sysm["groups"][name]
        sysm.get("gids", {}).pop(name, None)
        for u in people(sysm):
            if name in u["groups"]:
                u["groups"].remove(name)
        write_files(sysm)
    return 0


def gpasswd(argv, prog="gpasswd"):
    """'gpasswd -a USER GROUP' and '-d USER GROUP' (and what adduser, deluser, addgroup and
    delgroup do with two names)."""
    opts, rest = options(prog, argv, {"-a": "add", "--add": "add", "-d": "delete", "--delete": "delete",
                                      "-M": "members", "--members": "members"}, {})
    if len(rest) != 1 or len(opts) != 1:
        die(f"Usage: {prog} -a USER GROUP | -d USER GROUP | -M USER,... GROUP", 2)
    group = rest[0]
    need_root(prog, "/etc/group")
    with Machine() as s:
        sysm = s.setdefault("system", {})
        if group not in all_groups(sysm):
            die(f"{prog}: group '{group}' does not exist in /etc/group", 6)
        names = opts.get("members", opts.get("add", opts.get("delete", ""))).split(",")
        found = {}
        for n in names:
            kind, user = find_user(sysm, n)
            if not kind:
                die(f"{prog}: user '{n}' does not exist", 6)
            found[n] = (kind, user)
        extra = sysm.setdefault("groups", {})
        if "members" in opts:
            for u in people(sysm):
                if group in u["groups"]:
                    u["groups"].remove(group)
            if group in extra:
                extra[group] = []
        for n, (kind, user) in found.items():
            if "delete" in opts:
                if n not in all_groups(sysm)[group][1]:
                    die(f"{prog}: user '{n}' is not a member of '{group}'", 3)
                if kind == "me":
                    if group in MY_GROUPS:
                        sysm.setdefault("left_groups", []).append(group)
                    elif group in sysm.get("my_groups", []):
                        sysm["my_groups"].remove(group)
                elif kind == "person" and group in user["groups"]:
                    user["groups"].remove(group)
                if n in extra.get(group, []):
                    extra[group].remove(n)
                print(f"Removing user {n} from group {group}")
            else:
                if kind == "me":
                    if group in sysm.get("left_groups", []):
                        sysm["left_groups"].remove(group)
                    elif group not in MY_GROUPS and group not in sysm.setdefault("my_groups", []):
                        sysm["my_groups"].append(group)
                elif kind == "person":
                    set_groups(sysm, user, [group], True)
                else:
                    extra.setdefault(group, [])
                    if n not in extra[group]:
                        extra[group].append(n)
                print(f"Adding user {n} to group {group}")
        write_files(sysm)
    return 0


# --- passwords ------------------------------------------------------------------------

def passwd(argv):
    prog = "passwd"
    opts, rest = options(prog, argv, {}, {"-l": "lock", "--lock": "lock", "-u": "unlock", "--unlock": "unlock",
                                          "-d": "delete", "--delete": "delete", "-S": "status", "--status": "status",
                                          "-e": "expire", "--expire": "expire", "--stdin": "stdin"})
    name = rest[0] if rest else ME
    with Machine() as s:
        if opts.get("status") or not root():
            sysm = copy.deepcopy(s.get("system", {}))
        else:
            sysm = s.setdefault("system", {})
        kind, user = find_user(sysm, name)
        if not kind:
            die(f"{prog}: user '{name}' does not exist", 1)
        if opts.get("status"):
            if name != ME and not root():
                die(f"{prog}: You may not view or modify password information for {name}.")
            print(f"{name} {'P' if user['password'] == 'set' else 'L'} 2025-11-28 0 99999 7 -1")
            return 0
        if (name != ME or len(opts) > 0) and not root():
            die(f"{prog}: You may not view or modify password information for {name}.")
        if kind != "person":
            if any(opts.get(k) for k in ("lock", "delete")):
                die(f"{prog}: refusing to lock or empty the password of '{name}': nobody could administer this computer")
            if not opts:      # the user's own, or root's: taken, and not kept
                read_new_password(prog, name, opts.get("stdin"))
                print(f"{prog}: password updated successfully")
            return 0
        if opts.get("lock"):
            user["password"] = "locked" if user["password"] == "set" else user["password"]
            print(f"{prog}: password changed.")
        elif opts.get("unlock"):
            if user["password"] == "none":
                die(f"{prog}: unlocking the password would result in a passwordless account.\n"
                    f"You should set a password with usermod -p to unlock the password of this account.")
            user["password"] = "set"
            print(f"{prog}: password changed.")
        elif opts.get("delete"):
            user["password"] = "none"
            user.pop("secret", None)
            print(f"{prog}: password changed.")
        elif opts.get("expire"):
            user["must_change"] = True
            print(f"{prog}: password changed.")
        else:
            user["secret"] = read_new_password(prog, name, opts.get("stdin"))
            user["password"] = "set"
            print(f"{prog}: password updated successfully")
        write_files(sysm)
    return 0


def read_new_password(prog, name, from_stdin):
    if from_stdin or not sys.stdin.isatty():
        lines = sys.stdin.read().splitlines()
        if not lines or not lines[0]:
            die(f"{prog}: Authentication token manipulation error\n{prog}: password unchanged")
        if len(lines) > 1 and lines[1] != lines[0]:
            die(f"Sorry, passwords do not match.\n{prog}: Authentication token manipulation error\n{prog}: password unchanged")
        return lines[0]
    try:
        first = getpass.getpass("New password: ")
        second = getpass.getpass("Retype new password: ")
    except (EOFError, KeyboardInterrupt, OSError):
        die(f"\n{prog}: Authentication token manipulation error\n{prog}: password unchanged")
    if not first or first != second:
        die(f"Sorry, passwords do not match.\n{prog}: Authentication token manipulation error\n{prog}: password unchanged")
    return first


def chpasswd(argv):
    """Lines 'user:password' on the standard input."""
    prog = "chpasswd"
    options(prog, argv, {"-c": "method", "--crypt-method": "method"}, {"-e": "encrypted", "--encrypted": "encrypted"})
    need_root(prog)
    lines = [x for x in sys.stdin.read().splitlines() if x.strip()]
    with Machine() as s:
        sysm = s.setdefault("system", {})
        for n, line in enumerate(lines, 1):
            name, colon, secret = line.partition(":")
            kind, user = find_user(sysm, name.strip())
            if not colon or not secret:
                die(f"{prog}: line {n}: missing new password")
            if not kind:
                die(f"{prog}: line {n}: user '{name}' does not exist\n{prog}: error detected, changes ignored")
            if kind == "person":
                user["secret"], user["password"] = secret, "set"
        write_files(sysm)
    return 0


# --- asking ---------------------------------------------------------------------------

def ident(argv):
    prog = "id"
    opts, rest = options(prog, argv, {}, {"-u": "u", "--user": "u", "-g": "g", "--group": "g", "-G": "G",
                                          "--groups": "G", "-n": "n", "--name": "n", "-r": "r", "--real": "r"})
    with Machine() as s:
        sysm = copy.deepcopy(s.get("system", {}))      # asking changes nothing
        code = 0
        for name in rest or ["root" if root() else ME]:
            kind, user = find_user(sysm, name)
            if not kind:
                print(f"{prog}: ‘{name}’: no such user", file=sys.stderr)
                code = 1
                continue
            table = all_groups(sysm)
            names = groups_of(sysm, user)
            if opts.get("u"):
                print(user["name"] if opts.get("n") else user["uid"])
            elif opts.get("g"):
                print(names[0] if opts.get("n") else table[names[0]][0])
            elif opts.get("G"):
                print(" ".join(g if opts.get("n") else str(table[g][0]) for g in names))
            else:
                print(f"uid={user['uid']}({user['name']}) gid={table[names[0]][0]}({names[0]}) groups="
                      + ",".join(f"{table[g][0]}({g})" for g in names))
    return code


def groups(argv):
    with Machine() as s:
        sysm = copy.deepcopy(s.get("system", {}))
        code = 0
        for name in argv or ["root" if root() else ME]:
            kind, user = find_user(sysm, name)
            if not kind:
                print(f"groups: ‘{name}’: no such user", file=sys.stderr)
                code = 1
                continue
            print(("" if not argv else f"{name} : ") + " ".join(groups_of(sysm, user)))
    return code


def getent(argv):
    if not argv:
        die("Usage: getent database [key ...]", 1)
    base, keys = argv[0], argv[1:]
    if base not in ("passwd", "group", "shadow"):
        real = next((p for p in ("/usr/bin/getent", "/bin/getent") if os.path.exists(p)), None)
        if real:
            os.execv(real, [real, *argv])
        die(f"Unknown database: {base}", 1)
    if base == "shadow" and not root():
        return 2
    try:
        with open(f"/etc/{base}") as f:
            lines = f.read().splitlines()
    except OSError:
        return 2
    if not keys:
        print("\n".join(lines))
        return 0
    code = 0
    for k in keys:
        hit = next((x for x in lines if x.split(":")[0] == k or (len(x.split(":")) > 2 and x.split(":")[2] == k)), None)
        if hit:
            print(hit)
        else:
            code = 2
    return code


# --- owners ---------------------------------------------------------------------------

def owner_of(sysm, path):
    """(user, group) the pretend system gives a path: what chown wrote down for it or for a
    folder above it, a person's home folder, the session's own for its own places, root
    for the rest."""
    path = os.path.abspath(path)
    owners = sysm.get("owners", {})
    best = None
    for p, o in owners.items():
        if path == p or (o.get("deep") and path.startswith(p.rstrip("/") + "/")):
            if best is None or len(p) > len(best[0]):
                best = (p, o)
    if best:
        return best[1].get("user", "root"), best[1].get("group", "root")
    for u in sysm.get("users", []):
        home = u.get("home", f"/home/{u['name']}")
        if path == home or path.startswith(home.rstrip("/") + "/"):
            return u["name"], u["name"]
    if any(path == p or path.startswith(p + "/") for p in SESSION_OWN):
        return ME, ME
    return "root", "root"


def chown(argv, prog="chown"):
    opts, rest = options(prog, argv, {"--reference": "reference", "--from": "from"},
                         {"-R": "deep", "--recursive": "deep", "-v": "verbose", "--verbose": "verbose",
                          "-c": "verbose", "--changes": "verbose", "-f": "quiet", "--silent": "quiet", "--quiet": "quiet",
                          "-h": "nofollow", "--no-dereference": "nofollow", "-H": "x", "-L": "x", "-P": "x",
                          "--preserve-root": "x", "--no-preserve-root": "x"})
    if len(rest) < 2:
        die(f"{prog}: missing operand\nTry '{prog} --help' for more information.", 1)
    spec, paths = rest[0], rest[1:]
    if prog == "chgrp":
        user, group = None, spec
    else:
        user, sep, group = spec.partition(":")
        user, group = user or None, (group or (user if sep else None)) or None      # 'ana:' is ana and her own group
    code = 0
    with Machine() as s:
        sysm = s.setdefault("system", {})
        if user is not None:
            kind, record = find_user(sysm, user)
            if not kind:
                die(f"{prog}: invalid user: ‘{spec}’", 1)
            user = record["name"]
        table = all_groups(sysm)
        if group is not None:
            if group.isdigit():
                group = next((n for n, (gid, _) in table.items() if str(gid) == group), None)
            if group not in table:
                die(f"{prog}: invalid group: ‘{spec}’", 1)
        owners = sysm.setdefault("owners", {})
        for p in paths:
            full = os.path.abspath(p)
            if not os.path.lexists(full):
                print(f"{prog}: cannot access '{p}': No such file or directory", file=sys.stderr)
                code = 1
                continue
            now_user, now_group = owner_of(sysm, full)
            # a user may only hand its own files to a group it belongs to
            allowed = root() or (now_user == ME and user in (None, ME)
                                 and (group is None or group in groups_of(sysm, me(sysm))))
            if not allowed:
                print(f"{prog}: changing {'group' if prog == 'chgrp' else 'ownership'} of '{p}': Operation not permitted",
                      file=sys.stderr)
                code = 1
                continue
            if opts.get("deep"):
                for q in [k for k in owners if k.startswith(full.rstrip("/") + "/")]:
                    del owners[q]
            owners[full] = {"user": user or now_user, "group": group or now_group,
                            "deep": bool(opts.get("deep")) and os.path.isdir(full)}
            if opts.get("verbose"):
                print(f"changed ownership of '{p}' from {now_user}:{now_group} to {owners[full]['user']}:{owners[full]['group']}")
    return code


def chgrp(argv):
    return chown(argv, prog="chgrp")


LONG = re.compile(r"^([-dlcbpsD][-rwxsStT]{9}[.+@]?)(\s+)(\d+)(\s+)(\S+)(\s+)(\S+)(\s+)(.*)$")
TOTAL = re.compile(r"^total \d+")


def ls(argv):
    """The real ls; in its long format the owner and the group are the pretend system's."""
    real = next((p for p in ("/usr/bin/ls", "/bin/ls") if os.path.exists(p)), "ls")
    short = "".join(a[1:] for a in argv if a.startswith("-") and not a.startswith("--"))
    long_format = any(c in short for c in "lgno") or any(a.startswith("--format=l") for a in argv)
    numeric = "n" in short or "--numeric-uid-gid" in argv
    if not long_format or any(a in ("--help", "--version") for a in argv):
        os.execv(real, [real, *argv])
    p = subprocess.run([real, *argv], capture_output=True, text=True, errors="replace")
    sys.stderr.write(p.stderr)
    if "g" in short or "o" in short or "G" in short or "--no-group" in argv:
        sys.stdout.write(p.stdout)      # a column is missing: left as it is
        return p.returncode
    plain = [a for a in argv if not a.startswith("-")]
    here = None                  # the folder the next entries are in; None: each is an operand
    if len(plain) <= 1 and "d" not in short and "--directory" not in argv:
        target = plain[0] if plain else "."
        if os.path.isdir(target):
            here = target
    with Machine() as s:
        sysm = copy.deepcopy(s.get("system", {}))
    table = all_groups(sysm)
    rows, out = [], []
    for line in p.stdout.split("\n"):
        m = LONG.match(line)
        if line.endswith(":") and not m and os.path.isdir(line[:-1]):
            here = line[:-1]
        if not m:
            out.append(line)
            continue
        rest = m.group(9)
        # size (or 'major, minor'), then the date, then the name: the name is after the time or the year
        tail = re.match(r"^(\d+,\s*\d+|\S+)\s+(\S+\s+\S+\s+\S+)\s(.*)$", rest)
        name = tail.group(3) if tail else rest
        if m.group(1)[0] == "l" and " -> " in name:
            name = name.split(" -> ", 1)[0]
        name = name.strip("'\"")
        path = os.path.join(here, name) if here is not None else name
        if name in (".", "..") and here is not None:
            path = os.path.normpath(os.path.join(here, name))
        user, group = owner_of(sysm, path)
        mode = m.group(1)
        if mode[0] == "-" and re.fullmatch(r"/dev/(sd[a-z]+\d*|nvme\d+n\d+(p\d+)?|mmcblk\d+(p\d+)?)", os.path.abspath(path)):
            # a pretend disk (disks.py): an empty file here, a block device to whoever lists /dev
            mode, user, group = "brw-rw----", "root", "disk"
        if numeric:
            kind, record = find_user(sysm, user)
            user, group = str(record["uid"]) if kind else user, str(table.get(group, [group])[0])
        rows.append((len(out), m, user, group, mode))
        out.append(None)
    wu = max((len(r[2]) for r in rows), default=0)
    wg = max((len(r[3]) for r in rows), default=0)
    for i, m, user, group, mode in rows:
        out[i] = f"{mode}{m.group(2)}{m.group(3)} {user.ljust(wu)} {group.ljust(wg)}{m.group(8)}{m.group(9)}"
    sys.stdout.write("\n".join(out))
    return p.returncode


def adduser_named(prog):
    return {"adduser": adduser, "addgroup": lambda a: groupadd(a, prog="addgroup"),
            "deluser": lambda a: userdel(a, prog="deluser"), "delgroup": lambda a: groupdel(a, prog="delgroup")}[prog]


DOUBLES = {"useradd": useradd, "adduser": adduser, "userdel": userdel, "deluser": adduser_named("deluser"),
           "usermod": usermod, "groupadd": groupadd, "addgroup": adduser_named("addgroup"), "groupdel": groupdel,
           "delgroup": adduser_named("delgroup"), "gpasswd": gpasswd, "passwd": passwd, "chpasswd": chpasswd,
           "id": ident, "groups": groups, "getent": getent, "chown": chown, "chgrp": chgrp, "ls": ls, "init": init}
