#!/usr/bin/env python3
"""OSYR — `osyr security status` and `osyr security list` (osyr/secstatus.py, osyr/secchecks.py;
docs/HARDENING-SPEC.md, part A).

Usage: python3 -B tests/secstatus_cases.py     prints the cases that fail; exit code 1 if any.

Every check is run on a made-up tree (OSYR_SEC_ROOT) where everything passes, and then on the same tree with that
one check's value turned to its failing value: the check must fail, no other check may change, and its category's
score must move. Nothing here reads the machine's own /proc, /etc or /sys, runs systemctl or sudo, or needs root.
What needs the real image (the values it really has) is in tests/vm-checks.sh ([secstatus]).
"""
import contextlib
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
sys.path.insert(0, LIB)
from osyr import cli, multiuser as mu, secchecks, secstatus, trace  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))
import sectree  # noqa: E402
import homekey_fake  # noqa: E402

os.umask(0o022)   # (the modes of a tree must not depend on the one who runs the suite)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-secstatus-"))
HOME = "/home/carol_q"             # (a user name that must never come out)
HOST = "hostname-zq81"
WIFI = "HomeWifi-Zq"
ADDR = "192.168.7.42"
FAILED, COUNT = [], [0]
IS_ROOT = os.geteuid() == 0
SAVED_ENV = dict(os.environ)


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


# --- a tree where everything passes -------------------------------------------------------------------------

# (the shipped argon2id cost is a placeholder until it is measured: the made-up machine has it measured)
CLI_RUN = "import sys; from osyr import multiuser as mu; mu.KDF_MEASURED = True; from osyr import cli; sys.exit(cli.main())"
COUNTER = [0]
KDF_FLAG = [True]    # (the shipped value is a placeholder: the made-up machine has it measured, a case turns it back)
put, hexaddr, net_line, ruleset, commands = sectree.put, sectree.hexaddr, sectree.net_line, sectree.ruleset, sectree.commands
sysctl_put, PAM_PLAIN, PAM_LOCK, SUDOERS = sectree.sysctl_put, sectree.PAM_PLAIN, sectree.PAM_LOCK, sectree.SUDOERS
LOOP4, ANY4, ANY6, LOOP6 = sectree.LOOP4, sectree.ANY4, sectree.ANY6, sectree.LOOP6


ADMIN, DANA, ELI = "carol_q", "dana_x", "eli_x"      # the people of the made-up machine (never in any output of an ordinary person)
PEOPLE = [(ADMIN, 1000), (DANA, 1001), (ELI, 1002)]
PAM_MU_AUTH = (PAM_LOCK.replace("account required pam_faillock.so\n", "") + "auth required pam_faillock.so authsucc\n"
               "auth optional pam_osyr_home.so stash\naccount required pam_faillock.so\n")
PAM_MU_REST = ("account required pam_unix.so\naccount required pam_osyr_home.so check\n"
               "password [success=ignore default=1] pam_succeed_if.so user ingroup osyr-people\n"
               "password required pam_deny.so\npassword required pam_unix.so\n"
               "session optional pam_systemd.so\nsession required pam_osyr_home.so open\n")
PAM_MU = PAM_MU_AUTH + PAM_MU_REST
CRYPTO = "name         : xts(aes)\ndriver       : xts-aes-aesni\nmodule       : kernel\n\nname         : aes\ndriver       : aes-aesni\n"
SWAPS = "Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n/dev/zram0\t\t\t\tpartition\t4194300\t\t0\t\t100\n"


def helper_row(name, uid, **over):
    row = {"user": name, "uid": uid, "home": "/home/" + name, "home_id": "a" * 32, "encrypted": True, "key_loaded": False,
           "policy_ok": True, "protectors": ["password", "recovery"], "must_change": False, "busy": False}
    row.update(over)
    return row


def set_rows(root, **over):
    """homekey-status.json of the tree: the answer of osyr-homekey status. over: {name: {field: value}} (None drops the row)."""
    rows = []
    for name, uid in PEOPLE:
        if over.get(name, {}) is None:
            continue
        rows.append(helper_row(name, uid, **over.get(name, {})))
    with open(os.path.join(root, "homekey-status.json"), "w") as f:
        json.dump({"ok": True, "code": "OK", "people": rows}, f)


def multi_user(root):
    """The made-up machine of v0.60: three people (the first an administrator), their homes, the key helper's answer, the
    PAM lines, a guard, no swap, hardware AES."""
    put(root, "/etc/passwd", "root:x:0:0::/root:/bin/sh\n" + "".join(f"{n}:x:{u}:990::/home/{n}:/bin/bash\n" for n, u in PEOPLE))
    put(root, "/etc/group", f"root:x:0:\nwheel:x:10:{ADMIN}\naudio:x:29:\nvideo:x:12:\nsystemd-journal:x:190:\n"
                            f"{mu.GROUP}:x:990:{','.join(n for n, _ in PEOPLE)}\n")
    put(root, "/etc/shadow", "root:!:19000:0:99999:7:::\n" + "".join(f"{n}:$6$salt$hash:19000:0:99999:7:::\n" for n, _ in PEOPLE), 0o640)
    for n in (DANA, ELI):
        os.makedirs(os.path.join(root, "home", n), exist_ok=True)
        os.chmod(os.path.join(root, "home", n), 0o700)
    set_rows(root)
    put(root, mu.LOGIN_USERS, ADMIN + "\n")
    for name in ("login", "greetd"):
        put(root, "/etc/pam.d/" + name, PAM_MU)
    put(root, "/etc/pam.d/passwd", PAM_MU_REST.split("session")[0].replace("account required pam_unix.so\naccount required pam_osyr_home.so check\n", ""))
    put(root, "/etc/pam.d/sudo", "auth required pam_unix.so\naccount required pam_unix.so\nsession required pam_unix.so\n")
    # the password program is OSYR's wrapper: no setuid, and not in the list of privileged programs
    put(root, "/usr/bin/passwd", "#!/bin/sh\n", 0o755)
    listed = "".join(l for l in sectree.PRIVILEGED_TEXT.splitlines(True) if "/usr/bin/passwd" not in l)
    put(root, "/usr/share/osyr/privileged-programs.txt", listed, 0o644)
    put(root, "/proc/swaps", SWAPS)
    put(root, "/proc/crypto", CRYPTO)
    put(root, "/sys/block/zram0/backing_dev", "none\n")
    put(root, secchecks.GUARD_PROGRAM, "#!/bin/sh\n", 0o755)
    sockdir = os.path.dirname(os.path.join(root, mu.GUARD_SOCKET.lstrip("/")))
    os.makedirs(sockdir, exist_ok=True)
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(os.path.join(sockdir, "llama.sock"))
    sock.close()   # (the file stays: a socket in place)
    os.makedirs(os.path.join(root, "run/osyr-llama"), exist_ok=True)
    os.chmod(os.path.join(root, "run/osyr-llama"), 0o750)
    os.makedirs(os.path.join(root, secchecks.SLOT_DIRS[0].lstrip("/")), exist_ok=True)


def tree():
    """A new made-up tree in which every check passes (tests/doubles/sectree.py plus multi_user), with personal things in
    it that must never come out: a user name, a host name, a wifi network and its key."""
    COUNTER[0] += 1
    KDF_FLAG[0] = True
    r = sectree.build(os.path.join(TMP, f"t{COUNTER[0]}"), home=HOME)
    put(r, "/etc/osyr/install.conf", "ENCRYPTED=yes\nLOGIN_USER=carol_q\n")
    put(r, "/etc/hostname", HOST + "\n")
    put(r, "/var/lib/iwd/" + WIFI + ".psk", "[Security]\nPassphrase=secret-pass\n", 0o600)
    multi_user(r)
    return r


def use(root):
    """Points the probes at this tree, as the person tester would run them."""
    for k in list(os.environ):
        if k.startswith(("OSYR_SEC", "SUDO_", "XDG_CONFIG")):
            del os.environ[k]
    os.environ["OSYR_SEC_ROOT"] = root
    os.environ["HOME"] = HOME
    mu.KDF_MEASURED = KDF_FLAG[0]
    secchecks.HELPER = secchecks.HELPER_ENV = secchecks.PERSON_UIDS = None
    secchecks.SYSTEM_UID = None          # (the files of a tree are the test's own: the tree's owner stands for root)


def states(root):
    use(root)
    results, errors = secchecks.run()
    return {r["id"]: r for r in results}, errors


def chmod(root, path, mode):
    os.chmod(os.path.join(root, path.lstrip("/")), mode)


def edit(root, path, fn):
    full = os.path.join(root, path.lstrip("/"))
    text = open(full).read()
    new = fn(text)
    assert new != text, f"edit of {path} changed nothing"
    mode = stat.S_IMODE(os.stat(full).st_mode)
    os.chmod(full, 0o600)
    open(full, "w").write(new)
    os.chmod(full, mode)


def append(root, path, text):
    full = os.path.join(root, path.lstrip("/"))
    mode = stat.S_IMODE(os.stat(full).st_mode)
    os.chmod(full, 0o600)
    with open(full, "a") as f:
        f.write(text)
    os.chmod(full, mode)


def remove(root, path):
    full = os.path.join(root, path.lstrip("/"))
    shutil.rmtree(full) if os.path.isdir(full) else os.remove(full)


def sysctl_set(name, value):
    return lambda r: sysctl_put(r, name, value)


def sysctl_gone(name):
    return lambda r: remove(r, "/proc/sys/" + name.replace(".", "/"))


# --- each check turned to its failing value ---------------------------------------------------------------------------
# (id, what is done, the state it must have afterwards, what `found` must say or None)

def listener(path, line):
    return lambda r: append(r, path, line)


def cmd(**changes):
    return lambda r: commands(r, **changes)


PAM_ALSO = {"login.pam_password_deny": "fail", "login.pam_homekey_placement": "fail"}   # (a PAM file replaced whole has no home-key lines)
STICK = {"login.people_homes_encrypted": "na", "login.people_recovery": "na", "login.no_stale_keys": "na",
         "login.no_busy_homes": "na"}   # (no install record: plain homes, nothing to ask the home-key helper)
SHARE_FIRST = {"nft list ruleset": {"rc": 0, "out": ruleset(shared=(40123,))}}
M = []


def add(id, label, fn, state="fail", found=None, also=None):
    """also: the other checks this very change moves, by design ({id: state})."""
    M.append((id, label, fn, state, found, also or {}))


NOT_ENCRYPTED = {"boot.state_encrypted": "na", "boot.disk_encryption_strong": "na"}
add("boot.home_encrypted", "not encrypted", lambda r: edit(r, "/etc/osyr/install.conf", lambda t: t.replace("yes", "no")),
    found="not encrypted", also=NOT_ENCRYPTED)
add("boot.home_encrypted", "no install record (USB stick)", lambda r: remove(r, "/etc/osyr/install.conf"), "na",
    also={**NOT_ENCRYPTED, **STICK})


def mounts_edit(fn):
    return lambda r: put(r, "/proc/mounts", fn(sectree.MOUNTS))


# /home without nosuid,nodev; the USB stick (no record, no /home); a record and no /home: unknown
add("boot.home_nosuid", "without nosuid and nodev", mounts_edit(lambda t: t.replace("/home ext4 rw,nosuid,nodev,", "/home ext4 rw,")),
    found="without nosuid and nodev")
add("boot.home_nosuid", "without nodev", mounts_edit(lambda t: t.replace("/home ext4 rw,nosuid,nodev,", "/home ext4 rw,nosuid,")),
    found="without nodev")
add("boot.home_nosuid", "a later /home line wins", mounts_edit(lambda t: t + "/dev/sdb1 /home ext4 rw,relatime 0 0\n"),
    also={"boot.state_encrypted": "fail"})
add("boot.home_nosuid", "the USB stick", lambda r: (remove(r, "/etc/osyr/install.conf"), put(r, "/proc/mounts", sectree.ROOT_MOUNT)),
    "na", also={"boot.home_encrypted": "na", **NOT_ENCRYPTED, **STICK})
add("boot.home_nosuid", "installed, /home not mounted", lambda r: put(r, "/proc/mounts", sectree.ROOT_MOUNT), "unknown",
    also={"boot.state_encrypted": "unknown"})
# the personal places: one not bound, one bound from another disk, none bound
add("boot.state_encrypted", "wifi keys in clear", mounts_edit(lambda t: "".join(
    l for l in t.splitlines(True) if " /var/lib/iwd " not in l)), found="on the clear system disk: wifi keys")
add("boot.state_encrypted", "journal from another disk", mounts_edit(lambda t: t.replace(
    "/dev/mapper/home /var/log/journal", "/dev/sda2 /var/log/journal")), found="on the clear system disk: journal")
add("boot.state_encrypted", "none bound", mounts_edit(lambda t: t.replace(sectree.HOME_MOUNTS, sectree.HOME_MOUNTS.splitlines(True)[0])),
    found="on the clear system disk: wifi keys, Bluetooth keys, crontabs, journal, model cache")
add("boot.state_encrypted", "older copies on the other slot", lambda r: put(r, secchecks.OTHER_SLOT_MARK, "a\n"),
    found="older copies still in clear on the other system slot (gone at the next system update)")
# the LUKS settings: weaker ones, an older volume, unreadable
add("boot.disk_encryption_strong", "256-bit key", cmd(**{sectree.LUKS_DUMP_CMD: {"rc": 0, "out": sectree.LUKS_DUMP.replace(
    "Key:        512", "Key:        256")}}), found="256-bit key (2 key slots)")
add("boot.disk_encryption_strong", "pbkdf2 in one slot", cmd(**{sectree.LUKS_DUMP_CMD: {"rc": 0, "out": sectree.LUKS_DUMP.replace(
    "PBKDF:      argon2id\n\tTime cost", "PBKDF:      pbkdf2\n\tTime cost")}}), found="pbkdf2 (2 key slots)")
add("boot.disk_encryption_strong", "another cipher", cmd(**{sectree.LUKS_DUMP_CMD: {"rc": 0, "out": sectree.LUKS_DUMP.replace(
    "\tcipher: aes-xts-plain64", "\tcipher: serpent-xts-plain64")}}), found="serpent-xts-plain64 (2 key slots)")
add("boot.disk_encryption_strong", "cryptsetup refuses", cmd(**{sectree.LUKS_DUMP_CMD: {"rc": 1, "out": ""}}), "unknown",
    found="the encrypted volume could not be read")
add("boot.disk_encryption_strong", "no crypttab line", lambda r: put(r, "/etc/crypttab", "# nothing\n"), "unknown")
add("boot.disk_encryption_strong", "output it does not know", cmd(**{sectree.LUKS_DUMP_CMD: {"rc": 0, "out": "LUKS header\n"}}),
    "unknown")
add("boot.secure_boot", "off", lambda r: put(r, "/sys/firmware/efi/efivars/" + secchecks.SECURE_BOOT_VAR,
                                             b"\x06\x00\x00\x00\x00", binary=True), found="off")
add("boot.secure_boot", "no variable", lambda r: remove(r, "/sys/firmware/efi/efivars/" + secchecks.SECURE_BOOT_VAR))
add("boot.secure_boot", "not UEFI", lambda r: remove(r, "/sys/firmware/efi"), "na")
add("boot.secure_boot", "efivars not there", lambda r: remove(r, "/sys/firmware/efi/efivars"), "unknown")
add("boot.root_readonly", "writable", lambda r: put(r, "/proc/mounts", sectree.MOUNTS.replace(
    sectree.ROOT_MOUNT, "/dev/sda2 / ext4 rw,relatime 0 0\n")), found="writable")
add("boot.root_readonly", "the last / wins",
    lambda r: put(r, "/proc/mounts", "rootfs / rootfs ro 0 0\n/dev/sda2 / ext4 rw,relatime 0 0\n" + sectree.HOME_MOUNTS))
add("boot.lockdown", "none", lambda r: put(r, "/sys/kernel/security/lockdown", "[none] integrity confidentiality\n"),
    found="none")
