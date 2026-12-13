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
names of system files and settings only.
"""
import glob
import json
import os
import pwd
import re
import stat
import subprocess
from contextlib import contextmanager

from . import factorypw, net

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
    s = sudo_user()
    if s:
        return s.pw_dir
    return P(os.path.expanduser("~"))


def config_dir():
    """The folder of the person's settings, as osyr/shell.py and osyr/idle.py find it."""
    base = None if (root() or sudo_user()) else os.environ.get("XDG_CONFIG_HOME")
    return base or os.path.join(home(), ".config")


@contextmanager
def config_env():
    """XDG_CONFIG_HOME pointing at the person's folder, for the readers that other modules already have."""
    old = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = config_dir()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = old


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


BAD_BOOT_WORDS = re.compile(r"^(init=|rd\.break(=|$)|systemd\.unit=(rescue|emergency)|single$)")


@check("boot.cmdline_clean", "No way around the login at boot", "none of init=, rd.break, rescue, emergency, single",
       fix="This start used kernel options that skip the system's normal start. Restart without them.")
def _cmdline():
    text = slurp("/proc/cmdline")
    if text is None:
        return UNKNOWN, "not present"
    bad = [w.split("=")[0] + ("=" if "=" in w else "") for w in text.split() if BAD_BOOT_WORDS.match(w)]
    return (FAIL, ", ".join(bad)) if bad else (PASS, "clean")


# --- kernel -------------------------------------------------------------------------------------------------------

def sysctl_fix(setting, value):
    return f"Set {setting} to {value} in /etc/sysctl.d."


@check("kernel.kptr_restrict", "Kernel addresses hidden", ">= 1", ships=False, plan="4.2",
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


@check("kernel.kexec_disabled", "No loading of another kernel", "1 (or not built)", ships=False, plan="4.2",
       fix=sysctl_fix("kernel.kexec_load_disabled", 1))
def _kexec():
    return exactly("kernel.kexec_load_disabled", 1, nonexistent=(PASS, "not built"))


@check("kernel.perf_paranoid", "Performance counters closed to users", ">= 2",
       fix=sysctl_fix("kernel.perf_event_paranoid", 2))
def _perf():
    return at_least("kernel.perf_event_paranoid", 2)


@check("kernel.sysrq", "Magic SysRq key off", "0", ships=False, plan="4.2", fix=sysctl_fix("kernel.sysrq", 0))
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
       ships=False, plan="4.2", fix="Set fs.protected_fifos and fs.protected_regular to 2 in /etc/sysctl.d.")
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
    return (PASS if blocked == "blocked" else FAIL), ("drop" if blocked == "blocked" else "accept")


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
       ships=False, plan="4.2",
       fix="Set accept_redirects (IPv4 and IPv6) and send_redirects to 0 in /etc/sysctl.d.")
def _redirects():
    return all_zero(["net.ipv4.conf.all.accept_redirects", "net.ipv6.conf.all.accept_redirects",
                     "net.ipv4.conf.all.send_redirects"])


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


def pam_has(name, word):
    return any(word in line for line in lines_of(slurp("/etc/pam.d/" + name)))


@check("login.lockout", "Lock after wrong passwords", "pam_faillock in login and greetd, with a deny",
       fix="Put pam_faillock back in /etc/pam.d/login and greetd, and a deny line in /etc/security/faillock.conf.")
def _lockout():
    missing = []
    for name in ("login", "greetd"):
        if slurp("/etc/pam.d/" + name) is None:
            missing.append(name)
        elif not pam_has(name, "pam_faillock"):
            missing.append(name)
    conf = slurp("/etc/security/faillock.conf")
    deny = None if conf is None else kv(conf).get("deny")
    if deny is None:
        missing.append("faillock.conf deny")
    elif not deny.isdigit() or int(deny) < 1:
        missing.append("faillock.conf deny")
    return (FAIL, "missing in " + ", ".join(missing)) if missing else (PASS, f"deny after {deny}")


@check("login.no_empty_password", "No empty passwords accepted", "no nullok in /etc/pam.d",
       fix="Take the word nullok out of the files of /etc/pam.d that have it.")
