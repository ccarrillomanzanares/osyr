#!/usr/bin/env python3
"""A made-up system for `osyr security status` (osyr/secchecks.py reads it through OSYR_SEC_ROOT): a folder tree in
which every check passes, and named changes that turn one check to its failing value.

Used by tests/secstatus_cases.py (the checks, one at a time) and by the benchmark (bench/driver.py,
`[setup.security]`: the session's `osyr security status` reads this tree, never the build machine's own /proc).
Standard library only; it runs with the image's Python. Nothing here is a person's: the user is `osyr`, the
host has no name.

    python3 sectree.py ROOT [NAME...]     builds the tree at ROOT with those changes (python3 sectree.py --list)
"""
import json
import os
import stat
import sys

LIB = os.environ.get("OSYR_LIB", "/usr/lib/osyr")
if os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "board")) and not os.path.isdir(LIB):
    LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "board", "osyr", "rootfs-overlay",
                       "usr", "lib", "osyr")
sys.path.insert(0, LIB)
from osyr import secchecks  # noqa: E402

LOOP4, ANY4, ANY6 = "0100007F", "00000000", "0" * 32
LOOP6 = "00000000000000000000000001000000"
MAPPED_LOOP6 = "0000000000000000FFFF00000100007F"
EFI_UUID = "8be4df61-93ca-11d2-aa0d-00e098032b8c"

PAM_PLAIN = "auth required pam_unix.so\naccount required pam_unix.so\npassword required pam_unix.so\n"
PAM_LOCK = ("auth [success=1 default=ignore] pam_faillock.so preauth\nauth [success=1 default=bad] pam_unix.so\n"
            "auth [default=die] pam_faillock.so authfail\naccount required pam_faillock.so\n")
SUDOERS = ('Defaults!/usr/sbin/visudo env_keep += "SUDO_EDITOR EDITOR VISUAL"\n'
           'Defaults secure_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\n'
           "root ALL=(ALL:ALL) ALL\n%sudo ALL=(ALL:ALL) ALL\n@includedir /etc/sudoers.d\n")
SUDO_DEFAULTS = """# OSYR: sudo's own settings, written out here so that they do not depend on what the sudo
# package happens to ship. The name sorts first, so that every rule after it is read with them.
# A fixed PATH for everything sudo starts (the caller's is never used), a clean environment,
# a terminal of its own for the command, and a password remembered for one terminal only
# and for five minutes at most (osyr sys sudo can make the assistant ask more often).
Defaults secure_path="/usr/sbin:/usr/bin:/sbin:/bin"
Defaults env_reset
Defaults use_pty
Defaults timestamp_type=tty
Defaults timestamp_timeout=5
"""
RESOLVED_DROPIN = """# OSYR — no LLMNR or mDNS: they announced the computer on the local network
# (port 5355 open on every interface) and OSYR does not use them.
[Resolve]
LLMNR=no
MulticastDNS=no
# No DNSSEC validation (like Ubuntu and Fedora): many home routers strip the
# signatures and, until resolved downgrades, names do not resolve (seen on the
# 2014 laptop with ollama.com: ~1 min of "DNSSEC validation failed ... no-signature").
DNSSEC=no
"""
SIGNERS = ('# keys\nosyr-release@example namespaces="git,osyr-image" ssh-ed25519 '
           "AAAAC3NzaC1lZDI1NTE5AAAAIAPB5rs3UJGOmzNJu/rgqT4v6KEd\n")
RULESET = """table inet osyr {
\tset share4 {
\t\ttype ipv4_addr . inet_service
\t\tflags timeout
%(elements)s\t}
\tchain input {
\t\ttype filter hook input priority filter; policy %(input)s;
\t\tiif "lo" accept
\t\tct state established,related accept
\t\tmeta l4proto icmp accept
\t}
\tchain forward {
\t\ttype filter hook forward priority filter; policy %(forward)s;
\t}
}
"""
GOOD_SYSCTL = {"kernel.kptr_restrict": 1, "kernel.dmesg_restrict": 1, "kernel.yama.ptrace_scope": 1,
               "kernel.unprivileged_bpf_disabled": 2, "kernel.kexec_load_disabled": 1, "kernel.perf_event_paranoid": 2,
               "kernel.sysrq": 0, "fs.suid_dumpable": 0, "fs.protected_hardlinks": 1, "fs.protected_symlinks": 1,
               "fs.protected_fifos": 2, "fs.protected_regular": 2, "kernel.randomize_va_space": 2,
               "net.ipv4.conf.all.accept_redirects": 0, "net.ipv6.conf.all.accept_redirects": 0,
               "net.ipv4.conf.all.send_redirects": 0, "net.ipv4.conf.all.accept_source_route": 0}


