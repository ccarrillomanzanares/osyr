"""The checks behind `osyr security status`: one closed list, each check with an id, a category, a title, the
value expected, and a probe that reads the value found (docs/HARDENING-SPEC.md, part A).

Every probe reads through one root prefix, OSYR_SEC_ROOT (empty by default), for /proc, /sys, /etc, /run, /usr
and the person's home, so the tests and the benchmark run on a made-up tree and never on the machine's own.
The programs it runs (systemctl, the firewall read of net.py) go through one function, command(): on a real
system it runs them; with a prefix it answers from `<prefix>/commands.json` and nothing else, so a made-up tree
never reaches the real machine. A probe answers (state, found), state being:

  pass     the value holds
  fail     it does not
  unknown  it could not be read (found says why: "needs sudo", an exception's class name)
  na       it does not apply to this machine (no UEFI, SSH off, no install record)

A probe never raises out of run(): an exception is `unknown`, with the exception's class, and the caller gets
the list of them for the trace. Nothing personal is ever put in `found`: counts, numbers, fixed words and the
names of system files and settings only. That holds for the people of v0.60 too: a finding about the people says how
many, never which person. An administrator (the caller in `wheel`, or root itself) is counted over every person; an
ordinary person over their own row only, so they learn nothing about anyone else.
"""
import errno
import glob
import grp
import json
import os
import pwd
import re
import shlex
import stat
import subprocess

from . import diskcrypt, factorypw, net
from . import multiuser as mu

PASS, FAIL, UNKNOWN, NA = "pass", "fail", "unknown", "na"

CATEGORIES = [("boot", "Boot and disk"), ("kernel", "Kernel"), ("network", "Network"),
              ("login", "Accounts and login"), ("admin", "Administrator rights"),
              ("updates", "Updates"), ("assistant", "The assistant")]

# Who owns the system's files: root (0). In a made-up tree (OSYR_SEC_ROOT) nobody can be root, so the tree's own
# owner stands for it. A test sets this to play another owner.
SYSTEM_UID = None


def system_uid():
    if SYSTEM_UID is not None:
        return SYSTEM_UID
    return os.stat(root()).st_uid if root() else 0


def root():
    return os.environ.get("OSYR_SEC_ROOT", "").rstrip("/")


def P(path):
    """A system path as the probes read it: under the prefix when there is one."""
    r = root()
    return os.path.join(r, path.lstrip("/")) if r else path


class Unreadable(Exception):
    """A place that could not be read; the text is what `found` says."""


def slurp(path, binary=False):
    """The file's text, or None if it does not exist; Unreadable (needs sudo) if it is not allowed."""
    try:
        with open(P(path), "rb" if binary else "r", **({} if binary else {"errors": "replace"})) as f:
            return f.read()
    except FileNotFoundError:
        return None
    except NotADirectoryError:
        return None
    except PermissionError:
        raise Unreadable("needs sudo")
    except OSError as e:
        raise Unreadable(type(e).__name__)


def listdir(path):
    try:
        return sorted(os.listdir(P(path)))
    except (FileNotFoundError, NotADirectoryError):
        return None
    except PermissionError:
        raise Unreadable("needs sudo")
    except OSError as e:
        raise Unreadable(type(e).__name__)


def lines_of(text):
    """The lines that say something: comments and blanks out, continued lines joined."""
    out, carry = [], ""
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            carry += line[:-1] + " "
            continue
        line = (carry + line).strip()
        carry = ""
        if line and not line.startswith("#"):
            out.append(line)
    return out


def kv(text):
    """KEY=value lines of a configuration file; the last of each key wins; quotes taken off."""
    out = {}
    for line in lines_of(text):
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v.strip().strip("\"'")
    return out


def sysctl(name):
    """A /proc/sys value as text ('kernel.kptr_restrict'), or None if this kernel has no such file."""
    text = slurp("/proc/sys/" + name.replace(".", "/"))
    return None if text is None else text.strip()


def number(name):
    v = sysctl(name)
    return None if v is None else int(v)


# --- the programs it runs ------------------------------------------------------------------------------------

SYSTEMCTL = "/usr/bin/systemctl"   # (the image has it here; /bin is a link to /usr/bin)


def command(*words):
    """(returncode, output) of a read-only program. With a root prefix, from <prefix>/commands.json
    ({"systemctl is-active osyr-firewall.service": {"rc": 0, "out": "active"}}); anything not listed there is
    a program that could not be run (rc 127). A test may replace this function."""
    if root():
        try:
            with open(os.path.join(root(), "commands.json")) as f:
                answer = json.load(f).get(" ".join(words))
        except (OSError, ValueError):
            answer = None
        return (answer["rc"], answer.get("out", "")) if isinstance(answer, dict) else (127, "")
    if words[0] == "nft":   # the one passwordless sudo rule of osyr net firewall: nothing else is allowed through it
        from . import security
        args = [security.SUDO, "-n", net.NFT, *words[1:]]
    elif words[0] == "systemctl":   # by its full path, as nft and sudo are: the person's PATH is not trusted
        args = [SYSTEMCTL, *words[1:]]
    else:
        args = list(words)
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unreadable(type(e).__name__)


def service_state(verb, unit):
    """systemctl is-active / is-enabled: its word ('active', 'disabled'...), or Unreadable if it could not be run."""
    rc, out = command("systemctl", verb, unit)
    word = out.strip().splitlines()[0] if out.strip() else ""
    if rc == 127 or not word:
        raise Unreadable("systemctl not available")
    return word


def firewall_chains():
    rc, text = command("nft", "list", "ruleset")
    if rc != 0:
        raise Unreadable("needs sudo")
    return net.parse_ruleset(text), text


# --- the person ------------------------------------------------------------------------------------------------

def sudo_user():
    """The person who ran `sudo osyr security status`: root reads the person's files, not its own."""
    if root() or os.geteuid() != 0:
        return None
    try:
        return pwd.getpwnam(os.environ["SUDO_USER"]) if os.environ.get("SUDO_USER") else None
    except KeyError:
        return None


def person_uid():
    s = sudo_user()
    return s.pw_uid if s else os.getuid()


def home():
    """The person's home folder: from the password database, not from $HOME (which a program can set). In a
    made-up tree there is no password database to ask: the tree's own folder named by $HOME stands for it."""
    s = sudo_user()
    if s:
        return s.pw_dir
    if root():
        return P(os.path.expanduser("~"))
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        raise Unreadable("no home folder in the password database")


def config_dir():
    """The folder of the person's settings, as osyr/shell.py and osyr/idle.py find it."""
    base = None if (root() or sudo_user()) else os.environ.get("XDG_CONFIG_HOME")
    return base or os.path.join(home(), ".config")


def regular_file_text(absolute, limit=65536):
    """The text of one of the person's files, or None if there is none. Only a regular file is opened: a pipe
    would make the reader wait for ever, and as root a link is not followed (the person could point it at
    a file only root may read). Anything else is Unreadable, with a fixed word."""
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | (os.O_NOFOLLOW if os.geteuid() == 0 else 0)
    try:
        fd = os.open(absolute, flags)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except PermissionError:
        raise Unreadable("needs sudo")
    except OSError as e:   # (ELOOP: a link, met as root)
        raise Unreadable("a link" if e.errno == errno.ELOOP else type(e).__name__)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Unreadable("not a regular file")
        return os.read(fd, limit).decode("utf-8", "replace")
    finally:
        os.close(fd)


# --- the list ------------------------------------------------------------------------------------------------------

class Check:
    def __init__(self, id, title, expected, probe, ships=True, plan=None, fix=""):
        self.id, self.title, self.expected, self.probe = id, title, expected, probe
        self.ships, self.plan, self.fix = ships, plan, fix
        self.category = id.split(".", 1)[0]


CHECKS = []


def check(id, title, expected, ships=True, plan=None, fix=""):
    def register(fn):
        CHECKS.append(Check(id, title, expected, fn, ships, plan, fix))
        return fn
    return register


def at_least(name, floor, nonexistent=None):
    """(state, found) of a number that must be >= floor. nonexistent: the answer when there is no such file."""
    v = number(name)
    if v is None:
        return nonexistent or (UNKNOWN, "not present")
    return (PASS if v >= floor else FAIL), str(v)


def exactly(name, want, nonexistent=None):
    v = number(name)
    if v is None:
        return nonexistent or (UNKNOWN, "not present")
    return (PASS if v == want else FAIL), str(v)


# --- boot ---------------------------------------------------------------------------------------------------------

@check("boot.home_encrypted", "Home folder encrypted", "encrypted at install", ships=True,
       fix="Reinstall to the disk with encryption turned on: the installer asks, and it cannot be added later.")
def _home_encrypted():
    text = slurp("/etc/osyr/install.conf")
    if text is None:
        return NA, "no install record (running from the USB stick)"
    v = kv(text).get("ENCRYPTED", "no")
    return (PASS if v == "yes" else FAIL), ("encrypted" if v == "yes" else "not encrypted")


def install_record():
    """The install record's settings, or None on the USB stick (no record)."""
    text = slurp("/etc/osyr/install.conf")
    return None if text is None else kv(text)


def mounts_in_force():
    """{mount point: (source, [options])} from /proc/mounts; the last line of a point is the one in force."""
    text = slurp("/proc/mounts")
    if text is None:
        raise Unreadable("not present")
    out = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 4:
            out[f[1].replace("\\040", " ")] = (f[0], f[3].split(","))
    return out


@check("boot.home_nosuid", "No privileged programs or device files from the home folders", "the home folders' disk mounted nosuid,nodev",
       fix="Mount the home folders' disk with nosuid,nodev in the file system table; the next system update adds them by itself.")
def _home_nosuid():
    rec = install_record()
    home = mounts_in_force().get("/home")
    if home is None:
        return (NA, "no separate home disk (running from the USB stick)") if rec is None else (UNKNOWN, "home disk not mounted")
    missing = [o for o in ("nosuid", "nodev") if o not in home[1]]
    return (FAIL, "without " + " and ".join(missing)) if missing else (PASS, "nosuid,nodev")