def _nullok():
    names = listdir("/etc/pam.d")
    if names is None:
        return UNKNOWN, "no /etc/pam.d"
    bad = [n for n in names if re.search(r"\bnullok", " ".join(lines_of(slurp("/etc/pam.d/" + n))))]
    return (FAIL, "nullok in " + ", ".join(bad)) if bad else (PASS, "none")


def effective_sshd(path):
    """({keyword: first value}, stopped) of an sshd_config: the first value of a keyword is the one in force,
    Include lines are read in place, and the global part ends at the first Match."""
    out = {}
    for line in lines_of(slurp(path)):
        m = re.match(r"([A-Za-z]+)\s*[=\s]\s*(.*)$", line)
        if not m:
            continue
        word, rest = m[1].lower(), m[2].strip()
        if word == "match":
            return out, True
        if word == "include":
            for pattern in rest.split():
                pattern = pattern if pattern.startswith("/") else os.path.join("/etc/ssh", pattern)
                for sub in sorted(glob.glob(P(pattern))):
                    got, stop = effective_sshd(sub[len(root()):] if root() else sub)
                    for k, v in got.items():
                        out.setdefault(k, v)
                    if stop:
                        return out, True
            continue
        out.setdefault(word, rest.strip('"'))
    return out, False


@check("login.ssh", "SSH off, or only with keys and no root", "off; or PasswordAuthentication no and PermitRootLogin no",
       fix="Turn SSH off, or set PasswordAuthentication no and PermitRootLogin no in /etc/ssh/sshd_config.")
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
    cfg, _ = effective_sshd("/etc/ssh/sshd_config")
    bad = []
    if cfg.get("passwordauthentication", "yes").lower() != "no":
        bad.append("password login on")
    if cfg.get("permitrootlogin", "prohibit-password").lower() != "no":
        bad.append("root login not refused")
    return (FAIL, "on, " + ", ".join(bad)) if bad else (PASS, "on, keys only, no root")


@check("login.screen_lock", "Screen locks by itself", "lock after some minutes",
       fix="Turn the automatic screen lock on in the lock settings: the screen should lock after a few minutes without use.")
def _screen_lock():
    from . import idle
    with config_env():
        minutes = idle.settings()["lock_minutes"]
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

def sudoers_texts():
    """The text of /etc/sudoers and of /etc/sudoers.d, in the order sudo reads them."""
    texts = []
    main = slurp("/etc/sudoers")
    if main is None:
        raise Unreadable("no /etc/sudoers")
    texts.append(main)
    for n in listdir("/etc/sudoers.d") or []:
        if "." in n or n.endswith("~"):
            continue
        t = slurp("/etc/sudoers.d/" + n)
        if t is not None:
            texts.append(t)
    return texts


def split_top(text):
    """Comma-separated items, not splitting inside quotes or after a backslash."""
    return [m.group(0).strip() for m in re.finditer(r'(?:\\.|"[^"]*"|[^,\\"])+', text) if m.group(0).strip()]


def sudo_defaults(texts):
    """{name: value} of the unqualified Defaults lines, in order: the last word on each name."""
    state = {}
    for text in texts:
        for line in lines_of(text):
            m = re.match(r"Defaults\s+(.*)$", line)
            if not m:
                continue
            for item in split_top(m[1]):
                neg = item.startswith("!")
                name, sep, value = item.lstrip("!").partition("=")
                name = name.strip().rstrip("+-")
                state[name] = False if neg else (value.strip().strip('"') if sep else True)
    return state


@check("admin.sudo_defaults", "sudo's own settings fixed", "env_reset, use_pty, timestamp_type=tty, secure_path, timeout <= 5",
       fix="Restore /etc/sudoers.d/00-osyr-defaults, and remove any later line that changes these settings.")
def _sudo_defaults():
    d = sudo_defaults(sudoers_texts())
    bad = []
    if d.get("env_reset") is not True:
        bad.append("env_reset")
    if d.get("use_pty") is not True:
        bad.append("use_pty")
    if d.get("timestamp_type") != "tty":
        bad.append("timestamp_type")
    if not isinstance(d.get("secure_path"), str) or not d.get("secure_path"):
        bad.append("secure_path")
    try:
        t = float(d.get("timestamp_timeout"))
        if not 0 <= t <= 5:
            bad.append("timestamp_timeout")
    except (TypeError, ValueError):
        bad.append("timestamp_timeout")
    return (FAIL, "not as expected: " + ", ".join(bad)) if bad else (PASS, "as expected")