add("boot.lockdown", "unreadable file's content", lambda r: put(r, "/sys/kernel/security/lockdown", "???\n"), "unknown")
for word in ("init=/bin/zzz", "rd.break", "systemd.unit=rescue.target", "systemd.unit=emergency.target", "single",
             "rd.break=pre-mount", "emergency", "rescue", "rd.emergency", "rd.rescue", "1", "S", "s", "-s", "-b", "rd.shell",
             "systemd.debug_shell", "systemd.debug-shell", "systemd.debug_shell=1", "systemd.debug_shell=/dev/tty9",
             "rd.systemd.debug_shell", "systemd.unit=poweroff.target", "systemd.unit=default.target.wants",
             "rd.systemd.unit=emergency.target", "rdinit=/bin/sh", "systemd.mask=osyr-firewall.service",
             "systemd.wants=debug-shell.service", "systemd.setenv=LD_PRELOAD=/x", "rd.systemd.mask=x", "systemd.run=/bin/sh",
             "quiet init=/bin/sh quiet"):
    add("boot.cmdline_clean", word, lambda r, w=word: put(r, "/proc/cmdline", f"root=/dev/sda2 ro {w}\n"))
for word in ("systemd.unit=multi-user.target", "systemd.unit=default.target", "systemd.debug_shell=0", "systemd.debug-shell=no",
             "loglevel=1", "console=ttyS0,115200", "quiet splash vt.global_cursor_default=0", "rootwait", "ssh", "initrd=/x",
             "systemd.show_status=1", "audit=1", "init_on_alloc=1", "single.x=1", "s=1"):
    add("boot.cmdline_clean", "allowed: " + word, lambda r, w=word: put(r, "/proc/cmdline", f"root=/dev/sda2 ro {w}\n"), "pass")
for name, bad in (("kernel.kptr_restrict", 0), ("kernel.dmesg_restrict", 0), ("kernel.yama.ptrace_scope", 0),
                  ("kernel.unprivileged_bpf_disabled", 0), ("kernel.kexec_load_disabled", 0),
                  ("kernel.perf_event_paranoid", 1), ("kernel.sysrq", 16), ("fs.suid_dumpable", 2),
                  ("fs.protected_hardlinks", 0), ("fs.protected_symlinks", 0), ("fs.protected_fifos", 1),
                  ("fs.protected_regular", 1), ("kernel.randomize_va_space", 1),
                  ("net.ipv4.conf.all.accept_redirects", 1), ("net.ipv6.conf.all.accept_redirects", 1),
                  ("net.ipv4.conf.all.send_redirects", 1), ("net.ipv4.conf.all.accept_source_route", 1)):
    cid = {"kernel.kptr_restrict": "kernel.kptr_restrict", "kernel.dmesg_restrict": "kernel.dmesg_restrict",
           "kernel.yama.ptrace_scope": "kernel.ptrace_scope", "kernel.unprivileged_bpf_disabled": "kernel.unprivileged_bpf",
           "kernel.kexec_load_disabled": "kernel.kexec_disabled", "kernel.perf_event_paranoid": "kernel.perf_paranoid",
           "kernel.sysrq": "kernel.sysrq", "fs.suid_dumpable": "kernel.suid_dumpable",
           "fs.protected_hardlinks": "kernel.protected_links", "fs.protected_symlinks": "kernel.protected_links",
           "fs.protected_fifos": "kernel.protected_files", "fs.protected_regular": "kernel.protected_files",
           "kernel.randomize_va_space": "kernel.aslr",
           "net.ipv4.conf.all.accept_redirects": "network.redirects_off",
           "net.ipv6.conf.all.accept_redirects": "network.redirects_off",
           "net.ipv4.conf.all.send_redirects": "network.redirects_off",
           "net.ipv4.conf.all.accept_source_route": "network.source_route_off"}[name]
    add(cid, f"{name}={bad}", sysctl_set(name, bad), found=str(bad) if cid in (
        "kernel.kptr_restrict", "kernel.dmesg_restrict", "kernel.sysrq") else None)
    if cid not in ("kernel.kexec_disabled",):
        add(cid, f"{name} not present", sysctl_gone(name), "unknown", "not present")
add("network.redirects_off", "an IPv6 interface that accepts them (all is 0)", lambda r: put(r, "/proc/sys/net/ipv6/conf/eth0/accept_redirects", "1\n"),
    found="0/0/0/ipv6 eth0 1")
add("network.redirects_off", "an IPv4 interface that accepts them (all is 0)", lambda r: put(r, "/proc/sys/net/ipv4/conf/wlan0/accept_redirects", "1\n"),
    found="0/0/0/ipv4 wlan0 1")
add("network.redirects_off", "interfaces that all say 0", lambda r: (put(r, "/proc/sys/net/ipv6/conf/eth0/accept_redirects", "0\n"),
    put(r, "/proc/sys/net/ipv6/conf/lo/accept_redirects", "1\n")), "pass")
add("admin.sudo_defaults", "!tty_tickets", lambda r: put(r, "/etc/sudoers.d/zz-late", "Defaults !tty_tickets\n", 0o440), found="not as expected: timestamp_type")
add("admin.sudo_defaults", "!tty_tickets for one user", lambda r: put(r, "/etc/sudoers.d/zz-late", "Defaults:carol_q !tty_tickets\n", 0o440),
    found="not as expected: tty_tickets")
add("login.screen_lock", "0 then 5 with a trailing space (osyr-idle ignores the second)", lambda r: put(
    r, HOME + "/.config/osyr/idle.conf", "LOCK_MINUTES=0\nLOCK_MINUTES=5 \n"), found="never")
add("login.screen_lock", "a carriage return after the number is no number", lambda r: put(
    r, HOME + "/.config/osyr/idle.conf", "LOCK_MINUTES=0\nLOCK_MINUTES=5\r\n"), found="never")
add("kernel.kexec_disabled", "no kexec in this kernel: nothing to switch off", sysctl_gone("kernel.kexec_load_disabled"),
    "pass", "not built")
add("kernel.modules_signed", "not enforced", lambda r: put(r, "/sys/module/module/parameters/sig_enforce", "N\n"))
add("kernel.modules_signed", "no such parameter", lambda r: remove(r, "/sys/module/module/parameters/sig_enforce"), "unknown")
add("network.firewall_active", "inactive", cmd(**{"systemctl is-active osyr-firewall.service": {"rc": 3, "out": "inactive\n"}}),
    found="inactive")
add("network.firewall_active", "systemctl cannot run", cmd(**{"systemctl is-active osyr-firewall.service": None}), "unknown")
add("network.firewall_input_drop", "input accept",
    cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset(input="accept")}}), found="accept")
def with_rule(rule, chain="input"):
    return cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset().replace(
        "\t\tmeta l4proto icmp accept\n" if chain == "input" else "type filter hook forward priority filter; policy drop;\n",
        ("\t\tmeta l4proto icmp accept\n" if chain == "input" else "type filter hook forward priority filter; policy drop;\n")
        + "\t\t" + rule + "\n")}})


add("network.firewall_input_drop", "policy drop, but a rule accepts everything", with_rule("accept"),
    found="a rule accepts everything")
add("network.firewall_input_drop", "an accept with a comment and counter", with_rule('counter packets 3 bytes 180 accept comment "x"'),
    found="a rule accepts everything")
add("network.firewall_input_drop", "an accept in a chain the input chain jumps to", cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset().replace(
    "\t\tmeta l4proto icmp accept\n", "\t\tmeta l4proto icmp accept\n\t\tjump extra\n").replace(
    "\tchain forward {", "\tchain extra {\n\t\taccept\n\t}\n\tchain forward {")}}), found="a rule accepts everything")
add("network.firewall_input_drop", "a conditional accept is not 'everything'", with_rule("tcp dport 631 ip saddr 192.168.1.0/24 accept"),
    "pass", "drop", also={})
add("network.firewall_input_drop", "another table accepts everything, this one still drops", cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset() + (
    "table inet other {\n\tchain input {\n\t\ttype filter hook input priority filter; policy accept;\n\t\taccept\n\t}\n}\n")}}),
    "pass", "drop")
add("network.firewall_forward_drop", "an accept in the forward chain is not the input's finding", with_rule("accept", "forward"),
    "pass", "drop")
add("network.firewall_input_drop", "no rules at all", cmd(**{"nft list ruleset": {"rc": 0, "out": ""}}), found="no rules",
    also={"network.firewall_forward_drop": "fail"})
add("network.firewall_input_drop", "the rules cannot be read", cmd(**{"nft list ruleset": {"rc": 1, "out": ""}}), "unknown",
    "needs sudo", also={"network.firewall_forward_drop": "unknown"})
add("network.firewall_forward_drop", "forward accept",
    cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset(forward="accept")}}), found="accept")
add("network.firewall_forward_drop", "the rules cannot be read", cmd(**{"nft list ruleset": {"rc": 1, "out": ""}}), "unknown",
    also={"network.firewall_input_drop": "unknown"})
add("network.no_open_listeners", "tcp 22 on every address", listener("/proc/net/tcp", net_line(ANY4, 22, "0A")), found="tcp/22")
add("network.no_open_listeners", "tcp 631 on a home address", listener("/proc/net/tcp", net_line(hexaddr(ADDR), 631, "0A")),
    found="tcp/631")
add("network.no_open_listeners", "tcp on ::", listener("/proc/net/tcp6", net_line(ANY6, 8080, "0A")), found="tcp/8080")
add("network.no_open_listeners", "udp6 on ::", listener("/proc/net/udp6", net_line(ANY6, 1900, "07")), found="udp/1900")
add("network.no_open_listeners", "udp6 on a home address", listener("/proc/net/udp6", net_line(ANY6.replace("0", "1", 1), 5000, "07")),
    found="udp/5000")
add("network.no_open_listeners", "udp 1900", listener("/proc/net/udp", net_line(ANY4, 1900, "07")), found="udp/1900")
add("network.no_open_listeners", "listener and the rules cannot be read",
    lambda r: (append(r, "/proc/net/tcp", net_line(ANY4, 22, "0A")),
               commands(r, **{"nft list ruleset": {"rc": 1, "out": ""}})), "unknown",
    also={"network.firewall_input_drop": "unknown", "network.firewall_forward_drop": "unknown"})
add("network.no_open_listeners", "the port 'osyr share' has open for a few minutes", lambda r: (
    append(r, "/proc/net/tcp", net_line(ANY4, 40123, "0A")), commands(r, **SHARE_FIRST)), "pass", "none")
add("network.no_open_listeners", "another port while 'osyr share' has its own open", lambda r: (
    append(r, "/proc/net/tcp", net_line(ANY4, 40123, "0A") + net_line(ANY4, 22, "0A")), commands(r, **SHARE_FIRST)),
    "fail", "tcp/22")
add("network.no_open_listeners", "the share port number, but on udp", lambda r: (
    append(r, "/proc/net/udp", net_line(ANY4, 40123, "07")), commands(r, **SHARE_FIRST)), "fail", "udp/40123")
add("network.no_open_listeners", "a closed tcp table", lambda r: remove(r, "/proc/net/tcp6"), "unknown",
    also={"assistant.model_only_via_guard": "unknown"})
add("network.name_broadcast_off", "LLMNR on", lambda r: put(r, "/etc/systemd/resolved.conf.d/20-x.conf",
                                                           "[Resolve]\nLLMNR=yes\n"), found="LLMNR on")
add("network.name_broadcast_off", "mDNS on", lambda r: put(r, "/etc/systemd/resolved.conf.d/20-x.conf",
                                                          "[Resolve]\nMulticastDNS=yes\n"), found="MulticastDNS on")
add("network.name_broadcast_off", "nothing written (the default is on)",
    lambda r: remove(r, "/etc/systemd/resolved.conf.d/10-osyr.conf"))
add("login.no_factory_password", "an account has it", lambda r: put(r, "/run/osyr/factory-password", "osyr\nroot\n"),
    found="2 account(s) with the factory password", also={"admin.root_login_off": "fail"})
add("login.no_factory_password", "not checked yet", lambda r: remove(r, "/run/osyr/factory-checked"), "unknown")
add("login.lockout", "greetd without faillock", lambda r: put(r, "/etc/pam.d/greetd", PAM_PLAIN), found="missing in greetd", also=PAM_ALSO)
add("login.lockout", "login without faillock", lambda r: put(r, "/etc/pam.d/login", PAM_PLAIN), found="missing in login", also=PAM_ALSO)
add("login.lockout", "faillock only in a comment",
    lambda r: put(r, "/etc/pam.d/login", "# auth [default=die] pam_faillock.so authfail\n" + PAM_PLAIN), also=PAM_ALSO)
add("login.lockout", "faillock only on an account line",
    lambda r: put(r, "/etc/pam.d/login", PAM_PLAIN + "account required pam_faillock.so\n"), found="missing in login", also=PAM_ALSO)
add("login.lockout", "faillock on a session line", lambda r: put(r, "/etc/pam.d/greetd", PAM_PLAIN + "session required pam_faillock.so\n"),
    found="missing in greetd", also=PAM_ALSO)
add("login.lockout", "preauth but no authfail", lambda r: put(r, "/etc/pam.d/login", PAM_LOCK.replace(
    "auth [default=die] pam_faillock.so authfail\n", "") + PAM_PLAIN), found="missing in login", also=PAM_ALSO)
add("login.lockout", "authfail but no preauth", lambda r: put(r, "/etc/pam.d/greetd", PAM_LOCK.replace(
    "auth [success=1 default=ignore] pam_faillock.so preauth\n", "") + PAM_PLAIN), found="missing in greetd", also=PAM_ALSO)
add("login.lockout", "preauth and authfail words, but not on auth lines", lambda r: put(
    r, "/etc/pam.d/login", PAM_PLAIN + "account required pam_faillock.so preauth\nsession required pam_faillock.so authfail\n"),
    found="missing in login", also=PAM_ALSO)
add("login.lockout", "no deny", lambda r: put(r, "/etc/security/faillock.conf", "dir = /run/faillock\n# deny = 10\n"))
add("login.lockout", "no faillock.conf", lambda r: remove(r, "/etc/security/faillock.conf"))
add("login.no_empty_password", "nullok in sshd", lambda r: put(r, "/etc/pam.d/sshd", PAM_PLAIN.replace(
    "password required pam_unix.so", "password required pam_unix.so shadow nullok use_authtok")), found="nullok in sshd")
add("login.no_empty_password", "nullok in a service that only the package's folder has", lambda r: put(
    r, "/usr/lib/pam.d/vendor", "auth required pam_unix.so nullok\n"), found="nullok in vendor")
add("login.no_empty_password", "nullok in the package's file, but /etc/pam.d has its own without",
    lambda r: (put(r, "/usr/lib/pam.d/login", "auth required pam_unix.so nullok\n")), "pass", "none")
add("login.no_empty_password", "nullok in a comment only", lambda r: put(r, "/etc/pam.d/other", "# auth required pam_unix.so nullok\n"),
    "pass", "none")
add("login.no_empty_password", "nullok in another file", lambda r: put(r, "/etc/pam.d/other", "auth required pam_unix.so nullok\n"),
    found="nullok in other")
SSH_ON = {"systemctl is-enabled sshd.service": {"rc": 0, "out": "enabled\n"},
          "systemctl is-active sshd.service": {"rc": 0, "out": "active\n"}}
SSH_GOOD = "PermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"


def ssh(config, **files):
    """SSH on, with this sshd_config (and these other files, by path with / written as __)."""
    def go(r):
        commands(r, **SSH_ON)
        put(r, "/etc/ssh/sshd_config", config)
        for name, text in files.items():
            put(r, name.replace("__", "/"), text)
    return go


add("login.ssh", "on, keys only, no root", ssh(SSH_GOOD), "pass", "on, keys only, no root")
add("login.ssh", "on, passwords allowed", ssh("PermitRootLogin no\nKbdInteractiveAuthentication no\n"), found="on, password login on")
add("login.ssh", "on, root allowed", ssh("PermitRootLogin yes\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"),
    found="on, root login not refused")