OTHER_SLOT_MARK = "/var/lib/osyr/private-state-other-slot"   # privstate.OTHER_SLOT_MARK (a test compares them)
# The places osyr/privstate.py binds from the encrypted home disk (the same list; read here without importing it)
PRIVATE_PLACES = [("/var/lib/iwd", "wifi keys"), ("/var/lib/bluetooth", "Bluetooth keys"), ("/var/spool/cron", "crontabs"),
                  ("/var/log/journal", "journal"), ("/var/cache/private/osyr-llama", "model cache")]


@check("boot.state_encrypted", "Wifi and Bluetooth keys, crontabs, journal and model cache on the encrypted disk",
       "each bound from the encrypted home disk",
       fix="Restart: at each start the system moves them to the encrypted home disk (the journal of osyr-private-state says why "
           "not). Older copies left on the other system slot go at the next system update.")
def _state_encrypted():
    rec = install_record()
    if rec is None:
        return NA, "no install record (running from the USB stick)"
    if rec.get("ENCRYPTED", "no") != "yes":
        return NA, "home not encrypted (see boot.home_encrypted)"
    table = mounts_in_force()
    home = table.get("/home")
    if home is None:
        return UNKNOWN, "home disk not mounted"
    out = [label for path, label in PRIVATE_PLACES if table.get(path, ("",))[0] != home[0]]
    if out:
        return FAIL, "on the clear system disk: " + ", ".join(out)
    if slurp(OTHER_SLOT_MARK) is not None:
        return FAIL, "older copies still in clear on the other system slot (gone at the next system update)"
    return PASS, f"{len(PRIVATE_PLACES)} of {len(PRIVATE_PLACES)} on the encrypted disk"


CRYPTSETUP = "/usr/sbin/cryptsetup"


def luks_settings(text):
    """(segment ciphers, key sizes in bits, key slot KDFs) from `cryptsetup luksDump` of a LUKS2 volume."""
    ciphers = re.findall(r"^\s+cipher:\s+(\S+)", text, re.M)
    keys = [int(n) for n in re.findall(r"^\s+Key:\s+(\d+) bits", text, re.M)]
    kdfs = re.findall(r"^\s+PBKDF:\s+(\S+)", text, re.M)
    return ciphers, keys, kdfs


@check("boot.disk_encryption_strong", "Disk encryption settings strong",
       f"{diskcrypt.CIPHER}, {diskcrypt.KEY_BITS}-bit key, {diskcrypt.PBKDF} in every key slot",
       fix="These are chosen when the disk is encrypted: a new installation has them (cryptsetup reencrypt can change "
           "an existing one, slowly).")
def _luks():
    rec = install_record()
    if rec is None:
        return NA, "no install record (running from the USB stick)"
    if rec.get("ENCRYPTED", "no") != "yes":
        return NA, "home not encrypted (see boot.home_encrypted)"
    m = re.search(r"^\s*home\s+UUID=([0-9A-Fa-f-]+)\s", slurp("/etc/crypttab") or "", re.M)
    if not m:
        return UNKNOWN, "no home line in /etc/crypttab"
    if not root() and os.geteuid() != 0:
        return UNKNOWN, "needs sudo"
    rc, out = command(CRYPTSETUP, "luksDump", "/dev/disk/by-uuid/" + m[1])
    if rc != 0:
        return UNKNOWN, "cryptsetup not available" if rc == 127 else "the encrypted volume could not be read"
    ciphers, keys, kdfs = luks_settings(out)
    if not ciphers or not keys or not kdfs:
        return UNKNOWN, "unexpected cryptsetup output"
    bad = sorted({c for c in ciphers if c != diskcrypt.CIPHER}) \
        + sorted({f"{k}-bit key" for k in keys if k < diskcrypt.KEY_BITS}) + sorted({k for k in kdfs if k != diskcrypt.PBKDF})
    slots = f"{len(kdfs)} key slot{'s' if len(kdfs) != 1 else ''}"
    return (FAIL, ", ".join(bad) + f" ({slots})") if bad else (
        PASS, f"{diskcrypt.CIPHER}, {diskcrypt.KEY_BITS}-bit key, {diskcrypt.PBKDF} ({slots})")


SECURE_BOOT_VAR = "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"


@check("boot.secure_boot", "Secure Boot on", "on", ships=False, plan="5.1",
       fix="Turn Secure Boot on in the firmware setup (OSYR cannot boot with it yet).")
def _secure_boot():
    efi = P("/sys/firmware/efi")
    if not os.path.isdir(efi):
        return NA, "not a UEFI boot"
    names = listdir("/sys/firmware/efi/efivars")
    if not names:
        return UNKNOWN, "EFI variables not available"
    raw = slurp("/sys/firmware/efi/efivars/" + SECURE_BOOT_VAR, binary=True)
    if raw is None:
        return FAIL, "the firmware has no Secure Boot"
    if len(raw) < 5:
        return UNKNOWN, "unexpected variable"
    return (PASS if raw[4] == 1 else FAIL), ("on" if raw[4] == 1 else "off")


@check("boot.root_readonly", "System files read-only", "/ mounted read-only", ships=False, plan="4.1",
       fix="The system is mounted writable. A read-only system is planned.")
def _root_readonly():
    text = slurp("/proc/mounts")
    if text is None:
        return UNKNOWN, "not present"
    options = None
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 4 and f[1] == "/":
            options = f[3].split(",")   # (the last "/" is the one in force)
    if options is None:
        return UNKNOWN, "no root in the mount list"
    return (PASS if "ro" in options else FAIL), ("read-only" if "ro" in options else "writable")


@check("boot.lockdown", "Kernel lockdown on", "integrity or confidentiality", ships=False, plan="5.4",
       fix="The kernel's lockdown is off. It is planned with signed modules.")
def _lockdown():
    text = slurp("/sys/kernel/security/lockdown")
    if text is None:
        return UNKNOWN, "not present"
    m = re.search(r"\[(\w+)\]", text)
    if not m:
        return UNKNOWN, "unexpected content"
    return (PASS if m[1] in ("integrity", "confidentiality") else FAIL), m[1]


# What systemd and the kernel read from the command line that starts a shell, a rescue mode or another program
# before the login (kernel-command-line(7) and systemd(1) of the image's systemd 258): whole words, words with a
# value, and the debug shell. board/osyr/grub.cfg's normal entry has none of them; its recovery entry has one.
BOOT_WORDS = frozenset({"emergency", "rescue", "rd.emergency", "rd.rescue", "1", "S", "s", "-s", "single", "-b",
                        "rd.break", "rd.shell"})
BOOT_WITH_VALUE = frozenset({"init", "rdinit", "rd.break", "systemd.mask", "rd.systemd.mask", "systemd.wants",
                             "rd.systemd.wants", "systemd.setenv", "rd.systemd.setenv", "systemd.run",
                             "rd.systemd.run"})
BOOT_DEBUG_SHELL = frozenset({"systemd.debug_shell", "systemd.debug-shell", "rd.systemd.debug_shell",
                              "rd.systemd.debug-shell"})
BOOT_UNIT = frozenset({"systemd.unit", "rd.systemd.unit"})


def default_targets():
    """The names that mean the normal start: default.target and what it points to in this image."""
    names = {"default.target"}
    for path in ("/etc/systemd/system/default.target", "/usr/lib/systemd/system/default.target"):
        try:
            names.add(os.path.basename(os.readlink(P(path))))
        except OSError:
            pass
    return names if len(names) > 1 else names | {"graphical.target"}


def boot_problem(word, ok_units):
    """The name to show for one command line word that skips the normal start, or None."""
    name, eq, value = word.partition("=")
    if not eq:
        return name if name in BOOT_WORDS | BOOT_DEBUG_SHELL else None
    if name in BOOT_WITH_VALUE:
        return name + "="
    if name in BOOT_DEBUG_SHELL:
        return name + "=" if value.lower() not in ("0", "no", "false", "off", "n", "f") else None
    if name in BOOT_UNIT:
        return name + "=" if value not in ok_units else None
    return None


@check("boot.cmdline_clean", "No way around the login at boot", "no rescue, emergency, single, debug shell, init= or rd.break",
       fix="This start used kernel options that skip the system's normal start. Restart without them.")
def _cmdline():
    text = slurp("/proc/cmdline")
    if text is None:
        return UNKNOWN, "not present"
    ok_units = default_targets()
    bad = []
    for w in text.split():
        name = boot_problem(w, ok_units)
        if name and name not in bad:
            bad.append(name)
    return (FAIL, ", ".join(bad)) if bad else (PASS, "clean")


# --- kernel -------------------------------------------------------------------------------------------------------

def sysctl_fix(setting, value):
    return f"Set {setting} to {value} in /etc/sysctl.d."


@check("kernel.kptr_restrict", "Kernel addresses hidden", ">= 1",
       fix=sysctl_fix("kernel.kptr_restrict", 1))
def _kptr():
    return at_least("kernel.kptr_restrict", 1)


@check("kernel.dmesg_restrict", "Kernel log for administrators only", "1", fix=sysctl_fix("kernel.dmesg_restrict", 1))
def _dmesg():
    return exactly("kernel.dmesg_restrict", 1)


@check("kernel.ptrace_scope", "One program cannot read another's memory", ">= 1", plan=None,
       fix=sysctl_fix("kernel.yama.ptrace_scope", 1))
def _ptrace():
    return at_least("kernel.yama.ptrace_scope", 1)


@check("kernel.unprivileged_bpf", "Ordinary users cannot load kernel programs (BPF)", ">= 1",
       fix=sysctl_fix("kernel.unprivileged_bpf_disabled", 1))
def _bpf():
    return at_least("kernel.unprivileged_bpf_disabled", 1)


@check("kernel.kexec_disabled", "No loading of another kernel", "1 (or not built)",
       fix=sysctl_fix("kernel.kexec_load_disabled", 1))
def _kexec():
    return exactly("kernel.kexec_load_disabled", 1, nonexistent=(PASS, "not built"))


@check("kernel.perf_paranoid", "Performance counters closed to users", ">= 2",
       fix=sysctl_fix("kernel.perf_event_paranoid", 2))
def _perf():
    return at_least("kernel.perf_event_paranoid", 2)


@check("kernel.sysrq", "Magic SysRq key off", "0", fix=sysctl_fix("kernel.sysrq", 0))
def _sysrq():
    return exactly("kernel.sysrq", 0)


