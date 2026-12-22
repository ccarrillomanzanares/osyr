#!/usr/bin/env python3
"""OSYR — cases for the cheap hardening of the running system (docs/SECURITY.md "The running system's settings",
docs/SECURITY-PLAN.md 4.2 to 4.8): the sysctl file, the kernel fragment, the systemd units of the root services and
of the model, the firewall's ICMP rules, wifi address randomisation, the build protections and the inventory of
privileged programs.

Usage: tests/hardening_cases.py     prints the cases that fail; exit code 1 if any. No root, no build, no VM.
What can only be read on a booted image is in tests/vm-checks.sh, section [hardening].
Cases that need the kernel's source or the image's built tree (the main tree's build/output, or OSYR_SANDBOX_ROOT's
parent) say so and skip when it is not there.
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
UNITS = os.path.join(OVERLAY, "etc", "systemd", "system")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def find_build():
    """(target root, kernel source folder) of a build this machine has, or (None, None)."""
    cands = []
    if os.environ.get("OSYR_SANDBOX_ROOT"):
        cands.append(os.environ["OSYR_SANDBOX_ROOT"])
    cands += [os.path.join(ROOT, "build", "output", "target"), os.path.expanduser("~/osyr/build/output/target")]
    for t in cands:
        if os.path.isdir(t):
            ks = sorted(glob.glob(os.path.join(os.path.dirname(t), "build", "linux-[0-9]*")))
            return t, (ks[-1] if ks else None)
    return None, None


TARGET, KERNEL = find_build()


# --- 4.2 the sysctl file -------------------------------------------------------------------------------------------

SYSCTL = {
    "kernel.kptr_restrict": "1", "kernel.dmesg_restrict": "1", "kernel.yama.ptrace_scope": "1",
    "kernel.unprivileged_bpf_disabled": "1", "kernel.kexec_load_disabled": "1", "kernel.perf_event_paranoid": "2",
    "kernel.sysrq": "0", "fs.protected_hardlinks": "1", "fs.protected_symlinks": "1", "fs.protected_fifos": "2",
    "fs.protected_regular": "2", "fs.suid_dumpable": "0",
    "net.ipv4.conf.all.accept_redirects": "0", "net.ipv4.conf.default.accept_redirects": "0",
    "net.ipv6.conf.all.accept_redirects": "0", "net.ipv6.conf.default.accept_redirects": "0",
    "net.ipv4.conf.*.accept_redirects": "0", "net.ipv6.conf.*.accept_redirects": "0",
    "net.ipv4.conf.all.send_redirects": "0", "net.ipv4.conf.default.send_redirects": "0",
    "net.ipv6.conf.all.use_tempaddr": "2", "net.ipv6.conf.default.use_tempaddr": "2",
    "net.ipv4.ping_group_range": "0 2147483647",    # ping without a setuid bit (iputils' datagram sockets), IPv4 and IPv6
}


def parse_sysctl(text):
    out = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip().lstrip("-")] = v.strip()
    return out


def sysctl_cases():
    path = os.path.join(OVERLAY, "etc", "sysctl.d", "80-osyr-hardening.conf")
    check("sysctl-file-exists", os.path.isfile(path), path)
    if not os.path.isfile(path):
        return
    text = read(path)
    got = parse_sysctl(text)
    check("sysctl-values", got == SYSCTL, f"missing {sorted(set(SYSCTL) - set(got))} "
          f"wrong {sorted(k for k in got if k in SYSCTL and got[k] != SYSCTL[k])} extra {sorted(set(got) - set(SYSCTL))}")
    check("sysctl-no-userns-switch", not re.search(r"userns|user_namespaces|unprivileged_userns", text, re.I),
          "user namespaces stay on (podman and the boxes need them)")
    check("sysctl-no-minus-prefix", not re.search(r"^\s*-", text, re.M), "every key must exist in this kernel")
    # Order: after systemd's own 50-default.conf (which says sysrq=16, protected_*=1), before the zram file
    check("sysctl-file-order", "50-default" < "80-osyr-hardening" < "90-osyr-zram")
    # Every key has a kernel that offers it: read the built kernel's options when there is a build
    if KERNEL and os.path.exists(os.path.join(KERNEL, ".config")):
        cfg = read(os.path.join(KERNEL, ".config"))
        needs = {"kernel.yama.ptrace_scope": "CONFIG_SECURITY_YAMA=y", "kernel.sysrq": "CONFIG_MAGIC_SYSRQ=y",
                 "kernel.kexec_load_disabled": "CONFIG_KEXEC_CORE=y", "kernel.perf_event_paranoid": "CONFIG_PERF_EVENTS=y",
                 "kernel.unprivileged_bpf_disabled": "CONFIG_BPF_SYSCALL=y", "net.ipv6.conf.all.use_tempaddr": "CONFIG_IPV6=y"}
        for key, opt in needs.items():
            check(f"sysctl-key-exists {key}", re.search(rf"^{re.escape(opt)}$", cfg, re.M) is not None,
                  f"{opt} is not in {KERNEL}/.config: systemd-sysctl would fail on {key}")
        check("sysctl-yama-in-lsm", re.search(r'^CONFIG_LSM=".*\byama\b', cfg, re.M) is not None,
              "yama is not in CONFIG_LSM: kernel.yama.ptrace_scope would not exist")


# --- 4.3 the kernel fragment ---------------------------------------------------------------------------------------

# option -> wanted line. "n" is "# CONFIG_X is not set".
KERNEL_WANT = {
    "FIREWIRE": "n", "FIREWIRE_OHCI": "n", "FIREWIRE_SBP2": "n", "FIREWIRE_NET": "n", "FIREWIRE_NOSY": "n",
    "PROC_KCORE": "n", "LEGACY_TIOCSTI": "n", "X86_KERNEL_IBT": "y",
    "BUG_ON_DATA_CORRUPTION": "y", "LIST_HARDENED": "y", "IOMMU_DEFAULT_DMA_STRICT": "y",
    "IOMMU_DEFAULT_DMA_LAZY": "n", "DEBUG_FS_ALLOW_NONE": "y", "DEBUG_FS_ALLOW_ALL": "n",
}
# What the spec says must NOT be touched here (they go with 5.4 / are for later)
KERNEL_UNTOUCHED = ("KEXEC", "KEXEC_FILE", "MODULE_SIG_FORCE", "SECURITY_LOCKDOWN_LSM", "LOCK_DOWN_KERNEL_FORCE_NONE",
                    "LOCK_DOWN_KERNEL_FORCE_INTEGRITY", "LOCK_DOWN_KERNEL_FORCE_CONFIDENTIALITY")


def fragment_cases():
    path = os.path.join(ROOT, "board", "osyr", "kernel", "osyr.fragment")
    lines = read(path).splitlines()
    state = {}
    for i, line in enumerate(lines):
        m = re.fullmatch(r"CONFIG_(\w+)=(\S+)", line)
        n = re.fullmatch(r"# CONFIG_(\w+) is not set", line)
        if m:
            state[m[1]] = (m[2], i)
        elif n:
            state[n[1]] = ("n", i)
    for opt, want in KERNEL_WANT.items():
        got = state.get(opt, (None, 0))
        check(f"kernel-fragment {opt}", got[0] == want, f"want {want}, fragment says {got[0]}")
        # each one with its comment: going up from the line, over the option lines of the same block, a plain comment
        if opt in state:
            i = state[opt][1] - 1
            while i >= 0 and (re.fullmatch(r"# CONFIG_\w+ is not set|CONFIG_\w+=\S+", lines[i].strip())):
                i -= 1
            plain = i >= 0 and lines[i].startswith("# ") and i < state[opt][1] - 0
            check(f"kernel-fragment-comment {opt}", plain, f"no comment above the block: {lines[max(i, 0)]!r}")
    for opt in KERNEL_UNTOUCHED:
        check(f"kernel-fragment-leaves {opt}", opt not in state,
              f"{opt} must stay as it is (5.4 / later)")
    # The names exist in the kernel the build uses
    if KERNEL and os.path.isdir(KERNEL):
        kconfigs = []
        for top, _, files in os.walk(KERNEL):
            if "/Documentation" in top or "/tools" in top or "/scripts" in top:
                continue
            kconfigs += [os.path.join(top, f) for f in files if f.startswith("Kconfig")]
        blob = "\n".join(read(p) for p in kconfigs if os.path.getsize(p) < 3_000_000)
        for opt in KERNEL_WANT:
            check(f"kernel-kconfig-has {opt}", re.search(rf"^\s*config {opt}$", blob, re.M) is not None,
                  f"CONFIG_{opt} is not a symbol of {os.path.basename(KERNEL)}")
        # Nothing in the tree reads debugfs or /proc/kcore (the options go off): the guard that names kcore only
        # lists it among the places a command may not touch
        hits = []
        for top, _, files in os.walk(OVERLAY):
            if "/vendor/" in top:
                continue
            for f in files:
                p = os.path.join(top, f)
                if os.path.islink(p) or os.path.getsize(p) > 2_000_000:
                    continue
                try:
                    t = read(p)
                except (OSError, UnicodeDecodeError):
                    continue
                for ln in t.splitlines():
                    if re.search(r"/sys/kernel/debug|/proc/kcore|debugfs", ln) and "zones.py" not in p and not p.endswith("changes.md"):  # (the change notes say it is off)
                        hits.append(f"{os.path.relpath(p, OVERLAY)}: {ln.strip()[:80]}")
        check("kernel-nothing-reads-debugfs-or-kcore", not hits, "; ".join(hits[:5]))


# --- 4.4 the units -------------------------------------------------------------------------------------------------

def unit(name):
    """{key: [values]} of the [Service] section (comments out)."""
    sec, out = None, {}
    for line in read(os.path.join(UNITS, name)).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            sec = s
            continue
        if sec == "[Service]" and "=" in s:
            k, v = s.split("=", 1)
            out.setdefault(k.strip(), []).append(v.strip())
    return out


FULL = ["NoNewPrivileges=yes", "PrivateTmp=yes", "ProtectKernelModules=yes", "ProtectKernelLogs=yes",
        "ProtectControlGroups=yes", "RestrictRealtime=yes", "LockPersonality=yes", "IPAddressDeny=any"]
# Each unit: the lines it must have, and the directive names it must NOT have (the table in SECURITY.md says why)
MOUNTS = ("ProtectSystem", "ProtectHome", "PrivateTmp", "PrivateDevices", "ProtectKernelModules", "ProtectKernelLogs",
          "ProtectKernelTunables", "ProtectControlGroups", "ReadOnlyPaths", "InaccessiblePaths", "ReadWritePaths")
UNIT_WANT = {
    # mounts a disk for the person's session: a private mount namespace would hide the disk from it
    "osyr-automount@.service": (["NoNewPrivileges=yes", "RestrictRealtime=yes", "LockPersonality=yes",
                                 "RestrictAddressFamilies=AF_UNIX AF_NETLINK", "IPAddressDeny=any"], MOUNTS),
    "osyr-diskwatch.service": (FULL + ["ProtectSystem=strict", "ProtectHome=read-only",
                                       "RestrictAddressFamilies=AF_UNIX"], ("ReadWritePaths", "ProtectKernelTunables")),
    # not root: its own account in no group (a D-Bus policy file lets it call only what it uses), no capabilities, Unix sockets and netlink reads (iw) only, writes only /run/osyr-wififind
    "osyr-wififind.service": (FULL + ["ProtectSystem=strict", "ProtectHome=yes", "PrivateDevices=yes", "ProtectKernelTunables=yes",
                                      "RestrictAddressFamilies=AF_UNIX AF_NETLINK", "CapabilityBoundingSet=", "User=osyr-wififind",
                                      "ProtectProc=default", "ProcSubset=all",
                                      "RuntimeDirectory=osyr-wififind"], ("ReadWritePaths", "AmbientCapabilities=x", "PrivateUsers", "PrivatePIDs")),
    "osyr-factory-check.service": (FULL + ["ProtectSystem=strict", "ProtectHome=yes", "ReadWritePaths=/run",
                                           "RestrictAddressFamilies=AF_UNIX"], ()),
    "osyr-power.service": (FULL + ["ProtectSystem=strict", "ProtectHome=read-only", "ReadWritePaths=/run",
                                   "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", "IPAddressAllow=localhost"],
                           ("ProtectKernelTunables", "PrivateDevices")),     # it writes /sys (cpufreq) itself
    # the processor's power limit (v0.73.0): sysfs powercap and /run/osyr only, no network at all
    "osyr-power-limit.service": (FULL + ["ProtectSystem=strict", "ProtectHome=read-only", "ReadWritePaths=/run",
                                         "RestrictAddressFamilies=AF_UNIX", "IPAddressDeny=any"],
                                 ("ProtectKernelTunables", "PrivateDevices")),     # it writes /sys/class/powercap itself
    "osyr-version-sync.service": (FULL + ["ProtectHome=yes", "RestrictAddressFamilies=AF_UNIX"],
                                  ("ProtectSystem", "ReadWritePaths")),      # it rewrites /etc/os-release and build-info
    # early boot, with its own ordering history (the cycle that dropped the /tmp mount): nothing that adds a mount
    "osyr-zram.service": (["NoNewPrivileges=yes", "RestrictRealtime=yes", "LockPersonality=yes",
                           "RestrictAddressFamilies=AF_UNIX", "IPAddressDeny=any"], MOUNTS),
    # a mistake in these four is a system that does not start or goes back to the old one
    "osyr-firewall.service": (["NoNewPrivileges=yes", "RestrictRealtime=yes", "LockPersonality=yes"],
                              MOUNTS + ("RestrictAddressFamilies", "IPAddressDeny")),
    "osyr-growroot.service": (["NoNewPrivileges=yes", "RestrictRealtime=yes", "LockPersonality=yes"],
                              MOUNTS + ("RestrictAddressFamilies", "IPAddressDeny", "ProtectHome")),
    "osyr-boot-ok.service": ([], MOUNTS + ("NoNewPrivileges", "RestrictAddressFamilies", "IPAddressDeny",
                                           "RestrictRealtime", "LockPersonality")),
    "crond.service": ([], MOUNTS + ("NoNewPrivileges", "RestrictAddressFamilies", "IPAddressDeny",
                                    "RestrictRealtime", "LockPersonality")),
    # the model's units already confined: no network was promised in their comment, now it is enforced
    "osyr-llama.service": (["IPAddressDeny=any", "IPAddressAllow=localhost"], ()),
    "osyr-llama-vision.service": (["IPAddressDeny=any", "IPAddressAllow=localhost"], ()),
    "osyr-embed.service": (["IPAddressDeny=any", "IPAddressAllow=localhost"], ()),
    # the other browser's installer (docs/SECURITY.md 17): its own account, no capabilities, one folder of /home
    # writable, the Internet but not this computer's services nor the local network
    "osyr-firefox-update@.service": (["NoNewPrivileges=yes", "PrivateTmp=yes", "PrivateDevices=yes",
                                      "ProtectKernelModules=yes", "ProtectKernelLogs=yes", "ProtectKernelTunables=yes",
                                      "ProtectControlGroups=yes", "RestrictRealtime=yes", "LockPersonality=yes",
                                      "ProtectSystem=strict", "ProtectHome=tmpfs", "BindPaths=/home/.osyr/firefox",
                                      "User=osyr-firefox", "Group=osyr-firefox", "CapabilityBoundingSet=",
                                      "AmbientCapabilities=", "RestrictSUIDSGID=yes", "RestrictNamespaces=yes",
                                      "MemoryDenyWriteExecute=yes", "SystemCallArchitectures=native",
                                      "ProtectProc=invisible", "ProcSubset=pid", "UMask=0022",
                                      "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX"],
                                     ("ReadWritePaths", "DynamicUser", "SupplementaryGroups", "BindReadOnlyPaths",
                                      "IPAddressAllow", "PrivateNetwork")),
}


def unit_cases():
    for name, (want, forbid) in UNIT_WANT.items():
        u = unit(name)
        have = {f"{k}={v}" for k, vs in u.items() for v in vs}
        for line in want:
            check(f"unit {name}: {line}", line in have, "missing")
        for key in forbid:
            check(f"unit {name}: no {key}", key not in u, f"{key} is in the unit: see the table in SECURITY.md")
        if name == "osyr-diskwatch.service" or name == "osyr-factory-check.service" or name == "osyr-power.service" or name == "osyr-power-limit.service":
            # ReadWritePaths only where every written path is known: /run for the one folder /run/osyr
            if name != "osyr-diskwatch.service":
                check(f"unit {name}: writes only under /run", u.get("ReadWritePaths") == ["/run"], str(u.get("ReadWritePaths")))
    # the other browser's installer reaches the Internet only: never this computer's own services, nor the local
    # network (a hostile machine there could not serve it anything, but it should not even be asked)
    u = unit("osyr-firefox-update@.service")
    deny = " ".join(u.get("IPAddressDeny", [])).split()
    for net in ("localhost", "link-local", "multicast", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"):
        check(f"unit osyr-firefox-update@.service: IPAddressDeny {net}", net in deny, str(deny))
    check("unit osyr-firefox-update@.service: one writable folder", u.get("BindPaths") == ["/home/.osyr/firefox"],
          str(u.get("BindPaths")))
    check("unit osyr-firefox-update@.service: runs the instance's role", u.get("ExecStart") ==
          ["/usr/lib/osyr/osyr-firefox-update run --by %i"], str(u.get("ExecStart")))
    check("unit osyr-firefox-update@.service: no privileged calls", "~@privileged @mount" in u.get("SystemCallFilter", []),
          str(u.get("SystemCallFilter")))
    # IPAddressAllow=localhost must be paired with the Deny: an Allow alone changes nothing
    for name in ("osyr-llama.service", "osyr-llama-vision.service", "osyr-embed.service", "osyr-power.service"):
        u = unit(name)
        check(f"unit {name}: deny-all before allow-localhost", u.get("IPAddressDeny") == ["any"]
              and u.get("IPAddressAllow") == ["localhost"], str(u))


# --- 4.5 firewall, wifi, Bluetooth ---------------------------------------------------------------------------------

def input_chain():
    text = read(os.path.join(OVERLAY, "etc", "nftables.conf"))
    m = re.search(r"chain input \{(.*?)\n    \}", text, re.S)
    return [l.strip() for l in (m[1] if m else "").splitlines()
            if l.strip() and not l.strip().startswith(("#", "type filter hook"))]


def firewall_icmp_cases():
    rules = input_chain()
    icmp = [r for r in rules if re.search(r"\bicmp(v6)?\b|ipv6-icmp|l4proto icmp", r)]
    check("firewall-icmp-rules-exist", bool(icmp), "no ICMP rule")
    check("firewall-no-icmp-accept-all", not any(re.search(r"l4proto (ipv6-)?icmp\s+accept", r) for r in rules),
          "an ICMP rule still accepts every type")
    check("firewall-every-icmp-rule-names-types", all(" type " in r for r in icmp), str(icmp))
    joined = "\n".join(icmp)
    check("firewall-icmp4-types", re.search(r"icmp type \{[^}]*destination-unreachable[^}]*\}", joined)
          and "time-exceeded" in joined and "parameter-problem" in joined, joined)
    check("firewall-icmp4-echo-limited", re.search(r"\bicmp type echo-request limit rate \d+/second", joined) is not None, joined)
    v6 = [r for r in icmp if "icmpv6" in r]
    v6j = "\n".join(v6)
    for t in ("destination-unreachable", "packet-too-big", "time-exceeded", "parameter-problem", "nd-neighbor-solicit",
              "nd-neighbor-advert", "nd-router-advert"):
        check(f"firewall-icmp6-{t}", t in v6j, v6j)
    check("firewall-icmp6-echo-limited", re.search(r"icmpv6 type echo-request limit rate \d+/second", v6j) is not None, v6j)
    check("firewall-icmp6-no-redirect-no-router-solicit", "nd-redirect" not in v6j and "nd-router-solicit" not in v6j,
          "redirects are off, and a host does not answer router solicitations")
    # vm-checks [hardening] finds the IPv6 gateway by keyword: with systemd-networkd the route has a nexthop id before
    # 'via' (13 Dec 2026: the check pinged the id, 3392142995, and blamed the ICMP rules, which were fine)
    vm = read(os.path.join(ROOT, "tests", "vm-checks.sh"))
    m = re.search(r"^GW6_AWK='(.*)'$", vm, re.M)
    lines = {"default nhid 3392142995 via fe80::2 dev ens2 proto ra metric 1024 expires 3590sec hoplimit 64 pref medium\n": "fe80::2 ens2",
             "default via fe80::1 dev eth0 proto static metric 1024 onlink pref medium\n": "fe80::1 eth0",
             "default via 2001:db8::1 dev wlan0 proto dhcp metric 600\n": "2001:db8::1 wlan0", "": ""}
    got = {}
    for line, want in lines.items():
        r = subprocess.run(["awk", m[1] if m else "{}"], input=line, capture_output=True, text=True, timeout=10)
        got[line[:30]] = (r.stdout.strip(), want)
    check("vm-ipv6-gateway-by-keyword", m is not None and all(a == b for a, b in got.values()), str(got))
    # Neighbour discovery is accepted although 'ct state invalid drop' comes first: the kernel leaves it untracked (not
    # invalid), so the rules about it must only come after the policy lines, never be needed before them
    i_inv = next((i for i, r in enumerate(rules) if r == "ct state invalid drop"), -1)
    i_nd = next((i for i, r in enumerate(rules) if "nd-neighbor-solicit" in r), -1)
    check("firewall-icmp6-nd-after-the-state-rules", 0 <= i_inv < i_nd, str(rules[:8]))
    # The reader of the firewall (osyr net firewall) understands each rule as a rule it knows
    from osyr import net
    kinds = [net.describe_rule(r)[0] for r in rules]
    check("firewall-reader-understands-rules", all(k in ("allow", "skip", "port") for k in kinds), str(list(zip(kinds, rules))))
    check("firewall-reader-no-open-ports-from-icmp", not [r for r in icmp if net.describe_rule(r)[0] == "port"], joined)
    # The rest of the file is as it was
    text = read(os.path.join(OVERLAY, "etc", "nftables.conf"))
    check("firewall-policy-unchanged", "type filter hook input priority filter; policy drop;" in text
          and "type filter hook forward priority filter; policy drop;" in text and "ct state invalid drop" in text)


def network_privacy_cases():
    # systemd-networkd writes use_tempaddr=0 on every link it manages when the .network file leaves IPv6PrivacyExtensions
    # unset (networkd-sysctl.c, systemd 258), over the sysctl default of 2: each file must say yes itself.
    d = os.path.join(OVERLAY, "etc", "systemd", "network")
    for name in sorted(os.listdir(d)):
        if name.endswith(".network"):
            sect = re.search(r"^\[Network\]\n(.*?)(?=^\[|\Z)", read(os.path.join(d, name)), re.S | re.M)
            check(f"networkd-ipv6-privacy-{name}", sect is not None and re.search(r"^IPv6PrivacyExtensions=yes$", sect[1], re.M),
                  "networkd would set use_tempaddr=0 on the link")


def wifi_bluetooth_cases():
    main = read(os.path.join(OVERLAY, "etc", "iwd", "main.conf"))
    sect = re.search(r"^\[General\]\n(.*?)(?=^\[|\Z)", main, re.S | re.M)
    check("iwd-address-randomization-network", sect is not None and re.search(r"^AddressRandomization=network$", sect[1], re.M),
          main)
    # Bluetooth: AutoEnable=false was not applied, on purpose (docs/HARDENING-PART-B-NOTES.md): a paired keyboard, mouse
    # or headset needs the adapter on at boot to reconnect. The reason is a fact about the code: nothing powers it at boot.
    bt = read(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr", "bt.py"))
    check("bluetooth-power-on-when-asked", "def on_off" in bt and bt.count("power(path, True)") >= 2)
    check("bluetooth-autoenable-left-alone", not os.path.exists(os.path.join(OVERLAY, "etc", "bluetooth", "main.conf")),
          "if AutoEnable=false is applied, a reconnect of paired devices at boot must be done first (notes file)")


# --- 4.7 the build -------------------------------------------------------------------------------------------------

def ping_cases():
    """BusyBox without the setuid bit: ping is iputils' (SECURITY-PLAN 4.8)."""
    defc = read(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig"))
    for line in ("BR2_PACKAGE_IPUTILS=y", "BR2_PACKAGE_IPUTILS_PING=y", "# BR2_PACKAGE_IPUTILS_ARPING is not set",
                 "# BR2_PACKAGE_IPUTILS_CLOCKDIFF is not set", "# BR2_PACKAGE_IPUTILS_TRACEPATH is not set"):
        check(f"iputils-defconfig {line}", re.search(rf"^{re.escape(line)}$", defc, re.M) is not None, "not written")
    # The setuid bit stays a BusyBox build matter: FEATURE_SUID is not turned off in OSYR's fragment
    frag = read(os.path.join(ROOT, "board", "osyr", "busybox.fragment"))
    check("busybox-feature-suid-kept", "FEATURE_SUID" not in frag, "the fragment must not switch FEATURE_SUID off")
    # Every option the assistant's ping rules let through exists in iputils' ping (its usage, read on iputils 20250605)
    iputils_opts = set("346aABcCdeEfhHiIlLmMnOpqQsStUvVwW")
    sg = read(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr", "shellguard.py"))
    m = re.search(r'"ping": \("(\w*)", "(\w*)", "(\w*)"\)', sg)
    used = set("".join(m.groups())) if m else set()
    check("ping-options-exist-in-iputils", m is not None and used <= iputils_opts, f"{sorted(used - iputils_opts)}")
    ppath = os.path.join(OVERLAY, "etc", "sysctl.d", "80-osyr-hardening.conf")
    check("ping-group-range-written", parse_sysctl(read(ppath)).get("net.ipv4.ping_group_range") == "0 2147483647")
    # In the Buildroot tree of the main build: the names, where iputils installs ping, and the order
    bdir = os.path.expanduser("~/osyr/build/buildroot/package")
    if os.path.isdir(os.path.join(bdir, "iputils")):
        cfg = read(os.path.join(bdir, "iputils", "Config.in"))
        for sym in ("BR2_PACKAGE_IPUTILS", "BR2_PACKAGE_IPUTILS_PING", "BR2_PACKAGE_IPUTILS_ARPING",
                    "BR2_PACKAGE_IPUTILS_CLOCKDIFF", "BR2_PACKAGE_IPUTILS_TRACEPATH"):
            check(f"buildroot-has {sym}", re.search(rf"^config {sym}$", cfg, re.M) is not None)
        bb = read(os.path.join(bdir, "busybox", "busybox.mk"))
        check("busybox-installs-after-iputils", "$(if $(BR2_PACKAGE_IPUTILS),iputils)" in bb)
        check("busybox-does-not-overwrite", "install-noclobber" in bb)
        mk = read(os.path.join(bdir, "iputils", "iputils.mk"))
        check("iputils-ping-permissions-are-4755-without-xattr", re.search(r"/bin/ping\s+f 4755", mk) is not None,
              "the table line that permissions.txt overrides changed")


def build_cases():
    ping_cases()
    defc = read(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig"))
    for line in ("BR2_PIC_PIE=y", "BR2_RELRO_FULL=y", "BR2_SSP_STRONG=y", "BR2_FORTIFY_SOURCE_2=y"):
        check(f"defconfig {line}", re.search(rf"^{line}$", defc, re.M) is not None, "not written")
    # The names are Buildroot's: look in its Config.in when the main tree's copy is there
    cfg = os.path.expanduser("~/osyr/build/buildroot/Config.in")
    if os.path.exists(cfg):
        bc = read(cfg)
        for sym in ("BR2_PIC_PIE", "BR2_RELRO_FULL", "BR2_SSP_STRONG", "BR2_FORTIFY_SOURCE_2"):
            check(f"buildroot-has {sym}", re.search(rf"^config {sym}$", bc, re.M) is not None)
    # The binaries: PIE (type DYN) and full RELRO (GNU_RELRO and BIND_NOW) in a few of the image's own
    if TARGET:
        for rel in ("usr/bin/sudo", "usr/bin/passwd", "usr/sbin/unix_chkpwd", "usr/bin/bwrap", "usr/sbin/nft",
                    "usr/lib/systemd/systemd", "usr/sbin/crond", "bin/busybox", "usr/bin/python3.14"):
            p = os.path.join(TARGET, rel)
            if not os.path.exists(p):
                continue
            with open(os.path.realpath(p), "rb") as f:
                if f.read(4) != b"\x7fELF":
                    continue   # (since v0.60 usr/bin/passwd is OSYR's script, no longer shadow's program)
            h = subprocess.run(["readelf", "-hlWd", os.path.realpath(p)], capture_output=True, text=True).stdout
            check(f"binary-pie {rel}", re.search(r"Type:\s+DYN", h) is not None, "not position independent")
            check(f"binary-relro {rel}", "GNU_RELRO" in h and re.search(r"BIND_NOW|FLAGS.*\bNOW\b", h) is not None,
                  "no full RELRO")


# --- 4.8 the inventory of privileged programs ----------------------------------------------------------------------

LIST = os.path.join(OVERLAY, "usr", "share", "osyr", "privileged-programs.txt")


def parse_list(text):
    """(set of 'mode owner:group path' of the setuid/setgid files, set of 'path caps' of the file capabilities)."""
    progs, caps, sec = set(), set(), "programs"
    for line in text.splitlines():
        s = line.split("#", 1)[0].strip()
        if not s:
            continue
        if s == "[capabilities]":
            sec = "caps"
            continue
        (progs if sec == "programs" else caps).add(" ".join(s.split()))
    return progs, caps


def from_tree(target, table, extra=""):
    """The setuid/setgid regular files the image will have: the target's own modes, then the build's permission table
    (which is applied last, as makedevs does), as 'mode owner:group path'. `extra` is table text applied after it: the
    current board/osyr/permissions.txt, which an older build's table does not have yet."""
    found = {}
    for top, dirs, files in os.walk(target):
        for f in files:
            p = os.path.join(top, f)
            if os.path.islink(p):
                continue
            mode = os.lstat(p).st_mode
            if mode & 0o6000:
                found["/" + os.path.relpath(p, target)] = [format(mode & 0o7777, "o"), "root", "root"]
    for line in (read(table) + "\n" + extra).splitlines():
        s = line.split("#", 1)[0].split()
        if len(s) < 5 or s[1] != "f":
            continue
        path, mode, uid, gid = s[0], s[2].zfill(4), s[3], s[4]
        name = lambda x: "root" if x == "0" else x
        if int(mode, 8) & 0o6000:
            found[path] = [mode, name(uid), name(gid)]
        elif path in found:
            found[path][0] = mode
            if not int(mode, 8) & 0o6000:
                del found[path]
    return {f"{m} {u}:{g} {p}" for p, (m, u, g) in found.items()}


def inventory_cases():
    check("inventory-list-exists", os.path.isfile(LIST), LIST)
    if not os.path.isfile(LIST):
        return
    progs, caps = parse_list(read(LIST))
    paths = {p.split(" ", 2)[2] for p in progs}
    check("inventory-no-bwrap", not any(p.endswith("/bwrap") for p in paths), "bwrap must not be setuid")
    check("inventory-no-mount-su-ping-links", not (paths & {"/bin/mount", "/bin/umount", "/usr/bin/su", "/bin/su"}))
    check("inventory-no-capabilities", not caps, "the image has no file capabilities today")
    check("inventory-lines-wellformed", all(re.fullmatch(r"[0-7]{4} [\w.-]+:[\w.-]+ /\S+", p) for p in progs), str(progs))
    # The sudo rule of the one OSYR-made setuid program stays in permissions.txt
    perm = read(os.path.join(ROOT, "board", "osyr", "permissions.txt"))
    perm_paths = re.findall(r"^(\S+)\s+f\s+[24567][0-7]{3}\s", perm, re.M)
    check("inventory-lists-permissions-txt-setuid", perm_paths and all(p in paths for p in perm_paths),
          f"{perm_paths} / {sorted(paths)}")
    # The seven that do not need the bit (SECURITY-PLAN 4.8): the build's own permission table, which is applied last,
    # takes it off; they stay installed, root only
    NOT_SETUID = ("/bin/busybox", "/bin/ping", "/usr/bin/chfn", "/usr/bin/chsh", "/usr/bin/chage", "/usr/bin/expiry", "/usr/bin/gpasswd",
                  "/usr/bin/newgrp", "/usr/libexec/ssh-keysign")
    entries = {m[1]: m[2] for m in re.finditer(r"^(\S+)\s+f\s+([0-7]{3,4})\s", perm, re.M)}
    for path in NOT_SETUID:
        mode = entries.get(path, "")
        check(f"setuid-off-in-permissions-table {path}", mode.zfill(4) == "0755", f"board/osyr/permissions.txt says {mode!r}")
        check(f"setuid-off-not-in-list {path}", path not in paths, "still in the inventory")
    keep = {"/usr/bin/newgidmap", "/usr/bin/newuidmap", "/usr/bin/passwd", "/usr/bin/sudo",
            "/usr/libexec/dbus-daemon-launch-helper", "/usr/sbin/unix_chkpwd"}
    # v0.60 (docs/MULTIUSER-PLAN.md): /usr/bin/passwd is OSYR's wrapper over the home-key helper and has no setuid bit. The
    # permission table and the inventory say the same thing, whichever side of that change the tree is on
    passwd_plain = entries.get("/usr/bin/passwd", "").zfill(4) == "0755"
    check("inventory-and-permissions-agree-on-passwd", passwd_plain == ("/usr/bin/passwd" not in paths),
          f"permissions.txt {entries.get('/usr/bin/passwd')!r}, in the list: {'/usr/bin/passwd' in paths}")
    if passwd_plain:
        keep = keep - {"/usr/bin/passwd"}
    check("inventory-is-the-kept-ones", paths == keep, f"extra {sorted(paths - keep)} missing {sorted(keep - paths)}")
    # Nothing in the tree runs one of the seven as an ordinary user and relies on the bit
    users = []
    for top in ("board", "scripts", "sandbox"):
        for d, _, files in os.walk(os.path.join(ROOT, top)):
            if "/vendor" in d or "/call/" in d:
                continue
            for f in files:
                fp = os.path.join(d, f)
                if os.path.getsize(fp) > 2_000_000 or os.path.islink(fp):
                    continue
                try:
                    t = read(fp)
                except (OSError, UnicodeDecodeError):
                    continue
                for ln in t.splitlines():
                    if re.search(r"(?<![\w-])(chage|chfn|chsh|expiry|gpasswd|newgrp|ssh-keysign)\s", ln) \
                            and not ln.lstrip().startswith("#") and "falken-browser-ext" not in fp \
                            and not fp.endswith((".md", "shellguard.py", "privileged-programs.txt", "permissions.txt")) \
                            and "sudo" not in ln and "def " not in ln and not re.search(r"\bexpiry\b", ln):
                        users.append(f"{os.path.relpath(fp, ROOT)}: {ln.strip()[:80]}")
    check("setuid-off-nothing-relies-on-it", not users, "; ".join(users[:5]))
    # Against the built image, when there is one
    table = os.path.join(os.path.dirname(TARGET), "build", "buildroot-fs", "full_devices_table.txt") if TARGET else ""
    if TARGET and os.path.isfile(table):
        built = from_tree(TARGET, table, perm)
        check("inventory-matches-build (the build's table, then this tree's permissions.txt)", built == progs, f"in the build, not in the list: {sorted(built - progs)}; "
              f"in the list, not in the build: {sorted(progs - built)}")
        live = "\n".join(ln for ln in read(table).splitlines() if not ln.lstrip().startswith("#"))   # (permissions.txt's comments say "capability")
        check("build-table-has-no-capabilities", not re.search(r"\bxattr\b|cap_|capabilit", live, re.I))
        # The check fails on something new: a made-up setuid file in a copy of the tree is not in the list
        with tempfile.TemporaryDirectory(prefix="osyr-hardening-") as tmp:
            os.makedirs(os.path.join(tmp, "usr", "bin"))
            fake = os.path.join(tmp, "usr", "bin", "newtool")
            open(fake, "w").write("x")
            os.chmod(fake, 0o4755)
            empty = os.path.join(tmp, "table")
            open(empty, "w").write("")
            new = from_tree(tmp, empty)
            check("inventory-detects-a-new-setuid", new and not (new <= progs), str(new))
    else:
        print("note: no built image here: the inventory is not compared with build/output/target")


# --- 4.x no PAM service accepts an empty password (the finding of `osyr security status`, 13 Dec 2026) -------------

def pam_cases():
    """Buildroot's /etc/pam.d/sshd (openssh's contrib/sshd.pam.generic) has `nullok` on its password line. OSYR ships its
    own, the same line for line without it, and no other PAM file of the image has the word."""
    mine = os.path.join(OVERLAY, "etc", "pam.d")
    sshd = os.path.join(mine, "sshd")
    check("pam-sshd-is-in-the-overlay", os.path.isfile(sshd), sshd)
    if not os.path.isfile(sshd):
        return

    def active(path):
        return [" ".join(l.split()) for l in read(path).splitlines() if l.strip() and not l.lstrip().startswith("#")]

    check("pam-overlay-files-have-no-nullok", not [n for n in os.listdir(mine) if "nullok" in " ".join(active(os.path.join(mine, n)))],
          str(os.listdir(mine)))
    check("pam-sshd-keeps-the-first-line", read(sshd).startswith("#%PAM-1.0\n"))
    check("pam-sshd-has-the-four-kinds", {l.split()[0] for l in active(sshd)} == {"auth", "account", "password", "session"})
    if not TARGET:
        print("note: no built image here: the PAM files are not compared with build/output/target")
        return
    theirs = os.path.join(TARGET, "etc", "pam.d", "sshd")
    if os.path.isfile(theirs) and "nullok" in read(theirs):   # (the package's own file, before the overlay: a build has it)
        want = [l.replace(" nullok", "") for l in active(theirs)]
        check("pam-sshd-is-buildroots-without-nullok", active(sshd) == want, f"{active(sshd)} != {want}")
    # What the image has once the overlay is on top: /etc/pam.d, and /usr/lib/pam.d for a service /etc/pam.d does not have
    etc = {n: os.path.join(TARGET, "etc", "pam.d", n) for n in os.listdir(os.path.join(TARGET, "etc", "pam.d"))} \
        if os.path.isdir(os.path.join(TARGET, "etc", "pam.d")) else {}
    etc.update({n: os.path.join(mine, n) for n in os.listdir(mine)})
    vendor = os.path.join(TARGET, "usr", "lib", "pam.d")
    vendor = {n: os.path.join(vendor, n) for n in os.listdir(vendor)} if os.path.isdir(vendor) else {}
    used = dict(etc)
    used.update({n: p for n, p in vendor.items() if n not in etc})
    bad = sorted(n for n, p in used.items() if "nullok" in " ".join(active(p)))
    check("pam-no-service-accepts-empty-passwords", not bad, str(bad))
    shadowed = sorted(n for n, p in vendor.items() if "nullok" in " ".join(active(p)))
    print(f"note: package PAM files with nullok that /etc/pam.d replaces: {shadowed}")


# --- OSYR's own folders in the home are closed (0700) -----------------------------------------------------------------

def folders_session_cases():
    """~/.local/state/osyr on a fresh home: osyr-session is the first program to make it (13 Dec 2026, the VM's [secstatus]
    found it 0755), and skel-sync makes skel-base inside it. Both with the session's usual umask 022."""
    import stat as st
    from osyr import skel
    session = read(os.path.join(OVERLAY, "usr", "bin", "osyr-session"))
    head = session[session.index('LOG_DIR="$HOME'):session.index("# ~/.bashrc and ~/.bash_profile")]
    mode = lambda p: st.S_IMODE(os.stat(p).st_mode)
    with tempfile.TemporaryDirectory(prefix="osyr-session-") as home:
        state = os.path.join(home, ".local", "state", "osyr")
        run = lambda: subprocess.run(["sh", "-c", "umask 022\n" + head], env={"HOME": home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")},
                                     capture_output=True, text=True, timeout=10)
        r = run()
        check("folders-session-makes-state-osyr-0700", r.returncode == 0 and mode(state) == 0o700
              and mode(os.path.dirname(state)) == 0o700, f"rc={r.returncode} {r.stderr} {oct(mode(state)) if os.path.isdir(state) else 'missing'}")
        os.chmod(state, 0o755)
        run()
        check("folders-session-closes-an-open-state-osyr", mode(state) == 0o700, oct(mode(state)))
        shutil.rmtree(state)
        os.makedirs(os.path.join(home, "elsewhere"), mode=0o755)
        os.symlink(os.path.join(home, "elsewhere"), state)
        run()
        check("folders-session-follows-no-link", mode(os.path.join(home, "elsewhere")) == 0o755)
    old = os.umask(0o022)
    try:
        with tempfile.TemporaryDirectory(prefix="osyr-skel-") as tmp:
            skel.write(os.path.join(tmp, "state", "osyr", "skel-base", ".bashrc"), b"x")
            got = [mode(os.path.join(tmp, "state", *p)) for p in (("osyr",), ("osyr", "skel-base"))]
            check("folders-skel-base-makes-state-osyr-0700", got == [0o700, 0o700], str([oct(m) for m in got]))
    finally:
        os.umask(old)


def folders_cases():
    import stat as st
    from osyr import ai, idle, ownfolders, shell
    old = os.umask(0o022)
    try:
        with tempfile.TemporaryDirectory(prefix="osyr-folders-") as tmp:
            mode = lambda p: st.S_IMODE(os.stat(p).st_mode)
            # makedirs: every folder it makes is 0700, one that was there is left alone
            os.makedirs(os.path.join(tmp, "a"), mode=0o755)
            ownfolders.makedirs(os.path.join(tmp, "a", "b", "c", "osyr"))
            check("folders-makedirs-every-new-one-0700", all(mode(os.path.join(tmp, "a", x)) == 0o700 for x in ("b", "b/c", "b/c/osyr")),
                  str([oct(mode(os.path.join(tmp, "a", x))) for x in ("b", "b/c", "b/c/osyr")]))
            check("folders-makedirs-leaves-an-old-one", mode(os.path.join(tmp, "a")) == 0o755)
            ownfolders.makedirs(os.path.join(tmp, "a", "b"))   # (again: no error, nothing changes)
            # the writers that make them
            cfg, state = os.path.join(tmp, "cfg"), os.path.join(tmp, "state")
            os.environ["XDG_CONFIG_HOME"] = cfg
            old_perm, old_ai = shell.PERMISSIONS, ai.CONFIG
            shell.PERMISSIONS = os.path.join(cfg, "osyr", "permissions.json")
            ai.CONFIG = os.path.join(cfg, "osyr", "ai.json")
            try:
                idle.write({"LOCK_MINUTES": 5})
                check("folders-idle-write-makes-config-osyr-0700", mode(os.path.join(cfg, "osyr")) == 0o700, oct(mode(os.path.join(cfg, "osyr"))))
                shutil.rmtree(os.path.join(cfg, "osyr"))
                shell.save([])
                check("folders-permissions-save-makes-it-0700", mode(os.path.join(cfg, "osyr")) == 0o700)
                shutil.rmtree(os.path.join(cfg, "osyr"))
                ai.save({"active": "local", "providers": {}})
                check("folders-ai-save-makes-it-0700", mode(os.path.join(cfg, "osyr")) == 0o700)
            finally:
                shell.PERMISSIONS, ai.CONFIG = old_perm, old_ai
                os.environ.pop("XDG_CONFIG_HOME", None)
            # close(): open ones closed, one that is another account's, a link, a file or a closed one left as it is
            home = os.path.join(tmp, "home")
            for rel in (".config/osyr", ".local/share/osyr", ".local/state/osyr"):
                os.makedirs(os.path.join(home, rel))
                os.chmod(os.path.join(home, rel), 0o775)
            os.chmod(os.path.join(home, ".local/state/osyr"), 0o700)
            got = ownfolders.close(home, os.getuid())
            check("folders-close-the-open-ones", sorted(got) == [".config/osyr", ".local/share/osyr"]
                  and mode(os.path.join(home, ".config/osyr")) == 0o700 and mode(os.path.join(home, ".local/share/osyr")) == 0o700, str(got))
            os.chmod(os.path.join(home, ".config/osyr"), 0o755)
            check("folders-close-not-another-accounts", ownfolders.close(home, os.getuid() + 1) == []
                  and mode(os.path.join(home, ".config/osyr")) == 0o755)
            shutil.rmtree(os.path.join(home, ".local/share/osyr"))
            os.makedirs(os.path.join(tmp, "elsewhere"), mode=0o755)
            os.symlink(os.path.join(tmp, "elsewhere"), os.path.join(home, ".local/share/osyr"))
            ownfolders.close(home, os.getuid())
            check("folders-close-follows-no-link", mode(os.path.join(tmp, "elsewhere")) == 0o755)
            os.symlink(os.path.join(tmp, "elsewhere"), os.path.join(tmp, "homelink"))
            check("folders-close-a-home-that-is-a-link-is-left", ownfolders.close(os.path.join(tmp, "homelink"), os.getuid()) == []
                  and mode(os.path.join(tmp, "elsewhere")) == 0o755)
            check("folders-close-no-home-no-error", ownfolders.close(os.path.join(tmp, "nowhere"), os.getuid()) == [])
            # Falken's two folders (made by Falken, parents 0755 when it leaves them): closed too, so the shipped check holds
            from osyr import zones
            for rel in (".local/share/falken", ".local/state/falken"):
                os.makedirs(os.path.join(home, rel))
                os.chmod(os.path.join(home, rel), 0o755)
            got = ownfolders.close(home, os.getuid())
            check("folders-close-falkens-two", sorted(r for r in got if "falken" in r) == [".local/share/falken", ".local/state/falken"]
                  and mode(os.path.join(home, ".local/share/falken")) == 0o700, str(got))
            # (the other browser's code folders and podman's settings are hidden from the assistant and the box, not
            # OSYR's private data: not closed here)
            check("folders-close-covers-the-checks-own-folders", all(d in ownfolders.FOLDERS for d in zones.OWN_DIRS
                  if (d.startswith((".config/", ".local/share/falken", ".local/state/")) or d == ".local/share/osyr")
                  and d not in zones.BROWSER_CODE_DIRS and d != ".config/containers"), str(zones.OWN_DIRS))
    finally:
        os.umask(old)
    folders_session_cases()
    # the getty calls it at each start, as root, from the open folders
    getty =read(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-getty"))
    check("folders-getty-closes-them-after-the-home", "        close_home \"$h\"\n        close_own_folders \"$h\"\n" in getty
          and "ownfolders.py" in getty and "O_NOFOLLOW" in read(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr", "ownfolders.py")))


def main():
    sysctl_cases()
    network_privacy_cases()
    fragment_cases()
    unit_cases()
    firewall_icmp_cases()
    wifi_bluetooth_cases()
    build_cases()
    inventory_cases()
    pam_cases()
    folders_cases()
    total = COUNT[0]
    print(f"{total - len(FAILED)}/{total} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