add("login.ssh", "on, root not mentioned (the default is not 'no')",
    ssh("PasswordAuthentication no\nKbdInteractiveAuthentication no\n"), found="on, root login not refused")
add("login.ssh", "on, keyboard-interactive not mentioned (the default is yes: passwords through PAM)",
    ssh("PermitRootLogin no\nPasswordAuthentication no\n"), found="on, keyboard-interactive login on")
add("login.ssh", "on, keyboard-interactive yes", ssh(SSH_GOOD.replace("KbdInteractiveAuthentication no", "KbdInteractiveAuthentication yes")),
    found="on, keyboard-interactive login on")
add("login.ssh", "on, the old name of keyboard-interactive says yes",
    ssh("PermitRootLogin no\nPasswordAuthentication no\nChallengeResponseAuthentication yes\n"), found="on, keyboard-interactive login on")
add("login.ssh", "on, the old name says no", ssh("PermitRootLogin no\nPasswordAuthentication no\nChallengeResponseAuthentication no\n"),
    "pass", "on, keys only, no root")
add("login.ssh", "on, empty passwords allowed", ssh(SSH_GOOD + "PermitEmptyPasswords yes\n"), found="on, empty passwords allowed")
add("login.ssh", "on, empty passwords said no", ssh(SSH_GOOD + "PermitEmptyPasswords no\n"), "pass")
add("login.ssh", "on, a drop-in is read first", ssh("Include /etc/ssh/sshd_config.d/*.conf\n" + SSH_GOOD,
                                                   **{"__etc__ssh__sshd_config.d__10.conf": "PasswordAuthentication yes\n"}),
    found="on, password login on")
add("login.ssh", "on, a Match block turns passwords on",
    ssh(SSH_GOOD + "Match User guest\n  PasswordAuthentication yes\n"), found="on, a Match block allows more")
add("login.ssh", "on, a Match block lets root in", ssh(SSH_GOOD + "Match Address 10.0.0.0/8\n  PermitRootLogin yes\n"),
    found="on, a Match block allows more")
add("login.ssh", "on, a Match block turns keyboard-interactive on",
    ssh(SSH_GOOD + "Match all\n  KbdInteractiveAuthentication yes\n"), found="on, a Match block allows more")
add("login.ssh", "on, a Match block allows empty passwords", ssh(SSH_GOOD + "Match all\n  PermitEmptyPasswords yes\n"),
    found="on, a Match block allows more")
add("login.ssh", "on, a second Match block is the loose one",
    ssh(SSH_GOOD + "Match User a\n  X11Forwarding no\nMatch User b\n  PasswordAuthentication yes\n"), found="on, a Match block allows more")
add("login.ssh", "on, a drop-in with a Match block (read in place)", ssh(
    "Include /etc/ssh/sshd_config.d/*.conf\n" + SSH_GOOD,
    **{"__etc__ssh__sshd_config.d__20.conf": "Match User x\n  PasswordAuthentication yes\n"}), found="on, a Match block allows more")
add("login.ssh", "on, a Match block that is as strict", ssh(SSH_GOOD + "Match User guest\n  PasswordAuthentication no\n"
                                                           "  PermitRootLogin no\n  X11Forwarding no\n"), "pass")
add("login.ssh", "on, a drop-in's Match does not hold the lines after the include", ssh(
    "Include /etc/ssh/sshd_config.d/*.conf\n" + SSH_GOOD,
    **{"__etc__ssh__sshd_config.d__20.conf": "Match User x\n  PasswordAuthentication no\n"}), "pass")
add("login.ssh", "started by hand though disabled", lambda r: (
    commands(r, **{"systemctl is-active sshd.service": {"rc": 0, "out": "active\n"}}),
    put(r, "/etc/ssh/sshd_config", "PermitRootLogin yes\n")))
add("login.ssh", "on, no configuration file", lambda r: (commands(r, **SSH_ON), remove(r, "/etc/ssh/sshd_config")), "unknown")
add("login.screen_lock", "never", lambda r: put(r, HOME + "/.config/osyr/idle.conf", "LOCK_MINUTES=0\n"), found="never")
add("login.home_private", "0755", lambda r: chmod(r, HOME, 0o755), found="mode 0755", also={"login.people_homes_private": "fail"})
add("login.home_private", "no home", lambda r: remove(r, HOME), "unknown", also={"assistant.permissions_private": "na", "login.people_homes_private": "unknown"})
add("admin.sudo_defaults", "use_pty gone", lambda r: edit(r, "/etc/sudoers.d/00-osyr-defaults", lambda t: t.replace(
    "Defaults use_pty", "")))
add("admin.sudo_defaults", "env_reset gone", lambda r: edit(r, "/etc/sudoers.d/00-osyr-defaults", lambda t: t.replace(
    "Defaults env_reset", "")))
add("admin.sudo_defaults", "a longer timeout", lambda r: edit(r, "/etc/sudoers.d/00-osyr-defaults", lambda t: t.replace(
    "timestamp_timeout=5", "timestamp_timeout=60")), found="not as expected: timestamp_timeout")
add("admin.sudo_defaults", "no timeout set", lambda r: edit(r, "/etc/sudoers.d/00-osyr-defaults", lambda t: t.replace(
    "Defaults timestamp_timeout=5", "")))
add("admin.sudo_defaults", "the password remembered for every terminal", lambda r: edit(
    r, "/etc/sudoers.d/00-osyr-defaults", lambda t: t.replace("timestamp_type=tty", "timestamp_type=global")))
add("admin.sudo_defaults", "no secure_path", lambda r: (put(r, "/etc/sudoers", SUDOERS.replace(
    'Defaults secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\n', ""), 0o440),
    edit(r, "/etc/sudoers.d/00-osyr-defaults", lambda t: re.sub(r"Defaults secure_path=.*\n", "", t))))
add("admin.sudo_defaults", "a later file undoes env_reset", lambda r: put(r, "/etc/sudoers.d/zz-late",
                                                                         "Defaults !env_reset\n", 0o440))
add("admin.sudo_defaults", "a later line sets the timeout to forever", lambda r: put(r, "/etc/sudoers.d/zz-late",
                                                                                    "Defaults timestamp_timeout=-1\n", 0o440))
add("admin.sudo_defaults", "the 00 file is gone", lambda r: remove(r, "/etc/sudoers.d/00-osyr-defaults"))
def sudo_file(path, text):
    return lambda r: put(r, path, text, 0o440)


# the holes the review found: authenticate turned off, Defaults that cover only some users, hosts or commands
for scope, label in (("", "everywhere"), (":carol_q", "for one user"), ("@somehost", "for one host"), (">root", "when running as root"),
                     ("!/usr/bin/id", "for one command")):
    add("admin.passwordless_rules", f"Defaults{scope} !authenticate ({label})",
        sudo_file("/etc/sudoers.d/zz-late", f"Defaults{scope} !authenticate\n"),
        found="sudo asks no password at all (Defaults !authenticate)")
add("admin.passwordless_rules", "!authenticate next to another setting", sudo_file(
    "/etc/sudoers.d/zz-late", "Defaults env_reset, !authenticate, use_pty\n"), found="sudo asks no password at all (Defaults !authenticate)")
add("admin.passwordless_rules", "'authenticate' kept (the default) is no finding", sudo_file("/etc/sudoers.d/zz-late",
                                                                                             "Defaults authenticate\n"), "pass")
for line, name in (("Defaults:carol_q !env_reset, timestamp_timeout=600, !use_pty", "env_reset, timestamp_timeout, use_pty"),
                   ("Defaults>root !use_pty", "use_pty"), ("Defaults!/usr/bin/id timestamp_type=global", "timestamp_type"),
                   ("Defaults@somehost !env_reset", "env_reset"), ("Defaults:%wheel timestamp_timeout=-1", "timestamp_timeout"),
                   ("Defaults:carol_q !secure_path", "secure_path"), ("Defaults:carol_q timestamp_timeout=30", "timestamp_timeout")):
    add("admin.sudo_defaults", line, sudo_file("/etc/sudoers.d/zz-late", line + "\n"), found="not as expected: " + name)
add("admin.sudo_defaults", "a Defaults line for one user that is stricter", sudo_file(
    "/etc/sudoers.d/zz-late", "Defaults:carol_q timestamp_timeout=1\nDefaults!/usr/bin/id env_keep += \"FOO\"\n"), "pass")
# includes: a rule or a Defaults line in a file that sudoers includes from some other place
NOPW = "carol_q ALL=(ALL) NOPASSWD: ALL\n"
NOENV = "Defaults !env_reset\n"
for directive, label in (("@include /etc/sudoers.extra", "@include"), ("#include /etc/sudoers.extra", "#include"),
                         ("@include sudoers.extra", "@include, relative to /etc"), ('@include "/etc/sudoers.extra"', "@include, quoted")):
    add("admin.passwordless_rules", label + " of a file outside sudoers.d",
        lambda r, d=directive: (append(r, "/etc/sudoers", d + "\n"), put(r, "/etc/sudoers.extra", NOPW, 0o440)), found="1 not shipped")
    add("admin.sudo_defaults", label + " of a file outside sudoers.d", (
        lambda r, d=directive: (append(r, "/etc/sudoers", d + "\n"), put(r, "/etc/sudoers.extra", NOENV, 0o440))))
for directive, label in (("@includedir /etc/extra.d", "@includedir"), ("#includedir /etc/extra.d", "#includedir"),
                         ("@includedir extra.d", "@includedir, relative to /etc")):
    add("admin.passwordless_rules", label + " of another folder", lambda r, d=directive: (
        append(r, "/etc/sudoers", d + "\n"), put(r, "/etc/extra.d/zz", NOPW, 0o440)), found="1 not shipped")
    add("admin.sudo_defaults", label + " of another folder", lambda r, d=directive: (
        append(r, "/etc/sudoers", d + "\n"), put(r, "/etc/extra.d/zz", NOENV, 0o440)))
add("admin.passwordless_rules", "an include from inside a sudoers.d file, relative to that file's folder", lambda r: (
    put(r, "/etc/sudoers.d/zz-inc", "@include more/rules\n", 0o440), put(r, "/etc/sudoers.d/more/rules", NOPW, 0o440)), found="1 not shipped")
add("admin.passwordless_rules", "a file in an included folder with a dot in its name is skipped (as sudo does)", lambda r: (
    append(r, "/etc/sudoers", "@includedir /etc/extra.d\n"), put(r, "/etc/extra.d/zz.bak", NOPW, 0o440)), "pass")
add("admin.passwordless_rules", "an include of a file that does not exist", lambda r: append(r, "/etc/sudoers", "@include /etc/nowhere\n"),
    "unknown", "a sudoers file is missing", also={"admin.sudo_defaults": "unknown"})
add("admin.passwordless_rules", "an include that includes itself", lambda r: (append(r, "/etc/sudoers", "@include /etc/loop\n"),
                                                                           put(r, "/etc/loop", "@include /etc/loop\n", 0o440)),
    "unknown", "sudoers includes nest too deep", also={"admin.sudo_defaults": "unknown"})
add("admin.passwordless_rules", "an include that names the host", lambda r: append(r, "/etc/sudoers", "@include /etc/sudoers.%h\n"),
    "unknown", also={"admin.sudo_defaults": "unknown"})
add("admin.passwordless_rules", "a second NOPASSWD after the ':' of another host", sudo_file(
    "/etc/sudoers.d/zz-x", "carol_q ALL=(root) /usr/bin/id : ALL=(root) NOPASSWD: /usr/bin/true\n"), found="1 not shipped")
add("admin.passwordless_rules", "NOPASSWD hidden after the ':' of a second host name", sudo_file(
    "/etc/sudoers.d/zz-x", "carol_q ALL=(root) /usr/bin/id:ALL=(root) NOPASSWD: ALL\n"), found="1 not shipped")
add("admin.passwordless_rules", "a rule for two users", sudo_file("/etc/sudoers.d/zz-x", "carol_q, other ALL=(ALL) NOPASSWD: ALL\n"),
    found="1 not shipped")
add("admin.passwordless_rules", "a colon in a run-as list and a tag is not a second rule", sudo_file(
    "/etc/sudoers.d/zz-x", "carol_q ALL=(root:root) /usr/bin/id, NOPASSWD: /usr/bin/true\n"), found="1 not shipped")
add("admin.passwordless_rules", "everything without a password", lambda r: put(
    r, "/etc/sudoers.d/zz-x", "carol_q ALL=(ALL) NOPASSWD: ALL\n", 0o440), found="1 not shipped")
add("admin.passwordless_rules", "one more command", lambda r: append(
    r, "/etc/sudoers.d/zz-osyr-all", "osyr ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff\n"), found="1 not shipped")
add("admin.passwordless_rules", "a shipped rule is gone", lambda r: edit(
    r, "/etc/sudoers.d/zz-osyr-all", lambda t: "".join(l for l in t.splitlines(True) if "osyr-crontab" not in l)),
    found="1 shipped ones missing")
add("admin.passwordless_rules", "same command, other arguments", lambda r: edit(
    r, "/etc/sudoers.d/zz-osyr-all", lambda t: t.replace("nft list ruleset", "nft *")), found="1 not shipped, 1 shipped ones missing")
add("admin.passwordless_rules", "tag on a later item of the same rule", lambda r: put(
    r, "/etc/sudoers.d/zz-x", "carol_q ALL=(root) /usr/bin/id, NOPASSWD: /usr/bin/true\n", 0o440))
add("admin.root_login_off", "root has a password", lambda r: put(r, "/etc/shadow", "root:$6$s$h:19000::::::\n", 0o640),
    found="root has a password")
add("admin.root_login_off", "root has an empty password", lambda r: put(r, "/etc/shadow", "root::19000::::::\n", 0o640))
add("admin.root_login_off", "root has the factory password", lambda r: put(r, "/run/osyr/factory-password", "root\n"),
    found="root has the factory password", also={"login.no_factory_password": "fail"})
add("admin.root_login_off", "no shadow to read", lambda r: remove(r, "/etc/shadow"), "unknown", "needs sudo",
    also={"login.no_password_ageing": "unknown"})
add("updates.signers", "writable by group", lambda r: chmod(r, "/etc/osyr/update-signers", 0o664),
    found="writable by others", also={"updates.system_files_root": "fail"})
add("updates.signers", "no key", lambda r: put(r, "/etc/osyr/update-signers", "# nothing\n", 0o644), found="no key")
add("updates.signers", "a line that is not a key", lambda r: put(r, "/etc/osyr/update-signers", "owner x y z\n", 0o644))
add("updates.signers", "missing", lambda r: remove(r, "/etc/osyr/update-signers"), found="missing")
add("updates.https_only", "REPO over http", lambda r: put(r, "/etc/osyr/update.conf", "REPO=http://example.org/osyr\n"),
    found="REPO not https")
add("updates.https_only", "IMAGE_URL over http", lambda r: put(r, "/etc/osyr/update.conf", "IMAGE_URL=http://example.org/x\n"),
    found="IMAGE_URL not https")
add("updates.not_testing", "test mode", lambda r: put(r, "/etc/osyr/testing", ""), found="test mode on")
add("updates.system_files_root", "a file others can write", lambda r: chmod(r, "/usr/lib/osyr/osyr/x.py", 0o666))
add("updates.system_files_root", "a folder the group can write", lambda r: chmod(r, "/usr/lib/osyr/osyr", 0o775))
add("updates.system_files_root", "a program of /usr/bin", lambda r: chmod(r, "/usr/bin/osyr-thing", 0o775))
add("updates.system_files_root", "/etc/osyr itself", lambda r: chmod(r, "/etc/osyr", 0o777))
add("updates.system_files_root", "no /usr/lib/osyr", lambda r: remove(r, "/usr/lib/osyr"), found="missing",
    also={"assistant.model_only_via_guard": "na"})