@check("kernel.suid_dumpable", "No memory dumps of privileged programs", "0", fix=sysctl_fix("fs.suid_dumpable", 0))
def _suid_dumpable():
    return exactly("fs.suid_dumpable", 0)


def pair(names, want):
    """Several numbers that must all equal `want`: (state, 'a/b')."""
    values = [number(n) for n in names]
    if None in values:
        return UNKNOWN, "not present"
    return (PASS if all(v == want for v in values) else FAIL), "/".join(str(v) for v in values)


@check("kernel.protected_links", "Links in shared folders protected", "hardlinks 1 and symlinks 1",
       fix="Set fs.protected_hardlinks and fs.protected_symlinks to 1 in /etc/sysctl.d.")
def _links():
    return pair(["fs.protected_hardlinks", "fs.protected_symlinks"], 1)


@check("kernel.protected_files", "Files and pipes in shared folders protected", "fifos 2 and regular 2",
       fix="Set fs.protected_fifos and fs.protected_regular to 2 in /etc/sysctl.d.")
def _files():
    return pair(["fs.protected_fifos", "fs.protected_regular"], 2)


@check("kernel.aslr", "Memory layout randomised", "2", fix=sysctl_fix("kernel.randomize_va_space", 2))
def _aslr():
    return exactly("kernel.randomize_va_space", 2)


@check("kernel.modules_signed", "Only signed kernel modules load", "enforced", ships=False, plan="5.4",
       fix="Unsigned kernel modules can load. Signed-only modules are planned.")
def _modules_signed():
    v = slurp("/sys/module/module/parameters/sig_enforce")
    if v is None:
        return UNKNOWN, "not present"
    return (PASS if v.strip() == "Y" else FAIL), ("enforced" if v.strip() == "Y" else "not enforced")


# --- network ------------------------------------------------------------------------------------------------------

@check("network.firewall_active", "Firewall running", "osyr-firewall.service active",
       fix="The firewall service is not running. Start it or restart the computer.")
def _fw_active():
    word = service_state("is-active", net.FIREWALL_SERVICE)
    return (PASS if word == "active" else FAIL), word


def policy_of(hook):
    chains, _ = firewall_chains()
    mine = [c for c in chains if c["hook"] == hook]
    if not mine:
        return FAIL, "no rules"
    summary = net.firewall_summary(chains)
    blocked = summary["incoming"]["default"] if hook == "input" else summary["forwarding"]
    if blocked != "blocked":
        return FAIL, "accept"
    if hook == "input" and accepts_everything(chains):
        return FAIL, "a rule accepts everything"
    return PASS, "drop"


def accepts_everything(chains):
    """True when a chain of the input hook that drops by default has a rule that accepts every packet (a bare
    `accept`, with or without a comment or counter), in the chain itself or in one it jumps to."""
    for c in chains:
        if c["hook"] == "input" and c["policy"] in ("drop", "reject"):
            if any(net.bare_rule(r) == "accept" for r in net.chain_rules(chains, c)):
                return True
    return False


@check("network.firewall_input_drop", "Incoming connections dropped by default", "policy drop",
       fix="The firewall lets incoming connections through by default. Restore /etc/nftables.conf.")
def _fw_input():
    return policy_of("input")


@check("network.firewall_forward_drop", "Forwarding between networks dropped", "policy drop",
       fix="The firewall forwards traffic between networks by default. Restore /etc/nftables.conf.")
def _fw_forward():
    return policy_of("forward")


UDP_ALLOWED = {68, 546, 5353}   # DHCP client (v4, v6) and mDNS answers (printers and scanners)


def _is_loopback(addr):
    addr = addr.upper()
    if len(addr) == 8:
        return addr.endswith("7F")
    return addr == "00000000000000000000000001000000" or \
        (addr.startswith("0000000000000000FFFF0000") and addr.endswith("7F"))


def listeners():
    """[(proto, port)] of the sockets waiting for a connection on an address that is not loopback."""
    found = []
    for name, proto, state in (("tcp", "tcp", "0A"), ("tcp6", "tcp", "0A"), ("udp", "udp", "07"), ("udp6", "udp", "07")):
        text = slurp("/proc/net/" + name)
        if text is None:
            raise Unreadable(f"/proc/net/{name} not present")
        for line in text.splitlines()[1:]:
            f = line.split()
            if len(f) < 4 or f[3] != state:
                continue
            addr, _, port = f[1].partition(":")
            if not _is_loopback(addr):
                found.append((proto, int(port, 16)))
    return sorted(set(found))


@check("network.no_open_listeners", "Nothing listening to the network", "no open ports (except osyr share's)",
       fix="A program listens on the network. Stop it, or close its port in the firewall.")
def _listeners():
    open_ = [(p, n) for p, n in listeners() if not (p == "udp" and n in UDP_ALLOWED)]
    if open_:   # a port that 'osyr share' has open for a few minutes is not a finding
        try:
            _, text = firewall_chains()
        except Unreadable:
            return UNKNOWN, "needs sudo, to tell whether 'osyr share' opened them"
        shared = {int(s["port"]) for s in net.shared_ports(text) if s["port"].isdigit()}
        open_ = [(p, n) for p, n in open_ if not (p == "tcp" and n in shared)]
    if not open_:
        return PASS, "none"
    return FAIL, ", ".join(f"{p}/{n}" for p, n in open_[:8]) + (" ..." if len(open_) > 8 else "")


def all_zero(names):
    values = [number(n) for n in names]
    if None in values:
        return UNKNOWN, "not present"
    return (PASS if not any(values) else FAIL), "/".join(str(v) for v in values)


@check("network.redirects_off", "Route redirects ignored and not sent", "accept 0 (IPv4, IPv6), send 0",
       fix="Set accept_redirects (IPv4 and IPv6) and send_redirects to 0 in /etc/sysctl.d.")
def _redirects():
    # IPv6 uses the interface's own value (setting "all" does not change interfaces that already exist), and IPv4
    # takes the larger of "all" and the interface's: read every interface but lo (by path: a name may hold a dot).
    state, shown = PASS, []
    for n in ("net.ipv4.conf.all.accept_redirects", "net.ipv6.conf.all.accept_redirects", "net.ipv4.conf.all.send_redirects"):
        v = number(n)
        if v is None:
            return UNKNOWN, "not present"
        shown.append(str(v))
        if v:
            state = FAIL
    for proto in ("ipv4", "ipv6"):
        try:
            ifaces = sorted(os.listdir(P(f"/proc/sys/net/{proto}/conf")))
        except OSError:
            continue
        for i in ifaces:
            if i in ("all", "default", "lo"):
                continue
            text = slurp(f"/proc/sys/net/{proto}/conf/{i}/accept_redirects")
            if text is not None and text.strip() != "0":
                state = FAIL
                shown.append(f"{proto} {i} {text.strip()}")
    return state, "/".join(shown)


@check("network.source_route_off", "Source-routed packets refused", "0",
       fix=sysctl_fix("net.ipv4.conf.all.accept_source_route", 0))
def _source_route():
    return exactly("net.ipv4.conf.all.accept_source_route", 0)


def resolved_settings():
    """The [Resolve] settings in force: the main file, then the drop-ins by file name (/etc over /run over /usr)."""
    chosen = {}
    for d in ("/usr/lib/systemd/resolved.conf.d", "/run/systemd/resolved.conf.d", "/etc/systemd/resolved.conf.d"):
        for n in listdir(d) or []:
            if n.endswith(".conf"):
                chosen[n] = os.path.join(d, n)
    main = "/etc/systemd/resolved.conf" if os.path.exists(P("/etc/systemd/resolved.conf")) \
        else "/usr/lib/systemd/resolved.conf"
    out = {}
    for path in [main] + [chosen[n] for n in sorted(chosen)]:
        for k, v in kv(slurp(path)).items():
            out[k] = v
    return out


@check("network.name_broadcast_off", "No name announcements (LLMNR, mDNS)", "LLMNR=no and MulticastDNS=no",
       fix="Set LLMNR=no and MulticastDNS=no in /etc/systemd/resolved.conf.d.")
def _names():
    s = resolved_settings()
    on = [k for k in ("LLMNR", "MulticastDNS") if s.get(k, "yes").lower() not in ("no", "false", "off", "0")]
    return (FAIL, ", ".join(on) + " on") if on else (PASS, "off")


def ini(text):
    """{(section, key): value} of an INI file (iwd's); the last of each key wins."""
    out, section = {}, ""
    for line in lines_of(text):
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
        elif "=" in line:
            k, _, v = line.partition("=")
            out[(section, k.strip())] = v.strip()
    return out


@check("network.wifi_address_private", "Wifi address differs on each network", "iwd AddressRandomization=network",
       fix="Set AddressRandomization=network in the [General] part of /etc/iwd/main.conf.")
def _wifi_address():
    if not os.path.exists(P("/usr/libexec/iwd")):
        return NA, "no wifi service on this computer"
    text = slurp("/etc/iwd/main.conf")
    value = ini(text).get(("General", "AddressRandomization"), "disabled")   # (iwd's default: the hardware address)
    if value == "network":
        return PASS, "per network"
    return FAIL, value + (" (the hardware address is shown)" if value == "disabled" else "") if value in (
        "disabled", "once") else "an unexpected value"


# --- login --------------------------------------------------------------------------------------------------------

@check("login.no_factory_password", "No account with the factory password", "none",
       fix="An account still has the factory password: the person chooses their own at the first-start screen.")
def _factory():
    flag = factorypw.FLAG
    text = slurp(flag)
    if text is not None and any(w in factorypw.ACCOUNTS for w in text.split()):
        n = len({w for w in text.split() if w in factorypw.ACCOUNTS})
        return FAIL, f"{n} account(s) with the factory password"
    if slurp(os.path.join(os.path.dirname(flag), os.path.basename(factorypw.CHECKED))) is None:
        return UNKNOWN, "not checked yet (the check runs at boot)"
    return PASS, "none"


def pam_faillock_on_auth(name):
    """(preauth, authfail): whether the service's stack has pam_faillock on an `auth` line, before and after pam_unix.
    A pam_faillock on an account or session line only counts nothing."""
    auth = [l for l in lines_of(slurp("/etc/pam.d/" + name)) if re.match(r"-?auth\s", l) and "pam_faillock" in l]
    return any("preauth" in l.split() for l in auth), any("authfail" in l.split() for l in auth)


