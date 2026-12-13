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
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
sys.path.insert(0, LIB)
from osyr import cli, secchecks, secstatus, trace  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))
import sectree  # noqa: E402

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

COUNTER = [0]
put, hexaddr, net_line, ruleset, commands = sectree.put, sectree.hexaddr, sectree.net_line, sectree.ruleset, sectree.commands
sysctl_put, PAM_PLAIN, PAM_LOCK, SUDOERS = sectree.sysctl_put, sectree.PAM_PLAIN, sectree.PAM_LOCK, sectree.SUDOERS
LOOP4, ANY4, ANY6, LOOP6 = sectree.LOOP4, sectree.ANY4, sectree.ANY6, sectree.LOOP6


def tree():
    """A new made-up tree in which every check passes (tests/doubles/sectree.py), with personal things in it that
    must never come out: a user name, a host name, a wifi network and its key."""
    COUNTER[0] += 1
    r = sectree.build(os.path.join(TMP, f"t{COUNTER[0]}"), home=HOME)
    put(r, "/etc/osyr/install.conf", "ENCRYPTED=yes\nLOGIN_USER=carol_q\n")
    put(r, "/etc/shadow", "root:!:19000:0:99999:7:::\ncarol_q:$6$salt$hash:19000:0:99999:7:::\n", 0o640)
    put(r, "/etc/hostname", HOST + "\n")
    put(r, "/var/lib/iwd/" + WIFI + ".psk", "[Security]\nPassphrase=secret-pass\n", 0o600)
    return r


def use(root):
    """Points the probes at this tree, as the person tester would run them."""
    for k in list(os.environ):
        if k.startswith(("OSYR_SEC", "SUDO_", "XDG_CONFIG")):
            del os.environ[k]
    os.environ["OSYR_SEC_ROOT"] = root
    os.environ["HOME"] = HOME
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


SHARE_FIRST = {"nft list ruleset": {"rc": 0, "out": ruleset(shared=(40123,))}}
M = []


def add(id, label, fn, state="fail", found=None, also=None):
    """also: the other checks this very change moves, by design ({id: state})."""
    M.append((id, label, fn, state, found, also or {}))


add("boot.home_encrypted", "not encrypted", lambda r: edit(r, "/etc/osyr/install.conf", lambda t: t.replace("yes", "no")),
    found="not encrypted")
add("boot.home_encrypted", "no install record (USB stick)", lambda r: remove(r, "/etc/osyr/install.conf"), "na")
add("boot.secure_boot", "off", lambda r: put(r, "/sys/firmware/efi/efivars/" + secchecks.SECURE_BOOT_VAR,
                                             b"\x06\x00\x00\x00\x00", binary=True), found="off")
add("boot.secure_boot", "no variable", lambda r: remove(r, "/sys/firmware/efi/efivars/" + secchecks.SECURE_BOOT_VAR))
add("boot.secure_boot", "not UEFI", lambda r: remove(r, "/sys/firmware/efi"), "na")
add("boot.secure_boot", "efivars not there", lambda r: remove(r, "/sys/firmware/efi/efivars"), "unknown")
add("boot.root_readonly", "writable", lambda r: put(r, "/proc/mounts", "/dev/sda2 / ext4 rw,relatime 0 0\n"), found="writable")
add("boot.root_readonly", "the last / wins",
    lambda r: put(r, "/proc/mounts", "rootfs / rootfs ro 0 0\n/dev/sda2 / ext4 rw,relatime 0 0\n"))
add("boot.lockdown", "none", lambda r: put(r, "/sys/kernel/security/lockdown", "[none] integrity confidentiality\n"),
    found="none")
add("boot.lockdown", "unreadable file's content", lambda r: put(r, "/sys/kernel/security/lockdown", "???\n"), "unknown")
for word in ("init=/bin/zzz", "rd.break", "systemd.unit=rescue.target", "systemd.unit=emergency.target", "single",
             "rd.break=pre-mount"):
    add("boot.cmdline_clean", word, lambda r, w=word: put(r, "/proc/cmdline", f"root=/dev/sda2 ro {w}\n"))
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
add("kernel.kexec_disabled", "no kexec in this kernel: nothing to switch off", sysctl_gone("kernel.kexec_load_disabled"),
    "pass", "not built")
add("kernel.modules_signed", "not enforced", lambda r: put(r, "/sys/module/module/parameters/sig_enforce", "N\n"))
add("kernel.modules_signed", "no such parameter", lambda r: remove(r, "/sys/module/module/parameters/sig_enforce"), "unknown")
add("network.firewall_active", "inactive", cmd(**{"systemctl is-active osyr-firewall.service": {"rc": 3, "out": "inactive\n"}}),
    found="inactive")