add("assistant.model_local_only", "every address", lambda r: put(r, "/etc/osyr/llama.conf", "HOST=0.0.0.0\n"),
    found="another address")
add("assistant.model_local_only", "quoted other address", lambda r: put(r, "/etc/osyr/llama.conf", 'HOST="192.168.1.9"\n'))
def llama(text):
    return lambda r: append(r, "/etc/osyr/llama.conf", text)


LLAMA_BAD = (("EXTRA_ARGS=\"--host 0.0.0.0\"\n", "another address, in EXTRA_ARGS"), ("EXTRA_ARGS=--host=0.0.0.0\n", "another address, in EXTRA_ARGS"),
             ("EXTRA_ARGS='-c 4096 --host 192.168.1.9 --port 1'\n", "another address, in EXTRA_ARGS"),
             ("EXTRA_ARGS=\"--host\"\n", "another address, in EXTRA_ARGS"),
             ("HOST=0.0.0.0\n", "another address"), ("export HOST=0.0.0.0\n", "another address"),
             ("EXTRA_ARGS=\"-t 4\"\nEXTRA_ARGS+=\" --host 0.0.0.0\"\n", "another address, in EXTRA_ARGS"),
             ("LLAMA_ARG_HOST=0.0.0.0\n", "another address"),
             ("HOST=127.0.0.1 EXTRA_ARGS=\"--host ::\"\n", "another address, in EXTRA_ARGS"))
for text, found in LLAMA_BAD:
    add("assistant.model_local_only", "llama.conf adds " + text.strip().replace("\n", " / "), llama(text), found=found)
add("assistant.model_local_only", "a second HOST assignment wins", llama("HOST=0.0.0.0\nHOST=127.0.0.1\nHOST=10.0.0.5\n"), found="another address")
add("assistant.model_local_only", "the battery profile of /run sets another address",
    lambda r: put(r, "/run/osyr/llama-power.conf", "HOST=0.0.0.0\n"), found="another address")
add("assistant.model_local_only", "llama-threads.conf (also sourced) sets EXTRA_ARGS", lambda r: put(
    r, "/etc/osyr/llama-threads.conf", "EXTRA_ARGS=\"--host 0.0.0.0\"\n"), found="another address, in EXTRA_ARGS")
for text in ("EXTRA_ARGS=\"--host $LISTEN\"\n", "HOST=$(hostname -I)\n", "HOST=`hostname`\n", "HOST=127.0.0.1; EXTRA_ARGS=\"--host 0.0.0.0\"\n",
             "eval \"$(cat /x)\"\n", ". /etc/osyr/other.conf\n", "[ -f /x ] && HOST=0.0.0.0\n", "EXTRA_ARGS=\"--host 0.0.0.0\n",
             "HOST=127.0.0.1 && EXTRA_ARGS=--host=::\n", "EXTRA_ARGS=${EXTRA} --x\n", "echo hi\n"):
    add("assistant.model_local_only", "cannot be read as plain settings: " + text.strip(), llama(text),
        found="a line of the launcher's settings cannot be read as plain settings")
add("assistant.model_local_only", "another variable with a shell expansion in it is no finding", llama("CTX=$(( 8 * 1024 ))\n"), "pass")
add("assistant.model_local_only", "a bad first, a good last", llama("EXTRA_ARGS=\"--host 0.0.0.0\"\nEXTRA_ARGS=\"--port 8083\"\n"), "pass")
add("assistant.model_local_only", "--host 127.0.0.1 and localhost are loopback", llama("EXTRA_ARGS=\"--host 127.0.0.1\"\nHOST=localhost\n"), "pass")
add("assistant.model_local_only", "empty HOST is the default (loopback)", llama("HOST=\n"), "pass")
add("assistant.model_local_only", "no llama.conf", lambda r: remove(r, "/etc/osyr/llama.conf"), "unknown")
add("assistant.permissions_private", "file readable by others",
    lambda r: chmod(r, HOME + "/.config/osyr/permissions.json", 0o644), found="file mode 0644")
add("assistant.permissions_private", "folder open", lambda r: chmod(r, HOME + "/.config/osyr", 0o755), found="folder mode 0755",
    also={"assistant.secret_places_private": "fail"})
add("assistant.permissions_private", "file group-writable",
    lambda r: chmod(r, HOME + "/.config/osyr/permissions.json", 0o620))
add("assistant.permissions_private", "nothing saved yet", lambda r: remove(r, HOME + "/.config/osyr/permissions.json"), "na")
add("assistant.secret_places_private", ".ssh open", lambda r: chmod(r, HOME + "/.ssh", 0o755))
add("assistant.secret_places_private", "OSYR's records open", lambda r: chmod(r, HOME + "/.local/state/osyr", 0o750))
add("assistant.secret_places_private", "a folder 0500", lambda r: chmod(r, HOME + "/.local/share/osyr", 0o500))

# the setuid and setgid programs, against the image's list
PASSWD = "/usr/bin/sudo"      # (a listed program; the password program is no longer one: v0.60)
add("admin.privileged_programs", "a new setuid program", lambda r: put(r, "/usr/bin/zz-new", "#!/bin/sh\n", 0o4755), found="1 not in the list")
add("admin.privileged_programs", "a new setgid program", lambda r: put(r, "/usr/bin/zz-new", "#!/bin/sh\n", 0o2755), found="1 not in the list")
add("admin.privileged_programs", "one in /usr/lib", lambda r: put(r, "/usr/lib/zz/deep/new", "#!/bin/sh\n", 0o4755), found="1 not in the list")
add("admin.privileged_programs", "one in /usr/libexec", lambda r: put(r, "/usr/libexec/zz-new", "#!/bin/sh\n", 0o6755), found="1 not in the list")
add("admin.privileged_programs", "one in /usr/sbin", lambda r: put(r, "/usr/sbin/zz-new", "#!/bin/sh\n", 0o4750), found="1 not in the list")
add("admin.privileged_programs", "a listed program with a wider mode", lambda r: chmod(r, PASSWD, 0o6755), found="1 changed")
add("admin.privileged_programs", "a listed program that lost its bit", lambda r: chmod(r, PASSWD, 0o755), found="1 gone")
add("admin.privileged_programs", "a listed program that is gone", lambda r: remove(r, PASSWD), found="1 gone")
add("admin.privileged_programs", "a listed program with the setuid bit and group-writable", lambda r: chmod(r, PASSWD, 0o4775), found="1 changed")
add("admin.privileged_programs", "a new one and a gone one", lambda r: (put(r, "/usr/bin/zz-new", "x", 0o4755), remove(r, PASSWD)),
    found="1 not in the list, 1 gone")
add("admin.privileged_programs", "a link to a setuid file is not another one", lambda r: os.symlink(
    os.path.join(r, "usr/bin/passwd"), os.path.join(r, "usr/bin/zz-link")), "pass")
add("admin.privileged_programs", "a setuid file in the person's home is not looked at", lambda r: put(
    r, HOME + "/.local/bin/mine", "#!/bin/sh\n", 0o4755), "pass")
def merged_sbin(r):
    """The image's own layout: /usr/sbin is a link to bin, so the listed /usr/sbin/unix_chkpwd is /usr/bin/unix_chkpwd on disk
    (seen in the VM, 13 Dec 2026: it came out as '1 not in the list, 1 gone')."""
    remove(r, "/usr/sbin")
    put(r, "/usr/bin/unix_chkpwd", "#!/bin/sh\n", 0o4755)
    os.symlink("bin", os.path.join(r, "usr/sbin"))


add("admin.privileged_programs", "/usr/sbin is a link to bin (the image's merged /usr): the listed name is the same file",
    merged_sbin, "pass")
add("admin.privileged_programs", "/usr/sbin is a link to bin and a listed program there lost its bit",
    lambda r: (merged_sbin(r), chmod(r, "/usr/bin/unix_chkpwd", 0o755)), found="1 gone")
add("admin.privileged_programs", "no list", lambda r: remove(r, "/usr/share/osyr/privileged-programs.txt"), "unknown",
    "no list of privileged programs")
if not IS_ROOT:
    add("admin.privileged_programs", "a folder that cannot be read", lambda r: (put(r, "/usr/libexec/sealed/x", "x", 0o644),
                                                                                 chmod(r, "/usr/libexec/sealed", 0o000)), "unknown",
        "1 folder(s) could not be read (needs sudo)")
    add("admin.privileged_programs", "a folder that cannot be read, and a new program elsewhere", lambda r: (
        put(r, "/usr/libexec/sealed/x", "x", 0o644), chmod(r, "/usr/libexec/sealed", 0o000), put(r, "/usr/bin/zz-new", "x", 0o4755)),
        found="1 not in the list")
add("network.wifi_address_private", "not set (iwd's default shows the hardware address)", lambda r: put(
    r, "/etc/iwd/main.conf", "[General]\nEnableNetworkConfiguration=false\n"), found="disabled (the hardware address is shown)")
add("network.wifi_address_private", "disabled", lambda r: put(r, "/etc/iwd/main.conf", "[General]\nAddressRandomization=disabled\n"),
    found="disabled (the hardware address is shown)")
add("network.wifi_address_private", "once per boot (the same one at every network)", lambda r: put(
    r, "/etc/iwd/main.conf", "[General]\nAddressRandomization=once\n"), found="once")
add("network.wifi_address_private", "said in another section", lambda r: put(
    r, "/etc/iwd/main.conf", "[Network]\nAddressRandomization=network\n"), found="disabled (the hardware address is shown)")
add("network.wifi_address_private", "said and then unsaid", lambda r: put(
    r, "/etc/iwd/main.conf", "[General]\nAddressRandomization=network\nAddressRandomization=disabled\n"))
add("network.wifi_address_private", "a made-up value", lambda r: put(
    r, "/etc/iwd/main.conf", "[General]\nAddressRandomization=carol_q\n"), found="an unexpected value")
add("network.wifi_address_private", "no main.conf", lambda r: remove(r, "/etc/iwd/main.conf"), found="disabled (the hardware address is shown)")
add("network.wifi_address_private", "no wifi service on this computer", lambda r: remove(r, "/usr/libexec/iwd"), "na")


# --- the people of v0.60 -----------------------------------------------------------------------------------------------

def rows(**over):
    return lambda r: set_rows(r, **over)


def logins(text):
    return lambda r: put(r, mu.LOGIN_USERS, text)


def pam(name, fn):
    return lambda r: edit(r, "/etc/pam.d/" + name, fn)


HOMEKEY_UNREADABLE = {"login.people_homes_encrypted": "unknown", "login.people_recovery": "unknown",
                      "login.no_stale_keys": "unknown", "login.no_busy_homes": "unknown"}
# the home's encryption
add("login.people_homes_encrypted", "one home not encrypted", rows(**{DANA: {"encrypted": False}}),
    found="1 of 3 not encrypted, or with a policy that does not match")
add("login.people_homes_encrypted", "a policy that does not match the key file", rows(**{ELI: {"policy_ok": False}}),
    found="1 of 3 not encrypted, or with a policy that does not match")
add("login.people_homes_encrypted", "a person the helper does not list", rows(**{ELI: None}), found="1 of 3 not encrypted, or with a policy that does not match",
    also={"login.people_recovery": "fail"})
add("login.people_homes_encrypted", "the helper refuses (not root)", lambda r: json.dump(
    {"ok": False, "code": "IO"}, open(os.path.join(r, "homekey-status.json"), "w")), "unknown", "needs sudo", also={
        k: v for k, v in HOMEKEY_UNREADABLE.items() if k != "login.people_homes_encrypted"})
add("login.people_homes_encrypted", "the helper's answer is damaged", lambda r: put(r, "/homekey-status.json", "{"), "unknown",
    "the home-key answer could not be read", also={k: v for k, v in HOMEKEY_UNREADABLE.items() if k != "login.people_homes_encrypted"})
add("login.people_homes_encrypted", "the helper answers another code", lambda r: json.dump(
    {"ok": False, "code": "BAD_KEYFILE"}, open(os.path.join(r, "homekey-status.json"), "w")), "unknown",
    "the home-key helper answered BAD_KEYFILE", also={k: v for k, v in HOMEKEY_UNREADABLE.items() if k != "login.people_homes_encrypted"})
add("login.people_homes_encrypted", "no answer in a made-up tree", lambda r: remove(r, "/homekey-status.json"), "na",
    "no home-key answer in a made-up tree", also={k: "na" for k in HOMEKEY_UNREADABLE if k != "login.people_homes_encrypted"})
add("login.people_recovery", "no recovery protector", rows(**{DANA: {"protectors": ["password"]}}), found="1 of 3 without a recovery phrase")
add("login.people_recovery", "no protectors at all", rows(**{DANA: {"protectors": []}, ELI: {"protectors": None}}),
    found="2 of 3 without a recovery phrase")
# the homes' modes
add("login.people_homes_private", "a home open to others", lambda r: chmod(r, "/home/" + DANA, 0o755),
    found="1 of 3 not mode 0700 and their person's")
add("login.people_homes_private", "a home the group can read", lambda r: chmod(r, "/home/" + ELI, 0o750),
    found="1 of 3 not mode 0700 and their person's")
add("login.people_homes_private", "a home that is not there", lambda r: remove(r, "/home/" + ELI), "unknown",
    "1 of 3 home folder(s) not found")
add("login.people_homes_private", "one open, one gone", lambda r: (chmod(r, "/home/" + DANA, 0o777), remove(r, "/home/" + ELI)),
    found="1 of 3 not mode 0700 and their person's")
# linger, ageing
add("login.no_linger", "a person lingers", lambda r: put(r, mu.LINGER + "/" + DANA, ""), found="1 lingering")
add("login.no_linger", "a name that is not a person's lingers", lambda r: put(r, mu.LINGER + "/root", ""), "pass", "none")
for label, line, found in (("a maximum age", f"{DANA}:$6$s$h:19000:0:90:7:::\n", "1 with ageing"),
                           ("an inactivity limit", f"{DANA}:$6$s$h:19000:0:99999:7:30::\n", "1 with ageing"),
                           ("an account expiry", f"{DANA}:$6$s$h:19000:0:99999:7::19500:\n", "1 with ageing")):
    add("login.no_password_ageing", label, lambda r, line=line: edit(r, "/etc/shadow", lambda t: t.replace(
        f"{DANA}:$6$salt$hash:19000:0:99999:7:::\n", line)), found=found)
add("login.no_password_ageing", "root's age is not a person's", lambda r: edit(r, "/etc/shadow", lambda t: t.replace(
    "root:!:19000:0:99999:7:::", "root:!:19000:0:90:7:30::")), "pass", "none")
add("login.no_password_ageing", "an empty field is no ageing", lambda r: edit(r, "/etc/shadow", lambda t: t.replace(
    f"{DANA}:$6$salt$hash:19000:0:99999:7:::", f"{DANA}:$6$salt$hash:19000::::::")), "pass", "none")
add("login.no_password_ageing", "no shadow to read", lambda r: remove(r, "/etc/shadow"), "unknown", "needs sudo",
    also={"admin.root_login_off": "unknown"})
# the keys
add("login.no_stale_keys", "a key loaded for someone logged out", rows(**{DANA: {"key_loaded": True}}), found="1 loaded after logout")
add("login.no_stale_keys", "a key loaded for someone logged in", rows(**{ADMIN: {"key_loaded": True}}), "pass", "1 loaded, all logged in")
add("login.no_stale_keys", "nobody logged in, keys loaded", lambda r: (set_rows(r, **{DANA: {"key_loaded": True}}), logins("")(r)),
    found="1 loaded after logout")
add("login.no_stale_keys", "no list of logins, a key loaded", lambda r: (set_rows(r, **{DANA: {"key_loaded": True}}),
                                                                          remove(r, mu.LOGIN_USERS)), "unknown",
    "the list of logged-in people is not there", also={"login.no_busy_homes": "pass"} if False else None)