@check("login.lockout", "Lock after wrong passwords", "pam_faillock (preauth and authfail) in login and greetd, with a deny",
       fix="Put the pam_faillock preauth and authfail lines back in /etc/pam.d/login and greetd, and a deny line in /etc/security/faillock.conf.")
def _lockout():
    missing = []
    for name in ("login", "greetd"):
        if slurp("/etc/pam.d/" + name) is None:
            missing.append(name)
        elif not all(pam_faillock_on_auth(name)):
            missing.append(name)
    conf = slurp("/etc/security/faillock.conf")
    deny = None if conf is None else kv(conf).get("deny")
    if deny is None:
        missing.append("faillock.conf deny")
    elif not deny.isdigit() or int(deny) < 1:
        missing.append("faillock.conf deny")
    return (FAIL, "missing in " + ", ".join(missing)) if missing else (PASS, f"deny after {deny}")


@check("login.no_empty_password", "No empty passwords accepted", "no nullok in /etc/pam.d or /usr/lib/pam.d",
       fix="Take the word nullok out of the PAM files that have it.")
def _nullok():
    names = listdir("/etc/pam.d")
    if names is None:
        return UNKNOWN, "no /etc/pam.d"
    # a service with no file in /etc/pam.d is read from the package's folder, /usr/lib/pam.d
    vendor = [n for n in listdir("/usr/lib/pam.d") or [] if n not in names]
    bad = [n for n in names if re.search(r"\bnullok", " ".join(lines_of(slurp("/etc/pam.d/" + n))))]
    bad += [n for n in vendor if re.search(r"\bnullok", " ".join(lines_of(slurp("/usr/lib/pam.d/" + n))))]
    return (FAIL, "nullok in " + ", ".join(bad)) if bad else (PASS, "none")


SSH_ALIAS = {"challengeresponseauthentication": "kbdinteractiveauthentication"}   # (the old name of the same setting)


def parse_sshd(path, out=None, ctx=None, depth=0):
    """{"global": {keyword: first value}, "matches": [{keyword: first value}, ...]} of an sshd_config: the first
    value of a keyword is the one in force; Include lines are read in place; after a Match line the settings are
    that block's (until the next Match or the end of the file, an included file's own Match ending with it)."""
    if out is None:
        out = {"global": {}, "matches": []}
    if depth > 16:
        raise Unreadable("sshd_config includes nest too deep")
    for line in lines_of(slurp(path)):
        m = re.match(r"([A-Za-z0-9]+)\s*[=\s]\s*(.*)$", line)
        if not m:
            continue
        word, rest = SSH_ALIAS.get(m[1].lower(), m[1].lower()), m[2].strip()
        if word == "match":
            out["matches"].append({})
            ctx = len(out["matches"]) - 1
        elif word == "include":
            for pattern in rest.split():
                pattern = pattern if pattern.startswith("/") else os.path.join("/etc/ssh", pattern)
                for sub in sorted(glob.glob(P(pattern))):
                    parse_sshd(sub[len(root()):] if root() else sub, out, ctx, depth + 1)
        else:
            (out["global"] if ctx is None else out["matches"][ctx]).setdefault(word, rest.strip('"'))
    return out


def ssh_no(value):
    return value.lower() in ("no", "false")


@check("login.ssh", "SSH off, or only with keys and no root", "off; or key login only, no root, no empty passwords",
       fix="Turn SSH off, or set PasswordAuthentication no, KbdInteractiveAuthentication no and PermitRootLogin no "
           "in /etc/ssh/sshd_config, with nothing in a Match block that undoes them.")
def _ssh():
    enabled = service_state("is-enabled", "sshd.service")
    try:
        active = service_state("is-active", "sshd.service")
    except Unreadable:
        active = "unknown"
    if enabled not in ("enabled", "enabled-runtime", "alias") and active != "active":
        return PASS, "off"
    if not os.path.exists(P("/etc/ssh/sshd_config")):
        return UNKNOWN, "SSH is on and its configuration cannot be read"
    parsed = parse_sshd("/etc/ssh/sshd_config")
    cfg, bad = parsed["global"], []
    if not ssh_no(cfg.get("passwordauthentication", "yes")):
        bad.append("password login on")
    if cfg.get("permitrootlogin", "prohibit-password").lower() != "no":
        bad.append("root login not refused")
    if not ssh_no(cfg.get("kbdinteractiveauthentication", "yes")):
        bad.append("keyboard-interactive login on")
    if cfg.get("permitemptypasswords", "no").lower() in ("yes", "true"):
        bad.append("empty passwords allowed")
    for block in parsed["matches"]:   # (a Match block may only be as strict, or stricter)
        if any(k in block and not ssh_no(block[k]) for k in ("passwordauthentication", "kbdinteractiveauthentication")) \
                or ("permitrootlogin" in block and block["permitrootlogin"].lower() != "no") \
                or block.get("permitemptypasswords", "no").lower() in ("yes", "true"):
            bad.append("a Match block allows more")
            break
    return (FAIL, "on, " + ", ".join(bad)) if bad else (PASS, "on, keys only, no root")


@check("login.screen_lock", "Screen locks by itself", "lock after some minutes",
       fix="Turn the automatic screen lock on in the lock settings: the screen should lock after a few minutes without use.")
def _screen_lock():
    from . import idle
    text = regular_file_text(os.path.join(config_dir(), "osyr", "idle.conf"))
    minutes = idle.settings(idle.parse(text.split("\n")) if text else {})["lock_minutes"]
    return (PASS, f"after {minutes} min") if minutes else (FAIL, "never")


def mode_at(absolute):
    """(mode, uid) of a path that is already absolute (the person's home is prefixed by home())."""
    try:
        st = os.lstat(absolute)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except PermissionError:
        raise Unreadable("needs sudo")
    return stat.S_IMODE(st.st_mode), st.st_uid


@check("login.home_private", "Home folder closed to other accounts", "mode 0700",
       fix="Close the home folder to other accounts (mode 0700); the login does it at each start.")
def _home():
    m = mode_at(home())
    if m is None:
        return UNKNOWN, "home folder not found"
    return (PASS if m[0] == 0o700 else FAIL), f"mode {m[0]:04o}"


# --- admin --------------------------------------------------------------------------------------------------------

def sudoers_lines(text):
    """The lines of a sudoers file that say something: comments and blanks out, continued lines joined. A line that
    starts with # is a comment, except `#include`, `#includedir` and `#<number>` (a user id, as sudo reads them)."""
    out, carry = [], ""
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            carry += line[:-1] + " "
            continue
        line = (carry + line).strip()
        carry = ""
        if line and (not line.startswith("#") or re.match(r"#(includedir|include|\d)", line)):
            out.append(line)
    return out


SUDO_INCLUDE = re.compile(r"^[@#](include|includedir)\s+(.*\S)\s*$")


def sudoers_expand(path, seen, depth=0):
    """The lines of a sudoers file with each @include, #include, @includedir and #includedir line replaced by what it
    names, read in place as sudo does (a relative name is relative to the folder of the file that has the line; a
    folder's files in name order, those with a dot or ending in ~ left out). A file that is not there or that cannot be
    read is Unreadable: a rule may be in it. `seen` collects the folders read."""
    if depth > 128:   # (sudo's own limit)
        raise Unreadable("sudoers includes nest too deep")
    text = slurp(path)
    if text is None:
        raise Unreadable("a sudoers file is missing")
    out = []
    for line in sudoers_lines(text):
        m = SUDO_INCLUDE.match(line)
        if not m:
            out.append(line)
            continue
        target = m[2].strip().strip('"')
        if "%h" in target:   # (the host's name: not looked up here)
            raise Unreadable("a sudoers include names the host")
        target = os.path.normpath(target if target.startswith("/") else os.path.join(os.path.dirname(path), target))
        if m[1] == "include":
            out += sudoers_expand(target, seen, depth + 1)
            continue
        seen.add(target)
        for n in listdir(target) or []:
            if "." not in n and not n.endswith("~") and os.path.isfile(P(os.path.join(target, n))):   # (regular files only)
                out += sudoers_expand(os.path.join(target, n), seen, depth + 1)
    return out


def sudoers_texts():
    """The text sudo reads, as one item: /etc/sudoers with its includes followed in place, then /etc/sudoers.d if
    nothing included it (a file left there is meant to apply)."""
    seen = set()
    lines = sudoers_expand("/etc/sudoers", seen)
    if "/etc/sudoers.d" not in seen:
        for n in listdir("/etc/sudoers.d") or []:
            if "." not in n and not n.endswith("~") and os.path.isfile(P("/etc/sudoers.d/" + n)):
                lines += sudoers_expand("/etc/sudoers.d/" + n, seen)
    return ["\n".join(lines)]


def split_top(text):
    """Comma-separated items, not splitting inside quotes or after a backslash."""
    return [m.group(0).strip() for m in re.finditer(r'(?:\\.|"[^"]*"|[^,\\"])+', text) if m.group(0).strip()]


DEFAULTS_LINE = re.compile(r"Defaults(?:([:@>!])\s*(\S+))?\s+(.*)$")


def defaults_items(texts):
    """[(scope, name, value)] of every Defaults line, in order. scope: None for `Defaults x`, else the qualifier
    (`Defaults:user`, `Defaults@host`, `Defaults>runas`, `Defaults!command`). value: False when negated (`!x`),
    True for a flag, else the text after `=`."""
    out = []
    for text in texts:
        for line in sudoers_lines(text):
            m = DEFAULTS_LINE.match(line)
            if not m:
                continue
            for item in split_top(m[3]):
                neg = item.startswith("!")
                name, sep, value = item.lstrip("!").partition("=")
                out.append((m[1] and m[1] + m[2], name.strip().rstrip("+-"),
                            False if neg else (value.strip().strip('"') if sep else True)))
    return out


def sudo_defaults(texts):
    """{name: value} of the unqualified Defaults lines, in order: the last word on each name."""
    state = {}
    for scope, name, value in defaults_items(texts):
        if scope is None:
            state[name] = value
    return state