# The list of setuid and setgid programs the image is allowed (usr/share/osyr/privileged-programs.txt), as a made-up
# tree has it. A session of the benchmark sees the image's /usr/share only in part, so the list is also written out
# here; tests/secstatus_cases.py compares it with the file in the overlay.
PRIVILEGED_TEXT = """# (made-up copy of usr/share/osyr/privileged-programs.txt)
4755 root:root /usr/bin/newgidmap
4755 root:root /usr/bin/newuidmap
4755 root:root /usr/bin/passwd
4755 root:root /usr/bin/sudo
4750 root:dbus /usr/libexec/dbus-daemon-launch-helper
4755 root:root /usr/sbin/unix_chkpwd

[capabilities]
"""
# The mounts of an installed, encrypted system: /home from the LUKS volume with nosuid,nodev, and the system's personal
# places bound from it (osyr/privstate.py). ROOT_MOUNT is the line a change can turn writable.
ROOT_MOUNT = "/dev/sda2 / ext4 ro,relatime 0 0\n"
HOME_MOUNTS = ("/dev/mapper/home /home ext4 rw,nosuid,nodev,relatime 0 0\n"
               + "".join(f"/dev/mapper/home {p} ext4 rw,nosuid,nodev,noexec,relatime 0 0\n" for p, _ in secchecks.PRIVATE_PLACES))
MOUNTS = ROOT_MOUNT + "proc /proc proc rw 0 0\n" + HOME_MOUNTS
HOME_UUID = "0b5e8c4e-1111-4222-8333-944455556666"
LUKS_DUMP = """LUKS header information
Version:       \t2
Label:         \tosyr-home

Data segments:
  0: crypt
\toffset: 16777216 [bytes]
\tlength: (whole device)
\tcipher: aes-xts-plain64
\tsector: 4096 [bytes]

Keyslots:
  0: luks2
\tKey:        512 bits
\tPriority:   normal
\tCipher:     aes-xts-plain64
\tCipher key: 512 bits
\tPBKDF:      argon2id
\tTime cost:  4
  1: luks2
\tKey:        512 bits
\tPriority:   normal
\tCipher:     aes-xts-plain64
\tCipher key: 512 bits
\tPBKDF:      argon2id
Tokens:
Digests:
  0: pbkdf2
\tHash:       sha256
"""
LUKS_DUMP_CMD = f"{secchecks.CRYPTSETUP} luksDump /dev/disk/by-uuid/{HOME_UUID}"
IWD_MAIN = "[General]\nEnableNetworkConfiguration=false\nAddressRandomization=network\n\n[Network]\nNameResolvingService=systemd\n"


def privileged_programs():
    """[(mode, path)] of the programs in that list."""
    out = []
    for line in PRIVILEGED_TEXT.splitlines():
        line = line.split("#", 1)[0].strip()
        if line == "[capabilities]":
            break
        f = line.split()
        if len(f) == 3:
            out.append((int(f[0], 8), f[2]))
    return out