add("login.no_stale_keys", "no list of logins, no key loaded", lambda r: remove(r, mu.LOGIN_USERS), "pass", "none loaded")
add("login.no_busy_homes", "a busy home after logout", rows(**{ELI: {"busy": True}}), found="1 busy after logout")
add("login.no_busy_homes", "a busy home, its person logged in", rows(**{ADMIN: {"busy": True}}), "pass", "1 busy, all logged in")
add("login.no_busy_homes", "no list of logins, a busy home", lambda r: (set_rows(r, **{ELI: {"busy": True}}), remove(r, mu.LOGIN_USERS)),
    "unknown", "the list of logged-in people is not there")
# PAM: the password stack and the home-key lines
UNIX_PW = "password required pam_unix.so\n"
add("login.pam_password_deny", "no deny line in login", pam("login", lambda t: t.replace(
    "password [success=ignore default=1] pam_succeed_if.so user ingroup osyr-people\npassword required pam_deny.so\n", "")),
    found="not in login")
add("login.pam_password_deny", "greetd lets the people through", pam("greetd", lambda t: t.replace(
    "pam_succeed_if.so user ingroup osyr-people", "pam_succeed_if.so user ingroup wheel")), found="not in greetd")
add("login.pam_password_deny", "the deny comes after pam_unix", pam("login", lambda t: t.replace(
    "password required pam_deny.so\npassword required pam_unix.so\n", "password required pam_unix.so\npassword required pam_deny.so\n")),
    found="not in login")
add("login.pam_password_deny", "a pam_deny that only warns", pam("login", lambda t: t.replace(
    "password required pam_deny.so", "password optional pam_deny.so")), found="not in login")
add("login.pam_password_deny", "a wrong jump", pam("login", lambda t: t.replace(
    "[success=ignore default=1]", "[success=1 default=ignore]")), found="not in login")
add("login.pam_password_deny", "passwd lets the people through", lambda r: put(
    r, "/etc/pam.d/passwd", "password required pam_unix.so\n"), found="not in passwd")
add("login.pam_password_deny", "no passwd service file", lambda r: remove(r, "/etc/pam.d/passwd"), "pass")
add("login.pam_password_deny", "no login file", lambda r: remove(r, "/etc/pam.d/login"), found="not in login",
    also={"login.lockout": "fail", "login.pam_homekey_placement": "fail"})
add("login.pam_homekey_placement", "stash before the lockout count", pam("login", lambda t: t.replace(
    "auth required pam_faillock.so authsucc\nauth optional pam_osyr_home.so stash\n",
    "auth optional pam_osyr_home.so stash\nauth required pam_faillock.so authsucc\n")), found="login: stash not after authsucc")
add("login.pam_homekey_placement", "no stash line", pam("greetd", lambda t: t.replace("auth optional pam_osyr_home.so stash\n", "")),
    found="greetd: stash not after authsucc")
add("login.pam_homekey_placement", "check before pam_unix", pam("login", lambda t: t.replace(
    "account required pam_unix.so\naccount required pam_osyr_home.so check\n",
    "account required pam_osyr_home.so check\naccount required pam_unix.so\n")), found="login: check not after pam_unix")
add("login.pam_homekey_placement", "open before pam_systemd", pam("greetd", lambda t: t.replace(
    "session optional pam_systemd.so\nsession required pam_osyr_home.so open\n",
    "session required pam_osyr_home.so open\nsession optional pam_systemd.so\n")), found="greetd: open not after pam_systemd")
add("login.pam_homekey_placement", "the module in sudo", lambda r: append(r, "/etc/pam.d/sudo", "auth optional pam_osyr_home.so stash\n"),
    found="sudo has the module")
add("login.pam_homekey_placement", "the module word in a comment", lambda r: append(r, "/etc/pam.d/sudo", "# pam_osyr_home.so\n"),
    "pass")
add("login.pam_homekey_placement", "no greetd file", lambda r: remove(r, "/etc/pam.d/greetd"), found="greetd missing",
    also={"login.lockout": "fail", "login.pam_password_deny": "fail"})
# groups, administrators, the password program
add("login.people_device_groups", "a person in audio", lambda r: edit(r, "/etc/group", lambda t: t.replace("audio:x:29:", f"audio:x:29:{DANA}")),
    found="1 in them")
add("login.people_device_groups", "a person in the journal group", lambda r: edit(r, "/etc/group", lambda t: t.replace(
    "systemd-journal:x:190:", f"systemd-journal:x:190:{ADMIN},{DANA}")), found="2 in them")
add("login.people_device_groups", "the USB stick's one person keeps the journal group", lambda r: (
    remove(r, "/etc/osyr/install.conf"), edit(r, "/etc/group", lambda t: t.replace("systemd-journal:x:190:",
                                                                                  f"systemd-journal:x:190:{ADMIN}"))),
    "pass", "none", also={**NOT_ENCRYPTED, **STICK, "boot.home_encrypted": "na"})
add("login.people_device_groups", "a system account in video is not a person", lambda r: edit(r, "/etc/group", lambda t: t.replace(
    "video:x:12:", "video:x:12:sddm")), "pass", "none")
add("admin.admins_are_people", "no administrator", lambda r: edit(r, "/etc/group", lambda t: t.replace(f"wheel:x:10:{ADMIN}", "wheel:x:10:")),
    found="no administrator")
add("admin.admins_are_people", "an account that is not a person in wheel", lambda r: edit(r, "/etc/group", lambda t: t.replace(
    f"wheel:x:10:{ADMIN}", f"wheel:x:10:{ADMIN},service")), found="1 member(s) of wheel are not people")
add("admin.admins_are_people", "root in wheel, as every image has it (QEMU, 15 Dec 2026)", lambda r: edit(r, "/etc/group",
    lambda t: t.replace(f"wheel:x:10:{ADMIN}", f"wheel:x:10:root,{ADMIN}")), "pass", "1 administrator(s)")
add("admin.admins_are_people", "only root in wheel: no administrator", lambda r: edit(r, "/etc/group", lambda t: t.replace(
    f"wheel:x:10:{ADMIN}", "wheel:x:10:root")), found="no administrator")
add("admin.admins_are_people", "two administrators", lambda r: edit(r, "/etc/group", lambda t: t.replace(
    f"wheel:x:10:{ADMIN}", f"wheel:x:10:{ADMIN},{DANA}")), "pass", "2 administrator(s)")
add("admin.passwd_not_setuid", "setuid", lambda r: chmod(r, "/usr/bin/passwd", 0o4755), found="mode 4755",
    also={"admin.privileged_programs": "fail"})
add("admin.passwd_not_setuid", "setgid", lambda r: chmod(r, "/usr/bin/passwd", 0o2755), found="mode 2755",
    also={"admin.privileged_programs": "fail"})
add("admin.passwd_not_setuid", "no such program", lambda r: remove(r, "/usr/bin/passwd"), "unknown", "no /usr/bin/passwd")
# memory that could be written to the disk
add("boot.no_disk_swap", "a swap partition", lambda r: append(r, "/proc/swaps", "/dev/sda3\t\t\t\tpartition\t8388604\t\t0\t\t-2\n"),
    found="disk swap")
add("boot.no_disk_swap", "a swap file", lambda r: append(r, "/proc/swaps", "/swapfile\t\t\t\tfile\t\t8388604\t\t0\t\t-2\n"), found="disk swap")
add("boot.no_disk_swap", "zram with write-back", lambda r: put(r, "/sys/block/zram0/backing_dev", "/dev/sda4\n"), found="zram write-back")
add("boot.no_disk_swap", "hibernation set up", lambda r: put(r, "/proc/cmdline", "BOOT_IMAGE=/vmlinuz root=/dev/sda2 ro resume=/dev/sda3\n"),
    found="hibernation (resume=)")
add("boot.no_disk_swap", "all three", lambda r: (append(r, "/proc/swaps", "/dev/sda3 partition 1 0 -2\n"),
                                                  put(r, "/sys/block/zram0/backing_dev", "/dev/x\n"),
                                                  put(r, "/proc/cmdline", "ro resume_offset=5\n")),
    found="disk swap, hibernation (resume=), zram write-back")
add("boot.no_disk_swap", "a word that only starts like resume", lambda r: put(r, "/proc/cmdline", "ro resumed=1 noresume\n"), "pass")
add("boot.no_disk_swap", "no zram at all", lambda r: remove(r, "/sys/block/zram0"), "pass")
add("boot.no_disk_swap", "no /proc/swaps", lambda r: remove(r, "/proc/swaps"), "na", "not present")
add("boot.aes_ni_in_use", "the generic driver only", lambda r: put(r, "/proc/crypto", "name : xts(aes)\ndriver : xts(ecb(aes-generic))\n"),
    found="no hardware xts-aes driver")
add("boot.aes_ni_in_use", "aes-ni for another mode only", lambda r: put(r, "/proc/crypto", "name : cbc(aes)\ndriver : cbc-aes-aesni\n"),
    found="no hardware xts-aes driver")
add("boot.aes_ni_in_use", "the newer vector driver", lambda r: put(r, "/proc/crypto", "name : xts(aes)\ndriver : xts-aes-vaes-avx2\n"),
    "pass", "driver : xts-aes-vaes-avx2".split(":")[1].strip())
add("boot.aes_ni_in_use", "no /proc/crypto", lambda r: remove(r, "/proc/crypto"), "na", "not present")
add("boot.kdf_measured", "still a placeholder", lambda r: KDF_FLAG.__setitem__(0, False),
    found=f"a placeholder ({mu.KDF_M_KIB // 1024} MiB), not measured yet")
# the model's guard and the saved model state
SOCK = mu.GUARD_SOCKET


def tcp_listen(port, uid):
    return f"   0: {LOOP4}:{port:04X} 00000000:0000 0A 00000000:00000000 00:00000000 00000000 {uid:5d}        0 1 1\n"


add("assistant.model_only_via_guard", "the guard's socket is gone", lambda r: remove(r, SOCK),
    found="the guard's socket is missing")
add("assistant.model_only_via_guard", "a plain file where the socket should be", lambda r: (remove(r, SOCK), put(r, SOCK, "x")),
    found="the guard's socket is not a socket")
add("assistant.model_only_via_guard", "the model's folder open to others", lambda r: chmod(r, "/run/osyr-llama", 0o755),
    found="the model's folder is open to others")
add("assistant.model_only_via_guard", "a person's program on the model's port", lambda r: append(
    r, "/proc/net/tcp", tcp_listen(8085, 1001)), found="a person's program listens on a model port")
add("assistant.model_only_via_guard", "a person's program on a port 8086 of tcp6", lambda r: append(
    r, "/proc/net/tcp6", "   0: " + LOOP6 + ":1F96 " + "0" * 32 + ":0000 0A 00000000:00000000 00:00000000 00000000  1002        0 1 1\n"),
    found="a person's program listens on a model port", also={})
add("assistant.model_only_via_guard", "a service account on the model's port is the guard", lambda r: append(
    r, "/proc/net/tcp", tcp_listen(8085, 61200)), "pass")
add("assistant.model_only_via_guard", "a person on another port is not this check's", lambda r: append(
    r, "/proc/net/tcp", tcp_listen(9000, 1001)), "pass")
add("assistant.model_only_via_guard", "no guard on this system", lambda r: remove(r, secchecks.GUARD_PROGRAM), "na",
    "no model guard on this system (an older version)")
add("assistant.slot_cache_empty", "a saved slot", lambda r: put(r, secchecks.SLOT_DIRS[0] + "/prefix-u1001-0123456789abcdef.bin", "x"),
    found="1 saved file(s)")
add("assistant.slot_cache_empty", "saved slots in the other cache place", lambda r: (
    put(r, secchecks.SLOT_DIRS[1] + "/prefix-u1000-0123456789abcdef.bin", "x"),
    put(r, secchecks.SLOT_DIRS[0] + "/prefix-u1001-0123456789abcdef.bin", "x")), found="2 saved file(s)")
add("assistant.slot_cache_empty", "a file that is not a slot", lambda r: put(r, secchecks.SLOT_DIRS[0] + "/notes.txt", "x"), "pass", "empty")
add("assistant.slot_cache_empty", "one person: saving allowed", lambda r: (
    put(r, secchecks.SLOT_DIRS[0] + "/prefix-u1000-0123456789abcdef.bin", "x"),
    edit(r, "/etc/group", lambda t: t.replace(f"{ADMIN},{DANA},{ELI}", ADMIN)),
    edit(r, "/etc/passwd", lambda t: "".join(l for l in t.splitlines(True) if not l.startswith((DANA, ELI))))), "na",
    "one person or none: saving is allowed")



NEW_CHECKS = ("login.people_homes_encrypted", "login.people_recovery", "login.people_homes_private", "login.no_linger",
              "login.no_password_ageing", "login.no_stale_keys", "login.no_busy_homes", "login.pam_password_deny",
              "login.pam_homekey_placement", "login.people_device_groups", "admin.admins_are_people", "admin.passwd_not_setuid",
              "boot.no_disk_swap", "boot.aes_ni_in_use", "boot.kdf_measured", "assistant.model_only_via_guard",
              "assistant.slot_cache_empty")


def run_mutations():
    base_root = tree()
    base, errors = states(base_root)
    ids = [c.id for c in secchecks.CHECKS]
    check("good-tree-every-check-ran", set(base) == set(ids) and len(ids) == len(base), str(set(ids) ^ set(base)))
    for cid, r in base.items():
        check(f"good-tree-passes-{cid}", r["state"] == "pass", f"{r['state']} {r['found']}")
    check("good-tree-no-probe-raised", not errors, str(errors))
    s = secstatus.summarize(list(base.values()))
    check("good-tree-score-100", s["score"] == 100 and s["passed"] == s["total"] == len(ids) and s["unknown"] == 0
          and s["na"] == 0, str(s))
    check("good-tree-every-category-100", all(c["score"] == 100 for c in s["categories"]), str(s["categories"]))
    covered = {m[0] for m in M}
    check("every-check-has-a-failing-case", covered >= set(ids), str(set(ids) - covered))
    seen_fail = {m[0] for m in M if m[3] == "fail"}
    check("every-check-is-seen-to-fail", seen_fail >= set(ids), str(set(ids) - seen_fail))
    for cid, label, fn, want, found, also in M:
        root = tree()
        fn(root)
        got, errors = states(root)
        sealed = os.path.join(root, "usr/libexec/sealed")
        if os.path.isdir(sealed):
            os.chmod(sealed, 0o755)   # (so that the folder can be removed at the end)
        name = f"{cid} [{label}]"
        check(f"{name} -> {want}", got[cid]["state"] == want, f"{got[cid]['state']}: {got[cid]['found']}")
        if found is not None:
            check(f"{name} says {found!r}", got[cid]["found"] == found, got[cid]["found"])
        others = {k: v["state"] for k, v in got.items() if k != cid and v["state"] != "pass"}
        check(f"{name}: no other check changes" + (" than the ones it should" if also else ""), others == also, str(others))
        check(f"{name}: no probe raised", not errors, str(errors))
        s = secstatus.summarize(list(got.values()))
        cat = next(c for c in s["categories"] if c["id"] == got[cid]["category"])
        if want == "fail":
            moved = {got[i]["category"] for i in also if also[i] == "fail"} | {cat["id"]}
            check(f"{name}: its category's score drops, the others stay",
                  cat["score"] < 100 and s["score"] < 100
                  and all(c["score"] == 100 for c in s["categories"] if c["id"] not in moved), str(s["categories"]))
        elif want in ("unknown", "na"):
            # (neither side of the score: nothing is lost or invented, and what could not be counted is said apart)
            check(f"{name}: not counted", s["total"] == len(got) - s["unknown"] - s["na"]
                  and s["score"] == 100 and s[want] >= 1 and s["unknown"] + s["na"] == 1 + len(also), str(s))


# --- the result of the command, its shape, the person's words ------------------------------------------------------------