def weakens(name, value):
    """Whether one setting, in a Defaults line that covers only some users, hosts or commands, weakens a setting that
    the check wants everywhere."""
    if name in ("env_reset", "use_pty", "secure_path"):
        return value is False
    if name == "timestamp_type":
        return value != "tty"
    if name == "tty_tickets":   # (the old name: !tty_tickets is timestamp_type=global)
        return value is False
    if name == "timestamp_timeout":
        try:
            return not 0 <= float(value) <= 5
        except (TypeError, ValueError):
            return True
    return False


def scoped_weakening(texts):
    """The names of the watched settings that a qualified Defaults line weakens (for its own users, hosts or commands)."""
    bad = []
    for scope, name, value in defaults_items(texts):
        if scope is not None and weakens(name, value) and name not in bad:
            bad.append(name)
    return bad


def authenticate_off(texts):
    """Whether any Defaults line (of any scope) turns authenticate off: sudo then asks no password for the rules it covers."""
    return any(name == "authenticate" and value is False for _, name, value in defaults_items(texts))


@check("admin.sudo_defaults", "sudo's own settings fixed", "env_reset, use_pty, timestamp_type=tty, secure_path, timeout <= 5",
       fix="Restore /etc/sudoers.d/00-osyr-defaults, and remove any later line that changes these settings, "
           "for everyone or for some users, hosts or commands.")
def _sudo_defaults():
    texts = sudoers_texts()
    d = sudo_defaults(texts)
    bad = []
    if d.get("env_reset") is not True:
        bad.append("env_reset")
    if d.get("use_pty") is not True:
        bad.append("use_pty")
    if d.get("timestamp_type") != "tty" or d.get("tty_tickets") is False:   # (!tty_tickets = timestamp_type global)
        bad.append("timestamp_type")
    if not isinstance(d.get("secure_path"), str) or not d.get("secure_path"):
        bad.append("secure_path")
    try:
        t = float(d.get("timestamp_timeout"))
        if not 0 <= t <= 5:
            bad.append("timestamp_timeout")
    except (TypeError, ValueError):
        bad.append("timestamp_timeout")
    bad += [n for n in scoped_weakening(texts) if n not in bad]
    return (FAIL, "not as expected: " + ", ".join(bad)) if bad else (PASS, "as expected")


# What the image lets run as root without a password (who | as whom | command), from the files of
# /etc/sudoers.d/zz-osyr-*. Since v0.60 by group, never by a person's name: `%osyr-people` is every person,
# `%wheel` the administrators (docs/MULTIUSER-PLAN.md 2.6). tests/secstatus_cases.py compares this with those files.
PEOPLE_RULES = (
    "/usr/lib/osyr/osyr-crontab",
    "/usr/lib/osyr/osyr-automount eject *",
    "/usr/sbin/nft list ruleset",
    "/usr/bin/systemctl suspend",
    "/usr/lib/osyr/osyr-settings-root timezone *",
    "/usr/lib/osyr/osyr-settings-root lid *",
    "/usr/lib/osyr/osyr-settings-root power *",
    "/usr/lib/osyr/osyr-settings-root login-look *",
    "/usr/lib/osyr/osyr-settings-root bt-reset",
    "/usr/lib/osyr/osyr-share-port open *",
    "/usr/lib/osyr/osyr-share-port close *",
    "/usr/lib/osyr/osyr-homekey passwd",
    "/usr/lib/osyr/osyr-homekey status",
    "/usr/lib/osyr/osyr-homekey recovery",
    "/usr/bin/systemctl start --no-block osyr-firefox-update@person.service",   # (the other browser: docs/SECURITY.md 17)
)
WHEEL_RULES = (   # machine resources: administrators only
    "/usr/lib/osyr/osyr-settings-root llama-threads *",
    "/usr/lib/osyr/osyr-settings-root power-limit *",
    "/usr/lib/osyr/osyr-settings-root background *",
)
NOPASSWD_SHIPPED = frozenset({f"%osyr-people|root|{c}" for c in PEOPLE_RULES} | {f"%wheel|root|{c}" for c in WHEEL_RULES})

TAG_NAMES = ("NOPASSWD", "PASSWD", "SETENV", "NOSETENV", "EXEC", "NOEXEC", "LOG_INPUT", "NOLOG_INPUT", "LOG_OUTPUT",
             "NOLOG_OUTPUT", "MAIL", "NOMAIL", "FOLLOW", "NOFOLLOW", "INTERCEPT", "NOINTERCEPT")
TAGS = re.compile(r"^(?:(" + "|".join(TAG_NAMES) + r")\s*:\s*)")


def split_privileges(rest):
    """The privileges of one user line, split at the `:` that starts another `host = commands` (`a ALL=/x : b ALL=/y`),
    not at a tag's colon (NOPASSWD:), a run-as list's (root:root) or one inside quotes or after a backslash."""
    parts, buf, depth, quote, esc = [], "", 0, False, False
    for ch in rest:
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            quote = not quote
        elif not quote and ch == "(":
            depth += 1
        elif not quote and ch == ")":
            depth = max(0, depth - 1)
        elif ch == ":" and not quote and depth == 0:
            word = re.search(r"(\w+)\s*$", buf)
            if not (word and word[1] in TAG_NAMES):
                parts.append(buf)
                buf = ""
                continue
        buf += ch
    return parts + [buf]


def user_specs(line):
    """[(who, 'the commands part')] of a user line, one per `host = commands` it has."""
    m = re.match(r"(.+?)\s+(\S+?)\s*=\s*(.*)$", line)
    if not m:
        return []
    who, parts = re.sub(r"\s+", "", m[1]), split_privileges(m[3])
    out = [[who, parts[0]]]
    for seg in parts[1:]:
        h = re.match(r"\s*(\S+?)\s*=\s*(.*)$", seg)
        if h:
            out.append([who, h[2]])
        else:   # (a colon inside a command's arguments)
            out[-1][1] += ":" + seg
    return out


def passwordless(texts):
    """The set of 'who|as whom|command' that sudoers lets run without a password."""
    found = set()
    for text in texts:
        for line in sudoers_lines(text):
            if re.match(r"(Defaults|\w+_Alias|@include|#include)", line):
                continue
            for who, rest in user_specs(line):
                nopass, runas = False, "root"
                for item in split_top(rest):
                    r = re.match(r"\(([^)]*)\)\s*(.*)$", item)
                    if r:
                        runas, item = r[1].split(":")[0].strip() or "root", r[2]
                    while True:
                        t = TAGS.match(item)
                        if not t:
                            break
                        if t[1] == "NOPASSWD":
                            nopass = True
                        elif t[1] == "PASSWD":
                            nopass = False
                        item = item[t.end():]
                    if nopass and item.strip():
                        found.add(f"{who}|{runas}|{' '.join(item.split())}")
    return found


@check("admin.passwordless_rules", "Only the shipped commands run as root without a password", "exactly the shipped list",
       fix="Remove any sudoers rule that gives NOPASSWD beyond the ones OSYR ships, and any Defaults line that turns the password off.")
def _passwordless():
    texts = sudoers_texts()
    if authenticate_off(texts):
        return FAIL, "sudo asks no password at all (Defaults !authenticate)"
    got = passwordless(texts)
    extra, missing = got - NOPASSWD_SHIPPED, NOPASSWD_SHIPPED - got
    if not extra and not missing:
        return PASS, f"{len(got)} rules, as shipped"
    parts = ([f"{len(extra)} not shipped"] if extra else []) + ([f"{len(missing)} shipped ones missing"] if missing else [])
    return FAIL, ", ".join(parts)


@check("admin.root_login_off", "Root has no password to log in with", "root account locked",
       fix="Lock the root account: administrator rights come from the person's own password.")
def _root_login():
    flag = slurp(factorypw.FLAG)
    if flag is not None and "root" in flag.split():
        return FAIL, "root has the factory password"
    shadow = slurp("/etc/shadow") if os.path.exists(P("/etc/shadow")) else None
    if shadow is None:
        raise Unreadable("needs sudo")
    for line in shadow.splitlines():
        f = line.split(":")
        if f[0] == "root" and len(f) > 1:
            return (PASS, "locked") if f[1][:1] in ("!", "*") else (FAIL, "root has a password")
    return UNKNOWN, "no root entry"


PRIVILEGED_LIST = "/usr/share/osyr/privileged-programs.txt"
PRIVILEGED_DIRS = ("/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin", "/usr/lib", "/usr/libexec")


def privileged_listed():
    """{path: (mode, owner, group)} of the programs the image is allowed to have with a setuid or setgid bit, from
    its list (the part before [capabilities])."""
    out = {}
    text = slurp(PRIVILEGED_LIST)
    if text is None:
        raise Unreadable("no list of privileged programs")
    for line in lines_of(text):
        if line == "[capabilities]":
            break
        f = line.split()
        if len(f) == 3 and re.fullmatch(r"[0-7]{4}", f[0]) and ":" in f[1]:
            out[f[2]] = (f[0], *f[1].split(":", 1))
    return out


def privileged_real(path):
    """The path a listed program really has (its folders' links followed, the file itself not), in the same form as
    privileged_found()'s keys."""
    real = os.path.join(os.path.realpath(os.path.dirname(P(path))), os.path.basename(path))
    r = root()
    return real[len(r):] if r and real.startswith(r + "/") else real


def privileged_found():
    """({path: (mode, uid, gid)} of the regular files with a setuid or setgid bit, how many folders could not be read)
    in the folders of the PATH and /usr/lib and /usr/libexec: the places a program is started from, not a walk of the
    whole disk (the person's own folders are left out)."""
    tops = list(PRIVILEGED_DIRS)
    if not root():
        tops += [d for d in os.environ.get("PATH", "").split(":") if d.startswith("/")]
    mine = os.path.realpath(home()) if not root() else None
    seen, stack = set(), []
    for d in tops:
        real = os.path.realpath(P(d))
        if os.path.isdir(real) and real not in seen and not (mine and (real + "/").startswith(mine + "/")):
            seen.add(real)
            stack.append(real)
    found, unreadable, done = {}, 0, set()
    while stack:
        d = stack.pop()
        if d in done:
            continue
        done.add(d)
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except PermissionError:
            unreadable += 1
            continue
        except OSError:
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                stack.append(e.path)
            elif stat.S_ISREG(st.st_mode) and st.st_mode & 0o6000:
                found[e.path[len(root()):] if root() else e.path] = (f"{stat.S_IMODE(st.st_mode):04o}", st.st_uid, st.st_gid)
    return found, unreadable