def put(root, path, text="", mode=None, binary=False):
    full = os.path.join(root, path.lstrip("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if os.path.exists(full):
        os.chmod(full, 0o600)
    with open(full, "wb" if binary else "w") as f:
        f.write(text)
    if mode is not None:
        os.chmod(full, mode)
    return full


def hexaddr(ip):
    return "".join(f"{int(p):02X}" for p in reversed(ip.split(".")))


def net_header():
    return "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def net_line(addr, port, state):
    return f"   0: {addr}:{port:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 00000000     0        0 1 1\n"


def ruleset(input="drop", forward="drop", shared=(), lan="192.168.1.0/24"):
    els = "".join(f"\t\telements = {{ {lan} . {p} timeout 11m expires 9m58s }}\n" for p in shared)
    return RULESET % {"input": input, "forward": forward, "elements": els}


def commands(root, **changes):
    """commands.json of the tree: what the programs the probes run would answer (None removes one)."""
    path = os.path.join(root, "commands.json")
    base = {"systemctl is-active osyr-firewall.service": {"rc": 0, "out": "active\n"},
            "systemctl is-enabled sshd.service": {"rc": 1, "out": "disabled\n"},
            "systemctl is-active sshd.service": {"rc": 3, "out": "inactive\n"},
            "nft list ruleset": {"rc": 0, "out": ruleset()},
            LUKS_DUMP_CMD: {"rc": 0, "out": LUKS_DUMP}}
    if os.path.exists(path):
        base = json.load(open(path))
    for k, v in changes.items():
        if v is None:
            base.pop(k, None)
        else:
            base[k] = v
    json.dump(base, open(path, "w"))


def sysctl_put(root, name, value):
    put(root, "/proc/sys/" + name.replace(".", "/"), f"{value}\n")


def nopasswd_files():
    """The sudoers.d files of the image, as the check expects them: one rule per shipped command."""
    rules = sorted(secchecks.NOPASSWD_SHIPPED)
    return "".join(f"{r.split('|')[0]} ALL=({r.split('|')[1]}) NOPASSWD: {r.split('|', 2)[2]}\n" for r in rules)


def tree(root, home="/home/osyr"):
    """The tree in which every check passes, at `root` (a folder that may not exist yet)."""
    os.makedirs(root, exist_ok=True)
    for n, v in GOOD_SYSCTL.items():
        sysctl_put(root, n, v)
    put(root, "/proc/mounts", MOUNTS)
    put(root, "/etc/crypttab", f"# encrypted /home\nhome UUID={HOME_UUID} none luks,tries=0\n")
    put(root, "/proc/cmdline", "BOOT_IMAGE=/vmlinuz root=/dev/sda2 ro quiet\n")
    put(root, "/sys/module/module/parameters/sig_enforce", "Y\n")
    put(root, "/sys/kernel/security/lockdown", "none [integrity] confidentiality\n")
    put(root, "/sys/firmware/efi/efivars/" + secchecks.SECURE_BOOT_VAR, b"\x06\x00\x00\x00\x01", binary=True)
    put(root, f"/sys/firmware/efi/efivars/Timeout-{EFI_UUID}", b"\x07\x00\x00\x00\x00", binary=True)
    put(root, "/etc/osyr/install.conf", "ENCRYPTED=yes\n")
    put(root, "/etc/osyr/update-signers", SIGNERS, 0o644)
    put(root, "/etc/osyr/update.conf", "REPO=https://example.org/osyr\nIMAGE_URL=https://example.org/osyr.img.xz\n")
    put(root, "/etc/osyr/llama.conf", "MODEL=m.gguf\nHOST=127.0.0.1\nPORT=8083\n")
    put(root, "/usr/lib/osyr/osyr/x.py", "x = 1\n", 0o644)
    put(root, "/usr/bin/osyr-thing", "#!/bin/sh\n", 0o755)
    put(root, "/usr/share/osyr/privileged-programs.txt", PRIVILEGED_TEXT, 0o644)
    for mode, path in privileged_programs():
        put(root, path, "#!/bin/sh\n", mode)
    os.makedirs(os.path.join(root, "usr/lib/systemd/system"), exist_ok=True)
    if not os.path.lexists(os.path.join(root, "usr/lib/systemd/system/default.target")):
        os.symlink("multi-user.target", os.path.join(root, "usr/lib/systemd/system/default.target"))   # (the image's)
    put(root, "/usr/libexec/iwd", "#!/bin/sh\n", 0o755)
    put(root, "/etc/iwd/main.conf", IWD_MAIN, 0o644)
    put(root, "/run/osyr/factory-checked", "")
    put(root, "/etc/pam.d/login", PAM_LOCK + PAM_PLAIN)
    put(root, "/etc/pam.d/greetd", PAM_LOCK + PAM_PLAIN)
    put(root, "/etc/pam.d/sshd", "# comment with nullok in it\n" + PAM_PLAIN)
    put(root, "/etc/security/faillock.conf", "# deny = 99 (a comment)\ndir = /run/faillock\ndeny = 10\nfail_interval = 900\n")
    put(root, "/etc/ssh/sshd_config", "PermitRootLogin no\nPasswordAuthentication no\n")
    put(root, "/etc/sudoers", SUDOERS, 0o440)
    put(root, "/etc/sudoers.d/00-osyr-defaults", SUDO_DEFAULTS, 0o440)
    put(root, "/etc/sudoers.d/wheel", "%wheel ALL=(ALL:ALL) ALL\n", 0o440)
    put(root, "/etc/sudoers.d/zz-osyr-all", nopasswd_files(), 0o440)
    put(root, "/etc/shadow", "root:!:19000:0:99999:7:::\nosyr:$6$salt$hash:19000:0:99999:7:::\n", 0o640)
    put(root, "/etc/systemd/resolved.conf", "[Resolve]\n#LLMNR=yes\n")
    put(root, "/etc/systemd/resolved.conf.d/10-osyr.conf", RESOLVED_DROPIN)
    put(root, "/proc/net/tcp", net_header() + net_line(LOOP4, 8083, "0A"))
    put(root, "/proc/net/tcp6", net_header() + net_line(LOOP6, 8086, "0A") + net_line(MAPPED_LOOP6, 8087, "0A"))
    put(root, "/proc/net/udp", net_header() + net_line(ANY4, 68, "07") + net_line(ANY4, 5353, "07"))
    put(root, "/proc/net/udp6", net_header() + net_line(ANY6, 546, "07"))
    h = os.path.join(root, home.lstrip("/"))
    for d in ("", ".config/osyr", ".ssh", ".local/state/osyr", ".local/share/osyr"):
        os.makedirs(os.path.join(h, d), exist_ok=True)
        os.chmod(os.path.join(h, d), 0o700)
    put(root, home + "/.config/osyr/permissions.json", "[]", 0o600)
    commands(root)
    return root


# --- named failing values: the changes a benchmark family or a test can ask for -------------------------------------

def _sysctl(name, value):
    return lambda root, home: sysctl_put(root, name, value)


def _edit(path, old, new):
    def go(root, home):
        full = os.path.join(root, path.lstrip("/"))
        text = open(full).read()
        os.chmod(full, 0o600)
        open(full, "w").write(text.replace(old, new))
    return go


def _listener(path, line):
    def go(root, home):
        full = os.path.join(root, path.lstrip("/"))
        with open(full, "a") as f:
            f.write(line)
    return go


def _commands(**changes):
    return lambda root, home: commands(root, **changes)


FAILS = {
    "root_writable": lambda r, h: put(r, "/proc/mounts", MOUNTS.replace(ROOT_MOUNT, ROOT_MOUNT.replace(" ro,", " rw,"))),
    "secure_boot_off": lambda r, h: put(r, "/sys/firmware/efi/efivars/" + secchecks.SECURE_BOOT_VAR,
                                        b"\x06\x00\x00\x00\x00", binary=True),
    "lockdown_none": lambda r, h: put(r, "/sys/kernel/security/lockdown", "[none] integrity confidentiality\n"),
    "kptr_visible": _sysctl("kernel.kptr_restrict", 0),
    "kexec_allowed": _sysctl("kernel.kexec_load_disabled", 0),
    "sysrq_on": _sysctl("kernel.sysrq", 16),
    "protected_files_weak": lambda r, h: (sysctl_put(r, "fs.protected_fifos", 1), sysctl_put(r, "fs.protected_regular", 1)),
    "redirects_on": lambda r, h: (sysctl_put(r, "net.ipv4.conf.all.accept_redirects", 1),
                                  sysctl_put(r, "net.ipv6.conf.all.accept_redirects", 1),
                                  sysctl_put(r, "net.ipv4.conf.all.send_redirects", 1)),
    "modules_unsigned": lambda r, h: put(r, "/sys/module/module/parameters/sig_enforce", "N\n"),
    "nullok": lambda r, h: put(r, "/etc/pam.d/sshd", PAM_PLAIN.replace(
        "password required pam_unix.so", "password required pam_unix.so shadow nullok use_authtok")),
    "port_631_open": _listener("/proc/net/tcp", net_line(ANY4, 631, "0A")),
    "firewall_stopped": _commands(**{"systemctl is-active osyr-firewall.service": {"rc": 3, "out": "inactive\n"}}),
    "factory_password": lambda r, h: put(r, "/run/osyr/factory-password", "osyr\n"),
    "lock_never": lambda r, h: put(r, h + "/.config/osyr/idle.conf", "LOCK_MINUTES=0\n"),
    "wifi_address_shown": lambda r, h: put(r, "/etc/iwd/main.conf", IWD_MAIN.replace("AddressRandomization=network", "")),
    "setuid_extra": lambda r, h: put(r, "/usr/bin/zz-extra", "#!/bin/sh\n", 0o4755),
}
# What a laptop with the image of the hardening branch looks like: what is still not done (a read-only system,
# Secure Boot, the kernel's lockdown, signed modules: SECURITY-PLAN 4.1, 5.1, 5.4). The sysctl values, the empty
# passwords of sshd and the rest are the branch's and hold.
IMAGE_TODAY = ["root_writable", "secure_boot_off", "lockdown_none", "modules_unsigned"]


def build(root, fails=(), home="/home/osyr"):
    old = os.umask(0o022)   # (the modes of the tree must not depend on who builds it)
    try:
        tree(root, home)
        for name in fails:
            FAILS[name](root, home)
    finally:
        os.umask(old)
    return root


def main():
    if sys.argv[1:] == ["--list"]:
        print("\n".join(FAILS))
        return 0
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    build(sys.argv[1], sys.argv[2:], home=os.path.expanduser("~"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