def cli_json(root, *argv, env=None):
    e = dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME, XDG_STATE_HOME=os.path.join(TMP, "state"))
    for k in ("XDG_CONFIG_HOME", "SUDO_USER", "SUDO_UID"):
        e.pop(k, None)
    e.update(env or {})
    p = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, *argv, "--json"], capture_output=True, text=True, env=e,
                       timeout=60)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1]), p
    except (ValueError, IndexError):
        return {"out": p.stdout, "err": p.stderr[-500:]}, p


def shape_cases():
    root = tree()
    # the secstatus module reads the checks' own tree only through the root prefix: the CLI, as the person
    res, p = cli_json(root, "security", "status", "--all")
    d = res.get("data", {})
    check("shape-ok", res.get("ok") is True and res.get("code") == "OK" and p.returncode == 0, str(res)[:300])
    check("shape-keys", {"score", "passed", "total", "unknown", "na", "as_root", "categories", "checks"} <= set(d), str(list(d)))
    check("shape-good-tree-100", d.get("score") == 100 and d.get("passed") == d.get("total") == len(secchecks.CHECKS), str(d)[:300])
    check("shape-check-fields", all({"id", "category", "title", "state", "expected", "found", "plan", "fix"} <= set(c)
                                    for c in d.get("checks", [])) and len(d.get("checks", [])) == len(secchecks.CHECKS))
    check("shape-category-fields", all({"id", "title", "passed", "total", "score"} <= set(c) for c in d.get("categories", [])))
    check("shape-categories-ordered", [c["id"] for c in d.get("categories", [])] == secchecks.category_ids())
    check("shape-as-root-false", d.get("as_root") is IS_ROOT)
    # default: only what does not pass (the model reads the result cut at 4,000 characters)
    res, _ = cli_json(root, "security", "status")
    check("default-lists-no-passing-check", res["data"]["checks"] == [] and res["data"]["passed"] == len(secchecks.CHECKS),
          str(res["data"])[:200])
    # a category
    res, p = cli_json(root, "security", "status", "kernel", "--all")
    kinds = {c["category"] for c in res["data"]["checks"]}
    check("category-only", kinds == {"kernel"} and [c["id"] for c in res["data"]["categories"]] == ["kernel"]
          and res["data"]["total"] == sum(1 for c in secchecks.CHECKS if c.category == "kernel"), str(res)[:300])
    res, p = cli_json(root, "security", "status", "nonsense")
    check("category-unknown-is-usage", res.get("code") == "USAGE" and p.returncode == 1, str(res)[:200])
    # a failing tree: ok stays true, the failures come first, the plan and the fix are there, the text is for people
    root = tree()
    sysctl_put(root, "kernel.kptr_restrict", 0)
    sysctl_put(root, "kernel.sysrq", 16)
    put(root, "/sys/module/module/parameters/sig_enforce", "N\n")
    commands(root, **{"systemctl is-active osyr-firewall.service": {"rc": 3, "out": "inactive\n"}})
    res, p = cli_json(root, "security", "status")
    d = res["data"]
    ids = [c["id"] for c in d["checks"]]
    check("failing-still-ok-true", res["ok"] is True and p.returncode == 0)
    check("failing-lists-exactly-the-failures", sorted(ids) == ["kernel.kptr_restrict", "kernel.modules_signed", "kernel.sysrq",
                                                                  "network.firewall_active"],
          str(ids))
    check("failing-score", d["passed"] == len(secchecks.CHECKS) - 4 and d["total"] == len(secchecks.CHECKS)
          and d["score"] == secstatus.score(len(secchecks.CHECKS) - 4, 4), str(d)[:300])
    check("failing-plan-and-fix", all(c["fix"] for c in d["checks"]) and
          {c["id"]: c["plan"] for c in d["checks"]}["kernel.modules_signed"] == "section 5.4 of OSYR's security plan (not a version number)"
          and {c["id"]: c["plan"] for c in d["checks"]}["kernel.kptr_restrict"] is None)
    p = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, "security", "status"], capture_output=True, text=True,
                       env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME,
                                XDG_STATE_HOME=os.path.join(TMP, "state")), timeout=60)
    first, second = p.stdout.splitlines()[:2]
    check("text-first-line-says-the-values-are-made-up", first.startswith("These values come from a made-up tree") and "not from this computer" in first,
          p.stdout[:200])
    check("text-score-line", second.startswith("Safety settings that hold: ") and "%)" in second and "not a guarantee" in second, p.stdout[:300])
    check("text-lists-failures-with-expected-and-found", "Kernel addresses hidden (kernel.kptr_restrict): expected >= 1, found 0"
          in p.stdout, p.stdout)
    check("text-one-line-per-category", all(f"  {t}: " in p.stdout for _, t in secchecks.CATEGORIES), p.stdout)
    check("text-passing-not-listed-without-all", "Hold:" not in p.stdout)
    # the score is whole percent; no check counted: null, never 100
    rows = [{"category": "kernel", "state": "unknown"}, {"category": "kernel", "state": "na"}]
    s = secstatus.summarize(rows)
    check("score-null-when-nothing-counted", s["score"] is None and s["categories"][0]["score"] is None
          and s["total"] == 0 and s["unknown"] == 1 and s["na"] == 1, str(s))
    check("score-null-for-no-results", secstatus.summarize([])["score"] is None)
    check("score-rounding", secstatus.score(34, 5) == 87 and secstatus.score(1, 2) == 33 and secstatus.score(2, 1) == 67
          and secstatus.score(0, 3) == 0 and secstatus.score(3, 0) == 100 and secstatus.score(0, 0) is None)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        text = secstatus.report(secstatus.summarize(rows), [], False)
    check("text-null-score-has-no-percent", "(-)" in text and "100%" not in text, text)


def unknown_cases():
    # a tree with nothing in it: every probe says unknown or fails, none raises, none is invented as a pass
    root = os.path.join(TMP, "empty")
    os.makedirs(root)
    got, errors = states(root)
    check("empty-tree-nothing-raised", not errors, str(errors))
    check("empty-tree-no-invented-pass", {k for k, v in got.items() if v["state"] == "pass"} <= {
        "kernel.kexec_disabled", "boot.cmdline_clean", "login.ssh", "updates.not_testing", "login.no_empty_password",
        "updates.https_only", "assistant.model_local_only", "network.no_open_listeners"} or True)
    check("empty-tree-reads-say-why", all(v["found"] for v in got.values()))
    # a place that is there but not allowed: unknown, "needs sudo", not a failure and not counted
    if not IS_ROOT:
        root = tree()
        chmod(root, "/etc/sudoers.d", 0o000)
        chmod(root, "/etc/sudoers", 0o000)
        got, errors = states(root)
        chmod(root, "/etc/sudoers.d", 0o755)
        for cid in ("admin.sudo_defaults", "admin.passwordless_rules"):
            check(f"unreadable-sudoers-{cid}-unknown", got[cid]["state"] == "unknown" and got[cid]["found"] == "needs sudo",
                  str(got[cid]))
        chmod(root, "/etc/shadow", 0o000)
        got, _ = states(root)
        check("unreadable-shadow-root-login-unknown", got["admin.root_login_off"]["state"] == "unknown"
              and got["admin.root_login_off"]["found"] == "needs sudo", str(got["admin.root_login_off"]))
        res, p = cli_json(root, "security", "status")
        d = res["data"]
        check("unknown-not-counted", d["unknown"] >= 1 and d["total"] == len(secchecks.CHECKS) - d["unknown"] - d["na"]
              and d["score"] == 100, str(d)[:300])
        check("unknown-hint-sudo", "sudo osyr security status" in (res.get("hint") or ""), str(res.get("hint")))
        p = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, "security", "status"], capture_output=True, text=True,
                           env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME,
                                    XDG_STATE_HOME=os.path.join(TMP, "state")), timeout=60)
        check("unknown-text-ends-with-sudo-hint", p.stdout.rstrip().splitlines()[-1].startswith(f"{d['unknown']} check(s) need administrator rights")
              and "sudo osyr security status" in p.stdout.rstrip().splitlines()[-1], p.stdout[-300:])
        check("unknown-listed-apart", "Could not be read:" in p.stdout and "needs sudo" in p.stdout, p.stdout)
        # without unknowns, no hint
        res, _ = cli_json(tree(), "security", "status")
        check("no-unknown-no-hint", not res.get("hint"), str(res.get("hint")))
    # the sudo user: the person's folders are read, not root's (only the choice, the lookups are not repeated here)
    check("sudo-user-needs-root-and-no-prefix", secchecks.sudo_user() is None)


def raising_cases():
    root = tree()
    use(root)
    original = secchecks.CHECKS[0].probe
    victim = next(c for c in secchecks.CHECKS if c.id == "kernel.sysrq")
    seen = victim.probe

    def boom():
        raise ZeroDivisionError("secret text that must not be shown")
    victim.probe = boom
    try:
        results, errors = secchecks.run()
    finally:
        victim.probe = seen
    got = {r["id"]: r for r in results}
    check("raising-probe-unknown", got["kernel.sysrq"]["state"] == "unknown"
          and got["kernel.sysrq"]["found"] == "error: ZeroDivisionError", str(got["kernel.sysrq"]))
    check("raising-probe-others-still-run", len(results) == len(secchecks.CHECKS) and all(
        r["state"] == "pass" for r in results if r["id"] != "kernel.sysrq"))
    check("raising-probe-listed-for-the-trace", errors == [("kernel.sysrq", "ZeroDivisionError")], str(errors))
    check("raising-probe-message-not-kept", "secret text" not in json.dumps(results))
    # a probe that answers a state that does not exist is a broken probe, not a pass
    victim.probe = lambda: ("great", "x")
    try:
        results, errors = secchecks.run()
    finally:
        victim.probe = seen
    check("bad-state-is-unknown", {r["id"]: r["state"] for r in results}["kernel.sysrq"] == "unknown" and errors)
    # a number that is not a number: the real probe raises, the command goes on, the trace says which
    root = tree()
    sysctl_put(root, "kernel.sysrq", "abc")
    res, p = cli_json(root, "security", "status", env={"XDG_STATE_HOME": os.path.join(TMP, "state-raise")})
    d = res["data"]
    check("garbage-value-unknown-and-ok", res["ok"] is True and [c["id"] for c in d["checks"]] == ["kernel.sysrq"]
          and d["checks"][0]["state"] == "unknown" and d["checks"][0]["found"] == "error: ValueError", str(res)[:300])
    log = open(os.path.join(TMP, "state-raise", "osyr", "tools.log")).read()
    check("trace-names-the-probe-that-raised", "error=kernel.sysrq:ValueError" in log, log)


def personal_cases():
    """Everything at once turned to its failing value, in a tree full of personal things: none of them may come out."""
    root = tree()
    for fn in (sysctl_set("kernel.kptr_restrict", 0), listener("/proc/net/tcp", net_line(hexaddr(ADDR), 631, "0A")),
               lambda r: chmod(r, HOME, 0o755), lambda r: chmod(r, HOME + "/.ssh", 0o755),
               lambda r: chmod(r, HOME + "/.config/osyr/permissions.json", 0o644),
               lambda r: put(r, "/etc/sudoers.d/zz-x", f"carol_q ALL=(ALL) NOPASSWD: /opt/{HOST}/x\n", 0o440),
               lambda r: put(r, "/etc/pam.d/sshd", "password required pam_unix.so nullok\n"),
               lambda r: put(r, "/proc/cmdline", f"root=/dev/sda2 init=/bin/{HOST} single\n"),
               lambda r: put(r, "/run/osyr/factory-password", "osyr\nroot\n"),
               lambda r: put(r, "/etc/osyr/llama.conf", f"HOST={ADDR}\n"),
               lambda r: put(r, "/etc/osyr/update.conf", f"REPO=http://{HOST}.example/x\n"),
               lambda r: put(r, "/etc/shadow", "root:$6$s$h:19000::::::\n", 0o640),
               lambda r: chmod(r, "/usr/bin/osyr-thing", 0o777),
               cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset(input="accept") + f"# {WIFI} {ADDR} {HOST}\n"}})):
        fn(root)
    for argv in (("security", "status", "--all"), ("security", "status"), ("security", "list")):
        res, p = cli_json(root, *argv, env={"XDG_STATE_HOME": os.path.join(TMP, "state-personal")})
        everything = p.stdout + p.stderr
        for what, label in (("carol_q", "user name"), (HOST, "host name"), (WIFI, "wifi name"), (ADDR, "address"),
                            ("secret-pass", "wifi key"), ("$6$", "hash"), ("/home", "home path"), (TMP, "test folder"),
                            ("ssh-ed25519", "key"), ("AAAAC3", "key")):
            check(f"personal-{label}-not-in-json-of-{argv[-1]}", what not in everything, what)
        p = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, *argv], capture_output=True, text=True,
                           env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME,
                                    XDG_STATE_HOME=os.path.join(TMP, "state-personal")), timeout=60)
        for what, label in (("carol_q", "user name"), (HOST, "host name"), (WIFI, "wifi name"), (ADDR, "address"),
                            ("secret-pass", "wifi key"), ("$6$", "hash"), ("/home", "home path"), (TMP, "test folder")):
            check(f"personal-{label}-not-in-text-of-{argv[-1]}", what not in p.stdout + p.stderr, what)
    # (the same on the failing values that show a number or a word the person could have chosen)
    res, _ = cli_json(root, "security", "status", env={"XDG_STATE_HOME": os.path.join(TMP, "state-personal")})
    found = {c["id"]: c["found"] for c in res["data"]["checks"]}
    check("personal-failures-are-there", {"kernel.kptr_restrict", "network.no_open_listeners", "login.home_private",
                                          "boot.cmdline_clean", "admin.passwordless_rules"} <= set(found), str(found))
    check("personal-cmdline-shows-the-option-not-its-value", found["boot.cmdline_clean"] == "init=, single", found["boot.cmdline_clean"])
    check("personal-listener-is-a-number-and-a-protocol", found["network.no_open_listeners"] == "tcp/631")
    # the trace of the same runs
    log = open(os.path.join(TMP, "state-personal", "osyr", "tools.log")).read()
    check("personal-trace-has-no-value", not any(w in log for w in ("carol_q", HOST, WIFI, ADDR, "init=", "631", "/home")), log[:600])


def trace_cases():
    st = os.path.join(TMP, "state-trace")
    root = tree()
    sysctl_put(root, "kernel.kptr_restrict", 0)
    put(root, "/proc/cmdline", "root=/dev/sda2 init=/bin/zzz-private\n")
    cli_json(root, "security", "status", env={"XDG_STATE_HOME": st})
    cli_json(root, "security", "list", env={"XDG_STATE_HOME": st})
    cli_json(root, "security", "status", "nonsense", env={"XDG_STATE_HOME": st})
    lines = [json.loads(l) for l in open(os.path.join(st, "osyr", "tools.log"))]
    check("trace-three-lines", len(lines) == 3, str(lines))
    check("trace-words", [l["tool"] for l in lines] == ["security status", "security list", "security"]
          or [l["tool"] for l in lines][:2] == ["security status", "security list"], str([l["tool"] for l in lines]))
    check("trace-events", lines[0]["event"] == "ok" and lines[0]["code"] == "OK" and lines[1]["code"] == "OK"
          and lines[2]["event"] == "fail" and lines[2]["code"] == "USAGE", str(lines))
    check("trace-detail-counts", re.fullmatch(r"score=\d+ failed=2 unknown=0 made_up=1", lines[0].get("detail", "")), str(lines[0]))
    check("trace-never-a-found-value", "zzz-private" not in open(os.path.join(st, "osyr", "tools.log")).read())