def privileged_differs(path, listed, have):
    """Whether a file's mode or owner is not the listed one. In a made-up tree the owner is the tree's own (standing
    for root) and the group is not looked at."""
    mode, owner, group = listed
    if have[0] != mode:
        return True
    if root():
        return owner == "root" and have[1] != system_uid()
    try:
        return pwd.getpwuid(have[1]).pw_name != owner or grp.getgrgid(have[2]).gr_name != group
    except KeyError:
        return True


@check("admin.privileged_programs", "Only the listed programs run with another account's rights",
       "the setuid and setgid files are the list's (/usr/share/osyr/privileged-programs.txt)",
       fix="A program has a setuid or setgid bit that OSYR does not list (or a listed one lost its mode). "
           "Take the bit off the extra one, or restore the system.")
def _privileged():
    # The list names each program where people know it; the walk finds it where it really is. The image's /usr/sbin is
    # a link to bin (merged /usr), so /usr/sbin/unix_chkpwd is found as /usr/bin/unix_chkpwd: compare real paths.
    listed = {privileged_real(p): v for p, v in privileged_listed().items()}
    found, unreadable = privileged_found()
    extra = [p for p in found if p not in listed]
    changed = [p for p in found if p in listed and privileged_differs(p, listed[p], found[p])]
    gone = [p for p in listed if p not in found]
    if extra or changed or gone:
        parts = [f"{n} {w}" for n, w in ((len(extra), "not in the list"), (len(changed), "changed"), (len(gone), "gone")) if n]
        return FAIL, ", ".join(parts)
    if unreadable:
        return UNKNOWN, f"{unreadable} folder(s) could not be read (needs sudo)"
    return PASS, f"{len(found)} as listed"


# --- updates ------------------------------------------------------------------------------------------------------

@check("updates.signers", "Update signing keys protected", "root's, not writable by others, at least one key",
       fix="Restore /etc/osyr/update-signers from the installed image: root must own it and nobody else write it.")
def _signers():
    path = "/etc/osyr/update-signers"
    m = mode_at(P(path))
    if m is None:
        return FAIL, "missing"
    keys = [l for l in lines_of(slurp(path)) if re.search(r"\b(ssh|ecdsa|sk)-\S+\s+[A-Za-z0-9+/=]{20,}", l)]
    bad = []
    if m[1] != system_uid():
        bad.append("not root's")
    if m[0] & 0o022:
        bad.append("writable by others")
    if not keys:
        bad.append("no key")
    return (FAIL, ", ".join(bad)) if bad else (PASS, f"{len(keys)} key(s)")


@check("updates.https_only", "Updates only over https", "REPO and IMAGE_URL start with https://",
       fix="Set REPO and IMAGE_URL in /etc/osyr/update.conf to https:// addresses.")
def _https():
    conf = kv(slurp("/etc/osyr/update.conf"))
    bad = [k for k in ("REPO", "IMAGE_URL") if conf.get(k) and not conf[k].startswith("https://")]
    return (FAIL, ", ".join(bad) + " not https") if bad else (PASS, "https")


@check("updates.not_testing", "Not in test mode", "no /etc/osyr/testing",
       fix="Remove /etc/osyr/testing: it lets updates come over plain http and unsigned.")
def _testing():
    present = os.path.exists(P("/etc/osyr/testing"))
    return (FAIL, "test mode on") if present else (PASS, "off")


def loose(top):
    """Paths under `top` (and top) that are not the system's or that group or others can write. Links are skipped."""
    bad, count = [], 0
    for base, dirs, files in os.walk(P(top)):
        for n in [""] + dirs + files:
            path = os.path.join(base, n) if n else base
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                continue
            count += 1
            if st.st_uid != system_uid() or st.st_mode & 0o022:
                bad.append(path[len(root()):] if root() else path)
    return bad, count


@check("updates.system_files_root", "System files are root's and closed", "root's, not writable by group or others",
       fix="Give the system's files back to root and take write rights from others.")
def _system_files():
    bad, count = [], 0
    for top in ("/etc/osyr", "/usr/lib/osyr"):
        if not os.path.exists(P(top)):
            return FAIL, "missing"
        b, c = loose(top)
        bad += b
        count += c
    for path in sorted(glob.glob(P("/usr/bin/osyr*"))):
        rel = path[len(root()):] if root() else path
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):
            continue
        count += 1
        if st.st_uid != system_uid() or st.st_mode & 0o022:
            bad.append(rel)
    if bad:
        shown = ", ".join(bad[:2]) + (" ..." if len(bad) > 2 else "")
        return FAIL, f"{len(bad)} of {count} not root's or writable by others: {shown}"
    return PASS, f"{count} places checked"


# --- assistant ----------------------------------------------------------------------------------------------------

ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\+?)=(.*)$", re.S)
LAUNCHER_WATCHED = ("HOST", "EXTRA_ARGS", "LLAMA_ARG_HOST")
LAUNCHER_FILES = ("/etc/osyr/llama.conf", "/run/osyr/llama-power.conf", "/etc/osyr/llama-threads.conf")


class Uninterpretable(Exception):
    """A line of a launcher file that is not a plain assignment and could change what the launcher does."""


def launcher_settings():
    """{NAME: value} the launcher (/usr/bin/osyr-llama) ends up with: it sources llama.conf, then the battery profile in
    /run/osyr, then llama-threads.conf, as shell, so the last assignment of a name wins and `+=` appends. Only plain
    assignments are read. A line that is anything else, or that assigns a watched name with a shell expansion in it
    ($, backticks, ;, &, |, redirections, parentheses), raises Uninterpretable."""
    values = {}
    for path in LAUNCHER_FILES:
        for line in lines_of(slurp(path)):
            if re.search(r"[$`;&|<>()\\]", line):
                names = re.findall(r"(?:^|\s)(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\+?=", line)
                if not names or any(n in LAUNCHER_WATCHED for n in names) or not re.match(
                        r"(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\+?=", line):
                    raise Uninterpretable(line[:1])
                continue   # (an assignment of some other name, with an expansion in it: it cannot change the watched ones)
            try:
                words = shlex.split(line)
            except ValueError:
                raise Uninterpretable("quote")
            if words[:1] == ["export"]:
                words = words[1:]
            for w in words:
                m = ASSIGNMENT.match(w)
                if not m:
                    raise Uninterpretable("command")
                values[m[1]] = (values.get(m[1], "") if m[2] else "") + m[3]
    return values


def loopback_host(host):
    return host in ("localhost", "::1") or re.fullmatch(r"127(\.\d{1,3}){3}", host) is not None


@check("assistant.model_local_only", "The local model listens on this computer only",
       "no other address in llama.conf (since v0.60 llama-server listens on its own socket, behind the guard)",
       fix="Take any --host out of EXTRA_ARGS in /etc/osyr/llama.conf (and any HOST other than 127.0.0.1), and restart osyr-llama.")
def _model_host():
    # (since v0.60 the launcher always gives llama-server its unix socket, and the unit allows no other address
    # family; HOST no longer counts there, but an address in it is still reported: EXTRA_ARGS comes after the socket
    # and would win. Who reaches the model is assistant.model_only_via_guard.)
    if slurp("/etc/osyr/llama.conf") is None:
        return UNKNOWN, "no llama.conf"
    try:
        v = launcher_settings()
    except Uninterpretable:
        return FAIL, "a line of the launcher's settings cannot be read as plain settings"
    if not loopback_host(v.get("HOST") or "127.0.0.1") or not loopback_host(v.get("LLAMA_ARG_HOST") or "127.0.0.1"):
        return FAIL, "another address"
    args = v.get("EXTRA_ARGS", "").split()
    for i, a in enumerate(args):
        if a == "--host" or a.startswith("--host="):
            value = a.partition("=")[2] if "=" in a else (args[i + 1] if i + 1 < len(args) else "")
            if not loopback_host(value):
                return FAIL, "another address, in EXTRA_ARGS"
    return PASS, "this computer only"


@check("assistant.permissions_private", "The assistant's saved permissions are private", "the person's, mode 0600 in a closed folder",
       fix="Make the permissions file and its folder the person's, closed to other accounts (0600 and 0700).")
def _permissions():
    folder = os.path.join(config_dir(), "osyr")
    fm = mode_at(os.path.join(folder, "permissions.json"))
    if fm is None:
        return NA, "no permissions saved yet"
    dm = mode_at(folder)
    bad = []
    if fm[1] != person_uid() or (dm and dm[1] != person_uid()):
        bad.append("not the person's")
    if fm[0] & 0o077:
        bad.append(f"file mode {fm[0]:04o}")
    if dm and dm[0] & 0o077:
        bad.append(f"folder mode {dm[0]:04o}")
    return (FAIL, ", ".join(bad)) if bad else (PASS, "private")


@check("assistant.secret_places_private", "Folders with keys and OSYR's records are private", "each existing one mode 0700",
       fix="Close each folder named to other accounts (mode 0700).")
def _secret_places():
    from . import zones
    bad, seen = [], 0
    for rel in zones.HIDDEN_DIRS:
        m = mode_at(os.path.join(home(), rel))
        if m is None:
            continue
        seen += 1
        if m[0] != 0o700:
            bad.append(f"{rel} {m[0]:04o}")
    if bad:
        return FAIL, f"{len(bad)} of {seen} not 0700: " + ", ".join(bad[:4]) + (" ..." if len(bad) > 4 else "")
    return PASS, f"{seen} folder(s), all 0700" if seen else "none exist yet"


# --- people (v0.60: several people on one computer) ------------------------------------------------------------------
# What these read: the account files, the homes' own modes, /proc and /sys, and, for the encrypted homes, one answer of
# the key helper (osyr-homekey status, root only). An administrator (the caller is in `wheel`, or is root itself) is
# counted over every person; an ordinary person over their own row only. No finding ever names a person (2.7).

class NotHere(Exception):
    """The check does not apply to this machine (the text is what `found` says): the answer is `na`."""