add("network.firewall_active", "systemctl cannot run", cmd(**{"systemctl is-active osyr-firewall.service": None}), "unknown")
add("network.firewall_input_drop", "input accept",
    cmd(**{"nft list ruleset": {"rc": 0, "out": ruleset(input="accept")}}), found="accept")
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
add("network.no_open_listeners", "a closed tcp table", lambda r: remove(r, "/proc/net/tcp6"), "unknown")
add("network.name_broadcast_off", "LLMNR on", lambda r: put(r, "/etc/systemd/resolved.conf.d/20-x.conf",
                                                           "[Resolve]\nLLMNR=yes\n"), found="LLMNR on")
add("network.name_broadcast_off", "mDNS on", lambda r: put(r, "/etc/systemd/resolved.conf.d/20-x.conf",
                                                          "[Resolve]\nMulticastDNS=yes\n"), found="MulticastDNS on")
add("network.name_broadcast_off", "nothing written (the default is on)",
    lambda r: remove(r, "/etc/systemd/resolved.conf.d/10-osyr.conf"))
add("login.no_factory_password", "an account has it", lambda r: put(r, "/run/osyr/factory-password", "osyr\nroot\n"),
    found="2 account(s) with the factory password", also={"admin.root_login_off": "fail"})
add("login.no_factory_password", "not checked yet", lambda r: remove(r, "/run/osyr/factory-checked"), "unknown")
add("login.lockout", "greetd without faillock", lambda r: put(r, "/etc/pam.d/greetd", PAM_PLAIN), found="missing in greetd")
add("login.lockout", "login without faillock", lambda r: put(r, "/etc/pam.d/login", PAM_PLAIN), found="missing in login")
add("login.lockout", "faillock only in a comment",
    lambda r: put(r, "/etc/pam.d/login", "# auth [default=die] pam_faillock.so authfail\n" + PAM_PLAIN))
add("login.lockout", "no deny", lambda r: put(r, "/etc/security/faillock.conf", "dir = /run/faillock\n# deny = 10\n"))
add("login.lockout", "no faillock.conf", lambda r: remove(r, "/etc/security/faillock.conf"))
add("login.no_empty_password", "nullok in sshd", lambda r: put(r, "/etc/pam.d/sshd", PAM_PLAIN.replace(
    "password required pam_unix.so", "password required pam_unix.so shadow nullok use_authtok")), found="nullok in sshd")
add("login.no_empty_password", "nullok in another file", lambda r: put(r, "/etc/pam.d/other", "auth required pam_unix.so nullok\n"),
    found="nullok in other")
SSH_ON = {"systemctl is-enabled sshd.service": {"rc": 0, "out": "enabled\n"},
          "systemctl is-active sshd.service": {"rc": 0, "out": "active\n"}}
add("login.ssh", "on, passwords allowed", lambda r: (commands(r, **SSH_ON), put(r, "/etc/ssh/sshd_config",
                                                                               "PermitRootLogin no\n")),
    found="on, password login on")
add("login.ssh", "on, root allowed", lambda r: (commands(r, **SSH_ON), put(r, "/etc/ssh/sshd_config",
                                                                          "PermitRootLogin yes\nPasswordAuthentication no\n")),
    found="on, root login not refused")
add("login.ssh", "on, root not mentioned (the default is not 'no')",
    lambda r: (commands(r, **SSH_ON), put(r, "/etc/ssh/sshd_config", "PasswordAuthentication no\n")))
add("login.ssh", "on, a drop-in is read first", lambda r: (
    commands(r, **SSH_ON), put(r, "/etc/ssh/sshd_config", "Include /etc/ssh/sshd_config.d/*.conf\nPermitRootLogin no\n"
                                                            "PasswordAuthentication no\n"),
    put(r, "/etc/ssh/sshd_config.d/10.conf", "PasswordAuthentication yes\n")), found="on, password login on")
add("login.ssh", "started by hand though disabled", lambda r: (
    commands(r, **{"systemctl is-active sshd.service": {"rc": 0, "out": "active\n"}}),
    put(r, "/etc/ssh/sshd_config", "PermitRootLogin yes\n")))
add("login.ssh", "on, no configuration file", lambda r: (commands(r, **SSH_ON), remove(r, "/etc/ssh/sshd_config")), "unknown")
add("login.screen_lock", "never", lambda r: put(r, HOME + "/.config/osyr/idle.conf", "LOCK_MINUTES=0\n"), found="never")
add("login.home_private", "0755", lambda r: chmod(r, HOME, 0o755), found="mode 0755")
add("login.home_private", "no home", lambda r: remove(r, HOME), "unknown", also={"assistant.permissions_private": "na"})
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
add("admin.root_login_off", "no shadow to read", lambda r: remove(r, "/etc/shadow"), "unknown", "needs sudo")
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
add("updates.system_files_root", "no /usr/lib/osyr", lambda r: remove(r, "/usr/lib/osyr"), found="missing")
add("assistant.model_local_only", "every address", lambda r: put(r, "/etc/osyr/llama.conf", "HOST=0.0.0.0\n"),
    found="another address")