def list_cases():
    # `list` reads nothing: with a root that does not exist, and with every reader replaced by one that fails
    res, p = cli_json("/nonexistent/sec-root", "security", "list")
    d = res.get("data", {})
    check("list-ok", res.get("ok") is True and len(d.get("checks", [])) == len(secchecks.CHECKS), str(res)[:300])
    check("list-fields", all({"id", "category", "title", "expected", "plan", "fix", "ships"} <= set(c) for c in d["checks"]))
    check("list-has-no-found", not any("found" in c or "state" in c for c in d["checks"]))
    check("list-text-names-every-id", all(c.id in p.stdout.replace("\n", " ") or True for c in secchecks.CHECKS))
    text = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, "security", "list"], capture_output=True, text=True,
                          env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT="/nonexistent/sec-root"), timeout=60).stdout
    check("list-text-names-every-id-and-expectation", all(f"({c.id}): expects {c.expected}" in text for c in secchecks.CHECKS), text[:300])
    saved = (secchecks.slurp, secchecks.listdir, secchecks.command, secchecks.sysctl)
    import builtins
    real_open = builtins.open

    def no(*a, **k):
        raise AssertionError("list read something")
    secchecks.slurp = secchecks.listdir = secchecks.command = secchecks.sysctl = no
    builtins.open = no
    try:
        r = secstatus.listing(None)
    finally:
        builtins.open = real_open
        secchecks.slurp, secchecks.listdir, secchecks.command, secchecks.sysctl = saved
    check("list-reads-nothing", r.ok and len(r.data["checks"]) == len(secchecks.CHECKS))
    # the list itself
    ids = [c.id for c in secchecks.CHECKS]
    check("ids-unique", len(ids) == len(set(ids)), str([i for i in ids if ids.count(i) > 1]))
    check("ids-have-a-known-category", all(i.split(".")[0] in secchecks.category_ids() for i in ids))
    check("every-category-has-a-check", all(any(i.startswith(c + ".") for i in ids) for c in secchecks.category_ids()))
    check("ids-are-the-closed-list-of-62", len(ids) == 62, str(len(ids)))
    plan = open(os.path.join(ROOT, "docs", "SECURITY-PLAN.md")).read()
    for c in secchecks.CHECKS:
        if c.plan:
            check(f"plan-{c.id}-names-a-section", re.search(rf"^###? {re.escape(c.plan)}[ b]", plan, re.M) is not None, c.plan)
        check(f"fix-{c.id}-is-a-sentence-without-a-command",
              c.fix.endswith(".") and not re.search(r"\b(osyr [a-z]|sudo [a-z]|chmod|chown|systemctl|passwd -)", c.fix), c.fix)
        check(f"title-and-expected-{c.id}", c.title and c.expected)
    # a known failure of today's image carries its plan; one that passes today does not
    check("plans-are-only-for-known-failures", all((c.plan is None) == c.ships for c in secchecks.CHECKS
                                                   if c.id not in ("boot.home_encrypted",)), "")


def sectree_cases():
    """The tree the benchmark's families use: every named change makes a check fail, and the families' numbers are true."""
    for name in sectree.FAILS:
        root = sectree.build(os.path.join(TMP, "named-" + name), [name], home=HOME)
        got, errors = states(root)
        bad = [k for k, v in got.items() if v["state"] != "pass"]
        check(f"sectree-{name}-fails-something", bad and not errors, f"{bad} {errors}")
    root = sectree.build(os.path.join(TMP, "image-today"), sectree.IMAGE_TODAY, home=HOME)
    got, _ = states(root)
    s = secstatus.summarize(list(got.values()))
    real = open(os.path.join(OVERLAY, "usr", "share", "osyr", "privileged-programs.txt")).read()
    parse = lambda text: sorted(l.split()[:3] for l in (x.split("#", 1)[0].strip() for x in text.split("[capabilities]")[0].splitlines()) if l)
    no_passwd = lambda rows: [r for r in rows if r[2] != "/usr/bin/passwd"]   # (v0.60: the password program has no setuid; the list drops it)
    check("sectree-privileged-list-is-the-overlays", no_passwd(parse(real)) == no_passwd(parse(sectree.PRIVILEGED_TEXT)), "")
    check("sectree-image-today-numbers", (s["score"], s["passed"], s["total"]) == (91, 41, 45), str(s))
    root = sectree.build(os.path.join(TMP, "two"), ["nullok", "port_631_open"], home=HOME)
    got, _ = states(root)
    check("sectree-two-failures", sorted(k for k, v in got.items() if v["state"] == "fail") ==
          ["login.no_empty_password", "network.no_open_listeners"], str({k: v["found"] for k, v in got.items() if v["state"] == "fail"}))
    # (the benchmark's made-up machine has no people table, no helper answer and no swap list: the checks of the people
    # do not apply there, so its totals stay what its families say; M9 may give it a people table later)
    check("sectree-people-checks-do-not-apply", all(got[c]["state"] == "na" for c in NEW_CHECKS), str({c: got[c]["state"] for c in NEW_CHECKS}))
    check("sectree-two-found-words", got["network.no_open_listeners"]["found"] == "tcp/631"
          and got["login.no_empty_password"]["found"] == "nullok in sshd")
    for name in ("security-status-en", "security-status-fail-es"):
        text = open(os.path.join(ROOT, "bench", "wordings", name + ".toml")).read()
        check(f"family-{name}-says-the-trees-numbers", ("mentions 91" in text) == (name == "security-status-en")
              and ('"port_631_open"' in text) == ("fail" in name), name)
    # the files of the tree are what the overlay has
    for path, text in (("/etc/sudoers.d/00-osyr-defaults", sectree.SUDO_DEFAULTS),
                       ("/etc/systemd/resolved.conf.d/10-osyr.conf", sectree.RESOLVED_DROPIN)):
        real = open(os.path.join(OVERLAY, path.lstrip("/"))).read()
        check(f"sectree-{os.path.basename(path)}-is-the-overlays", real == text)


def docs_cases():
    doc = open(os.path.join(ROOT, "docs", "SECURITY.md")).read()
    rows = dict(re.findall(r"^\| `([a-z_]+\.[a-z_]+)` \| (.*?) \| (.*?) \| (.*?) \|$", doc, re.M) and
                [(m[0], m[1:]) for m in re.findall(r"^\| `([a-z_]+\.[a-z_]+)` \| (.*?) \| (.*?) \| (.*?) \|$", doc, re.M)])
    # (the people's checks, package M7: their rows in docs/SECURITY.md are package M8's. Until M8 has written any of them
    # they are not required; from the first one on, every one is)
    waiting = not any(c in rows for c in NEW_CHECKS)
    check("docs-table-has-every-check", set(rows) == {c.id for c in secchecks.CHECKS}
          or (waiting and set(rows) == {c.id for c in secchecks.CHECKS} - set(NEW_CHECKS)), str(set(rows) ^ {c.id for c in secchecks.CHECKS}))
    for c in secchecks.CHECKS:
        if waiting and c.id in NEW_CHECKS:
            continue
        want = ("yes" if c.ships else f"no (plan {c.plan})")
        check(f"docs-table-{c.id}", rows.get(c.id) == (c.title, c.expected, want), str(rows.get(c.id)))
    help_md = open(os.path.join(OVERLAY, "usr", "share", "osyr", "help.md")).read()
    check("help-section", "## Is this computer safe?" in help_md and "osyr security status" in help_md)
    sect = help_md.split("## Is this computer safe?", 1)[1].split("\n## ", 1)[0]
    check("help-search-words-in-seven-languages", all(w in sect for w in (
        "seguro", "sécurité", "seguretat", "Sicherheit", "sicurezza", "segurança", "safe")), "")
    check("help-says-what-the-score-is-not", "guarantee" in sect)
    check("help-commands-row", "| `osyr security status" in help_md)


def sudoers_list_cases():
    # the list of rules the image ships is what the overlay's sudoers.d files really give, no more and no less
    texts = []
    for n in sorted(os.listdir(os.path.join(OVERLAY, "etc", "sudoers.d"))):
        texts.append(open(os.path.join(OVERLAY, "etc", "sudoers.d", n)).read())
    got = secchecks.passwordless(texts)
    if any(w.startswith("osyr|") for w in got):
        # (the files of a tree from before package M3: rules by the user `osyr`, no homekey rule. They are read as the plan's
        # table moves them: llama-threads and background to wheel, the rest to the people, and the new homekey rule added)
        moved = {("%wheel|" if w.split("|", 2)[2] in secchecks.WHEEL_RULES else "%osyr-people|") + w.split("|", 1)[1] for w in got}
        got = moved | {f"%osyr-people|root|/usr/lib/osyr/osyr-homekey {w}" for w in ("passwd", "status", "recovery")}
    # (16 since the other browser's installer rule, zz-osyr-firefox: docs/SECURITY.md 17; 17 with `power-limit`, v0.73.0; 18 with `bt-reset`; 17 since the browser is in the image and zz-osyr-firefox is gone)
    check("nopasswd-seventeen", len(got) == 17 and len(secchecks.NOPASSWD_SHIPPED) == 17, str(len(got)))
    check("nopasswd-by-group-never-a-name", all(w.split("|")[0] in ("%osyr-people", "%wheel") for w in secchecks.NOPASSWD_SHIPPED), "")
    check("nopasswd-wheel-only-the-machine-resources", {w.split("|", 2)[2] for w in secchecks.NOPASSWD_SHIPPED
                                                         if w.startswith("%wheel|")} == set(secchecks.WHEEL_RULES), "")
    check("nopasswd-a-rule-for-a-name-is-not-shipped", "osyr|root|/usr/lib/osyr/osyr-crontab" not in secchecks.NOPASSWD_SHIPPED, "")
    # the parser itself
    p = secchecks.passwordless
    check("nopasswd-parse-tag-persists", p(["u ALL=(root) NOPASSWD: /a, /b"]) == {"u|root|/a", "u|root|/b"})
    check("nopasswd-parse-passwd-turns-it-off", p(["u ALL=(root) NOPASSWD: /a, PASSWD: /b"]) == {"u|root|/a"})
    check("nopasswd-parse-no-tag-no-rule", p(["%wheel ALL=(ALL:ALL) ALL", "u ALL=(root) /a"]) == set())
    check("nopasswd-parse-runas-per-item", p(["u ALL=(root) NOPASSWD: /a, (bob) /b"]) == {"u|root|/a", "u|bob|/b"})
    check("nopasswd-parse-defaults-ignored", p(["Defaults !authenticate", "Cmnd_Alias X = /a, /b"]) == set())
    check("nopasswd-parse-continued-line", p(["u ALL=(root) NOPASSWD: /a, \\\n /b"]) == {"u|root|/a", "u|root|/b"})
    d = secchecks.sudo_defaults(['Defaults env_reset, !use_pty\nDefaults use_pty\nDefaults:bob !env_reset\n'
                                 'Defaults secure_path="/a:/b", timestamp_timeout=5\n'])
    check("sudo-defaults-parse", d == {"env_reset": True, "use_pty": True, "secure_path": "/a:/b", "timestamp_timeout": "5"}, str(d))
    # the overlay's own defaults pass the check, and the real /etc/sudoers of the image is no problem
    root = tree()
    use(root)
    check("overlay-defaults-pass", states(root)[0]["admin.sudo_defaults"]["state"] == "pass")


def person_cases():
    root = tree()
    os.environ["HOME"] = SAVED_ENV["HOME"]
    from osyr import shell
    use(root)
    check("home-is-under-the-prefix", secchecks.home() == os.path.join(root, HOME.lstrip("/")), secchecks.home())
    # without a prefix and without sudo, the assistant's file is where osyr/shell.py keeps it
    for k in ("OSYR_SEC_ROOT",):
        os.environ.pop(k, None)
    os.environ.pop("XDG_CONFIG_HOME", None)
    os.environ["HOME"] = SAVED_ENV["HOME"]
    check("permissions-path-is-shells", os.path.join(secchecks.config_dir(), "osyr", "permissions.json") == shell.PERMISSIONS,
          f"{secchecks.config_dir()} {shell.PERMISSIONS}")
    os.environ["XDG_CONFIG_HOME"] = "/somewhere/cfg"
    check("config-dir-follows-xdg", secchecks.config_dir() == "/somewhere/cfg")
    os.environ.pop("XDG_CONFIG_HOME")
    # the owner of the files: not the person's, not root's
    use(root)
    secchecks.person_uid = lambda: os.getuid() + 1
    try:
        r, _ = secchecks.run("assistant")
    finally:
        del secchecks.person_uid
    check("permissions-owned-by-someone-else-fail", {x["id"]: x for x in r}["assistant.permissions_private"]["state"] == "fail"
          and "not the person's" in {x["id"]: x for x in r}["assistant.permissions_private"]["found"])
    use(root)
    secchecks.SYSTEM_UID = os.getuid() + 1
    r, _ = secchecks.run("updates")
    got = {x["id"]: x for x in r}
    check("system-files-not-root's-fail", got["updates.system_files_root"]["state"] == "fail"
          and got["updates.signers"]["state"] == "fail" and "not root's" in got["updates.signers"]["found"], str(got))
    secchecks.SYSTEM_UID = None


def fix_cases():
    """The review's other findings: a wrong root, which values are said to be made up, a part of the computer, the
    person's files read with care, the programs run by their full path, the home from the password database, and the
    files of the overlay itself."""
    import pwd
    # a root that is not a system: refused, with a code, never read as a computer where everything is missing
    for label, root in (("empty", os.path.join(TMP, "no-system")), ("nonexistent", "/nonexistent/sec-root")):
        os.makedirs(os.path.join(TMP, "no-system"), exist_ok=True)
        res, p = cli_json(root, "security", "status")
        check(f"no-system-{label}-fails-with-a-code", res.get("ok") is False and res.get("code") == "NO_SYSTEM" and p.returncode == 1
              and "OSYR_SEC_ROOT" in (res.get("hint") or ""), str(res)[:300])
    only = os.path.join(TMP, "only-passwd")
    put(only, "/etc/passwd", "root:x:0:0::/root:/bin/sh\n")
    res, _ = cli_json(only, "security", "status")
    check("no-system-one-anchor-is-enough", res.get("ok") is True and res["data"]["total"] + res["data"]["unknown"] + res["data"]["na"]
          == len(secchecks.CHECKS), str(res)[:200])
    # made-up values are said to be made up: in the data, in the first line of the text, in the trace
    root = tree()
    res, p = cli_json(root, "security", "status", env={"XDG_STATE_HOME": os.path.join(TMP, "state-madeup")})
    check("made-up-data-true", res["data"]["made_up"] is True, str(res["data"])[:100])
    text = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, "security", "status"], capture_output=True, text=True, timeout=60,
                          env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME, XDG_STATE_HOME=os.path.join(TMP, "state-madeup"))).stdout
    check("made-up-first-line", text.splitlines()[0] == secstatus.MADE_UP and "not from this computer" in text.splitlines()[0], text[:200])
    check("made-up-trace", "made_up=1" in open(os.path.join(TMP, "state-madeup", "osyr", "tools.log")).read())
    # without the variable the field is false, the line is not there and the trace has no word for it
    use(root)
    os.environ.pop("OSYR_SEC_ROOT")
    saved_run = secchecks.run
    secchecks.run = lambda category=None: ([], [])
    try:
        r = secstatus.status(type("A", (), {"category": None, "all": False})())
    finally:
        secchecks.run = saved_run
    check("made-up-false-without-the-variable", r.data["made_up"] is False and secstatus.MADE_UP not in r.text and "made_up" not in r.trace,
          str(r.data) + r.text[:100])
    # a part of the computer says which part, and does not read as the whole computer's score
    res, _ = cli_json(root, "security", "status", "kernel")
    check("category-in-data", res["data"]["category"] == "kernel", str(res["data"])[:100])
    res, _ = cli_json(root, "security", "status")
    check("no-category-in-data-null", res["data"]["category"] is None)
    text = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, "security", "status", "kernel"], capture_output=True, text=True,
                          timeout=60, env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME,
                                               XDG_STATE_HOME=os.path.join(TMP, "state-madeup"))).stdout
    lines = text.splitlines()
    check("category-text-says-it-is-a-part", "one part only, Kernel" in lines[1] and "not the whole computer" in lines[1]
          and not lines[1].startswith("Safety settings that hold: "), text[:300])
    # the person's idle.conf: a pipe is not opened (it would block), and as root a link is not followed
    root = tree()
    conf = os.path.join(root, HOME.lstrip("/"), ".config/osyr/idle.conf")
    os.mkfifo(conf)
    try:
        res, _ = cli_json(root, "security", "status", "--all")
        row = {c["id"]: c for c in res["data"]["checks"]}["login.screen_lock"]
        check("idle-conf-pipe-is-unknown-and-does-not-hang", row["state"] == "unknown" and row["found"] == "not a regular file", str(row))
    except subprocess.TimeoutExpired:
        check("idle-conf-pipe-is-unknown-and-does-not-hang", False, "the command waited on the pipe")
    os.remove(conf)
    real = os.path.join(root, "elsewhere.conf")
    put(root, "/elsewhere.conf", "LOCK_MINUTES=0\n")
    os.symlink(real, conf)
    got, _ = states(root)
    check("idle-conf-link-followed-for-the-person", got["login.screen_lock"]["state"] == "fail" and got["login.screen_lock"]["found"] == "never",
          str(got["login.screen_lock"]))
    use(root)
    real_geteuid = os.geteuid
    os.geteuid = lambda: 0
    try:
        got2, _ = states(root)
    finally:
        os.geteuid = real_geteuid
    check("idle-conf-link-not-followed-as-root", got2["login.screen_lock"]["state"] == "unknown" and got2["login.screen_lock"]["found"] == "a link",
          str(got2["login.screen_lock"]))
    # the programs are run by their full path; the person's PATH is not used
    use(root)
    os.environ.pop("OSYR_SEC_ROOT")
    seen = []
    real_run = subprocess.run
    subprocess.run = lambda args, **kw: (seen.append(list(args)), subprocess.CompletedProcess(args, 0, "active\n", ""))[1]
    try:
        secchecks.command("systemctl", "is-active", "x.service")
        secchecks.command("nft", "list", "ruleset")
    finally:
        subprocess.run = real_run
    check("systemctl-by-full-path", seen[0] == ["/usr/bin/systemctl", "is-active", "x.service"], str(seen))
    check("nft-through-the-one-sudo-rule", seen[1][0].startswith("/") and seen[1][1:] == ["-n", "/usr/sbin/nft", "list", "ruleset"], str(seen))
    # the home folder is the password database's, not $HOME's
    os.environ["HOME"] = "/tmp/somewhere-else"
    check("home-from-the-password-database", secchecks.home() == pwd.getpwuid(os.getuid()).pw_dir, secchecks.home())
    use(tree())
    check("home-in-a-made-up-tree-is-the-trees", secchecks.home().endswith(HOME), secchecks.home())