HELPER = None        # a test gives the stand-in of osyr-homekey (tests/doubles/homekey_fake.py); None: the real one
HELPER_ENV = None    # and the environment that stand-in needs
PERSON_UIDS = None   # a test: {name: uid} the files of a made-up tree are owned by (nobody can chown there)
_ROWS = []           # the answer of the helper, read once in a run


def passwd_group():
    return P("/etc/passwd"), P("/etc/group")


def people_table():
    """[(name, uid)] of every person on the computer, from the account files."""
    return mu.people(*passwd_group())


def caller_name():
    """The person the run is for: the one who ran sudo, or the one running; None for root itself (and, in a made-up
    tree, when OSYR_SEC_USER names nobody)."""
    s = sudo_user()
    if s:
        return s.pw_name
    if root():
        return os.environ.get("OSYR_SEC_USER") or None
    if os.geteuid() == 0:
        return None
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return None


def sees_all():
    """True for an administrator and for root itself: they may be told which person a finding is about."""
    name = caller_name()
    return name is None or name in mu.admins(*passwd_group())


def multi():
    """The people this run may see, [(name, uid)]; NotHere when the computer has no people table (not a v0.60 system).
    An ordinary person gets only themselves."""
    every = people_table()
    if not every:
        raise NotHere("no people on this computer")
    if sees_all():
        return every
    return [p for p in every if p[0] == caller_name()]


def homekey_answer():
    """The answer of `osyr-homekey status`, as the helper's dict. The helper is root's: as an ordinary person it is
    Unreadable (needs sudo), unless a sudo rule lets the person ask. In a made-up tree the answer is the file
    <prefix>/homekey-status.json (as commands.json is for the programs), and without one the check does not apply."""
    if root() and HELPER is None:
        try:
            with open(os.path.join(root(), "homekey-status.json")) as f:
                return json.load(f)
        except FileNotFoundError:
            raise NotHere("no home-key answer in a made-up tree")
        except (OSError, ValueError):
            raise Unreadable("the home-key answer could not be read")
    try:
        res, _ = mu.call_helper("status", helper=HELPER, sudo=not root() and os.geteuid() != 0,
                                env=HELPER_ENV or {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}, timeout=30)
    except (OSError, ValueError) as e:
        raise Unreadable(type(e).__name__)
    return res


def homekey_rows(visible):
    """{name: row} of the helper's answer for the people in `visible` (the rows of people this run may not see are
    dropped before any check looks at them)."""
    if not _ROWS:
        res = homekey_answer()
        if not isinstance(res, dict) or not res.get("ok") or not isinstance(res.get("people"), list):
            code = res.get("code") if isinstance(res, dict) else None
            raise Unreadable("needs sudo" if code in (None, "IO") else "the home-key helper answered " + str(code))
        _ROWS.append([r for r in res["people"] if isinstance(r, dict)])
    mine = {n for n, _ in visible}
    return {r.get("user"): r for r in _ROWS[0] if r.get("user") in mine}


def encrypted_homes():
    """(visible people, rows) for the checks of the encrypted homes; NotHere on the USB stick (plain home, no key file)."""
    visible = multi()
    if install_record() is None:
        raise NotHere("no install record (running from the USB stick)")
    return visible, homekey_rows(visible)


def logged_in():
    """The people with a session (osyr-getty's list), or None when the list is not there."""
    text = slurp(mu.LOGIN_USERS)
    return None if text is None else set(text.split())


def home_owner(name, uid):
    if PERSON_UIDS and name in PERSON_UIDS:
        return PERSON_UIDS[name]
    return os.stat(root()).st_uid if root() else uid


@check("login.people_homes_encrypted", "Each person's home folder encrypted with its own key",
       "every home has an encryption policy that matches its key file",
       fix="A home is not encrypted, or its policy does not match its key file. That person should not use the computer "
           "until an administrator has removed the person and added them again in the people settings.")
def _people_homes_encrypted():
    visible, rows = encrypted_homes()
    bad = [n for n, _ in visible if not (rows.get(n) or {}).get("encrypted") or not (rows.get(n) or {}).get("policy_ok")]
    if bad:
        return FAIL, f"{len(bad)} of {len(visible)} not encrypted, or with a policy that does not match"
    return PASS, f"{len(visible)} of {len(visible)}"


@check("login.people_recovery", "Each person has a recovery phrase", "a recovery protector in every key file",
       fix="The person makes a new recovery phrase in their settings (the old one stops working), and keeps it somewhere safe.")
def _people_recovery():
    visible, rows = encrypted_homes()
    bad = [n for n, _ in visible if "recovery" not in ((rows.get(n) or {}).get("protectors") or [])]
    if bad:
        return FAIL, f"{len(bad)} of {len(visible)} without a recovery phrase"
    return PASS, f"{len(visible)} of {len(visible)}"


@check("login.people_homes_private", "Every home folder closed to other accounts and owned by its person",
       "each home mode 0700, its person's",
       fix="Close each home to other accounts (mode 0700) and give it back to its person; the login does it at each start.")
def _people_homes_private():
    visible = multi()
    bad, gone = 0, 0
    for name, uid in visible:
        m = mode_at(P("/home/" + name))
        if m is None:
            gone += 1
        elif m[0] != 0o700 or m[1] != home_owner(name, uid):
            bad += 1
    if bad:
        return FAIL, f"{bad} of {len(visible)} not mode 0700 and their person's"
    if gone:
        return UNKNOWN, f"{gone} of {len(visible)} home folder(s) not found"
    return PASS, f"{len(visible)} of {len(visible)}"


@check("login.no_linger", "No person's programs left running after they log out", "no lingering person",
       fix="Remove the person's file in /var/lib/systemd/linger (the next start does it too).")
def _no_linger():
    visible = multi()
    there = set(listdir(mu.LINGER) or [])
    bad = [n for n, _ in visible if n in there]
    return (FAIL, f"{len(bad)} lingering") if bad else (PASS, "none")


@check("login.no_password_ageing", "No expiry on the people's passwords or accounts",
       "no maximum age, no inactivity limit, no account expiry",
       fix="Clear the password and account expiry of each person: the home key does not change with the password's age.")
def _no_ageing():
    visible = multi()
    text = slurp("/etc/shadow") if os.path.exists(P("/etc/shadow")) else None
    if text is None:
        raise Unreadable("needs sudo")
    mine = {n for n, _ in visible}
    bad = []
    for line in text.splitlines():
        f = line.split(":")
        if f[0] in mine and len(f) > 7 and (f[4] not in ("", "99999") or f[6] != "" or f[7] != ""):
            bad.append(f[0])
    return (FAIL, f"{len(bad)} with ageing") if bad else (PASS, "none")


@check("login.no_stale_keys", "No key left loaded for a person who has logged out", "keys loaded only for logged-in people",
       fix="The key is removed by a timer every few minutes; if it stays, restart the computer.")
def _no_stale_keys():
    visible, rows = encrypted_homes()
    loaded = [n for n, _ in visible if (rows.get(n) or {}).get("key_loaded")]
    if not loaded:
        return PASS, "none loaded"
    now = logged_in()
    if now is None:
        return UNKNOWN, "the list of logged-in people is not there"
    bad = [n for n in loaded if n not in now]
    return (FAIL, f"{len(bad)} loaded after logout") if bad else (PASS, f"{len(loaded)} loaded, all logged in")


@check("login.no_busy_homes", "No home folder held open after its person logged out", "no busy home of a logged-out person",
       fix="Something still uses a logged-out person's home, so its key stays: restart, or end the program.")
def _no_busy_homes():
    visible, rows = encrypted_homes()
    busy = [n for n, _ in visible if (rows.get(n) or {}).get("busy")]
    if not busy:
        return PASS, "none busy"
    now = logged_in()
    if now is None:
        return UNKNOWN, "the list of logged-in people is not there"
    bad = [n for n in busy if n not in now]
    return (FAIL, f"{len(bad)} busy after logout") if bad else (PASS, f"{len(busy)} busy, all logged in")


def pam_lines(name):
    """[(type, control, module, args)] of a PAM file, or None if there is none."""
    text = slurp("/etc/pam.d/" + name)
    if text is None:
        return None
    out = []
    for line in lines_of(text):
        m = re.match(r"-?(\w+)\s+(\[[^\]]*\]|\S+)\s+(\S+)\s*(.*)$", line)
        if m:
            out.append((m[1], m[2], os.path.basename(m[3]), m[4].split()))
    return out


def password_deny_problem(lines):
    """None when the file's `password` stack sends every person to pam_deny before pam_unix, else a few words."""
    pw = [l for l in lines if l[0] == "password"]
    unix = next((i for i, l in enumerate(pw) if l[2] == "pam_unix.so"), None)
    if unix is None:
        return None   # (no password change through this service at all)
    for i, (_, control, module, args) in enumerate(pw[:unix]):
        if module == "pam_succeed_if.so" and "ingroup" in args and mu.GROUP in args:
            flags = control.strip("[]").split()
            nxt = pw[i + 1] if i + 1 < len(pw) else None
            if "success=ignore" in flags and "default=1" in flags and nxt and nxt[2] == "pam_deny.so" \
                    and i + 1 < unix and (nxt[1] in ("required", "requisite") or "die" in nxt[1]):
                return None
    return "people may change their password here"


@check("login.pam_password_deny", "Nothing but OSYR's own program changes a person's password",
       "pam_deny for the people in the password stack of login, greetd and passwd",
       fix="Put the pam_succeed_if (ingroup osyr-people) and pam_deny lines back before pam_unix in the password section "
           "of /etc/pam.d/login, greetd and passwd.")
def _pam_password_deny():
    multi()
    bad = []
    for name in ("login", "greetd", "passwd"):
        lines = pam_lines(name)
        if lines is None:
            if name != "passwd":
                bad.append(name)
        elif password_deny_problem(lines):
            bad.append(name)
    return (FAIL, "not in " + ", ".join(bad)) if bad else (PASS, "login, greetd and passwd")


def line_index(lines, kind, module, word=None):
    for i, (t, _, m, args) in enumerate(lines):
        if t == kind and m == module and (word is None or word in args):
            return i
    return None