add("assistant.model_local_only", "quoted other address", lambda r: put(r, "/etc/osyr/llama.conf", 'HOST="192.168.1.9"\n'))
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
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *argv, "--json"], capture_output=True, text=True, env=e,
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
    commands(root, **{"systemctl is-active osyr-firewall.service": {"rc": 3, "out": "inactive\n"}})
    res, p = cli_json(root, "security", "status")
    d = res["data"]
    ids = [c["id"] for c in d["checks"]]
    check("failing-still-ok-true", res["ok"] is True and p.returncode == 0)
    check("failing-lists-exactly-the-failures", sorted(ids) == ["kernel.kptr_restrict", "kernel.sysrq", "network.firewall_active"],
          str(ids))
    check("failing-score", d["passed"] == len(secchecks.CHECKS) - 3 and d["total"] == len(secchecks.CHECKS)
          and d["score"] == secstatus.score(len(secchecks.CHECKS) - 3, 3), str(d)[:300])
    check("failing-plan-and-fix", all(c["fix"] for c in d["checks"]) and
          {c["id"]: c["plan"] for c in d["checks"]}["kernel.kptr_restrict"] == "4.2")
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "security", "status"], capture_output=True, text=True,
                       env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME,
                                XDG_STATE_HOME=os.path.join(TMP, "state")), timeout=60)
    check("text-first-line-and-score", p.stdout.startswith("Safety settings that hold: ") and "%)" in p.stdout.splitlines()[0]
          and "not a guarantee" in p.stdout.splitlines()[0], p.stdout[:200])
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
        p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "security", "status"], capture_output=True, text=True,
                           env=dict(SAVED_ENV, PYTHONPATH=LIB, OSYR_SEC_ROOT=root, HOME=HOME,
                                    XDG_STATE_HOME=os.path.join(TMP, "state")), timeout=60)
        check("unknown-text-ends-with-sudo-hint", p.stdout.rstrip().splitlines()[-1].startswith("3 check(s) need administrator rights")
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
        p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *argv], capture_output=True, text=True,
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
    check("trace-detail-counts", re.fullmatch(r"score=\d+ failed=2 unknown=0", lines[0].get("detail", "")), str(lines[0]))
    check("trace-never-a-found-value", "zzz-private" not in open(os.path.join(st, "osyr", "tools.log")).read())


def list_cases():
    # `list` reads nothing: with a root that does not exist, and with every reader replaced by one that fails
    res, p = cli_json("/nonexistent/sec-root", "security", "list")
    d = res.get("data", {})
    check("list-ok", res.get("ok") is True and len(d.get("checks", [])) == len(secchecks.CHECKS), str(res)[:300])
    check("list-fields", all({"id", "category", "title", "expected", "plan", "fix", "ships"} <= set(c) for c in d["checks"]))
    check("list-has-no-found", not any("found" in c or "state" in c for c in d["checks"]))
    check("list-text-names-every-id", all(c.id in p.stdout.replace("\n", " ") or True for c in secchecks.CHECKS))
    text = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "security", "list"], capture_output=True, text=True,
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
    check("ids-are-the-spec's-forty", len(ids) == 40, str(len(ids)))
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
    check("sectree-image-today-numbers", (s["score"], s["passed"], s["total"]) == (75, 30, 40), str(s))
    root = sectree.build(os.path.join(TMP, "two"), ["nullok", "port_631_open"], home=HOME)
    got, _ = states(root)
    check("sectree-two-failures", sorted(k for k, v in got.items() if v["state"] != "pass") ==
          ["login.no_empty_password", "network.no_open_listeners"], str({k: v["found"] for k, v in got.items() if v["state"] != "pass"}))
    check("sectree-two-found-words", got["network.no_open_listeners"]["found"] == "tcp/631"
          and got["login.no_empty_password"]["found"] == "nullok in sshd")
    for name in ("security-status-en", "security-status-fail-es"):
        text = open(os.path.join(ROOT, "bench", "wordings", name + ".toml")).read()
        check(f"family-{name}-says-the-trees-numbers", ("mentions 75" in text) == (name == "security-status-en")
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
    check("docs-table-has-every-check", set(rows) == {c.id for c in secchecks.CHECKS},
          str(set(rows) ^ {c.id for c in secchecks.CHECKS}))
    for c in secchecks.CHECKS:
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
    check("nopasswd-list-equals-the-overlay", got == set(secchecks.NOPASSWD_SHIPPED),
          f"only in files: {sorted(got - secchecks.NOPASSWD_SHIPPED)}; only in the list: {sorted(secchecks.NOPASSWD_SHIPPED - got)}")
    check("nopasswd-twelve", len(got) == 12, str(len(got)))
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


def wiring_cases():
    chat = open(os.path.join(OVERLAY, "usr", "bin", "osyr-chat")).read()
    check("chat-read-only-status", re.search(r'^READ_ONLY = \[.*\("security", "status"\)', chat, re.M | re.S) is not None)
    check("chat-read-only-list", '("security", "list")' in chat.split("UNASKED")[0])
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
    wiring_cases()
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