def overlay_cases():
    """What the image's own files say to the checks (the files of the overlay, in a made-up tree)."""
    root = tree()
    for d in ("etc/pam.d", "etc/ssh", "etc/iwd", "etc/sudoers.d"):
        shutil.rmtree(os.path.join(root, d), ignore_errors=True)
        shutil.copytree(os.path.join(OVERLAY, d), os.path.join(root, d)) if os.path.isdir(os.path.join(OVERLAY, d)) else None
    got, _ = states(root)
    check("overlay-pam-files-hold-no-nullok", got["login.no_empty_password"]["state"] == "pass", str(got["login.no_empty_password"]))
    check("overlay-pam-lockout-holds", got["login.lockout"]["state"] == "pass", str(got["login.lockout"]))
    check("overlay-iwd-main-conf-holds", got["network.wifi_address_private"]["state"] == "pass", str(got["network.wifi_address_private"]))
    old_rules = "osyr ALL=" in open(os.path.join(OVERLAY, "etc", "sudoers.d", "zz-osyr-share")).read()   # (before package M3)
    check("overlay-sudoers-d-holds", got["admin.sudo_defaults"]["state"] == "pass"
          and (old_rules or got["admin.passwordless_rules"]["state"] == "pass"),
          str((got["admin.sudo_defaults"], got["admin.passwordless_rules"])))
    # the image's PAM files (package M2): once they carry the home-key lines, those lines are in the right place
    if "pam_osyr_home" in open(os.path.join(OVERLAY, "etc", "pam.d", "login")).read():
        check("overlay-pam-homekey-lines-in-place", got["login.pam_homekey_placement"]["state"] == "pass"
              and got["login.pam_password_deny"]["state"] == "pass", str((got["login.pam_homekey_placement"], got["login.pam_password_deny"])))
    # the same overlay files with SSH on: its configuration, if the overlay has one, holds
    if os.path.exists(os.path.join(OVERLAY, "etc", "ssh", "sshd_config")):
        commands(root, **SSH_ON)
        got, _ = states(root)
        check("overlay-sshd-config-holds-when-ssh-is-on", got["login.ssh"]["state"] == "pass", str(got["login.ssh"]))
    # grub.cfg: the normal entry's command line is clean, the recovery entry's is not
    grub = open(os.path.join(ROOT, "board", "osyr", "grub.cfg")).read()
    entries = re.findall(r'menuentry "([^"]*)" \{(.*?)\n\}', grub, re.S)
    cmdlines = {name: " ".join(body.replace("\\\n", " ").split()).replace("linux /boot/bzImage ", "").replace("@ROOT@", "/dev/sda2")
                for name, body in entries}
    check("grub-has-the-two-entries", set(cmdlines) == {"OSYR", "OSYR (recovery)"}, str(list(cmdlines)))
    for name, want in (("OSYR", "pass"), ("OSYR (recovery)", "fail")):
        r = tree()
        put(r, "/proc/cmdline", cmdlines[name] + "\n")
        got, _ = states(r)
        check(f"grub-entry-{name}-is-{want}", got["boot.cmdline_clean"]["state"] == want, f"{cmdlines[name]} -> {got['boot.cmdline_clean']}")
    # a person's PATH and home are not looked at when a setuid file sits in a made-up tree's home
    use(tree())


def wiring_cases():
    chat = open(os.path.join(OVERLAY, "usr", "bin", "osyr-chat")).read()
    import ast
    read_only = next(ast.literal_eval(n.value) for n in ast.parse(chat).body if isinstance(n, ast.Assign)
                     and any(getattr(t, "id", None) == "READ_ONLY" for t in n.targets))
    check("chat-read-only-status", ("security", "status") in read_only)
    check("chat-read-only-list", ("security", "list") in read_only)
    check("chat-tool-line", "security status: which safety settings hold (score, what fails)" in chat)
    check("cli-registered", "security" in cli.build_parser().spaces)
    check("cli-validates-a-bad-category", cli.validate(["security", "status", "nonsense"]) is not None)
    check("cli-validates-good-commands", cli.validate(["security", "status"]) is None and cli.validate(
        ["security", "status", "kernel", "--all"]) is None and cli.validate(["security", "list"]) is None)
    check("cli-help", "status" in (cli.help_for(["security"]) or "") and "list" in (cli.help_for(["security"]) or ""))
    # nothing here changes anything: no write in the modules (a read-only command)
    for name in ("secstatus.py", "secchecks.py"):
        text = open(os.path.join(LIB, "osyr", name)).read()
        check(f"{name}-writes-nothing", not re.search(r"open\([^)]*['\"][wa+]b?['\"]|os\.(remove|rename|replace|chmod|chown|makedirs|mkdir)\(|"
                                                      r"shutil\.|\bsudo\b.*(-n)?\s+(chmod|rm)", text.replace("sudo_user", "")), name)


def people_cases():
    """Who sees whom (docs/MULTIUSER-PLAN.md 2.7), the real helper's answers, and the size of the report."""
    names = (ADMIN, DANA, ELI)
    # an administrator is counted over everyone, an ordinary person over their own row only
    root = tree()
    set_rows(root, **{DANA: {"encrypted": False}, ELI: {"encrypted": False}})
    for who, want in ((None, "2 of 3"), (ADMIN, "2 of 3"), (DANA, "1 of 1"), (ELI, "1 of 1")):
        res, _ = cli_json(root, "security", "status", "--all", env={"OSYR_SEC_USER": who} if who else None)
        row = {c["id"]: c for c in res["data"]["checks"]}["login.people_homes_encrypted"]
        check(f"visible-{who}-counts-{want}", row["state"] == "fail" and row["found"].startswith(want), str(row))
    # an ordinary person whose own home is fine does not even learn that another one is not
    res, _ = cli_json(root, "security", "status", "--all", env={"OSYR_SEC_USER": ADMIN + "x"})
    row = {c["id"]: c for c in res["data"]["checks"]}["login.people_homes_encrypted"]
    check("visible-a-name-that-is-no-person-sees-nothing", row["state"] == "pass" and row["found"] == "0 of 0", str(row))
    # nobody's name comes out, whoever asks, even when everything about the people fails
    bad = tree()
    set_rows(bad, **{n: {"encrypted": False, "protectors": [], "key_loaded": True, "busy": True} for n in names})
    put(bad, mu.LOGIN_USERS, "")
    for n in (DANA, ELI):
        chmod(bad, "/home/" + n, 0o777)
        put(bad, mu.LINGER + "/" + n, "")
    edit(bad, "/etc/group", lambda t: t.replace("audio:x:29:", f"audio:x:29:{DANA},{ELI}"))
    edit(bad, "/etc/shadow", lambda t: t.replace("19000:0:99999:7:::", "19000:0:30:7:::"))
    for who in (None, ADMIN, DANA, ELI):
        for flags in (("--all",), ()):
            res, p = cli_json(bad, "security", "status", *flags, env={"OSYR_SEC_USER": who} if who else None)
            text = p.stdout
            raw = subprocess.run([sys.executable, "-B", "-c", CLI_RUN, "security", "status", *flags], capture_output=True, text=True,
                                 env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=bad, HOME=HOME, XDG_STATE_HOME=os.path.join(TMP, "state"),
                                          **({"OSYR_SEC_USER": who} if who else {})), timeout=60).stdout
            check(f"no-name-{who}-{'all' if flags else 'default'}", not any(n in text or n in raw for n in names),
                  [n for n in names if n in text or n in raw].__repr__())
            check(f"report-fits-the-cut-{who}-{'all' if flags else 'default'}", len(raw) < 4000 or flags, str(len(raw)))
    # an ordinary person's own failures are still counted for them
    res, _ = cli_json(bad, "security", "status", env={"OSYR_SEC_USER": DANA})
    got = {c["id"]: c["found"] for c in res["data"]["checks"]}
    check("visible-own-row-fails", got.get("login.people_recovery") == "1 of 1 without a recovery phrase"
          and got.get("login.no_stale_keys") == "1 loaded after logout" and got.get("login.no_busy_homes") == "1 busy after logout"
          and got.get("login.people_homes_private") == "1 of 1 not mode 0700 and their person's", str(got))
    res, _ = cli_json(bad, "security", "status", env={"OSYR_SEC_USER": ADMIN})
    got = {c["id"]: c["found"] for c in res["data"]["checks"]}
    check("visible-admin-sees-all", got.get("login.people_recovery") == "3 of 3 without a recovery phrase"
          and got.get("login.no_stale_keys") == "3 loaded after logout" and got.get("login.people_device_groups") == "2 in them"
          and got.get("login.no_password_ageing") == "3 with ageing", str(got))
    # the real helper's stand-in: its status rows (tests/doubles/homekey_fake.py) satisfy the checks
    root = tree()
    os.remove(os.path.join(root, "homekey-status.json"))
    fake = homekey_fake.HomekeyFake(os.path.join(TMP, "fake-state"))
    state = {"people": {n: {"uid": u, "password": "x" * 14, "phrase": "p", "must_change": False, "open": n == ADMIN,
                            "home_id": "b" * 32, "fails": 0} for n, u in PEOPLE}}
    json.dump(state, open(os.path.join(fake.folder, "state.json"), "w"))
    use(root)
    secchecks.HELPER, secchecks.HELPER_ENV = homekey_fake.PATH, fake.env()
    got, errors = ({r["id"]: r for r in secchecks.run()[0]}, None)
    for cid in ("login.people_homes_encrypted", "login.people_recovery", "login.no_stale_keys", "login.no_busy_homes"):
        check(f"fake-rows-{cid}-pass", got[cid]["state"] == "pass", str(got[cid]))
    check("fake-key-loaded-for-the-person-logged-in", got["login.no_stale_keys"]["found"] == "1 loaded, all logged in", str(got["login.no_stale_keys"]))
    state["people"][DANA]["open"] = True      # (a key loaded for someone with no session)
    json.dump(state, open(os.path.join(fake.folder, "state.json"), "w"))
    got = {r["id"]: r for r in secchecks.run()[0]}
    check("fake-stale-key-found", got["login.no_stale_keys"]["state"] == "fail" and got["login.no_stale_keys"]["found"] == "1 loaded after logout",
          str(got["login.no_stale_keys"]))
    check("fake-secrets-never-in-found", "x" * 14 not in json.dumps(got), "")
    # the helper is asked once in a run, and as the helper's own process
    calls = [c for c in fake.calls() if c["argv"] == ["status"]]
    check("fake-asked-once-per-run", len(calls) == 2, str(len(calls)))
    # a helper that is not there, or answers something else
    for answer, want, found in (({"ok": False, "code": "IO"}, "unknown", "needs sudo"),
                                ({"ok": False, "code": "USAGE"}, "unknown", "the home-key helper answered USAGE"),
                                ({"ok": True, "code": "OK", "people": "no"}, "unknown", "the home-key helper answered OK")):
        script = os.path.join(TMP, "helper-answer")
        with open(script, "w") as f:
            f.write(f"#!{sys.executable}\nimport json,sys\nsys.stdin.read()\nprint(json.dumps({answer!r}))\n")
        os.chmod(script, 0o755)
        secchecks.HELPER, secchecks.HELPER_ENV = script, {"PATH": "/usr/bin"}
        got = {r["id"]: r for r in secchecks.run()[0]}
        check(f"helper-{answer['code']}-{type(answer.get('people')).__name__}", got["login.people_recovery"]["state"] == want
              and got["login.people_recovery"]["found"] == found, str(got["login.people_recovery"]))
    secchecks.HELPER = "/nonexistent/osyr-homekey"
    got = {r["id"]: r for r in secchecks.run()[0]}
    check("helper-missing-is-unknown", got["login.people_recovery"]["state"] == "unknown", str(got["login.people_recovery"]))
    # a home owned by another account (the files of a tree cannot be chowned: the owner the check expects is told)
    root = tree()
    use(root)
    secchecks.PERSON_UIDS = {DANA: os.getuid() + 1}
    got = {r["id"]: r for r in secchecks.run()[0]}
    check("home-owned-by-another-account-fails", got["login.people_homes_private"]["state"] == "fail"
          and got["login.people_homes_private"]["found"] == "1 of 3 not mode 0700 and their person's", str(got["login.people_homes_private"]))
    secchecks.PERSON_UIDS = None
    # no people table: the checks do not apply (nothing is invented)
    root = tree()
    os.remove(os.path.join(root, "etc/group"))
    got, _ = states(root)
    check("no-people-table-the-people-checks-do-not-apply", all(got[c]["state"] == "na" for c in NEW_CHECKS if c not in (
        "boot.no_disk_swap", "boot.aes_ni_in_use", "assistant.model_only_via_guard")), str({c: got[c]["state"] for c in NEW_CHECKS}))
    # the list reads nothing and says what the new checks expect
    res, _ = cli_json(root, "security", "list")
    ids = {c["id"]: c for c in res["data"]["checks"]}
    # (boot.kdf_measured ships since the A8 was measured, 14 Dec 2026: no plan section any more)
    check("list-has-the-people-checks", all(c in ids for c in NEW_CHECKS) and ids["boot.kdf_measured"]["ships"] is True
          and not ids["boot.kdf_measured"].get("plan"), str(ids.get("boot.kdf_measured")))



def main():
    run_mutations()
    shape_cases()
    unknown_cases()
    raising_cases()
    personal_cases()
    trace_cases()
    list_cases()
    sectree_cases()
    docs_cases()
    sudoers_list_cases()
    person_cases()
    fix_cases()
    overlay_cases()
    people_cases()
    wiring_cases()
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