def homekey_pam_problems(name):
    lines = pam_lines(name)
    if lines is None:
        return [f"{name} missing"]
    out = []
    succ = line_index(lines, "auth", "pam_faillock.so", "authsucc")
    stash = line_index(lines, "auth", "pam_osyr_home.so", "stash")
    if stash is None or succ is None or stash < succ:
        out.append(f"{name}: stash not after authsucc")
    unix = line_index(lines, "account", "pam_unix.so")
    chk = line_index(lines, "account", "pam_osyr_home.so", "check")
    if chk is None or unix is None or chk < unix:
        out.append(f"{name}: check not after pam_unix")
    sysd = line_index(lines, "session", "pam_systemd.so")
    opn = line_index(lines, "session", "pam_osyr_home.so", "open")
    if opn is None or sysd is None or opn < sysd:
        out.append(f"{name}: open not after pam_systemd")
    return out


@check("login.pam_homekey_placement", "The home-key lines in the login in the right place",
       "after faillock authsucc, pam_unix and pam_systemd in login and greetd; none in sudo",
       fix="Restore /etc/pam.d/login and greetd from the system, and take pam_osyr_home out of /etc/pam.d/sudo.")
def _pam_homekey():
    multi()
    bad = homekey_pam_problems("login") + homekey_pam_problems("greetd")
    sudo = pam_lines("sudo")
    if sudo and any(m == "pam_osyr_home.so" for _, _, m, _ in sudo):
        bad.append("sudo has the module")
    return (FAIL, "; ".join(bad)) if bad else (PASS, "login and greetd in order, none in sudo")


@check("login.people_device_groups", "No person in the audio, video or journal groups", "none",
       fix="Take the people out of those groups: devices go to the person at the screen by logind's uaccess.")
def _device_groups():
    visible = multi()
    mine = {n for n, _ in visible}
    bad = set()
    # On the USB stick (no install record) its one person keeps the journal group: nobody else uses that computer,
    # and osyr-diag and the kernel log's hint read the system journal as that person. Installed: nobody.
    groups = ("audio", "video") if install_record() is None else ("audio", "video", "systemd-journal")
    for line in lines_of(slurp("/etc/group")):
        f = line.split(":")
        if len(f) > 3 and f[0] in groups:
            bad |= mine & {n for n in f[3].split(",") if n}
    return (FAIL, f"{len(bad)} in them") if bad else (PASS, "none")


@check("admin.admins_are_people", "Administrators are people, and there is at least one",
       "every member of wheel is a person; at least one person is a member",
       fix="Make a person an administrator in the people settings, and take any account that is not a person out of wheel.")
def _admins_are_people():
    multi()
    every = {n for n, _ in people_table()}
    wheel = set()
    for line in lines_of(slurp("/etc/group")):
        f = line.split(":")
        if len(f) > 3 and f[0] == mu.ADMIN_GROUP:
            wheel |= {n for n in f[3].split(",") if n}
    # (root is in wheel in every image: Buildroot's group file puts it there. It has every right already and is locked:
    # its membership makes no one an administrator, so it is not counted either way)
    wheel.discard("root")
    outsiders = wheel - every
    if outsiders:
        return FAIL, f"{len(outsiders)} member(s) of wheel are not people"
    if not wheel:
        return FAIL, "no administrator"
    return PASS, f"{len(wheel)} administrator(s)"


@check("admin.passwd_not_setuid", "The password program has no extra rights", "/usr/bin/passwd without setuid or setgid",
       fix="Restore /usr/bin/passwd from the system: it is OSYR's program, which asks the home-key helper and has no setuid.")
def _passwd_plain():
    multi()
    m = mode_at(P("/usr/bin/passwd"))
    if m is None:
        return UNKNOWN, "no /usr/bin/passwd"
    return (FAIL, f"mode {m[0]:04o}") if m[0] & 0o6000 else (PASS, f"mode {m[0]:04o}")


# --- boot and the model: what could leak a key -----------------------------------------------------------------------

@check("boot.no_disk_swap", "Memory never written to the disk (no swap, no hibernation)",
       "only zram swap without write-back; no resume= on the kernel line",
       fix="Remove the swap partition or file and any resume= from the kernel line: memory can hold the home keys.")
def _no_disk_swap():
    text = slurp("/proc/swaps")
    if text is None:
        return NA, "not present"
    bad = []
    for line in text.splitlines()[1:]:
        f = line.split()
        if f and not os.path.basename(f[0]).startswith("zram"):
            bad.append("disk swap")
    back = slurp("/sys/block/zram0/backing_dev")
    if back is not None and back.strip() not in ("", "none"):
        bad.append("zram write-back")
    cmdline = slurp("/proc/cmdline") or ""
    if any(w == "resume" or w.startswith("resume=") or w.startswith("resume_offset=") for w in cmdline.split()):
        bad.append("hibernation (resume=)")
    return (FAIL, ", ".join(sorted(set(bad)))) if bad else (PASS, "zram only, no hibernation")


@check("boot.aes_ni_in_use", "The disk and home encryption use the processor's AES instructions",
       "xts-aes-aesni (or vaes) in /proc/crypto",
       fix="The kernel does not use hardware AES: check that the aesni_intel driver is built in. Without it encryption is slow.")
def _aes_ni():
    text = slurp("/proc/crypto")
    if text is None:
        return NA, "not present"
    found = re.search(r"^driver\s*:\s*xts-aes-(aesni|vaes)\S*", text, re.M)
    return (PASS, found[0].split(":")[1].strip()) if found else (FAIL, "no hardware xts-aes driver")


@check("boot.kdf_measured", "The password-hashing cost measured on the slowest laptop", "argon2id memory measured, not a placeholder",
       fix="Measure argon2id on the AMD A8 laptop (about 2 seconds) and set the memory and KDF_MEASURED in osyr/multiuser.py.")
def _kdf_measured():
    multi()
    if mu.KDF_MEASURED:
        return PASS, f"measured ({mu.KDF_M_KIB // 1024} MiB)"
    return FAIL, f"a placeholder ({mu.KDF_M_KIB // 1024} MiB), not measured yet"


GUARD_PROGRAM = "/usr/lib/osyr/osyr-llama-guard"
GUARD_PORTS = (8083, 8085, 8086)   # the model's old TCP ports: only a service account may hold them (the guard)
SLOT_DIRS = ("/var/cache/private/osyr-llama/slots", "/var/cache/osyr-llama/slots")


def tcp_owners(ports):
    """[(port, uid)] of the sockets waiting on any of `ports`, loopback or not."""
    out = []
    for name in ("tcp", "tcp6"):
        text = slurp("/proc/net/" + name)
        if text is None:
            raise Unreadable(f"/proc/net/{name} not present")
        for line in text.splitlines()[1:]:
            f = line.split()
            if len(f) > 7 and f[3] == "0A":
                port = int(f[1].partition(":")[2], 16)
                if port in ports:
                    out.append((port, int(f[7])))
    return out


@check("assistant.model_only_via_guard", "The model is reached only through its guard",
       "the guard's socket in place, the model's own folder closed, no person's program on the model's ports",
       fix="Restart osyr-llama-guard; the model's folder /run/osyr-llama must be closed to everyone but the guard.")
def _model_guard():
    if not os.path.exists(P(GUARD_PROGRAM)):
        return NA, "no model guard on this system (an older version)"
    bad = []
    try:
        if not stat.S_ISSOCK(os.lstat(P(mu.GUARD_SOCKET)).st_mode):
            bad.append("the guard's socket is not a socket")
    except FileNotFoundError:
        bad.append("the guard's socket is missing")
    except PermissionError:
        raise Unreadable("needs sudo")
    m = mode_at(os.path.dirname(P(mu.LLAMA_SOCKET)))
    if m is not None and m[0] & 0o007:
        bad.append("the model's folder is open to others")
    if any(mu.FIRST_UID <= uid <= mu.LAST_UID for _, uid in tcp_owners(GUARD_PORTS)):
        bad.append("a person's program listens on a model port")
    return (FAIL, "; ".join(bad)) if bad else (PASS, "guard in place, model closed")


@check("assistant.slot_cache_empty", "No saved model state with more than one person", "no saved slot file when there are 2 or more people",
       fix="Delete the saved slots (*.bin in the model's cache): with several people they could carry one person's prompt to another.")
def _slot_cache():
    n = len(people_table())
    if n < 2:
        return NA, "one person or none: saving is allowed"
    files = []
    for d in SLOT_DIRS:
        files += [x for x in listdir(d) or [] if x.endswith(".bin")]
    return (FAIL, f"{len(files)} saved file(s)") if files else (PASS, "empty")


# --- running them ---------------------------------------------------------------------------------------------------

def category_ids():
    return [c for c, _ in CATEGORIES]


def plan_label(plan):
    """A check's plan section as the output says it. A bare "5.4" was read by the assistant as a version ("planned for
    version 5.4", the laptop on v0.59.0, 14 Dec 2026): it is a section of docs/SECURITY-PLAN.md, and says so."""
    return None if plan is None else f"section {plan} of OSYR's security plan (not a version number)"


def describe(c):
    """A check without anything read: what `osyr security list` shows."""
    return {"id": c.id, "category": c.category, "title": c.title, "expected": c.expected, "ships": c.ships,
            "plan": plan_label(c.plan), "fix": c.fix}


def run(category=None):
    """([{id, category, title, state, expected, found, plan, fix}], [(id, exception class)]): every check, or
    one category's. A probe that raises is `unknown` with the exception's class name."""
    results, errors = [], []
    del _ROWS[:]
    for c in CHECKS:
        if category and c.category != category:
            continue
        try:
            state, found = c.probe()
            if state not in (PASS, FAIL, UNKNOWN, NA):
                raise ValueError("bad state")
        except Unreadable as e:
            state, found = UNKNOWN, str(e) or "unreadable"
        except NotHere as e:
            state, found = NA, str(e)
        except Exception as e:   # (never raised out: the other checks still run, and the trace says which one)
            state, found = UNKNOWN, f"error: {type(e).__name__}"
            errors.append((c.id, type(e).__name__))
        results.append({"id": c.id, "category": c.category, "title": c.title, "state": state, "expected": c.expected,
                        "found": found, "plan": plan_label(c.plan), "fix": c.fix})
    return results, errors