# What the image lets run as root without a password (who | as whom | command), from the files of
# /etc/sudoers.d/zz-osyr-*. tests/secstatus_cases.py compares this with those files, one by one.
NOPASSWD_SHIPPED = frozenset({
    "osyr|root|/usr/lib/osyr/osyr-crontab",
    "osyr|root|/usr/lib/osyr/osyr-automount eject *",
    "osyr|root|/usr/sbin/nft list ruleset",
    "osyr|root|/usr/bin/systemctl suspend",
    "osyr|root|/usr/lib/osyr/osyr-settings-root timezone *",
    "osyr|root|/usr/lib/osyr/osyr-settings-root lid *",
    "osyr|root|/usr/lib/osyr/osyr-settings-root power *",
    "osyr|root|/usr/lib/osyr/osyr-settings-root llama-threads *",
    "osyr|root|/usr/lib/osyr/osyr-settings-root background *",
    "osyr|root|/usr/lib/osyr/osyr-settings-root login-look *",
    "osyr|root|/usr/lib/osyr/osyr-share-port open *",
    "osyr|root|/usr/lib/osyr/osyr-share-port close *",
})

TAGS = re.compile(r"^(?:(NOPASSWD|PASSWD|SETENV|NOSETENV|EXEC|NOEXEC|LOG_INPUT|NOLOG_INPUT|LOG_OUTPUT|NOLOG_OUTPUT"
                  r"|MAIL|NOMAIL|FOLLOW|NOFOLLOW|INTERCEPT|NOINTERCEPT)\s*:\s*)")


def passwordless(texts):
    """The set of 'who|as whom|command' that sudoers lets run without a password."""
    found = set()
    for text in texts:
        for line in lines_of(text):
            if re.match(r"(Defaults|\w+_Alias|@include|#include)", line):
                continue
            m = re.match(r"(\S+)\s+\S+\s*=\s*(.*)$", line)
            if not m:
                continue
            who, nopass, runas = m[1], False, "root"
            for item in split_top(m[2]):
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
       fix="Remove any sudoers rule that gives NOPASSWD beyond the ones OSYR ships.")
def _passwordless():
    got = passwordless(sudoers_texts())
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

@check("assistant.model_local_only", "The local model listens on this computer only", "HOST=127.0.0.1",
       fix="Set HOST=127.0.0.1 in /etc/osyr/llama.conf and restart osyr-llama.")
def _model_host():
    text = slurp("/etc/osyr/llama.conf")
    if text is None:
        return UNKNOWN, "no llama.conf"
    host = kv(text).get("HOST", "127.0.0.1")
    return (PASS if host == "127.0.0.1" else FAIL), ("127.0.0.1" if host == "127.0.0.1" else "another address")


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


# --- running them ---------------------------------------------------------------------------------------------------

def category_ids():
    return [c for c, _ in CATEGORIES]


def describe(c):
    """A check without anything read: what `osyr security list` shows."""
    return {"id": c.id, "category": c.category, "title": c.title, "expected": c.expected, "ships": c.ships,
            "plan": c.plan, "fix": c.fix}


def run(category=None):
    """([{id, category, title, state, expected, found, plan, fix}], [(id, exception class)]): every check, or
    one category's. A probe that raises is `unknown` with the exception's class name."""
    results, errors = [], []
    for c in CHECKS:
        if category and c.category != category:
            continue
        try:
            state, found = c.probe()
            if state not in (PASS, FAIL, UNKNOWN, NA):
                raise ValueError("bad state")
        except Unreadable as e:
            state, found = UNKNOWN, str(e) or "unreadable"
        except Exception as e:   # (never raised out: the other checks still run, and the trace says which one)
            state, found = UNKNOWN, f"error: {type(e).__name__}"
            errors.append((c.id, type(e).__name__))
        results.append({"id": c.id, "category": c.category, "title": c.title, "state": state, "expected": c.expected,
                        "found": found, "plan": c.plan, "fix": c.fix})
    return results, errors
