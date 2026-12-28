"""osyr shellguard — classifies a shell command the agent asks for.

Design in docs/SHELL-DESIGN.md. Used by the shell tool of osyr-chat.

classify(command, cwd, home, said=None) returns a dict ('said': the words the person
typed in this conversation, as words() gives them):
  class   "pass"     only reads: run without asking
          "confirm"  changes something, or cannot be analysed: ask the user
          "block"    never run it
  code    for a block: BLOCKED (dangerous), INTERACTIVE (needs a keyboard),
          USE_OSYR_TOOL (osyr commands go through the osyr tool), USER_ONLY
          (osyr-diag: the user sends a report, with /report in the chat) or
          TOO_WIDE (it would read a whole folder that has a hidden place in it:
          the same search on a narrower folder is fine)
  reason  one line in English, for the model and for the dim line the user sees
  hint    for a block, what the model should do instead, when the classifier
          knows better than the chat's general hint for that code; else None
  reads   files of the user's folder whose content would reach the model (the
          chat asks before sending them to a remote provider)
  root    True when some part of it runs with sudo
  login   files it would write that are read at every login (zones.LOGIN): the
          chat says so above its question
  sends   names it would send to the network that the person did not type: the
          chat shows them above its question

rule(command, cwd, home) gives the permission a "yes, always" would save for a
command, or None when it must ask every time.

effect(command, cwd, home) gives one plain line for the question of a heavy
command ("This deletes 214 files (1.2 GB) in ~/Downloads"), or None.

It guards against the model's mistakes; it is not a security boundary. A list of
patterns can be dodged: the shell runs as the user, root needs sudo and the
user's password, and the base system is A/B. Anything it does not understand
is "confirm", never "pass".
"""
import collections
import fnmatch
import functools
import glob
import ipaddress
import itertools
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import time

from . import zones

PASS, CONFIRM, BLOCK = "pass", "confirm", "block"
ORDER = {PASS: 0, CONFIRM: 1, BLOCK: 2}

# --- Zones of the file system ------------------------------------------------------------
# user: the person's files and removable media (changes ask)
# config: system configuration and state (single files ask; whole trees are blocked)
# base: the system itself (changes are blocked)
USER_ROOTS = ("/tmp", "/var/tmp", "/run/media", "/mnt", "/media")
CONFIG_ROOTS = ("/etc", "/var", "/proc", "/sys", "/run", "/srv", "/home")
# The places that are hidden, read at login or part of the system: one list for the whole
# of OSYR, in osyr/zones.py
PROTECTED, SECRET = zones.SYSTEM, zones.SECRET
READS_HIDDEN = {"keys": "it reads a file that holds passwords or keys; they must not end up in the conversation",
                "own": "it reads what OSYR keeps for itself (its settings, conversations and records); "
                       "use the osyr commands for those",
                "app": "it reads what an application keeps for itself (the trash and the versions of the notes); "
                       "use the application's tools for those"}
WRITES_HIDDEN = {"keys": "it touches a file that holds passwords or keys",
                 "own": "it changes what OSYR keeps for itself (its settings, conversations and records); "
                        "use the osyr commands for those",
                 "app": "it changes what an application keeps for itself (the trash and the versions of the notes); "
                        "use the application's tools for those"}
SAFE_ENV = re.compile(r"^(LC_[A-Z]+|LANG|LANGUAGE|TZ|COLUMNS|LINES|NO_COLOR|TERM)=")
# The agent's own guard rails and audit trail
OWN = re.compile(r"\.local/state/osyr/(chat|shell|apps|tools)\.log|/usr/(bin/osyr[^/\s]*|lib/osyr)\b|osyr/shellguard")
DISK_DEV = re.compile(r"^/dev/(sd|hd|vd|xvd|nvme|mmcblk|dm-|md|loop|sr|mapper/|disk/|zram)")
HARMLESS_DEV = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/zero", "/dev/urandom", "/dev/random")

RAW_BLOCK = [
    (re.compile(r":\s*\(\s*\)\s*\{[^}]*\|[^}]*&[^}]*\}"), "it is a fork bomb"),
    (re.compile(r"\b(curl|wget|fetch)\b[^;&]*\|\s*(sudo(\s+-\S+)*\s+)?(env\s+)?(ba|z|da|a|k|fi)?sh\b"),
     "it runs code straight from the network; install software with osyr ext or osyr box"),
    (re.compile(r"\b(curl|wget)\b[^;&]*\|\s*(sudo(\s+-\S+)*\s+)?(python[0-9.]*|perl|ruby|node)\b"),
     "it runs code straight from the network; install software with osyr ext or osyr box"),
    (re.compile(r"\b(ba|z|da)?sh\b[^;|&]*(\$\(|`|<\()\s*(curl|wget)\b"),
     "it runs code straight from the network; install software with osyr ext or osyr box"),
    # OSYR's own sockets (a private call's control socket takes hang up, mute and verify): only the osyr commands,
    # which ask the person, talk to them; a socket path inside a script or a socat address is blocked anywhere
    (re.compile(r"(/run/user/\d+|\$\{?XDG_RUNTIME_DIR\}?)/(osyr|falken)/\S*\.sock\b"),
     "it talks to one of OSYR's own control sockets; use the osyr commands (they ask the user when needed)"),
]
# In a command that cannot be analysed, these words are enough to block it
RAW_DISK = re.compile(r"\b(mkfs(\.\w+)?|mke2fs|wipefs|blkdiscard|sgdisk|sfdisk|fdisk|parted)\b|\bdd\b[^;|&]*\bof=/dev/")

SHELLS = {"sh", "bash", "zsh", "dash", "ash", "ksh", "fish", "csh", "tcsh"}
INTERPRETERS = {"python", "python3", "perl", "ruby", "node", "lua", "php"}
WRAPPERS = {"env", "nice", "ionice", "nohup", "time", "command", "builtin", "stdbuf", "setsid", "chrt"}
CONTROL = {"for", "while", "until", "if", "case", "select", "function", "{", "}", "do", "done", "then",
           "fi", "esac", "[[", "!", "coproc"}
UNANALYSABLE_PROGS = {"eval", "exec", "xargs", "parallel", "source", ".", "trap", "watch", "script", "expect",
                      "busybox", "nsenter", "unshare", "chroot", "systemd-run", "at", "batch", "crontab"}
INTERACTIVE = {"vi", "vim", "nvim", "nano", "emacs", "pico", "ed", "top", "htop", "btop", "atop", "iotop",
               "mc", "ranger", "tmux", "screen", "ftp", "sftp", "telnet", "passwd", "chsh", "chfn", "visudo",
               "vipw", "vigr", "alsamixer", "nmtui", "cfdisk", "gdb", "mysql", "psql", "sqlite3", "bc", "dc"}
DISK_PROGS = {"mke2fs", "mkswap", "wipefs", "fdisk", "sfdisk", "parted", "sgdisk", "gdisk", "blkdiscard",
              "mkdosfs", "mkntfs", "pvcreate", "pvremove", "vgremove", "lvremove", "zpool", "badblocks"}
BOOT_PROGS = {"grub-install", "grub-mkconfig", "grub-editenv", "grub-reboot", "grub-set-default", "bootctl",
              "mkinitcpio", "dracut", "kexec", "flashrom", "fwupdmgr", "depmod"}
CLIPBOARD_READERS = {"wl-paste", "xclip", "xsel", "cliphist"}
CLIPBOARD_WRITERS = {"wl-copy"}
SCREEN_CAPTURERS = {"grim", "osyr-screenshot", "wf-recorder", "slurp"}
# The call's own media processes (VIDEO-CALLS-PLAN 7.3): a camera or a share starts only from the person's own press,
# and no picture of a call ever reaches the assistant
CALL_MEDIA = {"osyr-call-capture", "osyr-call-view", "osyr-call-rtc"}
PRIV_PROGS = {"su", "visudo", "vipw", "vigr", "pkexec", "doas", "setcap", "newgrp", "sg"}
# Programs that write the content of some argument to a destination argument
WRITERS = {"cp", "mv", "install", "ln", "rsync", "scp", "tee", "touch", "mkdir", "truncate", "dd", "shred",
           "rm", "rmdir", "unlink", "chmod", "chown", "chgrp", "chattr", "setfacl", "sed", "patch", "tar",
           "unzip", "gzip", "gunzip", "xz", "bzip2", "zstd", "mknod", "mkfifo", "wget", "curl", "git"}
# Programs whose output is the content of the files given
CONTENT_READERS = {"cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "sed", "awk", "sort",
                   "uniq", "cut", "diff", "cmp", "strings", "xxd", "hexdump", "od", "base64", "nl", "tac",
                   "wc", "tr", "column", "fold", "paste", "join", "comm", "zcat", "xzcat", "bzcat", "zless",
                   "jq", "pdftotext"}

# Programs that only read (secrets and zones are checked before). Which of their options pass
# is in OPTIONS, below: a reader passes only with options known to change nothing but what is shown.
READERS = CONTENT_READERS - {"sed", "awk"} | {
    "ls", "dir", "tree", "stat", "file", "du", "df", "free", "uptime", "uname", "arch", "nproc", "id",
    "whoami", "groups", "date", "cal", "pwd", "echo", "printf", "true", "false", "test", "[", "cd", "ps",
    "pgrep", "pidof", "pstree", "lsblk", "lsusb", "lspci", "lscpu", "lsmod", "lsmem", "lsof", "blkid",
    "findmnt", "printenv", "which", "type", "whereis", "realpath", "readlink", "basename", "dirname",
    "md5sum", "sha1sum", "sha256sum", "sha512sum", "cksum", "b2sum", "ss", "netstat", "dig", "nslookup",
    "host", "getent", "w", "who", "last", "lastlog", "users", "locale", "man", "apropos", "whatis", "help",
    "vmstat", "iostat", "mpstat", "sensors", "upower", "acpi", "lslocks", "lsns", "lsipc", "seq",
    "expr", "sleep", "tty", "zipinfo", "getfacl", "lsattr", "namei", "numfmt", "tput",
}


def _o(shorts="", takes="", longs="", files=None, optional=""):
    """One line of OPTIONS. shorts: letters that are flags; takes: letters followed by a value
    ('-k 2' or '-k2'); optional: letters whose value, if any, is stuck to them ('-I' or
    '-Iseconds'); longs: long options, with '=' at the end when they take a value;
    files: the most file arguments it may have (None: any number)."""
    return {"shorts": set(shorts) | set(takes) | set(optional), "takes": takes, "stops": takes + optional,
            "longs": set(longs.split()), "files": files}


# Readers that pass with any option: the options of each were read through, in the GNU and
# the BusyBox program, and none of them runs another program or writes a file.
ANY = "any"
OPTIONS = {prog: ANY for prog in (
    "cat head tail grep egrep fgrep cut diff cmp strings od base64 nl tac wc tr column fold paste join comm jq "
    "ls dir stat du df free uptime uname arch nproc id whoami groups cal pwd echo printf true false test [ cd "
    "ps pgrep pidof pstree lsblk lsusb lspci lscpu lsmod lsmem printenv which type whereis realpath readlink "
    "basename dirname md5sum sha1sum sha256sum sha512sum cksum b2sum w who last lastlog users locale help "
    "vmstat iostat mpstat acpi lslocks lsns lsipc seq expr sleep tty zipinfo getfacl lsattr namei numfmt tput "
    "dig nslookup host getent").split()}
# Readers with an option that runs a program, writes a file or never ends: only the options
# listed pass, written out in full (a shortened long option asks). Anything else asks.
OPTIONS.update({
    "sort": _o("bdfgiMhnRrVcCmsuz", "kt", "--reverse --numeric-sort --human-numeric-sort --unique --key= "
               "--field-separator= --ignore-case --version-sort --check --stable --general-numeric-sort "
               "--month-sort --random-sort --ignore-leading-blanks --dictionary-order --merge --zero-terminated"),
    # (a second file is where uniq writes)
    "uniq": _o("cdDiuz", "fsw", "--count --repeated --unique --ignore-case --skip-fields= --skip-chars= "
               "--check-chars= --zero-terminated --all-repeated --group", files=1),
    "xxd": _o("abeEipuC", "cglos", "", files=1),
    "hexdump": _o("bcCdovx", "nsLe", ""),
    "zcat": _o("fvq", "", "--force --verbose --quiet"),
    "xzcat": _o("fvq", "", "--force --verbose --quiet"),
    "bzcat": _o("fvq", "", "--force --verbose --quiet"),
    "rg": _o("ilnvwcFHoNSsxU.", "ABCgtTmje", "--ignore-case --smart-case --case-sensitive --line-number "
             "--files-with-matches --count --fixed-strings --word-regexp --invert-match --hidden --no-ignore "
             "--glob= --type= --max-count= --context= --after-context= --before-context= --files --no-heading "
             "--color= --max-depth= --follow --only-matching --no-messages --regexp="),
    "tree": _o("adfilpsugDhFCNSrtUvx1", "LPI", "--dirsfirst --noreport --charset= --du --prune --filelimit="),
    "file": _o("bhiLkrsz0NnpE", "F", "--brief --mime --mime-type --mime-encoding --dereference --no-dereference"),
    "date": _o("uR", "dr", "--utc --universal --date= --reference= --rfc-email --iso-8601 --iso-8601= --rfc-3339=",
               optional="I"),
    "ss": _o("HOnralomspTiszZNbtuMSdw0xX46V", "fA", "--numeric --resolve --all --listening --options --extended "
             "--memory --processes --threads --info --summary --tcp --udp --ipv4 --ipv6 --raw --unix --packet "
             "--family= --query= --socket= --no-header --oneline --tipc --sctp --mptcp --vsock --xdp"),
    "netstat": _o("rnalptuxeviWsgM46oCZT", "", "--route --numeric --all --listening --programs --tcp --udp "
                  "--unix --extend --interfaces --statistics --groups --wide --timers"),
    "lsof": _o("abCcDdEeFfgiKklLMnNoOPpRsStTuUvVwx", "", ""),
    "blkid": _o("pikD", "ostLUu", "--probe --match-tag= --output= --info --label= --uuid= --match-token="),
    "findmnt": _o("AabCcDdeiJklmnPRrsuUvy", "oOStTMN", "--all --ascii --list --json --noheadings --output= "
                  "--types= --target= --source= --mountpoint= --df --raw --real --pseudo --submounts --tree "
                  "--kernel --fstab --mtab --evaluate --first-only --invert --notruncate --options= --bytes"),
    "sensors": _o("AufjV", "", "--no-adapter --fahrenheit"),
    "upower": _o("de", "i", "--dump --enumerate --show-info="),
    "apropos": _o("aelrw", "s", "--and --exact --long --regex --wildcard --sections="),
    "whatis": _o("lrw", "s", "--long --regex --wildcard --sections="),
    # pagers: with options they can run other programs (asked about before this table is read)
    "less": _o(), "more": _o(), "man": _o(), "zless": _o(),
})
OPTIONS["ag"] = OPTIONS["rg"]
# pdftotext writes a file unless the text is sent to '-'. Its options are whole words.
PDFTOTEXT_FLAGS = {"-layout", "-raw", "-nopgbrk", "-q", "-htmlmeta", "-simple", "-nodiag"}
PDFTOTEXT_TAKES = {"-f", "-l", "-r", "-x", "-y", "-W", "-H", "-enc", "-eol", "-fixed"}
# The readers that are part of bash are not in the table: 'test -v', '[ -v' and 'printf -v'
# make bash evaluate a word a second time, as a calculation, and a calculation can run a
# command. reader_options() has the rule of each.
for _prog in ("echo", "printf", "test", "["):
    del OPTIONS[_prog]
# What test and [ may have that begins with '-': the checks on files, on text and on numbers
# (not -v and -R, which look a variable up by a name bash evaluates)
TEST_WORDS = set("-a -b -c -d -e -f -g -h -k -p -r -s -t -u -w -x -G -L -N -O -S -n -z -o "
                 "-ef -nt -ot -eq -ne -lt -le -gt -ge".split())


def reader_options(prog, words):
    """Why this reader, with these arguments, is not known to only read; None when it is."""
    if prog == "pdftotext":
        files, i = [], 0
        while i < len(words):
            if words[i] in PDFTOTEXT_TAKES:
                i += 1
            elif words[i].startswith("-") and words[i] != "-" and words[i] not in PDFTOTEXT_FLAGS:
                return f"'pdftotext {words[i]}' is not known to only read"
            elif words[i] not in PDFTOTEXT_FLAGS:
                files.append(words[i])
            i += 1
        return None if len(files) == 2 and files[1] == "-" else "pdftotext writes a file unless the text goes to '-'"
    if prog == "echo":
        return None  # (its options are -n, -e and -E; any other word is text that it prints)
    if prog in ("test", "["):
        for a in words:
            if "[" in a:
                return f"'{prog}' with '[' in a word: bash may evaluate that word as a calculation"
            if a.startswith("-") and a not in TEST_WORDS and not re.fullmatch(r"-\d+", a):
                return f"'{prog} {a}' is not known to only read"
        return None
    if prog == "printf":
        # (its only option, -v, sets a variable, and so does %n in the format: both ask.
        # The format is the first word, or the one after '--')
        if words[:1] == ["--"]:
            words = words[1:]
        elif words and words[0].startswith("-") and len(words[0]) > 1:
            return f"'printf {words[0]}' is not known to only read"
        if words and re.search(r"%[^a-zA-Z%]*[hlLjztq]*n", words[0].replace("%%", "")):
            return "'printf' with %n sets a variable"
        return None
    spec = OPTIONS.get(prog) or GIT_LISTS.get(prog[4:]) or _o()  # (no line in the table: no options at all)
    if spec == ANY:
        return None
    files, i = [], 0
    while i < len(words):
        a = words[i]
        if a == "--":
            files += words[i + 1:]
            break
        if a.startswith("--"):
            name, eq, _ = a.partition("=")
            if name + "=" in spec["longs"]:
                i += 0 if eq else 1  # its value is the next word
            elif (name not in spec["longs"] or eq) and name not in ("--help", "--version"):
                return f"'{prog} {name}' is not known to only read"
        elif a.startswith("-") and len(a) > 1:
            letters = leading(a, spec["stops"])
            if not set(letters) <= spec["shorts"]:
                return f"'{prog} {a}' is not known to only read"
            if letters[-1] in spec["takes"] and len(a) == len(letters) + 1:
                i += 1
        else:
            files.append(a)
        i += 1
    if spec["files"] is not None and len(files) > spec["files"]:
        return f"'{prog}' with {len(files)} files writes to the last one"
    return None


def safe_sed(script):
    """Is this sed script one print, delete or quit, or one substitution? Read character by
    character: a script with a second command in it (after ';' or a line break) is not."""
    if re.fullmatch(r"(\d+|\$)?(,(\d+|\$))?[pdq]|/[^/\n;]*/[pd]", script):
        return True
    if len(script) < 4 or script[0] != "s" or script[1] not in "/|#,@":
        return False
    d, parts, i = script[1], 0, 2
    while i < len(script) and parts < 2:
        if script[i] == "\\":
            i += 1
        elif script[i] == "\n":
            return False
        elif script[i] == d:
            parts += 1
        i += 1
    return parts == 2 and re.fullmatch(r"[gIi0-9p]*", script[i:]) is not None


# The systemd tools and their relatives: options that send the question to another machine,
# to another copy of the system or to an address of someone's choice
ELSEWHERE = ("--host", "--machine", "--root", "--image", "--address", "--server", "--directory", "--file")

SYSTEMCTL_READ = {"status", "show", "cat", "list-units", "list-unit-files", "list-timers", "list-sockets",
                  "list-dependencies", "list-jobs", "list-machines", "is-active", "is-enabled", "is-failed",
                  "is-system-running", "get-default", "show-environment", "help"}
SYSTEMCTL_BLOCK = {"isolate", "emergency", "rescue", "kexec", "soft-reboot", "switch-root", "default",
                   "set-default", "mask"}
GIT_READ = {"status", "log", "diff", "show", "blame", "shortlog", "describe", "rev-parse", "ls-files",
            "ls-tree", "cat-file", "grep", "reflog", "whatchanged", "version", "help"}
CTL_READ = {"status", "show", "list", "list-sessions", "list-users", "list-seats", "session-status",
            "user-status", "seat-status", "show-session", "show-user", "list-timezones", "list-locales",
            "list-keymaps", "timesync-status"}
# iwctl is read by the place of its words: 'FAMILY list', or 'FAMILY NAME show' and the like.
# Anywhere else such a word can be a name the line chooses ('station wlan0 connect NAME').
IWCTL_SHOW = ("show", "get-networks", "get-connected-network")


# For these tools the verb is the first word that is not an option nor the value of one, so
# every option has to be known: the ones that stand alone, and the ones that take a value
# (in the next word, or after '='). With any other option the word after it may be a value
# or the verb, and what the option itself does is not known: the command asks.
_SYSTEMD = "--no-pager --no-legend --help --version --legend="
CTL_PLAIN = _o("h", "", "--help --version")
CTL_OPTIONS = {
    "systemctl": _o("alqrh", "nptoP", _SYSTEMD + " --user --system --all --full --quiet --plain --failed --value "
                    "--recursive --reverse --after --before --with-dependencies --show-types --no-ask-password "
                    "--type= --state= --property= --lines= --output="),
    "loginctl": _o("aljh", "pno", _SYSTEMD + " --all --full --value --no-ask-password --property= --lines= "
                   "--output= --json="),
    "busctl": _o("lqjh", "", _SYSTEMD + " --user --system --full --quiet --verbose --json="),
    "timedatectl": _o("ah", "p", _SYSTEMD + " --all --value --property="),
    "networkctl": _o("aslh", "n", _SYSTEMD + " --all --stats --full --lines= --json="),
    "hostnamectl": _o("jh", "", _SYSTEMD + " --json="),
    "localectl": _o("lh", "", _SYSTEMD + " --full"),
    "coredumpctl": _o("h", "", _SYSTEMD),
    # (udevadm: the options of 'info' that only choose what is shown)
    "udevadm": _o("hVaetx", "qpn", "--help --version --no-pager --attribute-walk --export --export-db --tree "
                  "--value --query= --path= --name= --property= --json="),
    "bluetoothctl": _o("hv", "t", "--help --version --timeout="),
    "systemd-analyze": _o("h", "", _SYSTEMD + " --user --system"),
    "pactl": _o("h", "nf", "--help --version --format= --client-name="),
}


def ctl_words(prog, words):
    """The words of one of these tools that are neither options nor their values, the verb
    first. None when an option is not a known one: then the verb cannot be told from a value."""
    spec = CTL_OPTIONS.get(prog, CTL_PLAIN)
    out, i = [], 0
    while i < len(words):
        a = words[i]
        if a == "--":
            out += words[i + 1:]
            break
        if a.startswith("--"):
            name, eq, _ = a.partition("=")
            if name + "=" in spec["longs"]:
                i += 0 if eq else 1  # (its value: in the same word, or the next one)
            elif eq or name not in spec["longs"]:
                return None  # (not one of the known options, with a value or without)
        elif a.startswith("-") and len(a) > 1:
            letters = leading(a, spec["stops"])
            if not set(letters) <= spec["shorts"]:
                return None
            if letters[-1] in spec["takes"] and len(a) == len(letters) + 1:
                i += 1
        else:
            out.append(a)
        i += 1
    return out


def result(cls, reason="", code=None, reads=()):
    return {"class": cls, "code": code or ("BLOCKED" if cls == BLOCK else None), "reason": reason,
            "hint": None, "reads": list(reads), "root": False, "login": [], "sends": []}


# What updating means, for a model that reached for a command to update the system (the same words in box update's
# result and in the shell's block of 'osyr ... update')
# 10 Dec 2026, pilot 2: the model ran 'crontab -e' and hung until the timeout. Nothing in the assistant's shell has a
# keyboard, so an editor can never finish; the same words are what /usr/lib/osyr/no-editor prints (EDITOR and VISUAL
# in shell.ENV), so that a program that starts an editor by itself says the same.
EDITOR_HINT = ("no interactive editor here: write the file with a command (e.g. `osyr schedule add "
               "\"/path\" --at 06:30`, or `osyr routine`)")
HINT_CRON = ("no interactive editor here. To run a script or command on a schedule use `osyr schedule add \"<command>\" "
             "--at HH:MM [--days daily|mon,tue]` (it asks the user first; `osyr schedule list|logs|remove`). For something "
             "the assistant itself should do on a schedule use `osyr routine add <when> <request>`. Plain cron without an "
             "editor: (crontab -l 2>/dev/null; echo '30 6 * * * /path/script.sh') | crontab -")
HINT_FILE = ("no interactive editor here. Write the whole file with: cat > FILE <<'EOF' (the lines) EOF, add one line "
             "with: echo 'LINE' >> FILE, or change a line with: sed -i 's/old/new/' FILE")
HINT_SYSTEMD = ("no interactive editor here. Write the drop-in yourself: sudo mkdir -p /etc/systemd/system/UNIT.d && "
                "printf '[Service]\\nKEY=VALUE\\n' | sudo tee /etc/systemd/system/UNIT.d/override.conf && "
                "sudo systemctl daemon-reload")
EDITOR_PROGS = {"vi", "vim", "nvim", "view", "vimdiff", "nano", "pico", "emacs", "ed", "edit", "sudoedit",
                "visudo", "vipw", "vigr"}


HINT_GIT_MESSAGE = ("no interactive editor here. Give git the message on the command line: git commit -m 'message' "
                    "(git commit --amend --no-edit keeps the old one)")
HINT_GIT_INTERACTIVE = ("no keyboard here. Name what you mean instead of choosing it in a menu: git add FILE..., "
                        "git rebase without -i, git commit -m 'message'")
HINT_KEYGEN = ("no keyboard here: it would ask for a passphrase. Give everything on the command line: "
               "ssh-keygen -t ed25519 -N '' -f ~/.ssh/NAME (an empty -N is a key without a passphrase: say so to the user)")


def wants_editor(prog, opts, ops):
    """The hint for a command that waits for a keyboard (an editor, a menu, a question), else None. The assistant
    works through the osyr commands and the plain commands behind an application, never its interface for a person
    (the owner's rule, 10 Dec 2026)."""
    if prog == "crontab":
        return HINT_CRON if has_flag(opts, "e", ("--edit",)) else None
    if prog == "systemctl":
        return HINT_SYSTEMD if ops[:1] == ["edit"] and "--stdin" not in opts else None
    if prog == "ssh-keygen":
        return HINT_KEYGEN if not has_flag(opts, "NlFRHyYBrAKQ") else None
    if prog == "git" and ops:
        if ops[0] == "commit" and not has_flag(opts, "mFCcm", ("--message", "--file", "--no-edit", "--reuse-message",
                                                              "--dry-run")) and not any(
                o.startswith(("--message=", "--file=", "--reuse-message=")) for o in opts):
            return HINT_GIT_MESSAGE
        if ops[0] == "rebase" and has_flag(opts, "i", ("--interactive",)):
            return HINT_GIT_INTERACTIVE
        if ops[0] in ("add", "checkout", "reset", "restore") and has_flag(opts, "pi", ("--patch", "--interactive")):
            return HINT_GIT_INTERACTIVE
        return None
    return HINT_FILE if prog in EDITOR_PROGS else None


UPDATE_HINT = ("To update OSYR itself (the system), the user types /update in this chat (or runs 'sudo osyr update "
               "apply' in a terminal): tell them that and run nothing. 'box update' only updates the programs "
               "installed in the box, not OSYR.")

# 10 Dec 2026, the owner's laptop: "update the system" became 'sudo apt update && sudo apt upgrade -y' in the shell, and
# OSYR has no package manager. Only the verbs that change what is installed are stopped (apt list, apt show... pass)
PKG_MANAGERS = {"apt", "apt-get", "aptitude", "dnf", "yum", "pacman", "zypper", "apk", "snap", "flatpak"}
PKG_VERBS = {"update", "upgrade", "full-upgrade", "dist-upgrade", "install", "refresh", "up", "dup", "add"}
PACKAGE_HINT = ("OSYR has no apt, dnf or pacman. To update OSYR itself (the system), the user types /update in this "
                "chat (or runs 'sudo osyr update apply' in a terminal): tell them that and run nothing. To install a "
                "program, use 'osyr box install <program>' (programs live in the box); 'osyr box update' only "
                "updates those programs.")


# Options of apt/dnf/yum/zypper... whose value is the next word (apt-get -o Dpkg::X=Y install ...)
PKG_OPTS_WITH_VALUE = {"-o", "--option", "-c", "--config-file", "-t", "--target-release", "--default-release",
                       "-x", "--exclude", "--repo", "--repoid", "--enablerepo", "--disablerepo", "--setopt",
                       "--releasever", "--installroot", "-r", "--root", "--repository", "-X", "--channel"}
PACMAN_READ = set("silgp")   # -Ss search, -Si info, -Sl list, -Sg groups, -Sp print: nothing changes


def package_change(c, prog, opts, ops):
    """True if this command asks a package manager to update, upgrade or install something."""
    if prog not in PKG_MANAGERS:
        return False
    if prog == "pacman":   # -S/--sync installs or upgrades unless it only reads (-Ss, -Si...); -U/--upgrade installs
        short = "".join(o[1:] for o in opts if not o.startswith("--"))
        longs = {o.split("=", 1)[0] for o in opts if o.startswith("--")}
        if "U" in short or "--upgrade" in longs:
            return True
        if "S" in short or "--sync" in longs:
            reads = (set(short) & PACMAN_READ) or (longs & {"--search", "--info", "--list", "--groups", "--print"})
            return not reads
        return False
    words, verb, skip = c.words[1:], None, False
    for a in words:
        if skip:
            skip = False
        elif a == "--":
            continue
        elif a.startswith("-"):
            skip = "=" not in a and a in PKG_OPTS_WITH_VALUE
        else:
            verb = a
            break
    return verb in PKG_VERBS


# 21 Dec 2026, the first day of v0.69.0: asked "is Firefox installed?" the model ran `which firefox`, found nothing, offered
# to install it and then tried sudo. Firefox is OSYR's Other browser (a program of the system outside the PATH, whose
# name says nothing of its maker): any command that looks for it, starts it or installs it by that name is not run, and
# the hint says what it is and how it is opened.
# (and the programs of the browser in the image, /usr/lib/osyr-browser: never started from the shell)
FIREFOX_NAME = re.compile(r"(mozilla[- ])?firefox([- ]esr)?(-bin)?|osyr-browser(-bin)?", re.I)
FIREFOX_LOOKERS = {"which", "whereis", "type", "command", "hash", "dpkg", "dpkg-query", "apt", "apt-get", "aptitude",
                   "snap", "flatpak"}
FIREFOX_HINT = ("The browser is not in the shell's path. Open it with the browser tool (firefox and chrome mean the "
                "same browser). Do not install another.")


def firefox_words(words):
    return any(FIREFOX_NAME.fullmatch(os.path.basename(w)) for w in words)


# Words that lead a command without being the program: bash's own, and the wrappers whose options the guard does not
# follow to the end (exec, env -u NAME ...). 21 Dec 2026, the owner's first day: a command that began with VAR=value
# and then firefox was not given the hint when its redirection wrote to a file.
FIREFOX_LEADERS = {"exec", "!", "{", "(", "if", "then", "do", "else", "elif", "while", "until", "sudo", "timeout"}


def firefox_led(words):
    """Is the program, after the assignments, wrappers and their options, a Firefox? Looks only at the front of the
    command, so that a word 'firefox' further on (grep firefox log) does not count."""
    prev = ""
    for w in words[:16]:
        base = os.path.basename(w)
        if FIREFOX_NAME.fullmatch(base):
            return True
        if ASSIGNMENT.match(w) or w.startswith("-") or base in WRAPPERS or base in FIREFOX_LEADERS:
            prev = w
            continue
        if prev.startswith("-") and not prev.startswith("--") and len(prev) == 2 and not ASSIGNMENT.match(w):
            prev = ""   # (the value of an option such as env -u NAME or exec -a NAME)
            continue
        return False
    return False


def is_update_command(command):
    """Did this command try to update something (for the hint when the administrator's password was not given)?"""
    # the program in a command's place: at the start, after ; & | ( or after sudo/doas and their options
    return bool(re.search(r"(?:^|[;&|(]|\bsudo|\bdoas)\s*(?:-\S+\s+)*(?:\S*/)?"
                          r"(?:(?:apt|apt-get|aptitude|dnf|yum|zypper|apk|snap|flatpak)\s(?:[^;&|]*\s)?"
                          r"(?:update|upgrade|full-upgrade|dist-upgrade|refresh|install|up|dup)\b"
                          r"|pacman\s(?:[^;&|]*\s)?(?:-(?=[A-Za-z]*[SU])(?![A-Za-z]*[silgpQ])[A-Za-z]+\b|--sync\b|--upgrade\b)"
                          r"|osyr\s+(?:box\s+|update\s+)?(?:update|upgrade)\b)", command or ""))


def block(reason, code="BLOCKED", hint=None):
    r = result(BLOCK, reason, code)
    r["hint"] = hint
    return r


def expand(arg, cwd, home, norm=True):
    """Absolute path of an argument, with ~, $HOME and .. resolved; symlinks as written.
    norm=False leaves the '..' in it."""
    a = arg
    if a == "~" or a.startswith("~/"):
        a = home + a[1:]
    elif a == "~+" or a.startswith("~+/"):
        a = cwd + a[2:]
    elif a.startswith("~"):  # ~name: that user's home folder
        name, _, rest = a[1:].partition("/")
        a = (home if name in (os.path.basename(home), os.environ.get("USER", "")) else
             "/root" if name == "root" else "/home/" + name) + ("/" + rest if rest else "")
    a = a.replace("${HOME}", home).replace("$HOME", home)
    if not a.startswith("/"):
        a = os.path.join(cwd, a)
    # (/proc/<pid>/root/etc/passwd is /etc/passwd, and /proc/self/cwd/x is x in the folder the command runs in)
    return unproc(os.path.normpath(a), cwd) if norm else unproc(a, cwd)


def resolve(arg, cwd, home):
    """Absolute path of an argument, with ~, $HOME, .. and existing symlinks resolved."""
    a = expand(arg, cwd, home)
    # symlinks of the part that exists (so that ~/link-to-etc is seen as /etc)
    head, tail = a, []
    while head != "/" and not os.path.lexists(head):
        head, t = os.path.split(head)
        tail.insert(0, t)
    try:
        head = os.path.realpath(head)
    except OSError:
        pass
    return os.path.normpath(os.path.join(head, *tail))


MATCH_LIMIT = 5000  # the most matches of one pattern that are looked at one by one
GLOB_ENTRIES = 20000  # the most names the patterns of one command line may make the guard look at, all of them together
GUARD_SECONDS = 1.0   # the longest the guard spends on one command line; past that the line is refused


class OverBudget(Exception):
    """The guard looked at more names, or took longer, than it is given for one command line."""


_DEADLINE = [None]   # (time.monotonic() past which the line being checked is refused)
_GLOB_SEEN = [0]     # (the names the patterns of the line being checked have looked at so far)


def tick():
    """Stops the check of a line that has taken longer than GUARD_SECONDS (OverBudget)."""
    d = _DEADLINE[0]
    if d is not None and time.monotonic() > d:
        raise OverBudget("time")


def budgeted(fallback):
    """For a function called on its own (not from classify(), which has its own budget): the same deadline, and
    fallback(*args) when the budget runs out (a refusal, no rule, nothing to say)."""
    def wrap(fn):
        def inner(*a, **kw):
            if _DEADLINE[0] is not None:
                return fn(*a, **kw)
            _DEADLINE[0] = time.monotonic() + GUARD_SECONDS
            _GLOB_SEEN[0] = 0
            try:
                return fn(*a, **kw)
            except OverBudget:
                return fallback(*a, **kw)
            finally:
                _DEADLINE[0] = None
        inner.__name__, inner.__doc__ = fn.__name__, fn.__doc__
        return inner
    return wrap


def bounded_glob(pattern, limit=MATCH_LIMIT + 1):
    """The matches of a pattern as bash makes them (names starting with a dot only for a part that starts with one),
    at most limit of them. Within a check (a deadline set), the names walked count against the line's own budget,
    GLOB_ENTRIES for all its patterns together (OverBudget past that or past the deadline)."""
    if not glob.has_magic(pattern):
        return [pattern] if os.path.lexists(pattern) else []
    parts = [p for p in pattern.split("/") if p]
    paths, seen = ["/" if pattern.startswith("/") else ""], 0
    for k, part in enumerate(parts):
        last, nxt = k == len(parts) - 1, []
        for base in paths:
            if not glob.has_magic(part):
                q = os.path.join(base, part) if base else part
                if os.path.lexists(q) if last else os.path.isdir(q):
                    nxt.append(q)
                continue
            try:
                with os.scandir(base or ".") as entries:
                    for e in entries:
                        seen += 1
                        if _DEADLINE[0] is not None:
                            _GLOB_SEEN[0] += 1
                        if seen > GLOB_ENTRIES or _GLOB_SEEN[0] > GLOB_ENTRIES:
                            raise OverBudget("names")
                        if seen % 256 == 0:
                            tick()
                        if e.name.startswith(".") and not part.startswith("."):
                            continue
                        if fnmatch.fnmatchcase(e.name, part) and (last or e.is_dir()):
                            nxt.append(os.path.join(base, e.name) if base else e.name)
            except OSError:
                pass
        paths = nxt
        if not paths:
            break
    return paths[:limit]


def secret_path(arg, cwd, home, content=True):
    """Does this argument name a hidden place? "keys", "own" or None; "?" when it is a pattern
    with more matches than are looked at. content: the command reads or copies what is inside
    (then a whole hidden folder counts too; listing its names does not)."""
    if not content:
        return None
    p = resolve(arg, cwd, home)
    kind = zones.hidden(p)
    if kind or not any(ch in p for ch in "*?["):
        return kind
    # (every match is looked at, links followed; with more of them than that, it is not known)
    matches = bounded_glob(p, MATCH_LIMIT + 1)
    if len(matches) > MATCH_LIMIT:
        return "?"
    return next((k for k in (zones.hidden(os.path.realpath(x)) for x in matches) if k), None)


BRACE_LIMIT = 64


def braces(word, limit=BRACE_LIMIT):
    """bash brace expansion of the comma form: a{b,c}d -> abd, acd (bounded: a word that gives
    as many as the limit may have more, and the command asks)."""
    out, todo, steps = [], [word], 0
    while todo and len(out) <= limit:
        steps += 1
        if steps > 4 * limit + 16:   # (more pieces than are taken apart one by one: as many as the limit, "too many")
            return (out + todo + [word] * (limit + 1))[:limit]
        w = todo.pop()
        m = re.search(r"\{([^{}]*,[^{}]*)\}", w)
        if not m:
            out.append(w)
            continue
        todo += [w[:m.start()] + alt + w[m.end():] for alt in reversed(m.group(1).split(","))]
    return out[:limit]


under = zones.under


def zone(path, home):
    if under(path, home) or any(under(path, r) for r in USER_ROOTS):
        return "user"
    if path.startswith("/dev/"):
        return "dev"
    if any(under(path, r) for r in CONFIG_ROOTS):
        return "config"
    return "base"


def is_glob_all(name):
    return name in ("*", ".*", ".[!.]*", "..?*", "{*,.*}", "{.,}*", ".??*")


def looks_like_path(arg):
    return arg.startswith(("/", "~", "./", "../", "$HOME", "${HOME}")) or "/" in arg


class Cmd:
    """One simple command: program, arguments, redirections."""

    def __init__(self):
        self.words, self.writes, self.reads_from = [], [], []
        self.root = False
        self.opaque = None  # why it cannot be analysed
        self.login = []     # files it writes that are read at every login
        self.unknown = False  # some word has a variable whose value is not known here
        self.before = self.end = None  # the operator before it and the one after it ("|", "&&", ";", "\n"...)
        self.wrapped = set()  # the programs it runs behind: env, nice, timeout...
        self.timed = False  # its first word is bash's own 'time', not the program of that name
        self.globbed = set()  # its words with a pattern outside quotes: bash puts file names there


BLANK, OPERATOR = " \t", "();<>|&"
# Characters that do not show for what they are when the command is printed in the question:
# a carriage return, the other control characters, and the ones that change the direction
# of the text or take no room
UNSEEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏ -‮⁦-⁩﻿]")
# Variables whose value is known here: the command gets the chat's own environment
KNOWN_VARS = ("USER", "LOGNAME", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
              "XDG_CACHE_HOME")
VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")


class Unreadable(Exception):
    """The command line has something the lexer does not read as bash would."""


def dollar(command, i, word):
    """A $ that bash would expand, at position i. Puts in the word what bash will put there
    when that is known here, and returns (the next position, True when it is not known)."""
    m = VARIABLE.match(command, i)
    name = m and (m.group(1) or m.group(2))
    if name == "HOME":
        word.append("$HOME")  # (expand() puts the home folder there)
        return m.end(), False
    value = str(os.getuid()) if name == "UID" else os.environ.get(name, "") if name in KNOWN_VARS else ""
    if re.match(r"^[\w@%+=:,./-]+$", value):
        word.append(value)
        return m.end(), False
    word.append("$")
    nxt = command[i + 1:i + 2]
    # ('$[' is bash's old way to write a calculation: not known here, like a variable)
    return i + 1, bool(nxt) and (nxt.isalnum() or nxt in "_{@*#?$!-[")


# What bash opens in the unquoted part of a word and this code cannot open exactly as bash
# will: a range in braces ({a..e}), a set of characters that is not of the plainest kind
# ([^x], [[:alpha:]], one with a quoted character in it), and bash's short names for a folder
# other than '~' and '~/...' (~-, ~+, ~2, ~name). Such a word is never judged on a guess: the
# command asks.
ODD_BRACES = re.compile(r"\{[^{}\x00]*\.\.[^{}\x00]*\}")
ODD_TILDE = re.compile(r"~[^/\x00]")
PLAIN_SET = re.compile(r"\[!?[A-Za-z0-9_.-]+\]")
PATTERN = re.compile(r"[*?]|\[.*\]", re.S)  # (in the part of a word that is outside quotes)


def odd_pattern(plain):
    """Why a word cannot be opened here exactly as bash will open it, or None. plain: the
    word as written outside quotes, with one \\0 for each piece that is quoted, comes after
    a backslash or comes from a '$'."""
    if ODD_BRACES.search(plain):
        return "it has a range in braces, which is not opened here as bash will open it"
    if ODD_TILDE.match(plain):
        return "it names a folder by one of bash's short forms (~-, ~+, ~name...), which is not opened here"
    i = plain.find("[")
    while i >= 0:
        m = PLAIN_SET.match(plain, i)
        if not m and "]" in plain[i + 1:]:
            return "it has a set of characters in a pattern that is not opened here as bash will open it"
        i = plain.find("[", m.end() if m else i + 1)
    return None


def scan(command):
    """The words and operators of a command line, read as bash reads them: quotes, backslashes,
    comments and line breaks. Returns (tokens, lines): each token is (kind, text, unknown, bare,
    odd), with kind "word", "op" (a run of ();<>|&) or "nl" (a line break outside quotes),
    unknown True for a word with a variable whose value is not known here, bare True for a word
    written with no quote, backslash or $, and odd the reason why the word cannot be opened here
    exactly as bash will (odd_pattern()), or None; a sixth value, True for a word with a
    pattern outside quotes ('*', '?', '[...]'), in whose place bash puts the names of files.
    lines: the command has a line break outside quotes, or a line continued with a backslash."""
    toks, word, plain, started, unknown, bare, lines = [], [], [], False, False, True, False
    i, n = 0, len(command)

    def flush():
        nonlocal word, plain, started, unknown, bare
        if started:
            text = "".join(word)
            # A word that holds the start of a substitution or of a calculation once its quotes
            # are gone (pieces written side by side): a program that evaluates its argument
            # again would run it. Not known here, whatever the program.
            unknown = unknown or "$(" in text or "`" in text or "$[" in text
            outside = "".join(plain)
            toks.append(("word", text, unknown, bare, odd_pattern(outside), bool(PATTERN.search(outside))))
        word, plain, started, unknown, bare = [], [], False, False, True

    while i < n:
        ch = command[i]
        if ch == "\\":
            if i + 1 >= n:
                raise Unreadable("a backslash at the end")
            if command[i + 1] == "\n":  # the line goes on: bash takes both characters away
                lines = True
            else:
                word.append(command[i + 1])
                plain.append("\0")
                started, bare = True, False
            i += 2
        elif ch == "'":
            j = command.find("'", i + 1)
            if j < 0:
                raise Unreadable("unbalanced quotes")
            word.append(command[i + 1:j])
            plain.append("\0")
            started, bare, i = True, False, j + 1
        elif ch == '"':
            plain.append("\0")
            started, bare, i = True, False, i + 1
            while i < n and command[i] != '"':
                if command[i] == "\\" and command[i + 1:i + 2] in ('"', "\\", "$", "`", "\n"):
                    if command[i + 1] != "\n":
                        word.append(command[i + 1])
                    i += 2
                elif command[i] == "$":
                    i, u = dollar(command, i, word)
                    unknown = unknown or u
                else:
                    word.append(command[i])
                    i += 1
            if i >= n:
                raise Unreadable("unbalanced quotes")
            i += 1
        elif ch == "$":
            if command[i + 1:i + 2] in ("'", '"'):  # $'...' has its own rules for where it ends
                raise Unreadable("a kind of quoting it does not analyse")
            i, u = dollar(command, i, word)
            plain.append("\0")
            started, bare, unknown = True, False, unknown or u
        elif ch in BLANK:
            flush()
            i += 1
        elif ch == "\n":
            flush()
            toks.append(("nl", "\n", False, False, None, False))
            lines = True
            i += 1
        elif ch == "#" and not started:  # a comment, to the end of the line (only at the start of a word)
            j = command.find("\n", i)
            i = n if j < 0 else j
        elif ch in OPERATOR:
            flush()
            j = i
            while j < n and command[j] in OPERATOR:
                j += 1
            toks.append(("op", command[i:j], False, False, None, False))
            i = j
        else:
            word.append(ch)
            plain.append(ch)
            started = True
            i += 1
    flush()
    return toks, lines


def lex(command):
    """Splits into simple commands. Returns (commands, opaque reason or None, background, lines);
    lines as in scan()."""
    if "`" in command or "$(" in command or "<(" in command or ">(" in command:
        return [], "command substitution", False, "\n" in command
    if "<<" in command:
        return [], "here-document", False, "\n" in command
    try:
        toks, lines = scan(command)
    except Unreadable as e:
        return [], str(e), False, "\n" in command
    cmds, cur, background, i = [], Cmd(), False, 0
    fresh = True  # nothing of the current command has been read yet

    def close(op):
        nonlocal cur, fresh
        cur.end = op
        cmds.append(cur)
        cur = Cmd()
        cur.before = op
        fresh = True

    while i < len(toks):
        kind, t, unknown, bare, odd, globbed = toks[i]
        first, fresh = fresh, False
        nkind, nxt = toks[i + 1][:2] if i + 1 < len(toks) else (None, None)
        if nkind != "word":
            nxt = None
        if kind == "nl":
            close("\n")  # a line break ends a command, as ';' does
        elif kind == "word":
            # '2' in '2>/dev/null' arrives as a word of its own
            if not (t in ("0", "1", "2") and nkind == "op" and toks[i + 1][1] in (">", ">>", ">&", "<", ">|")):
                # ('time' is bash's own word only when it is written plainly and is the very first
                # thing of a command that is not fed by a pipe; anywhere else it is /usr/bin/time)
                if first and bare and t == "time" and cur.before in (None, ";", "&&", "||", "&", "\n"):
                    cur.timed = True
                cur.words.append(t)
                cur.unknown = cur.unknown or unknown
                cur.opaque = cur.opaque or odd
                if globbed:
                    cur.globbed.add(t)
        elif t in ("|", "||", "&&", ";", "|&", ";;"):
            close(t)
        elif t == "&":
            background = True
            close(t)
        elif t in (">&", "<&") and nxt is not None and (nxt.isdigit() or nxt == "-"):
            i += 1  # 2>&1: a duplicated descriptor, not a file
        elif t in (">", ">>", ">|", "&>", "&>>", ">&"):
            if nxt is None:
                return [], "redirection without a target", False, lines
            if nxt not in HARMLESS_DEV:
                cur.writes.append(nxt)
            cur.unknown = cur.unknown or toks[i + 1][2]
            cur.opaque = cur.opaque or toks[i + 1][4]
            i += 1
        elif t == "<":
            if nxt is None:
                return [], "redirection without a source", False, lines
            cur.reads_from.append(nxt)
            cur.unknown = cur.unknown or toks[i + 1][2]
            cur.opaque = cur.opaque or toks[i + 1][4]
            i += 1
        else:
            return [], "shell syntax it does not analyse", False, lines
        i += 1
    cmds.append(cur)
    return [c for c in cmds if c.words or c.writes or c.reads_from], None, background, lines


# Paths the kernel answers differently for each process (the folder and the open files of
# "this" process): what they lead to cannot be known from the chat's own process
SYSTEM_BIN = {os.path.realpath(d) for d in ("/usr/bin", "/bin", "/usr/sbin", "/sbin")}
MAGIC = re.compile(r"^/proc/[^/]+/(task/[^/]+/)?(cwd|root|exe|fd|map_files)(/|$)|^/dev/fd(/|$)")
NET_DEV = re.compile(r"^/dev/(tcp|udp)(/|$)")
# Commands after which nothing is known about the folder or the variables of the rest of the line
RESETS = {"export", "declare", "typeset", "local", "readonly", "set", "shopt", "unset", "alias", "eval",
          "source", ".", "exec", "trap", "enable", "popd"}


def after(c, cwd, home):
    """The folder the next command of the line runs in, after this one: the same one unless
    this is a cd or a pushd that bash will carry out. None when it cannot be known: then
    nothing after it passes without a question."""
    prog = os.path.basename(c.words[0]) if c.words else ""
    if c.opaque or prog in RESETS:
        return None
    if prog not in ("cd", "pushd"):
        return cwd
    if c.before in ("|", "|&") or c.end in ("|", "|&", "&"):
        return cwd  # in a pipeline or in the background it runs in a shell of its own
    # ('cd x || y': y runs where it was, and what comes after y may run in either folder;
    # behind env or nice it is another program called cd, and the folder does not change)
    if c.end == "||" or c.wrapped - {"command", "builtin", "time"} or c.root or c.unknown \
            or os.environ.get("CDPATH"):
        return None
    args = c.words[1:]
    while args and args[0].startswith("-") and args[0] != "-":
        if args[0] == "--":
            args = args[1:]
            break
        if prog == "pushd" and args[0] == "-n":
            return cwd  # only the list of folders changes
        if prog != "cd" or not re.match(r"^-[LPe@]+$", args[0]):
            return None
        args = args[1:]
    if not args:
        return home if prog == "cd" else None  # (pushd alone swaps two folders of its list)
    if len(args) > 1 or args[0] == "-" or args[0].startswith("+") or any(ch in args[0] for ch in "*?["):
        return None
    target = resolve(args[0], cwd, home)
    if ".." in args[0].split("/") and os.path.realpath(expand(args[0], cwd, home, norm=False)) != target:
        return None  # 'link/..' is one folder for cd and another for cd -P
    if MAGIC.search(expand(args[0], cwd, home)) or MAGIC.search(target):
        return None
    if not os.path.isdir(target) or not os.access(target, os.X_OK):
        return None  # the cd fails and the rest runs where it was
    return target


WALK_LIMIT, WALK_SECONDS = 20000, 0.5


def hidden_in_tree(folder, home, root, follows):
    """A hidden place that a program walking this folder would reach, or None. follows: the
    program goes through links, so the links of the tree are looked at too (for a moment:
    "?" when the folder is too large to finish); "files" when it reads the files that links
    lead to and leaves the folders, as the grep of the image does with -r."""
    place = zones.hidden_inside(folder, home, root)
    if place or not os.path.isdir(folder):
        return place
    seen, end = 0, time.monotonic() + WALK_SECONDS
    for d, dirs, names in os.walk(folder):
        for n in dirs + names:
            path = os.path.join(d, n)
            seen += 1
            if seen > WALK_LIMIT or time.monotonic() > end:
                return "?" if follows else None
            if n in dirs and zones.KEY_DIR.search(path + "/"):
                return path  # a copy of a folder of keys
            if follows and os.path.islink(path):
                target = os.path.realpath(path)
                if follows == "files" and os.path.isdir(target):
                    continue  # (this program reads the files that links lead to, not the folders)
                if zones.hidden(target):
                    return path
                if os.path.isdir(target) and zones.hidden_inside(target, home, root):
                    return path
    return None


# What find may run on each file without reading it
NOT_READERS = {"rm", "rmdir", "unlink", "chmod", "chown", "chgrp", "touch", "ls", "stat", "du", "echo", "printf",
               "true", "basename", "dirname", "realpath", "readlink", "test", "["}


# Options of grep and rg whose value is the next word, or the rest of their own word
SEARCH_VALUES = {"grep": "efmABCdD", "egrep": "efmABCdD", "fgrep": "efmABCdD", "rg": "efgmABCtTjMEdr"}
# The long options of grep that take a value ('--name=value' or '--name value'; any beginning
# of the name is the name)
SEARCH_LONGS = ("--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context",
                "--binary-files", "--devices", "--directories", "--exclude", "--exclude-from", "--exclude-dir",
                "--include", "--label", "--group-separator")
# With these options a program that otherwise only shows names reads a file: (letters, long names)
NAME_FILES = {"du": ("X", ("--files0-from", "--exclude-from")), "file": ("fm", ("--files-from", "--magic-file")),
              "tree": ("", ("--fromfile", "--fromtabfile", "--gitfile", "--infofile"))}
OPEN_LIMIT = 32


def searched(prog, words):
    """(the files and folders a grep or rg is given, the files it takes its patterns from,
    whether it may be given no file at all). The value of an option is not a file to search,
    and the first plain word is the pattern unless an option gave one. For grep the options
    that take a value are known. For rg they are not all known: the word after a long option
    written without '=' is kept as a file, and the last answer is True when no file is left
    once such words are taken for values."""
    takes = SEARCH_VALUES.get(prog, "")
    files, lists, loose, given, i = [], [], [], False, 0
    while i < len(words):
        a = words[i]
        if a == "--":
            files += words[i + 1:]
            break
        if a.startswith("--"):
            name, eq, value = a.partition("=")
            if not eq and i + 1 < len(words):
                if prog in SEARCH_VALUES and prog != "rg" and len(name) > 2 and any(
                        n.startswith(name) for n in SEARCH_LONGS):
                    i, eq = i + 1, "="
                    value = words[i]  # (its value is the next word)
                elif not words[i + 1].startswith("-"):
                    loose.append(words[i + 1])
            if len(name) > 2 and any(n.startswith(name) for n in ("--regexp", "--file", "--files")):
                given = True
                if eq and "--file".startswith(name):
                    lists.append(value)
        elif a.startswith("-") and len(a) > 1:
            letters = leading(a, takes)
            if letters[-1] in takes:
                value = a[len(letters) + 1:]
                if not value:
                    i += 1
                    value = words[i] if i < len(words) else ""
                given = given or letters[-1] in "ef"
                if letters[-1] == "f":
                    lists.append(value)
        else:
            files.append(a)
        i += 1
    sure = [f for f in files if f not in loose]
    return (files if given else files[1:]), lists, bool(loose) and not (sure if given else sure[1:])


def opened(arg, cwd, home):
    """(the folders an operand stands for, whether that is exact): itself when it is one, and
    for a pattern the folders bash will put in its place. A pattern that cannot be opened here
    exactly as bash will (a set of characters, a range in braces, too many matches) stands
    for the nearest folder above it: the program may be given anything in there, a link too."""
    out = [arg] if os.path.isdir(resolve(arg, cwd, home)) else []
    p = expand(arg, cwd, home)
    parts = p.split("/")
    marked = [i for i, part in enumerate(parts) if any(ch in part for ch in "*?[")
              or re.search(r"\{[^{}]*(,|\.\.)[^{}]*\}", part)]
    if not marked:
        return out, True
    if len(marked) <= 2 and not any(ch in p for ch in "[{"):
        # (exactly only when every match was looked at: none is left out of a long list)
        matches = bounded_glob(p, OPEN_LIMIT * 8 + 1)
        found = [m for m in matches if os.path.isdir(m)] if len(matches) <= OPEN_LIMIT * 8 else None
        if found is not None and len(found) <= OPEN_LIMIT:
            return out + found, True
    base = "/".join(parts[:marked[0]]) or "/"
    while not os.path.isdir(base):
        base = os.path.dirname(base)
    return out + [base], False


def walked(prog, c, opts, ops, cwd, home):
    """(the folders this command reads through, whether it goes through links) for the
    programs that read or copy whole trees; ([], False) for the rest. When a pattern stood for
    the folder above it, the links of that folder count: the pattern may give the program one
    of them by name, and a link named on the command line is followed."""
    guessed = []
    folders, follows = walked_exactly(prog, c, opts, ops, cwd, home, guessed)
    return folders, True if guessed and folders else follows


def walked_exactly(prog, c, opts, ops, cwd, home, guessed):
    """walked(), before the patterns that could not be opened exactly are counted (their
    words are added to 'guessed')."""
    def flag(short, longs):
        # (any beginning of a long option is that option for these programs)
        return any((o.startswith("--") and any(name.startswith(o.split("=", 1)[0]) for name in longs))
                   or (not o.startswith("--") and any(ch in o[1:] for ch in short)) for o in opts)

    def of(args):
        # (a folder named by a pattern counts like one named in full)
        out = []
        for a in args:
            found, exact = opened(a, cwd, home)
            if not exact:
                guessed.append(a)
            out += [d for d in found if d not in out]
        return out

    if prog in ("grep", "egrep", "fgrep", "rg", "ag"):
        # (every plain word that is a folder, as before; of the patterns, only those in the
        # place of a file: the text to look for is not a path)
        files, _, maybe_none = searched(prog, c.words[1:])
        dirs = [a for a in ops if os.path.isdir(resolve(a, cwd, home))]
        # (with no file given, or perhaps none, it reads the folder it is in)
        here = (len(ops) < 2 and not dirs) or not files or maybe_none
        dirs += [d for d in of(files) if d not in dirs]
        if prog in ("rg", "ag"):
            return dirs + (["."] if here and "." not in dirs else []), True
        deep = flag("rR", ("--recursive", "--dereference-recursive")) or any("recurse" in a for a in c.words[1:])
        # (-R goes through every link. -r in BusyBox, the grep of the image, reads the files
        # that links lead to and leaves only the folders)
        return dirs + (["."] if deep and here and "." not in dirs else []), \
            True if flag("R", ("--dereference-recursive",)) else "files" if deep else False
    dirs = of(ops)
    if prog == "diff":
        return dirs, True
    if prog == "find":
        starts = []
        for a in c.words[1:]:
            if a.startswith(("-", "(", "!")) and a not in ("-L", "-H", "-P"):
                break
            if not a.startswith("-"):
                starts.append(a)
        run = [c.words[i + 1] for i, a in enumerate(c.words[:-1]) if a in ("-exec", "-execdir", "-ok", "-okdir")]
        if any(os.path.basename(r) not in NOT_READERS for r in run):
            return (starts + [d for d in of(starts) if d not in starts]) or ["."], True
        return [], False
    if prog in ("tar", "bsdtar"):
        mode = "".join(o.lstrip("-") for o in c.words[1:2]) + "".join(o[1:] for o in opts if not o.startswith("--"))
        if set(mode) & set("cru") or flag("", ("--create", "--append", "--update")):
            return dirs, "h" in mode or flag("", ("--dereference",))
        return [], False
    if prog == "git" and (flag("", ("--no-index",)) or {"diff", "grep"} & set(ops)):
        # (grep and diff read plain folders with this option, outside a repository, and when a
        # path is outside it: git decides which, so every folder named is one it may read)
        if "grep" in ops:
            at = c.words.index("grep")
            dirs = [a for a in ops if os.path.isdir(resolve(a, cwd, home))]
            dirs += [d for d in of(searched("grep", c.words[at + 1:])[0]) if d not in dirs]
        return dirs or (["."] if flag("", ("--no-index",)) and "grep" in ops[:1] else []), True
    if prog == "zip":
        first = of(ops[:1])
        return of(ops[1:]) if first == ops[:1] else first + [d for d in of(ops[1:]) if d not in first], True
    if prog in ("cp", "rsync", "scp", "install"):
        return of(ops[:-1]) or (dirs if flag("t", ("--target-directory",)) else []), \
            flag("LH", ("--dereference", "--copy-links"))
    return [], False


# The options of each wrapper that are read here: (the ones that stand alone, the ones that
# take a value). With any other option the command asks: the wrapper may then do more than
# start the program (/usr/bin/time writes its report to a file, env changes folder...).
WRAPPER_OPTIONS = {
    # (env: none. '-i' and '-' would empty the environment every command is given, and with it
    # the settings that keep git's own helpers off for a command that only reads)
    "env": (set(), set()),
    "nice": (set(), {"-n", "--adjustment"}),
    "ionice": ({"-t", "--ignore"}, {"-c", "-n", "--class", "--classdata"}),
    "stdbuf": (set(), {"-i", "-o", "-e", "--input", "--output", "--error"}),
    "command": ({"-p", "-v", "-V"}, set()),
    "setsid": ({"-w", "--wait"}, set()),
    "timeout": ({"--preserve-status"}, {"-s", "-k", "--signal", "--kill-after"}),
    "nohup": (set(), set()), "builtin": (set(), set()), "chrt": (set(), set()), "time": (set(), set()),
}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def wrapper_option(head, w):
    """The option at the front of w, after this wrapper: (how many words it takes up, whether
    it is one of the wrapper's own, read whole and with a plain value)."""
    flags, takes = WRAPPER_OPTIONS[head]
    f, plain = w[0], lambda v: bool(re.fullmatch(r"[-+]?[A-Za-z0-9.]+", v))
    if f in flags or (head == "nice" and re.fullmatch(r"-\d+", f)):
        return 1, True
    if f in takes:  # (its value is the next word)
        return 2, plain(w[1] if len(w) > 1 else "")
    if f.startswith("--"):
        name, eq, value = f.partition("=")
        return 1, bool(eq) and name in takes and plain(value)
    if f[:2] in takes:  # ('-n5': the value is stuck to it)
        return 1, plain(f[2:])
    # (not one of its own: the words dropped are the ones that were always dropped here, so
    # that the program behind is still found and judged)
    return 2 if head in ("nice", "ionice", "chrt", "stdbuf") and f in ("-n", "-c", "-p", "-i", "-o", "-e") else 1, False


def strip_wrappers(c, cwd=None, home=None):
    """Drops VAR=value, sudo and harmless wrappers from the front. Returns a block result or None.
    A wrapper named by a path outside the system's folders of programs ('./nice') is a file
    of that folder, whatever its name: it stays as the program, and the command asks."""
    w = c.words
    if w and all(ASSIGNMENT.match(a) for a in w):
        # (nothing but assignments: bash keeps the value for the rest of the line, and for its
        # own later use of the name, whatever the name is)
        c.opaque = c.opaque or "it sets a variable for the commands after it"
    at_start = True
    while w:
        head, first, at_start = os.path.basename(w[0]), at_start, False
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w[0]):
            if not SAFE_ENV.match(w[0]):
                c.opaque = "it sets a variable that can change what the program does"
            w = w[1:]
        elif "/" in w[0] and (head in ("sudo", "timeout") or head in WRAPPERS) and os.path.realpath(
                os.path.dirname(expand(w[0], cwd or "/", home or "/"))) not in SYSTEM_BIN:
            break
        elif head == "sudo":
            c.root = True
            # (sudo_options: the options that take a value take the rest of a bundle or the next word, -Hu root)
            w, problem = sudo_options(w[1:])
            if problem == "shell":
                return block("it opens a root shell or editor; ask for the exact command with sudo instead")
            if problem:
                return unnamed_block(f"'sudo {problem}' is an option that is not known here")
            if not w:
                c.words = ["sudo"]
                return None
        elif head == "timeout" or head in WRAPPERS:
            c.wrapped.add(head)
            if head == "time":
                if not (c.timed and first and w[0] == "time"):
                    # (not bash's own word here but the program, whose options write a file)
                    c.opaque = c.opaque or "'time' is the program /usr/bin/time here, not bash's own word " \
                                           "(that is only the plain first word of a command): it is not analysed"
                elif w[1:2] == ["-p"]:  # (the one option bash's own 'time' has)
                    w = w[1:]
            w = w[1:]
            while w and (w[0].startswith("-") or (head != "timeout" and ASSIGNMENT.match(w[0]))):
                if w[0].startswith("-"):
                    n, own = wrapper_option(head, w)
                    if not own:
                        c.opaque = c.opaque or f"'{head} {w[0]}' is an option that is not analysed"
                    w = w[n:]
                    continue
                if head != "env":
                    # (only env takes variables: any other wrapper takes this word for the program)
                    c.opaque = c.opaque or f"'{head}' is followed by a word with '=' in place of a program"
                elif not SAFE_ENV.match(w[0]):
                    c.opaque = "it sets a variable that can change what the program does"
                w = w[1:]
            if head == "timeout":
                if not re.fullmatch(r"\d+(\.\d+)?[smhd]?", w[0] if w else ""):
                    c.opaque = c.opaque or "'timeout' without a plain length of time"
                w = w[1:]  # the duration
        else:
            break
    c.words = w
    return None


def args_of(c):
    """(options, operands) of the command, after its program name."""
    opts, ops, only_ops = [], [], False
    for a in c.words[1:]:
        if only_ops or not a.startswith("-") or a == "-":
            ops.append(a)
        elif a == "--":
            only_ops = True
        else:
            opts.append(a)
    return opts, ops


def has_flag(opts, short="", longs=()):
    for o in opts:
        if o.startswith("--"):
            if o.split("=", 1)[0] in longs:
                return True
        elif any(ch in o[1:] for ch in short):
            return True
    return False


def maybe(opts, names):
    """Is one of these long options given? Programs take any beginning of a long option that
    fits only one ('--rot' is '--rotate'), so any beginning of a name counts."""
    return any(o.startswith("--") and len(o) > 2 and any(n.startswith(o.split("=", 1)[0]) for n in names)
               for o in opts)


def leading(cluster, takes):
    """The option letters of '-abc': up to the first one that takes a value (the rest is its value)."""
    out = ""
    for ch in cluster[1:]:
        out += ch
        if ch in takes:
            break
    return out


@budgeted(lambda *a, **kw: block("it names more files than can be checked", hint="Not run. Name the files "
                                                                                  "plainly, fewer at a time."))
def check_write(path_arg, cwd, home, root, recursive=False, delete=False, what="writes to", login=None,
                whole=False):
    """Block result for changing this path, or None when it only needs confirmation.
    login: a list that gets the path when it is one of the places read at login.
    whole: the command takes the folder with everything under it (rm -r, mv, chmod -R)."""
    p = resolve(path_arg, cwd, home)
    base = os.path.basename(p)
    if p in HARMLESS_DEV:
        return None
    if account_file(path_arg, cwd, home):
        return people_block("other")
    if OWN.search(p):
        return block("it changes the assistant's own programs or its log")
    kind = zones.hidden(p) or ("keys" if SECRET.search(path_arg) else None)
    # (a new public key, or a line in known_hosts, is the person's to decide: it asks)
    if kind:
        return block(WRITES_HIDDEN[kind])
    if login is not None and zones.login(p, home) and p not in login:
        login.append(p)
    if PROTECTED.search(p):
        return block(f"{p} is not edited by hand: it can lock you out or stop the system from starting")
    z = zone(p, home)
    if z == "dev":
        if DISK_DEV.search(p):
            return block(f"it {what} the disk {p} directly and would destroy what is on it")
        return block(f"it {what} the device {p}")
    if z == "base":
        return block(f"it {what} {p}, part of the system itself; the system is replaced as a whole by updates")
    if is_glob_all(base) and delete:
        parent = os.path.dirname(p)
        if parent == home or zone(parent, home) in ("base", "dev") or (
                zone(parent, home) == "config" and len([x for x in parent.split("/") if x]) <= 2):
            return block(f"it would delete everything in {parent}")
    if z == "user":
        if delete and p == home:
            return block("it would delete your whole home folder")
        if delete and p in USER_ROOTS:
            return block(f"it would delete everything in {p}")
        if under(home, p) and p != home and (delete or recursive):
            return block(f"it would affect every user's files ({p})")
        inside = zones.hidden_inside(p, home, root) if whole else None
        if inside:
            return block(f"it would also take {short(inside, home)}, which holds keys or what OSYR keeps for "
                         f"itself; name the folders inside {short(p, home)} one by one")
        return None
    # config zone: one file is an administrator's job; whole trees are not
    depth = len([x for x in p.split("/") if x])
    if p in CONFIG_ROOTS or ((recursive or delete) and depth <= 2 and (recursive or os.path.isdir(p))):
        return block(f"it would change all of {p}")
    if delete and recursive and depth <= 3 and os.path.isdir(p) and p.startswith("/etc/"):
        return block(f"it would delete the configuration in {p}")
    return None


GIT_BEFORE_VERB = {"--no-pager", "-P", "--no-optional-locks", "--literal-pathspecs", "--no-replace-objects"}
# Options of the reading verbs that run a program, open a browser or write a file
GIT_RUNS = ("--output", "--ext-diff", "--textconv", "--filters", "--open-files-in-pager", "--web", "--man",
            "--info", "--contents", "--exec", "--upload-pack", "--receive-pack", "--config", "--paginate",
            # (these go into a repository kept inside this one, with its own settings)
            "--submodule", "--ignore-submodules", "--recurse-submodules")
GIT_LISTS = {
    "branch": _o("arvlqi", "", "--all --remotes --list --verbose --show-current --merged --no-merged --contains "
                 "--no-contains --sort= --format= --color --no-color --column --points-at="),
    "tag": _o("l", "", "--list --sort= --contains --merged --no-merged --points-at= --format= --column",
              optional="n"),
    "remote": _o("v", "", "--verbose"),
    "config": _o("lz", "", "--list --show-origin --show-scope --local --name-only"),
}


def git_reads(words):
    """Why this git command (the words after 'git') is not known to only read; None when it is."""
    changes = "it changes a git repository or talks to a server"
    i = 0
    while i < len(words) and words[i].startswith("-"):
        if words[i] not in GIT_BEFORE_VERB | {"--version", "--help"}:
            # (-C, -c, --git-dir, --exec-path...: another repository, other settings, other programs)
            return "git with options in front of the command is not analysed"
        i += 1
    verb, rest = (words[i] if i < len(words) else ""), words[i + 1:]
    opts = [a for a in rest if a.startswith("-") and a != "-"]
    ops = [a for a in rest if not a.startswith("-")]
    if not verb:
        return None
    if verb in GIT_LISTS:
        # (listing only: a name after it creates, and 'remote show' asks the server)
        listing = verb in ("branch", "tag") and {"-l", "--list"} & set(opts)  # (then the names are patterns)
        if (ops and not listing and not (verb == "remote" and ops[0] == "get-url")) or reader_options(
                "git " + verb, rest):
            return changes
        return None
    if verb == "stash":
        return None if ops[:1] in (["list"], ["show"]) and not maybe(opts, GIT_RUNS) else changes
    if verb not in GIT_READ:
        return changes
    if maybe(opts, GIT_RUNS):
        return "git runs another program, or writes a file, with this option"
    if verb == "grep" and any(not o.startswith("--") and "O" in leading(o, "efABCm") for o in opts):
        return "git runs another program, or writes a file, with this option"
    if verb == "help" and not set(opts) <= {"-a", "--all", "-g", "--guides"}:
        return "git help opens a browser or another program with this option"
    if verb == "reflog" and ops[:1] and ops[0] in ("expire", "delete", "drop"):
        return changes
    return None


# Settings a repository may carry in its own .git/config without git running anything for a
# command that only reads: whole sections, and the harmless keys of the others. Anything
# else (a filter, a diff driver, a program to watch files or to reach a server, an include)
# is taken as naming a program.
GIT_SECTIONS = {"branch", "user", "author", "committer", "pull", "push", "fetch", "init", "color", "column",
                "advice", "log", "commit", "tag", "format", "rebase", "rerere", "gc", "pack", "index",
                "feature", "i18n", "apply", "grep", "lfs", "gui", "http", "merge", "svn-remote", "gitflow"}
GIT_KEYS = {
    "core": {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase", "precomposeunicode",
             "symlinks", "autocrlf", "eol", "safecrlf", "quotepath", "compression", "loosecompression",
             "bigfilethreshold", "abbrev", "untrackedcache", "preloadindex", "commitgraph", "multipackindex",
             "sparsecheckout", "sparsecheckoutcone", "longpaths", "protectntfs", "protecthfs", "trustctime",
             "checkstat", "splitindex", "whitespace"},
    "remote": {"url", "fetch", "pushurl", "gh-resolved", "tagopt", "prune", "prunetags", "mirror", "skipdefaultupdate", "push"},
    "submodule": {"url", "active", "branch", "path", "fetchrecursesubmodules"},
    "diff": {"renames", "algorithm", "colormoved", "context", "mnemonicprefix", "noprefix",
             "wserrorhighlight", "statgraphwidth", "indentheuristic", "renamelimit", "autorefreshindex",
             "tool", "guitool"},
    "status": {"short", "branch", "showuntrackedfiles", "relativepaths", "color", "aheadbehind", "renames",
               "showstash", "displaycommentprefix"},
    # (not the whole section: one of its settings names a file whose first line git prints)
    "blame": {"blankboundary", "coloring", "date", "showemail", "showroot", "markunblamablelines",
              "markignoredlines"},
}
GIT_PLAIN = ("core", "diff", "status", "blame")  # (sections of GIT_KEYS whose keys have no name in between)
GIT_CONFIG_MAX = 256 * 1024
GIT_INDEX_MAX = 64 * 1024 * 1024
# git reads its settings byte by byte: a line ends at a line feed and nowhere else, and white
# space is the space, the tab and the carriage return. These say the same, so that this never
# sees a line, a section or a name where git sees another.
GIT_ODD = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")
GIT_HEADER = re.compile(r'\[([A-Za-z0-9-]+)(?:\.([A-Za-z0-9.-]+)|[ \t]+"((?:[^"\\]|\\.)*)")?\]')
GIT_NAME = re.compile(r"([A-Za-z][A-Za-z0-9-]*)[ \t]*(?:=|$)")
# How git writes, in its list of files, a repository kept inside this one (mode 160000)
GIT_INSIDE = b"\x00\x00\xe0\x00"
# The verbs that read only what the repository has recorded: they never look at the working
# folder, so they never go into a repository kept inside this one
GIT_HISTORY = {"log", "shortlog", "whatchanged", "reflog", "show", "rev-parse", "ls-tree", "cat-file",
               "branch", "tag", "remote", "config", "stash", "version", "help"}
GIT_ELSEWHERE = "this folder belongs to a repository kept somewhere else, whose settings are not checked"


def git_setting_runs(text):
    """The first setting in the text of a .git/config that may make git run a program, as
    'section.key'; None when every setting is a known harmless one. The text is taken apart
    the way git does it (see GIT_ODD); what git itself would refuse counts as not readable."""
    section, sub = "", None
    for line in text.removeprefix("﻿").split("\n"):
        line = line.strip(" \t\r")
        if not line or line[0] in "#;":
            continue
        if GIT_ODD.search(line):
            return "a line it cannot read"
        m = GIT_HEADER.fullmatch(line)
        if m:
            section, sub = m.group(1).lower(), m.group(3) if m.group(2) is None else m.group(2)
            continue
        m = GIT_NAME.match(line)
        if not m or not section or line.endswith("\\"):
            return "a line it cannot read"
        key = m.group(1).lower()
        name = f"{section}.{sub}.{key}" if sub is not None else f"{section}.{key}"
        if section in GIT_SECTIONS and (sub is None or section in ("branch", "color", "lfs", "gui", "http",
                                                                   "svn-remote", "gitflow")):
            continue
        if key in GIT_KEYS.get(section, ()) and ((sub is None) == (section in GIT_PLAIN)):
            continue
        return name
    return None


def git_bytes(path, limit):
    """What an ordinary file of a repository holds, at most limit + 1 bytes. None when there is
    no such file; False when something else has that name (a folder, a pipe: never waited for)
    or it cannot be read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        data = b""
        while len(data) <= limit:
            chunk = os.read(fd, min(1 << 20, limit + 1 - len(data)))
            if not chunk:
                break
            data += chunk
        return data
    except OSError:
        return False
    finally:
        os.close(fd)


def git_lists_repos(gitdir):
    """Does the list of files of this repository name a repository kept inside it? True also
    when the list cannot be looked at. The four bytes are looked for wherever they fall, so a
    chance match costs a question and a real entry is never missed."""
    try:
        names = [n for n in os.listdir(gitdir) if n == "index" or n.startswith("sharedindex.")]
    except OSError:
        return True
    for name in names:
        try:
            fd = os.open(os.path.join(gitdir, name), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            continue
        except OSError:
            return True
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return True
            seen, tail = 0, b""
            while True:
                chunk = os.read(fd, 1 << 20)
                if not chunk:
                    break
                seen += len(chunk)
                if seen > GIT_INDEX_MAX or GIT_INSIDE in tail + chunk:
                    return True
                tail = chunk[-3:]
        except OSError:
            return True
        finally:
            os.close(fd)
    return False


def git_dir_runs(gitdir, verb, where):
    """Why a reading git command may run a program because of this one folder that holds a
    repository (a .git folder, or a repository with no working folder); None when nothing does."""
    if os.path.lexists(os.path.join(gitdir, "commondir")):
        # (its settings, hooks and history are then in the folder that file names)
        return GIT_ELSEWHERE
    if os.path.lexists(os.path.join(gitdir, "config.worktree")) or os.path.lexists(
            os.path.join(gitdir, "hooks", "post-index-change")):
        return f"{where} has settings or a hook of its own that are not checked"
    data = git_bytes(os.path.join(gitdir, "config"), GIT_CONFIG_MAX)
    if data is False:
        return f"the settings of {where} cannot be read"
    if data is not None:
        found = "a very long file" if len(data) > GIT_CONFIG_MAX else git_setting_runs(data.decode("utf-8", "replace"))
        if found:
            return f"the settings of {where} name a program that git would run ({found})"
    if verb not in GIT_HISTORY and git_lists_repos(gitdir):
        # (git goes into each of them with that repository's own settings: 'describe --dirty'
        #  always, 'status' and 'diff' whenever a file of the repository says so)
        return f"{where} has other repositories inside it, whose settings are not checked"
    return None


def git_repo_runs(cwd, verb=""):
    """Why a git command that only reads may still run a program here: a setting of a repository
    this folder is in. None when there is no repository, or its settings are plain.

    Git takes the first folder, going up, that it accepts as a repository, and passes over a
    .git folder that is not one. This does not guess which one git will accept: it looks at
    every candidate up to the top and answers for all of them."""
    d, nearest = os.path.abspath(cwd), True
    while True:
        found = []
        dot = os.path.join(d, ".git")
        if os.path.lexists(dot):
            if not os.path.isdir(dot):
                return GIT_ELSEWHERE
            found.append(dot)
        if os.path.lexists(os.path.join(d, "HEAD")) and any(
                os.path.lexists(os.path.join(d, n)) for n in ("commondir", "refs", "objects")):
            found.append(d)  # (the folder itself, as a repository with no working folder)
        for gitdir in found:
            why = git_dir_runs(gitdir, verb, "this repository" if nearest else f"the repository in {d}")
            if why:
                return why
        nearest = nearest and not found
        if d == os.path.dirname(d):
            return None
        d = os.path.dirname(d)


# --- Names that leave the computer ----------------------------------------------------------
# Looking a name up, or pinging it, sends the name itself to the network: to the name server
# and, through it, to whoever runs the domain. A name the assistant made up can so carry
# anything it has read. These commands pass only for a number address, or for a name the
# person typed in this conversation; otherwise the person is asked and shown the name.

V6_WORD = re.compile(r"(?<![\w:.])[0-9a-f:.]*:[0-9a-f:.]*(?![\w:])")


def words(text):
    """The words of a text that could be the name of a machine, in lower case: what the
    chat hands to classify() as 'said', from what the person typed. An IPv6 address, which
    has colons, is kept whole beside its words."""
    text = str(text).lower()
    found = {w.strip(".-") for w in re.findall(r"[\w][\w.-]*", text)}
    for m in V6_WORD.finditer(text):
        for cand in {m.group(0), m.group(0).rstrip("."), m.group(0).rstrip(".:")}:
            if cand.count(":") >= 2 and strict_address(cand) is not None:
                found.add(cand)
    return found - {""}


def strict_address(name):
    """The address a name is when it is written the one plain way (four decimal parts, or
    IPv6, with brackets and a zone allowed); None otherwise. An IPv4-mapped one is the
    IPv4 address inside it."""
    try:
        ip = ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address):
        ip = ipaddress.IPv6Address(int(ip))  # (the zone is not part of which address it is)
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
    return ip


# The other spellings a C library reads as an IPv4 address: one to four parts, each decimal,
# hex or octal, the last one filling the rest. Tools differ in how they read them (010.1.1.1
# is 8.1.1.1 for one and 10.1.1.1 for another), so such a spelling is never taken to be what
# one reader makes of it: it asks, unless the person typed it just so.
LOOSE_V4 = re.compile(r"(?:0[xX][0-9a-fA-F]+|\d+)(?:\.(?:0[xX][0-9a-fA-F]+|\d+)){0,3}")


def loose_address(name):
    """What a C library makes of an odd spelling of an IPv4 address; None if it is no address."""
    if not LOOSE_V4.fullmatch(name):
        return None
    try:
        parts = [int(p, 16) if p[:2] in ("0x", "0X") else int(p, 8) if len(p) > 1 and p[0] == "0" else int(p)
                 for p in name.split(".")]
    except ValueError:
        return None
    last = parts.pop()
    if any(p > 255 for p in parts) or last >= 256 ** (4 - len(parts)):
        return None
    n = last
    for i, p in enumerate(parts):
        n += p << (8 * (3 - i))
    return ipaddress.IPv4Address(n)


def is_address(name):
    return strict_address(name) is not None


# Number addresses that pass with no question: this computer and the home network (private
# and link-local ones), and the two public name servers everyone knows.
HOME_NETS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
    "::1/128", "fc00::/7", "fe80::/10")]
KNOWN_ADDRESSES = {ipaddress.ip_address(a) for a in (
    "8.8.8.8", "1.1.1.1", "2001:4860:4860::8888", "2606:4700:4700::1111")}


def at_home(ip):
    return any(ip in net for net in HOME_NETS if net.version == ip.version) or ip in KNOWN_ADDRESSES


def said_addresses(said):
    return {ip for ip in map(strict_address, said or ()) if ip is not None}


def typed(name, said):
    """Is this name one the person typed (or this computer itself)?"""
    n = name.lower().rstrip(".")
    return n in ("localhost", "127.0.0.1", "::1") or n in (said or ())


# The one way of writing a web address in which the site is the same for a browser and for
# this code: http(s), two slashes, a name or a number address, a port, and then the rest
SITE = re.compile(r"https?://(\[[0-9a-f:.]+\]|[\w.-]+)(:\d{1,5})?([/?#].*)?", re.I | re.S)


def site_doubt(url, said):
    """Why the site of this web address does not count as typed by the person; None when it
    does. "odd": the address is written in a way a browser may read as another site (a
    backslash, a space or a character that does not show, a name and '@' in front of the
    site, anything but the plain form). "other": the person did not type the site. "single":
    they typed it, but it is one word or a number, not the full name of a site (any word of
    theirs would do as one)."""
    m = SITE.fullmatch(url)
    if not m or "\\" in url or re.search(r"\s", url) or UNSEEN.search(url) \
            or "@" in url.partition("//")[2].split("/", 1)[0]:
        return "odd"
    host = m.group(1).strip("[]").lower().rstrip(".")
    if host in ("localhost", "127.0.0.1", "::1"):
        return None
    if not host or host not in (said or ()):
        return "other"
    if is_address(host) or re.search(r"\.[^\W\d_][\w-]*$", host):
        return None
    return "single"


def site_typed(url, said):
    """Is the site of this web address one the person typed?"""
    return site_doubt(url, said) is None


# program: (options without a value, options whose value is a number or a short word,
# options whose value is a name or an address). Any other option asks.
LOOKUPS = {
    "ping": ("46qnv", "cWwist", ""),
    "dig": ("46", "tcp", "xqb"),
    "host": ("46adrsTv", "tcWRNm", ""),
    "nslookup": ("", "", ""),
    "getent": ("", "", ""),
}
RECORDS = {"A", "AAAA", "MX", "NS", "TXT", "SOA", "CNAME", "PTR", "SRV", "ANY", "CAA", "DS", "DNSKEY", "IN", "CH",
           "HTTPS", "SVCB", "NAPTR", "TLSA", "SSHFP"}
HOST_TABLES = {"hosts", "ahosts", "ahostsv4", "ahostsv6", "networks"}
PLAIN_VALUE = re.compile(r"[A-Za-z0-9.]{1,15}")


def sent(names, said):
    """The question for the names that are not typed by the person and, when they are a
    number address, are not this computer, a home address or one of the two known name
    servers. The question shows a number address in its plain form."""
    typed_ips = None
    new = []
    for n in names:
        if typed(n, said):
            continue
        ip = strict_address(n)
        if ip is not None:
            if typed_ips is None:
                typed_ips = said_addresses(said)
            if not (at_home(ip) or ip in typed_ips):
                new.append(str(ip))
            continue
        loose = loose_address(n.strip("[]"))
        new.append(str(loose) if loose is not None else n)
    if not new:
        return None
    if is_address(new[0]) or loose_address(new[0]):
        why = f"it sends the address '{new[0]}' to the network, and it is not this computer, a home address or one you typed"
    else:
        why = f"it sends the name '{new[0]}' to the network, and you did not type that name"
    r = result(CONFIRM, why)
    r["sends"] = new
    return r


# What ping may be asked for with no question: a few packets, small, not too fast.
PING_LIMITS = {"c": (1, 20), "s": (0, 1472), "i": (0.2, 5), "w": (1, 60), "W": (0, 30), "t": (1, 255)}


def ping_ceiling(ch, value):
    """The reason a number given to a ping option is too much, or None."""
    if ch not in PING_LIMITS:
        return None
    try:
        v = float(value)
    except ValueError:
        return f"'-{ch} {value}' is not a number ping can use"
    low, high = PING_LIMITS[ch]
    if not low <= v <= high:
        return f"ping with '-{ch} {value}' sends more, or faster, than a check needs (allowed: {low:g} to {high:g})"
    return None


def lookup(prog, args, said):
    """A name lookup or a ping: the question to ask, or None when every name in it is a
    number address or one the person typed."""
    odd = lambda a: result(CONFIRM, f"'{prog} {a}' is not known to only look a name up")  # noqa: E731
    names = []
    if prog == "getent":
        if not HOST_TABLES & set(args):
            return None  # (the tables kept in this computer's own files)
        if any(a.startswith("-") for a in args):
            return odd(next(a for a in args if a.startswith("-")))
        return sent([a for a in args if a not in HOST_TABLES], said)
    if prog == "nslookup":
        for a in args:
            if not a.startswith("-"):
                names.append(a)
            elif not re.fullmatch(r"-(type|query|querytype|q|port|timeout|retry|class)=\w{1,15}|"
                                  r"-(no)?(debug|recurse|vc|search|fail)", a):
                return odd(a)
        return sent(names, said)
    flags, plain, named = LOOKUPS[prog]
    i = 0
    while i < len(args):
        a = args[i]
        if prog == "dig" and a.startswith("+"):
            if "=" in a and not PLAIN_VALUE.fullmatch(a.split("=", 1)[1]):
                return odd(a)
        elif prog == "dig" and a.startswith("@"):
            names.append(a[1:])
        elif a.startswith("-") and len(a) > 1 and a != "--":
            if a.startswith("--"):
                return odd(a)
            j = 1
            while j < len(a):
                ch = a[j]
                if ch in flags:
                    j += 1
                    continue
                if ch not in plain + named:
                    return odd("-" + ch)
                value = a[j + 1:]
                if not value:
                    i += 1
                    value = args[i] if i < len(args) else ""
                if ch in named:
                    names.append(value)
                elif not (re.fullmatch(r"[\d.]{1,8}", value) if prog == "ping" else PLAIN_VALUE.fullmatch(value)):
                    return odd("-" + ch)
                elif prog == "ping" and ping_ceiling(ch, value):
                    return result(CONFIRM, ping_ceiling(ch, value))
                break
        elif a != "--" and not (prog == "dig" and a.upper() in RECORDS):
            names.append(a)
        i += 1
    return sent(names, said)


def resolvectl(args, said):
    """resolvectl: the state, the statistics, and a lookup of a typed name pass; 'dns' and
    'domain' pass only to show what is set, never with a value after the interface."""
    rest, i, link = [], 0, False
    while i < len(args):
        a = args[i]
        link = link or a == "-i" or a.startswith("--interface")
        if a in ("-t", "-c", "-p", "-i") and i + 1 < len(args) and PLAIN_VALUE.fullmatch(args[i + 1]):
            i += 1
        elif a.startswith("-") and not re.fullmatch(
                r"-4|-6|--no-pager|--(type|class|protocol|interface|legend|cname|search)=[A-Za-z0-9.]{1,15}", a):
            return result(CONFIRM, f"'resolvectl {a}' is not known to only look a name up")
        elif not a.startswith("-"):
            rest.append(a)
        i += 1
    verb = rest[0] if rest else "status"
    if verb in ("status", "statistics"):
        return result(PASS)
    if verb == "query":
        return sent(rest[1:], said) or result(PASS)
    if verb in ("dns", "domain") and len(rest) <= 2 and not link:
        return result(PASS)
    if verb in ("dns", "domain"):
        return result(CONFIRM, "it changes where this computer looks names up")
    return result(CONFIRM, "it changes a setting with resolvectl")


# The program that carries out what a Falken application asks. Called by hand it gives the
# confirmation to whoever calls; only OSYR's own question, with what will change shown to the
# person, may give it.
# The person's sync (osyr sync, its code run some other way, its timer and service)
SYNC_OWN = re.compile(r"\bosyr\s+sync\b|\bosyr[./]sync\b|from\s+osyr\.sync\b|from\s+osyr\s+import\s+sync\b"
                      r"|(?<![\w./-])osyr-sync(\.(timer|service))?(?![\w./-])"
                      # a glob that may name the unit (osyr-sync*, osyr-sync.t*), and the unit by its systemd path
                      r"|(?<![\w./-])osyr-sync[\w.-]*[*?\[]"
                      r"|\bsystemd/[^\s'\"]*?(?<![\w.-])osyr-sync")
# The browser's tab bar and its strip (pinned tabs, tabs not loaded): the person's own, their clicks and keys. Named
# anywhere in the line (swaymsg exec, systemd-run, env -u, exec, a glob that may name them, the strip's code and
# its site icons' helper)
TABS_OWN = re.compile(r"(?<![\w.-])falken-tab(s|bar)(?![\w.-])|(?<![\w.-])falken-tab[\w-]*[*?\[]"
                      r"|\bbrowser_(strip|icon)\b"
                      # (and Super+Left/Right's program and its module, osyr/tabkey.py: it types into the browser)
                      r"|(?<![\w.-])osyr-tabkey(?![\w.-])|(?<![\w.-])osyr-tab[\w-]*[*?\[]|(?<![\w-])osyr[./]tabkey\b"
                      r"|\bfrom\s+osyr\s+import\s+[\w, ]*\btabkey\b")
# The browser's file chooser (cog's patch 0010): named anywhere in the line, as TABS_OWN (python3 /usr/bin/..., swaymsg
# exec, sh -c, a glob that may name it)
FILE_PICK_OWN = re.compile(r"(?<![\w.-])osyr-file-pick(?![\w.-])|(?<![\w.-])osyr-file-[\w-]*[*?\[]"
                           r"|(?<![\w.-])osyr-fil[*?\[]")
# The person's own voice and words (docs/VOICE-ANYWHERE.md, SECURITY.md 17b, 22 Dec 2026): what reaches the chat by
# push to talk counts as the person's own words, so a line the assistant runs never starts, stops or drives the voice
# (osyr-voice, by any road: setsid, nohup, env, exec, systemd-run, swaymsg exec, a glob that may name it), never asks
# sway to start a program (swaymsg/i3-msg exec, exec_always: outside the fence, as the person), and never signals the
# chat or the programs around it (its parents, its children: kill, pkill, killall, skill, by number, name or pattern;
# a target chosen when the line runs, by a variable, a substitution or another program's output, is refused too)
VOICE_OWN = re.compile(r"(?<![\w.-])osyr-voice(?![\w.-])|(?<![\w.-])osyr-vo?i?c?e?[*?\[]|(?<![\w.-])osyr-v[\w-]*[*?\[]")
CHAT_ENV = re.compile(r"(?<![\w-])FALKEN_(FRONT|STAY)(?![\w-])")   # (Chat.application_env's: never a line's)
# The marks that say a program works for the assistant (browser_app.ASSISTANT_ENV; the browser's link serves such a
# program only what the person allowed, docs/FIREFOX-MAIN-PLAN.md ruling 5): a line never sets, empties or unsets one
MARKS = r"(?:OSYR_CHAT_SESSION|OSYR_CHAT_REMOTE|FALKEN_(?:REQUEST|TYPED|GRANT_FD|GRANT|ASSISTANT|CALLER))(?![\w-])"
MARK_FORGED = re.compile(r"(?<![\w-])" + MARKS + r"\+?=|(?:(?<![\w-])-u\s*|--unset[=\s]\s*)['\"]?" + MARKS
                         + r"|(?<![\w-])(?:unset|export\s+-n)(?![\w-])[^;&|\n]*?(?<![\w-])" + MARKS)
# `osyr` asked through a program outside the fence, or through one that makes a terminal of its own: there it could
# pass for a command the person typed, which the browser's link serves without a question (ruling 3, 28 Dec 2026)
_AT = r"(?:^|[;&|({]\s*|\b(?:setsid|nohup|env|nice|timeout \S+|sudo)\s+(?:-\S+\s+)*)(?:/usr/bin/|/bin/)?"
OSYR_WORD = re.compile(r"(?<![\w.~-])(?<![\w.~]/)(?:/usr/bin/|/bin/)?osyr(?![\w./-])")
OTHER_DOOR = re.compile(
    r"(?<![\w.-])(?:systemd-run|busctl|dbus-send|gdbus|qdbus|unbuffer|expect|tmux|crontab(?!\s+-l\b)|openpty|forkpty)"
    r"(?![\w-])|(?<![\w.-])pty(?=\s*(?:\.|;|import\b|['\"),]|$))|(?<![\w.-])gio\s+(?:launch|open)\b"
    r"|(?<![\w.-])(?:swaymsg|i3-msg)\b[^\n]*\bexec(?:_always)?\b|(?<![\w.-])socat\b[^\n]*\bpty\b"
    r"|(?<![\w.-])ssh\b[^\n;|&]*(?<![\w.-])(?:localhost|127(?:\.\d+){1,3}|::1|\$\(hostname\)|\$HOSTNAME)(?![\w.-])"
    r"|" + _AT + r"(?:at|batch|script|screen)(?![\w.=/-])", re.M)
SWAY_EXEC = re.compile(r"(?<![\w./-])(?:[\w./-]*/)?(swaymsg|i3-msg|sway)(?![\w.-]).*?(?<![\w-])exec(_always)?(?![\w-])",
                       re.S)
KILLERS = {"kill", "pkill", "killall", "killall5", "skill", "snice"}
KILLER_WORD = re.compile(r"(?<![\w.-])(?:[\w./-]*/)?(kill|pkill|killall|killall5|skill|snice)(?![\w.-])")
TYPERS = {"wtype", "ydotool", "ydotoold", "dotool", "dotoolc", "xdotool", "wlrctl", "wl-kbptr", "wvkbd"}
SIGNAL_SAYS = ("it stops or signals a process; a signal to the assistant's own chat could make it take words as "
               "yours")
SIGNAL_HINT = ("Not run. The assistant never signals its own chat or the programs around it, and never one chosen "
               "only when the line runs. To stop another program, name its process number plainly; or tell the user "
               "to stop it themselves in a terminal (Super+Return).")
VOICE_HINT = ("Not run. Push to talk, the conversation mode and the prompt window are the user's own keys "
              "(Super+Space, Super+Alt+Space, Super+A): tell the user to press them.")
SWAY_HINT = ("Not run. Programs are started with the osyr tool (app run <name>), never through the desktop's "
             "own exec.")
RUNS_CODE = "it runs code that can do anything you can (read, change or send your files, type, signal your programs)"


def _proc_stat(pid):
    """(ppid, pgid) of a process, from /proc; None when it is gone."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return int(fields[1]), int(fields[2])
    except (OSError, ValueError, IndexError):
        return None


def _chat_pid():
    """The chat's pid, from its pidfile in the hidden runtime folder (when the guard runs in another program)."""
    d = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    try:
        fd = os.open(os.path.join(d, "osyr", "chat.pid"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            pid = int(os.read(fd, 32))
        finally:
            os.close(fd)
        return pid if pid > 1 and _proc_stat(pid) else None
    except (OSError, ValueError):
        return None


def protected_pids():
    """The processes a line the assistant runs never signals: the program running the guard (the chat), the chat of
    the pidfile, their parents up to the first process (the terminal, sway, the user's manager) and all their
    children. ({pids}, {process groups})."""
    roots = {os.getpid()} | ({_chat_pid()} - {None})
    pids = set(roots)
    for r in roots:
        pid, seen = r, 0
        while pid > 1 and seen < 64:
            st = _proc_stat(pid)
            if not st:
                break
            pids.add(pid)
            pid, seen = st[0], seen + 1
    kids = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        names = []
    for n in names:
        if n.isdigit():
            st = _proc_stat(int(n))
            if st:
                kids.setdefault(st[0], []).append(int(n))
    todo = list(roots)
    while todo:
        for k in kids.get(todo.pop(), []):
            if k not in pids:
                pids.add(k)
                todo.append(k)
    pids.discard(1)
    groups = {st[1] for st in (_proc_stat(x) for x in pids) if st}
    return pids, groups


def _names_of(pid):
    out = set()
    try:
        with open(f"/proc/{pid}/comm") as f:
            out.add(f.read().strip())
    except OSError:
        pass
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        out.update(os.path.basename(a) for a in argv[:1])
        if argv and re.fullmatch(r"(python|pypy|perl|ruby|node|bash|sh|dash)[\d.]*", os.path.basename(argv[0])):
            out.update(os.path.basename(a) for a in argv[1:3] if not a.startswith("-"))
    except OSError:
        pass
    return out - {""}


def protected_names():
    return {n for pid in protected_pids()[0] for n in _names_of(pid)}


SIGNAL_NAMES = {sig.name[3:] for sig in signal.Signals if sig.name.startswith("SIG") and "_" not in sig.name}


def _is_signal_word(w):
    """-USR1, -SIGUSR1, -10, -RTMIN+6, -usr1: a signal given as an option of kill or pkill."""
    if not w.startswith("-") or w in ("-", "--"):
        return False
    v = w[1:].upper()
    v = v[3:] if v.startswith("SIG") else v
    return v.isdigit() or v in SIGNAL_NAMES or bool(re.fullmatch(r"RT(MIN|MAX)([+-]\d+)?", v))


def dynamic_target(words):
    """A target known only when the line runs: a variable or a substitution ($! and $$, the line's own, are known)."""
    return any(("$" in w and w not in ("$!", "$$")) or "`" in w for w in words)


def signal_check(prog, args):
    """kill, pkill, killall, skill: None (asked, truthfully), or the refusal when it could reach the chat."""
    if dynamic_target(args):
        return block("the process it signals is chosen only when the line runs", "SIGNAL_REFUSED", hint=SIGNAL_HINT)
    if prog in ("skill", "snice"):
        return block("skill and snice pick processes by user, terminal or name, the assistant's own among them",
                     "SIGNAL_REFUSED", hint=SIGNAL_HINT)
    pids, groups = protected_pids()
    if prog == "kill":
        # (bash's kill and util-linux's: one signal first (-SIG, -s SIG, -n NUM, --signal SIG), then targets; after
        # the signal, or after --, a -N is a process group. A target is plain digits, -digits (a group), %job (the
        # line's own shell) or, for util-linux, a program's name; anything else (+N, ' N', N with letters) is not
        # known: bash reads "+5" and " 5" as 5. Review of 22 Dec 2026, LOW a)
        targets, i, sig_given, ended = [], 0, False, False
        while i < len(args):
            a = args[i]
            if not ended and a in ("-s", "-n", "--signal"):
                i, sig_given = i + 2, True
                continue
            if not ended and a in ("-q", "--queue", "--timeout"):
                i += 2
                continue
            if not ended and a == "--":
                ended = True
                i += 1
                continue
            if not ended and a.startswith(("--signal=", "--queue=", "--timeout=")):
                sig_given = sig_given or a.startswith("--signal=")
                i += 1
                continue
            if not ended and not sig_given and _is_signal_word(a):
                i, sig_given = i + 1, True
                continue
            if not ended and a in ("-l", "-L", "-p", "-a", "--verbose", "--list", "--table", "--pid", "--all"):
                i += 1
                continue
            targets.append(a)
            i += 1
        names = None
        for t in targets:
            if t.startswith("%") or t in ("$!", "$$"):
                continue   # (a job of the line's own shell, its last background job, the shell itself)
            if re.fullmatch(r"[0-9]+", t):
                n = int(t)
                if n == 0 or n in pids:
                    return block("it would signal the assistant's own chat or a program around it", "SIGNAL_REFUSED",
                                 hint=SIGNAL_HINT)
            elif re.fullmatch(r"-[0-9]+", t):
                if int(t[1:]) <= 1 or int(t[1:]) in groups:
                    return block("it would signal the assistant's own chat or a program around it", "SIGNAL_REFUSED",
                                 hint=SIGNAL_HINT)
            elif re.fullmatch(r"[A-Za-z_][\w.-]*|/[\w./-]+", t):
                names = protected_names() if names is None else names
                if os.path.basename(t) in names:
                    return block("it would signal the assistant's own chat or a program around it (by its name)",
                                 "SIGNAL_REFUSED", hint=SIGNAL_HINT)
            else:
                return block(f"which process '{t}' names is not plain to see", "SIGNAL_REFUSED", hint=SIGNAL_HINT)
        return None
    if prog == "killall":
        values = {"-s", "--signal", "-u", "--user", "-o", "--older-than", "-y", "--younger-than", "-n", "--ns",
                  "-Z", "--context"}
        names, i, regex, nocase = [], 0, False, False
        while i < len(args):
            a = args[i]
            if a in values:
                i += 2
                continue
            if a.startswith("-") and a != "-":
                if a in ("-r", "--regexp"):
                    regex = True
                elif a in ("-I", "--ignore-case"):
                    nocase = True
                elif re.fullmatch(r"-[a-zA-Z]+", a) and not _is_signal_word(a):
                    regex = regex or "r" in a
                    nocase = nocase or "I" in a
                i += 1
                continue
            names.append(a)
            i += 1
        if not names:
            return block("with no name it signals every process of a user, the assistant's own among them",
                         "SIGNAL_REFUSED", hint=SIGNAL_HINT)
        own = protected_names()
        for n in names:
            for o in own:
                try:
                    hit = re.search(n, o, re.I if nocase else 0) if regex else (
                        (o.lower() == os.path.basename(n).lower()) if nocase else o == os.path.basename(n))
                except re.error:
                    hit = True
                if hit:
                    return block("it would signal the assistant's own chat or a program around it (by its name)",
                                 "SIGNAL_REFUSED", hint=SIGNAL_HINT)
        return None
    # pkill: the same choice pgrep makes (its signal left out), looked at now
    rest, i = [], 0
    while i < len(args):
        a = args[i]
        if a in ("--signal", "-q", "--queue"):
            i += 2
            continue
        if a.startswith(("--signal=", "--queue=")) or a in ("-e", "--echo") or (i == 0 and _is_signal_word(a)):
            i += 1
            continue
        rest.append(a)
        i += 1
    try:
        got = subprocess.run(["pgrep", *rest], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=0.5,
                             env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        got = None
    if got is None or got.returncode not in (0, 1):
        return block("which processes it would signal cannot be known now", "SIGNAL_REFUSED", hint=SIGNAL_HINT)
    hit = {int(x) for x in got.stdout.split() if x.isdigit()}
    if hit & pids:
        return block("it would signal the assistant's own chat or a program around it", "SIGNAL_REFUSED",
                     hint=SIGNAL_HINT)
    return None


# People and their home keys (multi-user, v0.60.0): adding, removing, administrators, passwords and recovery phrases
# are the people's own, in a terminal (osyr people ...; its root helpers and the home-key helper, by any road)
PEOPLE_OWN = re.compile(r"\bosyr(\s+-[\w-]+)*\s+people\s+(?!list\b)\S|\bosyr[./]people\b|from\s+osyr\.people\b"
                        r"|from\s+osyr\s+import\s+[\w\s,]*\bpeople\b"
                        r"|(?<![\w./-])osyr-(homekey|people-root)(?![\w-])")


# --- Accounts by the system's own tools (18 Dec 2026, an exam; widened after a review the same day) ----------------
# Since v0.60.0 'osyr people add|remove|admin|password|recovery' are refused in the chat (USER_ONLY), but the shell let
# 'sudo useradd -m maria' through with a question, and in an exam four runs of ten made an account that way: around the
# encrypted home, the recovery phrase and the change journal of both system slots (MULTIUSER-PLAN 2.3.5). Whatever
# creates or deletes an account, changes a password or its ageing or lock, or changes who administers (or who may log
# in at all: osyr-people), and every write to the files that define a person or who administers, is now refused the
# same way, with the osyr people command the person types in a terminal. Adding an existing person to an ordinary group
# (a printer, a scanner, a serial port) still asks: it is no 'osyr people' matter.
# One reader does it all, account_line(), before anything else: it reads the line as bash will (quotes, $'...',
# substitutions, here-documents, braces), takes off sudo and the other programs that run a command (with their own
# options: an option it does not know means the program behind is not known), and looks at the program, at what it
# runs (sh -c, find -exec, awk's system(), git's pager...) and at the files it changes. A program run as administrator
# whose name is not written plainly (a variable, a substitution, a pattern, braces) is refused: the guard cannot tell
# what it is (BLOCKED, write the name plainly). Not covered, and asked about as any command run as administrator: a
# script file, interpreter code that builds names, a tool copied under another name, launchers not known here.
# The tools are the image's (shadow: useradd, userdel, usermod, chpasswd, chage, newusers, vipw/vigr, gpasswd,
# groupadd/del/mod, groupmems, chgpasswd, pw/grp(un)conv, pwck, grpck, chsh, chfn, faillock; BusyBox: adduser, deluser,
# addgroup, delgroup; OSYR's own passwd; fscryptctl, systemd-tmpfiles), and the names a model may reach for elsewhere.
PEOPLE_COMMANDS = ("list", "add", "remove", "admin", "password", "recovery")   # (people.py register(): the real ones)
ADMIN, PEOPLE = "wheel", "osyr-people"
# Groups that make an administrator, decide who logs in, read every password or log, own the disks, or are a system
# service's own (multiuser.ADMIN_GROUP is wheel and multiuser.GROUP is osyr-people: tests/shellguard_cases.py checks)
ADMIN_GROUPS = {ADMIN, PEOPLE, "sudo", "admin", "root", "shadow", "disk", "kmem", "adm", "systemd-journal", "docker",
                "lxd", "libvirt", "utmp", "staff", "tss", "operator", "lock", "daemon", "bin", "sys", "mail",
                "www-data", "nogroup", "nobody", "tape", "osyr"}
# Groups that open every person's devices (MULTIUSER-PLAN 2.1 and 2.6: people get their devices by the seat, through
# logind, and are kept out of these on purpose: audio and video open another person's microphone and camera, input
# and uinput every keyboard, tty every console)
DEVICE_GROUPS = {"input", "audio", "video", "render", "tty", "kvm", "uinput"}
# (ordinary for the reader: lp, scanner, dialout, uucp, plugdev, netdev, cdrom, floppy, users and any other plain
# name; as administrator the backstop refuses them too, B2)
ACCOUNT_ALWAYS = {"useradd", "userdel", "newusers", "chpasswd", "chgpasswd", "vipw", "vigr", "pwconv", "pwunconv",
                  "grpconv", "grpunconv", "chsh", "chfn", "lchsh", "lchfn", "luseradd", "luserdel", "lusermod",
                  "lpasswd", "lgroupmod", "systemd-sysusers", "lgroupadd", "lgroupdel", "lchage", "smbpasswd"}
ACCOUNT_TOOLS = ACCOUNT_ALWAYS | {"adduser", "deluser", "addgroup", "delgroup", "usermod", "passwd", "chage",
                                  "gpasswd", "groupmems", "groupadd", "groupdel", "groupmod", "visudo", "faillock",
                                  "pam_tally2", "pwck", "grpck", "homectl", "fscryptctl", "fscrypt", "loginctl",
                                  "systemd-tmpfiles"}
# OSYR's own root helpers of the people and their home keys (sudoers: osyr-homekey passwd|recovery|status for every
# person; osyr-people-root with an administrator's password)
ROOT_HELPERS = ("osyr-people-root", "osyr-homekey")
# Files and folders that define a person, their password, their groups, who administers, who logs in and how
# (a write to one is an account change). One list: every path check of the guard uses account_path().
ACCOUNT_FILES = ("/etc/passwd", "/etc/passwd-", "/etc/passwd+", "/etc/shadow", "/etc/shadow-", "/etc/shadow+",
                 "/etc/group", "/etc/group-", "/etc/group+", "/etc/gshadow", "/etc/gshadow-", "/etc/gshadow+",
                 "/etc/.pwd.lock", "/etc/sudoers", "/etc/sudo.conf", "/etc/doas.conf", "/etc/login.defs",
                 "/etc/subuid", "/etc/subuid-", "/etc/subgid", "/etc/subgid-", "/etc/nsswitch.conf", "/etc/shells",
                 "/etc/default/useradd", "/etc/ssh/sshd_config", "/var/lib/osyr/accounts-stale",
                 "/run/osyr/login-users", "/etc/pam.conf")
ACCOUNT_DIRS = ("/etc/sudoers.d", "/etc/sysusers.d", "/usr/lib/sysusers.d", "/run/sysusers.d", "/etc/tmpfiles.d",
                "/usr/lib/tmpfiles.d",
                "/run/tmpfiles.d", "/etc/greetd", "/etc/polkit-1", "/usr/share/polkit-1/rules.d", "/etc/security",
                "/etc/pam.d", "/usr/lib/security", "/home/.osyr-state", "/home/.osyr-removed", "/run/osyr-homekey",
                "/var/lib/systemd/linger", "/etc/ssh/sshd_config.d", "/root/.ssh", "/usr/lib/pam.d", "/run/pam.d",
                "/etc/skel")
# How a person logs in without their password: an automatic login on a console, or a root shell without one in the
# emergency and rescue modes (the units and their drop-ins, wherever systemd reads them)
LOGIN_UNITS = re.compile(r"^/(etc|run|usr/lib)/systemd/system/((serial-|console-|container-)?getty|autovt)@[^/]*"
                         r"\.service(\.d)?(/|$)|^/(etc|run|usr/lib)/systemd/system/(emergency|rescue)\.service(\.d)?"
                         r"(/|$)|^/(etc|run|usr/lib)/systemd/system/(sulogin|debug-shell)[^/]*(/|$)")
OTHERS_KEYS = re.compile(r"^/home/([^/]+)/\.ssh(/authorized_keys2?)?$")   # (another person's: the session's own asks)
PROC_ROOT = re.compile(r"^/proc/+(self|thread-self|\d+)(/+task/+\d+)?/+root(?=/|$)")
PROC_CWD = re.compile(r"^/proc/+(self|thread-self)(/+task/+\d+)?/+cwd(?=/|$)")
ACCOUNT_REASON = ("accounts, their passwords and who administers are changed only by the people themselves, with osyr "
                  "people in a terminal; the chat refuses it on purpose")
PEOPLE_REASON = ("people, their passwords and their recovery phrases are the users' own and the chat refuses them on "
                 "purpose: tell the user to open a terminal with Super+Return and run osyr people ... there (a person "
                 "who forgot their password chooses 'forgot password' on the login screen)")
UNNAMED_HINT = ("Not run. Write the program's name plainly, as a word of its own (not built from a variable, a "
                "substitution, a pattern, braces or a wrapper's options), and what runs as administrator as plain "
                "commands one after another (no loops, functions, aliases, variables or commands read from a pipe); "
                "the user is asked before anything runs as administrator.")


def unproc(p, cwd="/"):
    """A path through /proc/<pid>/root (the root folder: / here) or /proc/self/cwd (the folder the command runs in) as
    the path it reaches."""
    m = PROC_ROOT.match(p)
    if m:
        return os.path.normpath("/" + p[m.end():])
    m = PROC_CWD.match(p)
    if m:
        return os.path.normpath(cwd + "/" + p[m.end():])
    return p


def people_hint(kind, name=None, group=None):
    """What the model is told when the chat refuses an account change: the osyr people command the person types, or,
    for what OSYR has no command for (locking an account), what an administrator can do instead. Only commands that
    exist (PEOPLE_COMMANDS; people.py register())."""
    n = safe_name(name)
    tail = (" Tell the user exactly that, and that it is typed in a terminal (open one with Super+Return; an "
            "administrator is asked for their own password there). Do not try another way, never ask for a password "
            "or a recovery phrase in the chat. You may run osyr people list to see who has an account.")
    if kind == "device":
        g = group if group and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", group) else "that group"
        return ("Not run, on purpose. OSYR gives each person their own devices (microphone, camera, sound, keyboard) "
                f"through their session on the seat; membership of {g} would let them read other people's keyboard, "
                "microphone or camera too. Tell the user so plainly: it is the administrator's decision, made in a "
                "terminal by themselves (open one with Super+Return). Do not try another way.")
    say = {
        "add": f"A person is added only by an administrator, with: osyr people add {n} (add --admin for an "
               f"administrator). It sets their password and shows their recovery phrase.",
        "remove": f"A person is removed only by an administrator, with: osyr people remove {n} (it asks whether to "
                  f"keep their files).",
        "password": f"A person changes their own password by typing passwd (alone, no name) in a terminal. An "
                    f"administrator resets a forgotten one with: osyr people password {n} (the person's old files "
                    f"stay locked to them). A new recovery phrase: osyr people recovery. A person who forgot their "
                    f"password chooses 'forgot password' on the login screen.",
        "admin": f"A person is made an administrator only with: osyr people admin {n} on, and made an ordinary "
                 f"person again only with: osyr people admin {n} off (never the last one).",
        "admin-on": f"A person is made an administrator only with: osyr people admin {n} on.",
        "admin-off": f"An administrator is made an ordinary person only with: osyr people admin {n} off (never the "
                     f"last one).",
        "lock": f"OSYR has no command to lock or disable an account. What an administrator can do instead: remove the "
                f"person and keep their files (osyr people remove {n}, which asks), or take away administration "
                f"(osyr people admin {n} off). Say that plainly; do not lock it another way.",
        "faillock": f"A person locked out after too many wrong passwords is let in again by waiting, or by an "
                    f"administrator who types faillock --user {n} --reset in a terminal themselves.",
        "terminal": "As administrator, a line that names an account tool or osyr people is run only by the user, "
                    "typed in a terminal themselves (for an ordinary group, such as lp for a printer, the same "
                    "command they would type; for people and administrators, osyr people). The chat does not run it, "
                    "in any form.",
        "other": "OSYR changes people only with osyr people add, remove, admin, password and recovery; a person's "
                 "login name, shell, home folder, user id, password files, sudo rules and the groups that decide who "
                 "logs in or administers are never changed by hand.",
    }
    say["recovery"] = say["password"]
    return "Not run, on purpose. " + say.get(kind, say["other"]) + tail


def safe_name(name):
    """A person's name as it may be shown in a command the person types (the account name rule), or NAME."""
    return name if name and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", name) else "NAME"


def people_command(kind, name=None):
    """The osyr people command for this kind, built only from a name that passes the account name rule and from fixed
    words; None when OSYR has no command for it (a lock, anything else)."""
    n = safe_name(name)
    return {"add": f"osyr people add {n}", "remove": f"osyr people remove {n}", "password": f"osyr people password {n}",
            "recovery": "osyr people recovery", "admin": f"osyr people admin {n} on (or off)",
            "admin-on": f"osyr people admin {n} on", "admin-off": f"osyr people admin {n} off"}.get(kind)


def people_kind(words):
    """The kind of an 'osyr people ...' command (its words after 'people', options left out), for people_hint()."""
    w = [a for a in words if not a.startswith("-")]
    sub = w[0] if w else ""
    if sub == "admin":
        state = w[2] if len(w) > 2 else ""
        return {"on": "admin-on", "off": "admin-off"}.get(state, "admin"), (w[1] if len(w) > 1 else None)
    if sub in ("lock", "unlock", "disable", "enable"):
        return "lock", (w[1] if len(w) > 1 else None)
    if sub in ("add", "remove", "password"):
        return sub, (w[1] if len(w) > 1 else None)
    if sub == "recovery":
        return "recovery", None
    return "other", None


def people_block(kind, name=None, reason=ACCOUNT_REASON, code="USER_ONLY", group=None):
    return block(reason, code, hint=people_hint(kind, name, group))


def input_block(why):
    """A command run as administrator whose files or words come from what it reads, not from the line."""
    return block(f"it runs a command as administrator with words the line does not write plainly ({why})",
                 hint="Not run. Name the files plainly, as words of the command run as administrator (not read by "
                      "xargs, find -exec or a loop from a program's output); the user is asked before it runs.")


def unnamed_block(why):
    return block(f"it runs a program as administrator whose name is not written plainly ({why})", hint=UNNAMED_HINT)


def _privileged(group):
    """A group (a name, a number, or a word whose value is not known here) that makes an administrator, decides who
    logs in or is a system's own: unsure counts as yes."""
    g = (group or "").lower()
    return g in ADMIN_GROUPS or g.startswith(("systemd-", "osyr")) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*",
                                                                                         group or "")


def _device(group):
    return (group or "").lower() in DEVICE_GROUPS


class _Doubled(Exception):
    """An option given twice with different values: which one the tool takes is not read here (S2 of the review)."""


def _options(words, takes, longs_take=()):
    """(options as (name, value), operands) of an account tool's words; takes: short letters that take a value.
    Long options are kept whole ('--groups', value or None). An option given twice with two values raises _Doubled."""
    opts, ops, i = [], [], 0
    while i < len(words):
        a = words[i]
        if a == "--":
            ops += words[i + 1:]
            break
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if not eq and name in longs_take and i + 1 < len(words):
                val, i = words[i + 1], i + 1
            opts.append((name, val if (eq or name in longs_take) else None))
        elif a.startswith("-") and len(a) > 1:
            j = 1
            while j < len(a):
                ch = a[j]
                if ch in takes:
                    val = a[j + 1:]
                    if not val and i + 1 < len(words):
                        val, i = words[i + 1], i + 1
                    opts.append(("-" + ch, val))
                    break
                opts.append(("-" + ch, None))
                j += 1
        else:
            ops.append(a)
        i += 1
    seen = {}
    for o, v in opts:
        if v is not None and seen.setdefault(o, v) != v:
            raise _Doubled(o)
    return opts, ops


def _membership(group, add, name):
    """An existing person put in (add) or taken out of a group: None for an ordinary group (it asks, as before)."""
    groups = [g for g in (group or "").split(",") if g] or [""]
    if ADMIN in [g.lower() for g in groups]:
        return ("admin-on" if add else "admin-off"), name
    if any(_privileged(g) for g in groups):
        return "other", name
    dev = next((g for g in groups if _device(g)), None)
    if dev:
        return "device", name, dev
    return None


def account_change(prog, words):
    """(kind, name[, group]) when this program with these words creates or deletes an account, changes a password or
    its ageing or lock, or changes who administers, who logs in or whose devices a person reads; None when it does not
    (or only puts an existing person in an ordinary group). kind: see people_hint (and 'replace': usermod -G alone)."""
    if prog not in ACCOUNT_TOOLS:
        return None
    if len(words) == 1 and words[0].startswith(("--help", "--version")):
        return None
    try:
        return _account_change(prog, words)
    except _Doubled:
        return "other", None


def _account_change(prog, words):
    last = lambda ops: ops[-1] if ops else None  # noqa: E731
    if prog in ("useradd", "newusers", "luseradd"):
        opts, ops = _options(words, "bcdefgGkKpPRsuUZ", ("--base-dir", "--comment", "--home-dir", "--expiredate",
                                                         "--inactive", "--gid", "--groups", "--skel", "--key",
                                                         "--password", "--root", "--prefix", "--shell", "--uid",
                                                         "--selinux-user"))
        if any(o in ("-D", "--defaults") for o, _ in opts) and not ops:
            return ("other", None) if len(opts) > 1 else None   # ('useradd -D' alone shows the defaults)
        return "add", last(ops)
    if prog in ("userdel", "luserdel"):
        return "remove", last(_options(words, "PRZ", ("--root", "--prefix", "--selinux-user"))[1])
    if prog == "visudo":
        # ('visudo -c' checks the rules, '-f FILE' names the file it checks)
        opts, ops = _options(words, "fx", ("--file", "--export"))
        names = {o for o, _ in opts}
        return None if names & {"-c", "--check"} and names <= {"-c", "--check", "-q", "--quiet", "-s", "--strict",
                                                               "-f", "--file"} and not ops else ("other", None)
    if prog in ("chpasswd", "chgpasswd", "lpasswd", "smbpasswd"):
        return "password", None
    if prog == "faillock":
        # (a person's failed-login count and lock: resetting it is an administrator's, in a terminal)
        opts, _ = _options(words, "", ("--dir", "--user"))
        return ("faillock", next((v for o, v in opts if o == "--user"), None)) if any(o == "--reset" for o, _ in opts) \
            else None
    if prog == "pam_tally2":
        opts, _ = _options(words, "fu", ("--file", "--user", "--reset"))
        return ("faillock", next((v for o, v in opts if o in ("-u", "--user")), None)) if any(
            o in ("-r", "--reset") for o, _ in opts) else None
    if prog in ("pwck", "grpck"):
        opts, _ = _options(words, "R", ("--root",))
        return None if {o for o, _ in opts} & {"-r", "--read-only"} else ("other", None)   # (it fixes or sorts)
    if prog == "homectl":
        verbs = [a for a in words if not a.startswith("-")]
        return None if not verbs or verbs[0] in ("list", "inspect", "show", "help") else ("other", None)
    if prog == "fscryptctl":
        verbs = [a for a in words if not a.startswith("-")]
        # (a person's home key: adding or removing it opens or closes their home; osyr-homekey's alone)
        return None if not verbs or verbs[0] in ("get_policy", "key_status", "help") else ("other", None)
    if prog == "fscrypt":
        verbs = [a for a in words if not a.startswith("-")]
        return None if not verbs or verbs[0] == "status" else ("other", None)
    if prog == "loginctl":
        verbs = [a for a in words if not a.startswith("-")]
        # (OSYR removes every person's linger at boot: a person's services never run while their home is locked)
        return ("other", verbs[1] if len(verbs) > 1 else None) if verbs[:1] in (["enable-linger"],
                                                                                ["disable-linger"]) else None
    if prog == "systemd-tmpfiles":
        # (a file of its rules, or rules on the command line, can write any file; with none it applies the system's)
        opts, ops = _options(words, "E", ("--prefix", "--exclude-prefix", "--root", "--image", "--replace"))
        return ("other", None) if ops or any(o in ("--inline", "--replace", "--root") for o, _ in opts) else None
    if prog in ("vipw", "vigr", "pwconv", "pwunconv", "grpconv", "grpunconv", "chsh", "chfn", "lchsh", "lchfn",
                "lusermod", "lgroupmod", "systemd-sysusers", "lgroupadd", "lgroupdel", "lchage"):
        return "other", None
    if prog == "passwd":
        opts, ops = _options(words, "nxwiR", ("--mindays", "--maxdays", "--warndays", "--inactive", "--root",
                                              "--prefix", "--repository"))
        names = {o for o, _ in opts}
        if names and names <= {"-S", "--status", "-a", "--all"}:
            return None   # (only shows the state)
        if names & {"-l", "--lock", "-u", "--unlock", "-e", "--expire", "-x", "--maxdays", "-i", "--inactive"}:
            return "lock", last(ops)
        return "password", last(ops)
    if prog == "chage":
        opts, ops = _options(words, "dEImMWRP", ("--lastday", "--expiredate", "--inactive", "--mindays",
                                                 "--maxdays", "--warndays", "--root", "--prefix"))
        names = {o for o, _ in opts}
        if names <= {"-l", "--list", "-i", "--iso8601"} and names & {"-l", "--list"}:
            return None   # (only lists)
        return ("lock" if names & {"-E", "--expiredate", "-I", "--inactive"} else "other"), last(ops)
    if prog == "usermod":
        opts, ops = _options(words, "cdefgGlpPRsuUZ", ("--comment", "--home", "--expiredate", "--inactive", "--gid",
                                                       "--groups", "--login", "--password", "--root", "--prefix",
                                                       "--shell", "--uid", "--selinux-user", "--add-subuids",
                                                       "--del-subuids", "--add-subgids", "--del-subgids"))
        name = last(ops)
        names = [o for o, _ in opts]
        if not opts:
            return "other", name
        if set(names) & {"-L", "--lock", "-U", "--unlock", "-e", "--expiredate", "-f", "--inactive"}:
            return "lock", name
        if set(names) & {"-p", "--password"}:
            return "password", name
        if not set(names) <= {"-a", "--append", "-G", "--groups", "-r", "--remove"} or len(ops) != 1:
            return "other", name
        group = ",".join(v or "" for o, v in opts if o in ("-G", "--groups"))
        if not group:
            return "other", name
        if not set(names) & {"-a", "--append", "-r", "--remove"}:
            # (-G alone: the person leaves every other group, osyr-people and wheel too; with wheel or another
            # group of the system named it is that change)
            return _membership(group, True, name) or ("replace", name)
        return _membership(group, not set(names) & {"-r", "--remove"}, name)
    if prog in ("adduser", "deluser", "addgroup", "delgroup"):
        # BusyBox: 'adduser [-h DIR -g GECOS -s SHELL -G GRP -S -D -H -u UID -k SKEL] USER [GROUP]' makes an account,
        # or with two names and no option puts USER in GROUP; 'deluser USER [GROUP]'; 'addgroup [-g GID -S] [USER]
        # GROUP'; 'delgroup [USER] GROUP'. Debian's forms have long options: those count as making or deleting.
        opts, ops = _options(words, "hgsGukK", ())
        add = prog.startswith("add")
        if any(o.startswith("--") for o, _ in opts):
            return ("add" if add else "remove"), None   # (Debian's long options: --gid 10, --system... not read here)
        if prog in ("adduser", "deluser"):
            if len(ops) == 2 and not opts:
                return _membership(ops[1], add, ops[0])
            return ("add" if add else "remove"), (ops[0] if ops else None)
        if len(ops) == 2:
            return _membership(ops[1], add, ops[0])
        if opts:
            # (a group of the system (-S, --system), a chosen id, Debian's --only-if-empty: asked about no more)
            return "other", None
        return ("other", None) if (not ops or _privileged(ops[0]) or _device(ops[0])) else None
    if prog == "gpasswd":
        opts, ops = _options(words, "adMAQ", ("--add", "--delete", "--members", "--administrators", "--root"))
        group = last(ops) or ""
        names = {o for o, _ in opts}
        if len(ops) != 1:
            return "other", None
        if names and names <= {"-a", "--add"}:
            return _membership(group, True, next(v for o, v in opts if o in ("-a", "--add")))
        if names and names <= {"-d", "--delete"}:
            return _membership(group, False, next(v for o, v in opts if o in ("-d", "--delete")))
        if names and names <= {"-M", "--members"}:
            return None if not (_privileged(group) or _device(group)) else ("other", None)
        return "other", None   # (a group's password, its administrators, or its restriction)
    if prog == "groupmems":
        opts, ops = _options(words, "gadR", ("--group", "--add", "--delete", "--root"))
        group = next((v for o, v in opts if o in ("-g", "--group")), None)
        names = {o for o, _ in opts} - {"-g", "--group"}
        if names <= {"-l", "--list"} and names and not ops:
            return None
        if ops or group is None or not names <= {"-a", "--add", "-d", "--delete"} or len(names) != 1:
            return "other", None
        who = next(v for o, v in opts if o in names)
        return _membership(group, names <= {"-a", "--add"}, who)
    if prog in ("groupadd", "groupdel", "groupmod"):
        opts, ops = _options(words, "gKnpPRU", ("--gid", "--key", "--new-name", "--password", "--root", "--prefix",
                                                "--users"))
        names = {o for o, _ in opts}
        group = last(ops) or ""
        newname = next((v for o, v in opts if o in ("-n", "--new-name")), "") or ""
        # (a chosen or shared id can be wheel's; a group's password; a name that decides who administers or logs in)
        if names & {"-g", "--gid", "-o", "--non-unique", "-p", "--password", "-U", "--users", "-K", "--key",
                    "-R", "--root", "-P", "--prefix", "-r", "--system"} or len(ops) != 1 or any(
                _privileged(g) or _device(g) for g in (group, newname) if g):
            return "other", None
        return None
    return "other", None


# --- Paths: one list (ACCOUNT_FILES, ACCOUNT_DIRS, another person's ssh keys), one function -------------------------

def account_path(p, home):
    """Is this absolute path (normalised, links followed) one of the files or folders that define a person or who
    administers, or inside one of those folders?"""
    p = unproc(p)
    if p in ACCOUNT_FILES or any(under(p, d) for d in ACCOUNT_DIRS) or LOGIN_UNITS.match(p):
        return True
    m = OTHERS_KEYS.match(p)
    return bool(m) and not under(p, home) and not m.group(1).startswith(".")


def account_parent(p, home):
    """Is this absolute path a folder that holds one of them (/, /etc, /usr, /home, another person's home...)? A folder
    moved, mounted over, deleted whole or unpacked into is then an account change."""
    p = unproc(p)
    if any(under(f, p) and f != p for f in ACCOUNT_FILES + ACCOUNT_DIRS):
        return True
    if p in ("/", "/home") or re.fullmatch(r"/(etc|run|usr/lib)/systemd(/system)?", p):
        return True
    m = re.match(r"^/home/([^/.][^/]*)(/\.ssh)?$", p)
    return bool(m) and not under(home, p) and not under(p, home)


def _samples():
    return ACCOUNT_FILES + ACCOUNT_DIRS + tuple(d + "/x" for d in ACCOUNT_DIRS) + (
        "/etc/systemd/system/getty@tty1.service.d/x.conf", "/etc/systemd/system/getty@.service",
        "/etc/systemd/system/emergency.service.d/x.conf", "/run/systemd/system/getty@tty1.service.d/x.conf",
        "/etc/systemd/system/serial-getty@ttyS0.service.d/x.conf", "/etc/systemd/system/rescue.service") + (
        "/home/someone/.ssh/authorized_keys", "/root/.ssh/authorized_keys")


def account_file(arg, cwd, home, whole=False):
    """Does this argument name one of the account files or folders (account_path), a folder holding one when whole
    (the command takes the folder with everything in it), or a pattern that may stand for either?"""
    p = resolve(arg, cwd, home)
    if account_path(p, home) or (whole and account_parent(p, home)):
        return True
    if not any(ch in p for ch in "*?["):
        return False
    if any(fnmatch.fnmatchcase(f, p) for f in _samples()):
        return True
    reading = _READING[0]
    key = (p, home, whole)
    if reading is not None and key in reading.files:
        return reading.files[key]
    folder = os.path.dirname(p)
    # A pattern only in its last part, in a folder with no link on the way that can hold none of them (/tmp/*): only
    # the matches that are links can lead to one; the others are looked at by their names
    links_only = not glob.has_magic(folder) and os.path.realpath(folder) == folder and not _reaches_account(folder)
    found = False
    for x in bounded_glob(p, MATCH_LIMIT):
        if links_only and not os.path.islink(x):
            continue
        r = os.path.realpath(x)
        if account_path(r, home) or (whole and account_parent(r, home)):
            found = True
            break
    if reading is not None:
        reading.files[key] = found
    return found


def _reaches_account(folder):
    """Can a path in this folder (links not followed) be an account path or a folder holding one?"""
    return folder == "/" or any(under(t, folder) or under(folder, t) for t in ACCOUNT_FILES + ACCOUNT_DIRS + (
        "/home", "/root", "/etc/systemd/system", "/run/systemd/system", "/usr/lib/systemd/system"))


def _prefix_of_account(s):
    """A text that a script may complete into an account path ('/etc/pas' + 'swd')."""
    s = unproc(s)
    return len(s) > 1 and any(f.startswith(s) for f in ACCOUNT_FILES + ACCOUNT_DIRS)


# --- Reading a line as bash will, for the accounts -------------------------------------------------------------------

class Word(str):
    """A word as bash will see it (quotes gone, $'...' decoded), with what bash will still do to it: dyn (a variable or
    a substitution in it), glob (a pattern outside quotes), brace (braces outside quotes)."""
    dyn = glob = brace = False


def _word(text, dyn=False, globbed=False, brace=False):
    w = Word(text)
    w.dyn, w.glob, w.brace = dyn, globbed, brace
    return w


ANSI_C = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
          "\\": "\\", "'": "'", '"': '"', "?": "?"}


def _ansi_c(s):
    """The text of bash's $'...' quoting (without the $' and the closing quote). Like bash: \\xHH and \\NNN are
    bytes (two of them may make one letter: $'\\303\\251' is 'é'), \\u and \\U letters; the bytes are then read
    as UTF-8 (a byte that is no letter stays as it is, a surrogate)."""
    out, i = bytearray(), 0
    while i < len(s):
        ch = s[i]
        if ch != "\\" or i + 1 >= len(s):
            out += ch.encode("utf-8", "surrogateescape")
            i += 1
            continue
        nx = s[i + 1]
        if nx in ANSI_C:
            out += ANSI_C[nx].encode()
            i += 2
        elif nx == "x":
            m = re.match(r"[0-9a-fA-F]{1,2}", s[i + 2:])
            out += bytes([int(m.group(0), 16)]) if m else b"\\x"
            i += 2 + (len(m.group(0)) if m else 0)
        elif nx in "uU":
            m = re.match(r"[0-9a-fA-F]{1,%d}" % (4 if nx == "u" else 8), s[i + 2:])
            code = int(m.group(0), 16) if m else None
            out += chr(code).encode("utf-8", "surrogatepass") if code is not None and code < 0x110000 else \
                ("\\" + nx).encode()
            i += 2 + (len(m.group(0)) if m else 0)
        elif nx in "01234567":
            m = re.match(r"[0-7]{1,3}", s[i + 1:])
            out += bytes([int(m.group(0), 8) & 0xFF])
            i += 1 + len(m.group(0))
        elif nx == "c" and i + 2 < len(s):
            out += bytes([ord(s[i + 2]) & 0x1F])
            i += 3
        else:
            out += ("\\" + nx).encode("utf-8", "surrogateescape")
            i += 2
    return out.decode("utf-8", "surrogateescape")


def _backtick(text, i, also=""):
    """(the command inside the `...` that starts at i, the index after it): a backslash before `, $, \\ (and " inside
    double quotes) is taken off, as bash does, so `a \\`b\\` c` holds a command with `b` inside it."""
    out, j, n = [], i + 1, len(text)
    while j < n:
        c = text[j]
        if c == "\\" and j + 1 < n and text[j + 1] in "`$\\" + also:
            out.append(text[j + 1])
            j += 2
            continue
        if c == "`":
            return "".join(out), j + 1
        out.append(c)
        j += 1
    return "".join(out), n


def _closing(text, i, open_, close):
    """Index just after the bracket that closes the one before i (quotes inside skipped); len(text) when none."""
    depth, n, cases = 1, len(text), 0   # (cases: 'case ... esac' open inside, whose patterns end with a lone ')')
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if open_ == "(" and (i == 0 or text[i - 1] in " \t\n;&|(") and re.match(r"(case|esac)(?=[\s;&|()]|$)",
                                                                             text[i:]):
            cases += 1 if text[i] == "c" else -1
            i += 4
            continue
        if ch == close and depth == 1 and cases > 0:
            i += 1   # (a case pattern's ')')
            continue
        if ch == "'" and open_ != "{":
            j = text.find("'", i + 1)
            i = n if j < 0 else j + 1
            continue
        if ch == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if ch == open_:
            depth += 1
        elif ch == close:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


class _Reading:
    """What the reader met in one command line, for the backstop (backstop()): whether something runs as
    administrator, what it could not read exactly, every word and text it read, every command with its words."""
    def __init__(self):
        self.priv = False        # a command runs as administrator (sudo, su, run0...)
        self.dyn_prog = False    # a program's name is built when the line runs: it may be any of them
        self.unknown = []        # what was not read exactly
        self.words = []          # every word read (as bash will see it) and every text given to a program
        self.cmds = []           # (program, its words, runs as administrator, read in full in the line itself, its folder,
        #                           home, the program's word as written)
        self.made = set()        # the names of the files the line writes to (a redirection's), to tell a program made here
        self.flows = False       # some output goes to a file or to a program that may keep or run it
        self.dyn_names = []      # program words that are patterns (as written: /usr/sbin/useradd*)
        self.files = {}          # (account_file's answers for patterns, looked up once per line)
        self.assigned = {}       # names the line gives a value: NAME=VALUE (None: not known; read NAME, for NAME in...)
        self.loops = {}          # a for loop's variable -> its words, when they are written plainly (patterns kept)
        self.cmd_vars = False    # PAGER=, EDITOR=... set in the line (sudo -E hands them to root)
        self.keep_env = False    # sudo -E / --preserve-env
        self.sudo_stdin = False  # a sudo (in command position, read with its real options) has -S/--stdin or -A/--askpass
        self.targets = []        # (kind, word, its value when the reader knows it then, its folder): a redirection's file
        #                           ("write", "read") or a word a program reads or writes as a file ("arg"), round 6
        self.heads = set()       # every program word the reader met in command position, launchers included
        self.assign_count = {}   # how many times the line gives each name a value (more than once: not known, round 6)


_READING = [None]


def _note(why):
    """The reader could not read something exactly: under administrator, the line is refused (backstop)."""
    r = _READING[0]
    if r is not None and why not in r.unknown:
        r.unknown.append(why)


def _saw(*texts):
    r = _READING[0]
    if r is not None:
        r.words.extend(t for t in texts if t)


class _Seg:
    def __init__(self):
        self.words, self.writes, self.reads = [], [], []
        self.herestr, self.docs = [], []   # here-strings; here-documents as [body, quoted]
        self.piped = False                 # its input is the output of the command before it (a | before it)


KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "fi", "done", "esac", "time", "coproc",
            "[[", "]]"}


LOOP_WORDS = 32   # the most words of a for loop that are read one by one (see account_words)
OPENERS = {"if", "then", "else", "elif", "do", "while", "until", "{"}   # (a new list of commands starts behind them)


def _steady(name):
    """A variable the reader knows does not make a word into another command: the person's own name and folders."""
    return name == "HOME" or name in KNOWN_VARS


def rough(text):
    """(segments, substitutions) of a line: each segment one simple command (_Seg) with its words (Word), the files its
    redirections write, its here-strings and here-documents; substitutions: the text inside every $(...), `...`, <(...)
    and >(...), which bash runs too. Read as bash does, closely enough for the accounts (a lexer that refuses nothing)."""
    segs, subs, cur = [], [], _Seg()
    buf, dyn, globbed, brace, started, plain = [], False, False, False, False, []
    redirect, pending = None, []   # the redirection waiting for its word; here-documents waiting for the line's end
    i, n = 0, len(text)

    def flush():
        nonlocal buf, dyn, globbed, brace, started, plain, redirect
        if not started:
            return
        w = _word("".join(buf), dyn, globbed, bool(re.search(r"\{[^{}]*,[^{}]*\}", "".join(plain))))
        _saw(w)
        if redirect in (">", ">>", ">|", "&>", "&>>", ">&", "<>"):
            cur.writes.append(w)
        elif redirect in ("<", "<&"):
            cur.reads.append(w)
        elif redirect == "<<<":
            cur.herestr.append(w)
        elif redirect in ("<<", "<<-"):
            doc = [None, w != "".join(plain)]   # (a quoted delimiter: the body is taken as it is)
            cur.docs.append(doc)
            pending.append((doc, str(w), redirect == "<<-"))
        else:
            cur.words.append(w)
        redirect = None
        buf, dyn, globbed, brace, started, plain = [], False, False, False, False, []

    def end():
        nonlocal cur
        flush()
        # (bash's words are its own only where a command starts; 'time' only where a pipeline starts: after a '|' it
        # is the program /usr/bin/time, a launcher, read as such (RUN_SPECS). A keyword that opens a list (if, do,
        # {...) starts a new pipeline behind it.)
        start = not cur.piped
        while cur.words and (cur.words[0] in KEYWORDS or cur.words[0] == "function"):
            if cur.words[0] == "time" and not start:
                break
            kw = cur.words.pop(0)
            if kw in OPENERS:
                start = True
            if kw == "time":
                # (bash's own time: '-p' and then '--' may follow it)
                if cur.words[:1] == ["-p"]:
                    cur.words.pop(0)
                if cur.words[:1] == ["--"]:
                    cur.words.pop(0)
            elif kw == "coproc":
                _note("'coproc' runs a command beside the line")
                if len(cur.words) > 1 and cur.words[1] in ("{", "(") and re.fullmatch(r"\w+", cur.words[0]):
                    cur.words.pop(0)   # (coproc NAME { ...; }: the name)
            elif kw == "function":
                _note("it defines a function")
                if cur.words and re.fullmatch(r"[^\s()]+(\(\))?", cur.words[0]):
                    cur.words.pop(0)
        if cur.words and cur.words[0] in ("for", "select") and len(cur.words) > 1 and _READING[0] is not None:
            # (for NAME in WORDS: not a command; the loop's variable takes one of its words at a time)
            kw, var, vals = cur.words[0], str(cur.words[1]), cur.words[3:]
            _READING[0].assigned[var] = None
            _READING[0].loops.pop(var, None)
            if kw == "for" and cur.words[2:3] == ["in"] and vals and len(vals) <= LOOP_WORDS and \
                    re.fullmatch(r"[A-Za-z_]\w*", var) and not any(_dynamic(v) or getattr(v, "brace", False) for v in vals):
                _READING[0].loops[var] = list(vals)
            cur.words = []
        if cur.words or cur.writes or cur.herestr or cur.docs:
            segs.append(cur)
        cur = _Seg()

    def sub(j, close_at):
        subs.append(text[j:close_at - 1])

    while i < n:
        ch = text[i]
        if ch == "\\":
            if text[i + 1:i + 2] == "\n":
                i += 2
                continue
            buf.append(text[i + 1:i + 2])
            plain.append("\0")
            started = True
            i += 2
        elif ch == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(text[i + 1:j])
            plain.append("\0")
            started, i = True, j + 1
        elif ch == "$" and text[i + 1:i + 2] == '"':
            i += 1   # ($"...": the same text as "..." where no translation is installed, as here)
        elif ch == "$" and text[i + 1:i + 2] == "'":
            j = i + 2
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            buf.append(_ansi_c(text[i + 2:j]))
            plain.append("\0")
            started, i = True, j + 1
        elif ch == '"':
            plain.append("\0")
            started, j = True, i + 1
            while j < n and text[j] != '"':
                c2 = text[j]
                if c2 == "\\" and text[j + 1:j + 2] in ('"', "\\", "$", "`", "\n"):
                    if text[j + 1] != "\n":
                        buf.append(text[j + 1])
                    j += 2
                elif c2 == "$" and text[j + 1:j + 2] == "(":
                    k = _closing(text, j + 2, "(", ")")
                    sub(j + 2, k)
                    buf.append(text[j:k])
                    dyn, j = True, k
                elif c2 == "$" and text[j + 1:j + 2] == "{":
                    k = _closing(text, j + 2, "{", "}")
                    buf.append(text[j:k])
                    dyn = dyn or not _steady(text[j + 2:k - 1])
                    j = k
                elif c2 == "`":
                    inner, k = _backtick(text, j, '"')
                    subs.append(inner)
                    buf.append(text[j:k])
                    dyn, j = True, k
                elif c2 == "$" and re.match(r"[\w@*#?$!-]", text[j + 1:j + 2]):
                    m = re.match(r"\w+|.", text[j + 1:])
                    buf.append("$" + m.group(0))
                    dyn = dyn or not _steady(m.group(0))
                    j += 1 + len(m.group(0))
                else:
                    buf.append(c2)
                    j += 1
            i = j + 1
        elif ch == "$" and text[i + 1:i + 2] in ("(", "{", "["):
            o = text[i + 1]
            k = _closing(text, i + 2, o, {"(": ")", "{": "}", "[": "]"}[o])
            if o == "(" and text[i + 2:i + 3] != "(":
                sub(i + 2, k)
            buf.append(text[i:k])
            plain.append("\0")
            dyn = dyn or not (o == "{" and _steady(text[i + 2:k - 1]))
            started = True
            i = k
        elif ch == "$" and re.match(r"[\w@*#?$!-]", text[i + 1:i + 2]):
            m = re.match(r"\w+|.", text[i + 1:])
            name = m.group(0)
            buf.append("$" + name)
            dyn = dyn or not _steady(name)
            plain.append("\0")
            started, i = True, i + 1 + len(name)
        elif ch == "`":
            inner, k = _backtick(text, i)
            subs.append(inner)
            buf.append(text[i:k])
            plain.append("\0")
            dyn = started = True
            i = k
        elif ch in "<>" and text[i + 1:i + 2] == "(":
            k = _closing(text, i + 2, "(", ")")
            sub(i + 2, k)
            flush()
            buf.append(text[i:k])
            dyn = started = True
            i = k
        elif ch == "#" and not started:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif ch in " \t":
            flush()
            i += 1
        elif ch == "\n":
            end()
            i += 1
            for doc, delim, tabs in pending:
                lines = []
                while i < n:
                    j = text.find("\n", i)
                    j = n if j < 0 else j
                    line = text[i:j]
                    i = j + 1
                    if (line.lstrip("\t") if tabs else line) == delim:
                        break
                    lines.append(line)
                doc[0] = "\n".join(lines)
                _saw(doc[0])
            pending = []
        elif ch in "<>&|;()":
            m = re.match(r"<<<|<<-|<<|&>>|&>|>>|>\||>&|<&|<>|>|<|&&|\|\||;;|\|&|[;&|()]", text[i:])
            op = m.group(0)
            if op[0] in "<>&" and op not in ("&&", "&"):
                if started and "".join(buf).isdigit() and "\0" not in plain:
                    buf, plain, started = [], [], False   # ('2>': the descriptor's number)
                elif started and op[0] != "&" and re.fullmatch(r"\{[A-Za-z_]\w*\}", "".join(plain)):
                    buf, plain, started = [], [], False   # ('{fd}>': a descriptor bash picks)
                    _note("a redirection to a descriptor named by a variable ({fd}>)")
                flush()
                if op in (">&", "<&") and re.match(r"\s*(\d+|-)(\s|$|[;&|])", text[i + 2:]):
                    m2 = re.match(r"\s*(\d+|-)", text[i + 2:])
                    i += 2 + len(m2.group(0))
                    continue
                redirect = op
            else:
                flush()
                if op == "(" and len(cur.words) == 1 and not (cur.writes or cur.docs or cur.herestr) and \
                        re.match(r"\s*\)", text[i + 1:]):
                    _note("it defines a function")   # (NAME () { ...; }: the name is not a command)
                    cur.words.pop()
                end()
                if op in ("|", "|&"):
                    cur.piped = True
            i += len(op)
        else:
            buf.append(ch)
            plain.append(ch)
            if ch in "*?" or (ch == "[" and re.match(r"[^\s;&|<>()]*\]", text[i + 1:])):
                globbed = True
            started = True
            i += 1
    end()
    for doc, _, _ in pending:   # (a here-document to the end of the text)
        doc[0] = ""
    return segs, subs


# --- Taking off what runs the program -------------------------------------------------------------------------------
# The option grammar of each program that runs another one, as the image has it (the versions built into OSYR:
# sudo 1.9.17, systemd 258, coreutils 9.10, util-linux 2.41, procps-ng 4.0, BusyBox 1.38 for xargs, time, chrt,
# setpriv, su and start-stop-daemon). Short options as getopt strings ('+': options stop at the first other word;
# 'x:' takes a value, attached or the next word; 'x::' takes one only attached); long ones {name: 0 none, 1 needed,
# 2 only attached}. glibc's getopt_long takes any unique beginning of a long name ('--chd=/' is '--chdir=/'), and so
# does _getopt. An option not in the grammar means the program behind it is not known.

class _BadOption(Exception):
    pass


def _shorts(spec):
    out, i = {}, 0
    spec = spec.lstrip("^+")
    while i < len(spec):
        ch, n = spec[i], 0
        if spec[i + 1:i + 3] == "::":
            n, step = 2, 3
        elif spec[i + 1:i + 2] == ":":
            n, step = 1, 2
        else:
            step = 1
        out[ch] = n
        i += step
    return out


def _getopt(words, spec, longs, permute=False):
    """getopt_long over words: ([(option, value)], the other words). _BadOption for an option not in the grammar."""
    shorts, opts, others, k = _shorts(spec), [], [], 0
    permute = permute and not spec.lstrip("^").startswith("+")
    while k < len(words):
        a = words[k]
        if a == "--":
            return opts, others + list(words[k + 1:])
        if a.startswith("--"):
            name, eq, val = a[2:].partition("=")
            found = [n for n in longs if n == name] or [n for n in longs if n.startswith(name)]
            if not name or len(found) != 1:
                raise _BadOption(a)
            kind = longs[found[0]]
            if kind == 0 and eq:
                raise _BadOption(a)
            if kind == 1 and not eq:
                if k + 1 >= len(words):
                    raise _BadOption(a)
                k, val = k + 1, words[k + 1]
            opts.append(("--" + found[0], val if (eq or kind == 1) else None))
            k += 1
            continue
        if a.startswith("-") and a != "-":
            j = 1
            while j < len(a):
                ch = a[j]
                if ch not in shorts:
                    raise _BadOption("-" + ch)
                if shorts[ch] == 0:
                    opts.append(("-" + ch, None))
                    j += 1
                    continue
                if shorts[ch] == 2:
                    opts.append(("-" + ch, a[j + 1:] or None))
                elif a[j + 1:]:
                    opts.append(("-" + ch, a[j + 1:]))
                else:
                    if k + 1 >= len(words):
                        raise _BadOption(a)
                    k += 1
                    opts.append(("-" + ch, words[k]))
                break
            k += 1
            continue
        if not permute:
            return opts, others + list(words[k:])
        others.append(a)
        k += 1
    return opts, others


SUDO_SHORT = "+Aa:BbC:c:D:Eeg:Hh::iKklNnPp:R:r:SsT:t:U:u:Vv"
SUDO_LONG = {"background": 0, "preserve-env": 2, "edit": 0, "set-home": 0, "login": 0, "remove-timestamp": 0,
             "list": 0, "preserve-groups": 0, "shell": 0, "other-user": 1, "validate": 0, "askpass": 0,
             "auth-type": 1, "bell": 0, "close-from": 1, "login-class": 1, "chdir": 1, "group": 1, "help": 0,
             "host": 1, "reset-timestamp": 0, "no-update": 0, "non-interactive": 0, "prompt": 1, "chroot": 1,
             "role": 1, "stdin": 0, "command-timeout": 1, "type": 1, "user": 1, "version": 0}


def sudo_options(w):
    """The words of a command after sudo's own options: (rest, problem). problem: "shell" for a root shell or editor,
    or the option that is not known here (then the program behind is not known)."""
    w = list(w)
    # ('-h HOST': sudo takes the next word as the host when it is not an option or NAME=VALUE; bare -h is its help)
    for k, a in enumerate(w):
        if not a.startswith("-") or a == "--":
            break
        if a == "-h" and k + 1 < len(w) and not w[k + 1].startswith("-") and not ASSIGNMENT.match(w[k + 1]):
            w[k:k + 2] = ["-h" + w[k + 1]]
            break
    try:
        opts, rest = _getopt(w, SUDO_SHORT, SUDO_LONG)
    except _BadOption as e:
        return w, str(e)
    names = {o for o, _ in opts}
    if _READING[0] is not None and names & {"-E", "--preserve-env"}:
        _READING[0].keep_env = True   # (sudo -E, --preserve-env: the line's variables reach root)
    if _READING[0] is not None and names & {"-S", "--stdin", "-A", "--askpass"}:
        _READING[0].sudo_stdin = True   # (the password through standard input or a program: refused, terminal_reach)
    if names & {"-s", "-i", "-e", "--shell", "--login", "--edit"}:
        return w, "shell"
    return rest, None


# For each program that runs the words after it: (short options, long options, how the command follows)
RUN_SPECS = {
    "env": ("+a:C:iS:u:v0", {"argv0": 1, "ignore-environment": 0, "null": 0, "unset": 1, "chdir": 1,
                             "default-signal": 2, "ignore-signal": 2, "block-signal": 2, "list-signal-handling": 0,
                             "debug": 0, "split-string": 1, "help": 0, "version": 0}),
    "nice": ("+n:", {"adjustment": 1, "help": 0, "version": 0}),
    "ionice": ("+c:n:p:P:u:thV", {"class": 1, "classdata": 1, "pid": 1, "pgid": 1, "uid": 1, "ignore": 0, "help": 0,
                                 "version": 0}),
    "nohup": ("+", {"help": 0, "version": 0}),
    "timeout": ("+fk:ps:v", {"foreground": 0, "kill-after": 1, "preserve-status": 0, "signal": 1, "verbose": 0,
                             "help": 0, "version": 0}),
    "stdbuf": ("+i:o:e:", {"input": 1, "output": 1, "error": 1, "help": 0, "version": 0}),
    "setsid": ("+Vhcfw", {"ctty": 0, "fork": 0, "wait": 0, "version": 0, "help": 0}),
    "flock": ("+sexnoFuw:E:hV", {"shared": 0, "exclusive": 0, "unlock": 0, "nonblocking": 0, "nb": 0, "timeout": 1,
                                 "wait": 1, "conflict-exit-code": 1, "close": 0, "no-fork": 0, "verbose": 0,
                                 "fcntl": 0, "help": 0, "version": 0}),
    "prlimit": ("+c::d::e::f::i::l::m::n::q::r::s::t::u::v::x::y::p:o:Vh",
                {"pid": 1, "output": 1, "as": 2, "core": 2, "cpu": 2, "data": 2, "fsize": 2, "locks": 2,
                 "memlock": 2, "msgqueue": 2, "nice": 2, "nofile": 2, "nproc": 2, "rss": 2, "rtprio": 2, "rttime": 2,
                 "sigpending": 2, "stack": 2, "version": 0, "help": 0, "noheadings": 0, "raw": 0, "verbose": 0}),
    "setarch": ("+hVv3BFILRSTXZ", {"help": 0, "version": 0, "verbose": 0, "addr-no-randomize": 0,
                                   "fdpic-funcptrs": 0, "mmap-page-zero": 0, "addr-compat-layout": 0,
                                   "read-implies-exec": 0, "32bit": 0, "short-inode": 0, "whole-seconds": 0,
                                   "sticky-timeouts": 0, "3gb": 0, "4gb": 0, "uname-2.6": 0, "list": 0, "show": 2}),
    "chrt": ("+mprfobi", {}),
    "time": ("+vpao:f:", {}),
    "setpriv": ("+d", {"dump": 0, "nnp": 0, "no-new-privs": 0, "inh-caps": 1, "ambient-caps": 1}),
    "xargs": ("+trn:s:e::E:ox0I:i::P:a:", {"no-run-if-empty": 0}),
    "watch": ("+bCcefd::ghq:n:prs:twvx", {"color": 0, "no-color": 0, "differences": 2, "help": 0, "interval": 1,
                                         "beep": 0, "errexit": 0, "follow": 0, "chgexit": 0, "equexit": 1, "exec": 0,
                                         "precise": 0, "no-rerun": 0, "shotsdir": 1, "no-title": 0, "no-wrap": 0,
                                         "version": 0}),
    "systemd-run": ("+hrC:H:M:E:p:tTPqvGdSu:",
                    {"help": 0, "version": 0, "user": 0, "system": 0, "capsule": 1, "scope": 0, "unit": 1,
                     "description": 1, "slice": 1, "slice-inherit": 0, "remain-after-exit": 0,
                     "expand-environment": 1, "send-sighup": 0, "host": 1, "machine": 1, "service-type": 1,
                     "wait": 0, "uid": 1, "gid": 1, "nice": 1, "setenv": 1, "property": 1, "tty": 0, "pty": 0,
                     "pty-late": 0, "pipe": 0, "quiet": 0, "verbose": 0, "on-active": 1, "on-boot": 1,
                     "on-startup": 1, "on-unit-active": 1, "on-unit-inactive": 1, "on-calendar": 1,
                     "on-timezone-change": 0, "on-clock-change": 0, "timer-property": 1, "path-property": 1,
                     "socket-property": 1, "no-block": 0, "no-ask-password": 0, "collect": 0,
                     "working-directory": 1, "same-dir": 0, "shell": 0, "job-mode": 1, "ignore-failure": 0,
                     "background": 1, "no-pager": 0, "json": 1}),
    "run0": ("+hVu:g:D:i", {"help": 0, "version": 0, "no-ask-password": 0, "machine": 1, "unit": 1, "property": 1,
                            "description": 1, "slice": 1, "slice-inherit": 0, "user": 1, "group": 1, "nice": 1,
                            "chdir": 1, "via-shell": 0, "login": 0, "setenv": 1, "background": 1, "pty": 0,
                            "pty-late": 0, "pipe": 0, "shell-prompt-prefix": 1, "lightweight": 1, "area": 1}),
    "systemd-inhibit": ("+h", {"help": 0, "version": 0, "no-ask-password": 0, "what": 1, "who": 1, "why": 1,
                               "mode": 1, "list": 0, "no-pager": 0, "no-legend": 0}),
    "systemd-cat": ("+ht:p:", {"help": 0, "version": 0, "identifier": 1, "priority": 1, "stderr-priority": 1,
                               "level-prefix": 1, "namespace": 1}),
    "command": ("+pvV", {}),   # (bash's own)
    "builtin": ("+", {}),
    "exec": ("+cla:", {}),
    "chroot": ("+", {"userspec": 1, "groups": 1, "skip-chdir": 0, "help": 0, "version": 0}),
}
SETARCH_NAMES = {"linux32", "linux64", "i386", "x86_64", "uname26"}
# Programs that run a command but are not on OSYR, or whose options are not read here: the program behind them is not
# known (under administrator the line is refused)
NOT_READ_RUNNERS = {"doas", "pkexec", "runuser", "taskset", "unshare", "nsenter", "strace", "ltrace",
                    "firejail", "unbuffer", "machinectl", "systemd-nspawn", "capsh", "fakeroot", "chpst", "softlimit",
                    "setuidgid", "envuidgid", "expect", "screen", "tmux", "dbus-launch", "valgrind", "gdb",
                    "torsocks", "proxychains", "nsjail", "bwrap", "flatpak-spawn", "toolbox", "distrobox",
                    "systemd-socket-activate", "foot", "footclient", "alacritty", "kitty", "xterm", "nnn",
                    "parallel", "su-exec", "gosu"}
PRIVILEGED_RUNNERS = {"sudo", "doas", "pkexec", "run0", "systemd-run", "runuser", "su", "sg", "newgrp",
                      "machinectl", "systemd-nspawn"}
# Variables that a program runs as a command (a pager, an editor)
COMMAND_VARS = {"PAGER", "MANPAGER", "GIT_PAGER", "SYSTEMD_PAGER", "EDITOR", "VISUAL", "GIT_EDITOR", "SUDO_EDITOR",
                "GIT_SSH_COMMAND", "GIT_SSH", "LESSOPEN", "LESSCLOSE", "BROWSER", "SHELL", "PROMPT_COMMAND",
                "BASH_ENV", "ENV", "GIT_EXTERNAL_DIFF", "SUDO_ASKPASS"}


def _command_var(name):
    """A variable whose value a program runs, or that changes what runs (sudo -E hands them to root)."""
    return name in COMMAND_VARS or name.startswith(("GIT_", "LESS", "LD_", "PYTHON", "PERL", "RUBY", "NODE_")) or \
        name in ("ENV", "BASH_ENV", "PS4", "IFS", "PATH", "TERMINFO", "MANOPT", "SYSTEMD_EDITOR", "SYSTEMD_LESS")


def _assignments(w, texts):
    """Takes NAME=VALUE words off the front (the commands some of them hand the program go to texts)."""
    while w and ASSIGNMENT.match(w[0]):
        name, _, value = w[0].partition("=")
        if name in COMMAND_VARS:
            texts.append(value)
        if _command_var(name) and _READING[0] is not None:
            _READING[0].cmd_vars = True
        w = w[1:]
    return w


def unwrap(words):
    """The program a command runs and its words, with everything in front of it taken off: VAR=value, sudo and the
    other programs that run a command (RUN_SPECS), busybox before an applet, 'su -c TEXT' as 'sh -c TEXT'.
    Returns (words, root, problem, texts): words None when nothing is run ('command -v'); root when it runs as
    administrator; problem the reason the program behind is not known here (or "shell": a root shell); texts the
    commands that variables in front give to the program (PAGER=...)."""
    w, root, texts, from_input, replace = list(words), False, [], False, None

    def done(ws, problem=None):
        if problem is None and from_input:
            if not ws:
                problem = "xargs takes the program from its input"
            elif replace and replace in ws[0]:
                problem = "xargs puts its input in the program's place"
        return ws, root, problem, texts

    def built(cur, rest):
        """A word built when the line runs among the words a runner takes for itself (its options, a duration, a
        lock file...): where the program starts is then not known."""
        n = len(cur) - (len(rest) if rest else 0)
        return any(_dynamic(a) for a in cur[1:n])

    while w:
        tick()
        head = os.path.basename(w[0])
        if _READING[0] is not None:
            _READING[0].heads.add(head)   # (every program word in command position, launchers included: outside())
        cur = w
        if ASSIGNMENT.match(w[0]):
            w = _assignments(w, texts)
            continue
        if head == "busybox":
            if len(w) > 1 and not w[1].startswith("-"):
                w = w[1:]
                continue
            break
        if head == "sudo":
            root = True
            w, problem = sudo_options(w[1:])
            if problem:
                return done(w, problem)
            if built(cur, w):
                return done(w, "a word built when the line runs among sudo's options")
            continue
        if head in NOT_READ_RUNNERS:
            if head in PRIVILEGED_RUNNERS:
                root = True
            return done(w, f"'{head}' runs a command in a way that is not read here")
        if head == "su":
            # (BusyBox su: options anywhere, -c TEXT, -s SHELL; 'su [-] [USER [ARGS]]' starts a shell)
            root = True
            try:
                opts, rest = _getopt(w[1:], "mplc:s:", {}, permute=True)
            except _BadOption as e:
                return done(w, f"'su {e}' is an option that is not known here")
            text = next((v for o, v in reversed(opts) if o == "-c"), None)
            shell = next((v for o, v in reversed(opts) if o == "-s"), None)
            if any(_dynamic(a) for a in w[1:] if a is not text):
                return done(w, "a word built when the line runs among su's words")
            if shell and os.path.basename(shell) not in SHELLS:
                return done(w, f"'su -s {shell}': a program that is not a shell")
            if text is None:
                return done([])   # (a shell for that user: refused elsewhere)
            return done(["sh", "-c", text])
        if head in ("sg", "newgrp"):
            # (shadow's sg: 'sg [-] GROUP [-c] TEXT', one text run by sh -c; newgrp only starts a shell)
            root = True
            v = w[1:]
            if v[:1] in (["-"], ["-l"]):
                v = v[1:]
            if head == "newgrp" or len(v) < 2:
                return done([])
            text = v[2] if v[1] == "-c" and len(v) > 2 else v[1]
            if any(_dynamic(a) for a in w[1:] if a is not text):
                return done(w, f"a word built when the line runs among {head}'s words")
            return done(["sh", "-c", text])
        if head == "dbus-run-session":
            v = w[1:]
            while v and v[0].startswith("-"):
                if v[0] == "--":
                    v = v[1:]
                    break
                if v[0] in ("--config-file", "--dbus-daemon"):
                    v = v[2:]
                elif v[0].startswith(("--config-file=", "--dbus-daemon=")):
                    v = v[1:]
                else:
                    return done(w, f"'dbus-run-session {v[0]}' is an option that is not known here")
            if built(cur, v):
                return done(w, "a word built when the line runs among dbus-run-session's options")
            w = v
            continue
        if head == "ip":
            v, k = w[1:], 0
            alln = False
            while k < len(v) and v[k].startswith("-"):
                if re.fullmatch(r"--?(a|al|all)", v[k]):
                    alln = True
                k += 1
            sub = v[k:k + 2]
            if "exec" in v and not (len(sub) == 2 and sub[1] == "exec" and (
                    sub[0] == "vrf" or (len(sub[0]) >= 3 and "netns".startswith(sub[0])))):
                return done(w, "'ip ... exec' in a form that is not read here")
            if len(sub) == 2 and sub[1] == "exec":
                if any(a not in ("-a", "-all", "--all", "-al") for a in v[:k]):
                    return done(w, "'ip' with options before 'netns exec' that are not read here")
                nxt = v[k + 2:] if alln and "netns".startswith(sub[0]) else v[k + 3:]
                if built(cur, nxt):
                    return done(w, "a word built when the line runs among ip's words")
                w = nxt
                continue
            break
        if head == "start-stop-daemon":
            try:
                opts, rest = _getopt(w[1:], "KSbqtma:n:s:u:c:d:x:p:O:ovN:R:",
                                     {"stop": 0, "start": 0, "background": 0, "quiet": 0, "test": 0,
                                      "make-pidfile": 0, "output": 1, "oknodo": 0, "verbose": 0, "nicelevel": 1,
                                      "startas": 1, "name": 1, "signal": 1, "user": 1, "chuid": 1, "chdir": 1,
                                      "exec": 1, "pidfile": 1, "retry": 1}, permute=True)
            except _BadOption as e:
                return done(w, f"'start-stop-daemon {e}' is an option that is not known here")
            prog = next((v for o, v in opts if o in ("-x", "--exec", "-a", "--startas")), None)
            if any(_dynamic(a) for a in w[1:]):
                return done(w, "a word built when the line runs among start-stop-daemon's words")
            if not any(o in ("-S", "--start") for o, _ in opts):
                return done(None)
            return done([prog] + rest if prog else rest)
        spec_name = "setarch" if head in SETARCH_NAMES else head
        if spec_name not in RUN_SPECS:
            break
        if head in PRIVILEGED_RUNNERS:
            root = True
        short, longs = RUN_SPECS[spec_name]
        v = w[1:]
        if head == "setarch" and v and not v[0].startswith("-"):
            v = v[1:]   # (the architecture)
        if head == "nice":
            while v and re.fullmatch(r"-[-+]?\d+", v[0]):
                v = v[1:]   # (the old form: nice -5)
        if head == "env" and v[:1] == ["-"]:
            v = v[1:]
        try:
            opts, v = _getopt(v, short, longs)
        except _BadOption as e:
            return done(w, f"'{head} {e}' is an option that is not known here")
        if head == "env" and v[:1] == ["-"]:
            v = v[1:]
        names = [o for o, _ in opts]
        if head == "env":
            split = None
            for k, (o, value) in enumerate(opts):
                if o in ("-a", "--argv0"):
                    return done(w, "env -a gives the program another name")
                if o in ("-S", "--split-string"):
                    split = k
                    break
            if split is not None:
                # (env puts the split words in the text's place and reads its options again: env -S'-i sudo' ...)
                o, value = opts[split]
                try:
                    pieces = shlex.split(value)
                except ValueError:
                    return done(w, "env -S with a text that is not read here")
                if "$" in value or "\\" in value:
                    return done(w, "env -S with variables or escapes in its text")
                back = lambda part: [f"{a}={b}" if b is not None and a.startswith("--") else (a + b if b else a)
                                     for a, b in part]  # noqa: E731
                w = ["env"] + back(opts[:split]) + pieces + back(opts[split + 1:]) + v
                continue
            v = _assignments(v, texts)
        if head == "command" and ("-v" in names or "-V" in names):
            return done(None)
        if head in ("run0", "systemd-run"):
            for o, value in opts:
                if o in ("-p", "--property") and value and re.match(r"Exec\w*=", value):
                    texts.append(value.split("=", 1)[1].lstrip("-@:+!|"))   # (ExecStartPost=...: runs a command)
            if head == "systemd-run" and any(o in ("-S", "--shell") for o in names):
                return done(w, "shell")
            if head == "run0" and not v:
                return done(w, "shell")
        if head == "exec":
            alias = next((value for o, value in opts if o == "-a"), None)
            if alias and v and os.path.basename(v[0]) == "busybox":
                v = [v[0], alias] + v[1:]   # (busybox runs the applet its name says: exec -a adduser busybox)
        if head == "chrt":
            if "-p" in names:
                return done(None)
            if not v or not re.fullmatch(r"\d+", v[0]):
                return done(w, "'chrt' without a plain priority")
            v = v[1:]
        if head == "timeout":
            if not v or not re.fullmatch(r"\d+(\.\d+)?[smhd]?", v[0]):
                return done(w, "'timeout' without a plain length of time")
            v = v[1:]
        if head == "flock":
            if not v:
                return done(None)
            v = v[1:]   # the lock file (or a descriptor's number)
            if v[:1] in (["-c"], ["--command"]):
                if built(cur, v):
                    return done(w, "a word built when the line runs among flock's words")
                return done(["sh", "-c", v[1] if len(v) > 1 else ""])
        if head == "prlimit" and any(o in ("-p", "--pid") for o in names):
            return done(None)
        if head == "ionice" and (any(o in ("-p", "--pid", "-P", "--pgid", "-u", "--uid") for o in names) or not v):
            return done(None)   # (it changes, or shows, a running process's: it runs nothing)
        if head == "setarch" and any(o in ("--list", "--show") for o in names):
            return done(None)
        if head == "chroot":
            if not v:
                return done(None)
            v = v[1:] or ["sh"]   # (the new root; then the command, a shell when none)
        if built(cur, v):
            return done(w, f"a word built when the line runs among {head}'s options")
        if head == "watch":
            return done(["sh", "-c", " ".join(v)] if "-x" not in names and "--exec" not in names else v)
        if head == "xargs":
            from_input = True
            for o, value in opts:
                if o == "-I":
                    replace = value
                elif o == "-i":
                    replace = value or "{}"
            if not v:
                return done(["echo"])   # (xargs runs echo)
        w = v
    return done(w)


# --- What a program runs besides itself -----------------------------------------------------------------------------

GIT_COMMAND_KEYS = re.compile(r"^(core\.(pager|editor|sshcommand|fsmonitor|askpass|hookspath)|sequence\.editor|"
                              r"pager\..*|diff\.external|diff\..*\.(command|textconv)|merge\..*\.driver|"
                              r"filter\..*\.(clean|smudge|process)|credential\.helper|gpg\.program|alias\..*|"
                              r"interactive\.difffilter|uploadpack\.packobjectshook)$", re.I)
TAR_COMMAND_OPTIONS = ("--to-command", "--checkpoint-action", "--use-compress-program", "--info-script",
                       "--new-volume-script", "--rsh-command", "--rmt-command")


def embedded(prog, words):
    """The command texts a program is given to run itself (awk's system(), sed's e, git's pager, man's pager, tar's
    commands, a trap, eval, script -c, ssh's remote command), for the accounts. ('dyn', why) when such a text is built
    when it runs."""
    out = []
    args = words[1:]
    if prog in ("awk", "gawk", "mawk", "nawk"):
        script = next((a for a in args if not a.startswith("-")), "")
        if re.search(r"system\s*\(\s*(?!\"[^\"]*\"\s*\))", script) or \
                re.search(r"(?<!\|)\|&?(?!\|)\s*+(?!getline\b)(?!\"[^\"]*\"(?!\s*[^\s;}]))", script) or \
                re.search(r"(?<![\"\w])\s*\|\s*getline", script) and \
                not re.search(r"\"[^\"]*\"\s*\|\s*getline", script):
            _note("awk runs a command it builds")
        out += re.findall(r"system\s*\(\s*\"([^\"]*)\"", script)
        out += re.findall(r"\"([^\"]*)\"\s*\|\s*getline", script)
        out += re.findall(r"\|\s*\"([^\"]*)\"", script)
    elif prog == "sed":
        scripts = [args[k + 1] for k, a in enumerate(args[:-1]) if a in ("-e", "--expression")] + [
            a.split("=", 1)[1] for a in args if a.startswith("--expression=")]
        if not scripts:
            scripts = [next((a for a in args if not a.startswith("-")), "")]
        for s in scripts:
            for piece in re.split(r"[;\n]", s):
                piece = re.sub(r"^\s*(\d+|\$|/[^/]*/)(\s*,\s*(\d+|\$|/[^/]*/))?\s*!?\s*", "", piece)
                if re.match(r"e\s", piece):
                    out.append(piece[1:].strip())
    elif prog == "git":
        for k, a in enumerate(args[:-1]):
            if a == "-c" and "=" in args[k + 1]:
                key, _, value = args[k + 1].partition("=")
                if GIT_COMMAND_KEYS.match(key):
                    out.append(value.lstrip("!"))
    elif prog == "man":
        for k, a in enumerate(args):
            if a in ("-P", "--pager", "-H", "--html") and k + 1 < len(args):
                out.append(args[k + 1])
            elif a.startswith(("--pager=", "--html=")) or (a.startswith("-P") and len(a) > 2):
                out.append(a.split("=", 1)[1] if "=" in a else a[2:])
    elif prog in ("tar", "bsdtar"):
        for k, a in enumerate(args):
            name, eq, value = a.partition("=")
            if name in TAR_COMMAND_OPTIONS:
                v = value if eq else (args[k + 1] if k + 1 < len(args) else "")
                out.append(re.sub(r"^exec=", "", v))
            elif a in ("-I", "-F") and k + 1 < len(args):
                out.append(args[k + 1])
    elif prog == "trap" and args and args[0] not in ("-l", "-p", "-"):
        out.append(args[0])
    elif prog == "script":
        try:
            opts, _ = _getopt(args, *SCRIPT_SPEC, permute=True)
        except _BadOption:
            _note("script with an option that is not known here")
            return out
        out += [v for o, v in opts if o in ("-c", "--command") and v is not None]
    elif prog == "ssh":
        k = 0
        while k < len(args) and args[k].startswith("-"):
            k += 2 if args[k][-1] in "bcDEeFIiJLlmOoPpQRSWw" and len(args[k]) == 2 else 1
        if k + 1 < len(args):
            out.append(" ".join(args[k + 1:]))
    return out


def _start_paths(words):
    """The folders a find starts from (its words before the first test), and the rest."""
    w, k = words[1:], 0
    while k < len(w) and w[k] in ("-H", "-L", "-P") or (k < len(w) and re.fullmatch(r"-O\d", w[k])):
        k += 1
    if k < len(w) and w[k] == "-D":
        k += 2
    starts = []
    while k < len(w) and not w[k].startswith(("-", "(", "!")) and w[k] != ",":
        starts.append(w[k])
        k += 1
    return starts or ["."], w[k:]


# --- Code given to an interpreter ------------------------------------------------------------------------------------

EXEC_INTENT = re.compile(r"\b(system|popen|subprocess|execv\w*|execl\w*|spawn\w*|execute|check_call|check_output|"
                         r"Popen|qx|proc_open|shell_exec|passthru|child_process|execSync|spawnSync|exec|run)\b|`")
WRITE_INTENT = re.compile(r"open\s*\([^)]*?,\s*['\"][rbt]*[wax+]|open\s*\(?\s*\w*\s*,?\s*['\"]\s*\+?[>|]|"
                          r"\.write|write_text|write_bytes|rename|replace\s*\(|unlink|remove|rmtree|chmod|chown|"
                          r"symlink|link\s*\(|truncate|copy|move|sysopen|file_put_contents|fopen\s*\([^)]*['\"][wax+]|"
                          r"fs\.\w*(write|append|rename|copy|unlink|rm)|io\.open\s*\([^)]*['\"][wax+]|"
                          r"File\.(write|open\s*\([^)]*['\"][wax+])|mkdir|makedirs|os\.mknod|shutil")
TOOL_WORD = re.compile(r"(?<![\w.-])(" + "|".join(sorted(map(re.escape, ACCOUNT_TOOLS | set(ROOT_HELPERS)),
                                                       key=len, reverse=True)) + r")(?![\w.-])")
OSYR_PEOPLE_CODE = re.compile(r"\bosyr[./](homekey|people)\b|from\s+osyr\s+import\s+[\w\s,]*\b(homekey|people)\b")
OSYR_HELPER_CODE = re.compile(r"\bosyr[./]multiuser\b|from\s+osyr\s+import\s+[\w\s,]*\bmultiuser\b")


def code_block(code, root, cwd, home, depth=0):
    """The refusal for interpreter code (python -c, perl -e...) that changes accounts, or None. It counts only with an
    intent: writing, renaming, removing or changing the mode of an account file, or running an account tool or a root
    helper. Code that only reads (open(...).read(), pwd, grp) is not refused."""
    if PEOPLE_OWN.search(code) or OSYR_PEOPLE_CODE.search(code) or (root and OSYR_HELPER_CODE.search(code)):
        return people_block("other", reason=PEOPLE_REASON)
    execs, writes = EXEC_INTENT.search(code), WRITE_INTENT.search(code)
    if RELEASE_CODE.search(code) or (execs and re.search(r"sign-release|\bosyr\W+release\b", code)):
        return release_block()
    if execs:
        for m in re.finditer(r"['\"]([^'\"]+)['\"]", code):
            if TOOL_WORD.search(m.group(1)):
                r = account_line(m.group(1), cwd, home, root, depth + 1)
                if r:
                    return r
            if any(os.path.basename(x) in ROOT_HELPERS for x in m.group(1).split()):
                return people_block("other", reason=PEOPLE_REASON)
    if execs or writes:
        for m in re.finditer(r"['\"]\s*[+<>|]*\s*(/[^'\"]*)['\"]", code):
            s = m.group(1)
            if account_path(os.path.normpath(s), home) or (root and _prefix_of_account(s)):
                return people_block("other")
    return None


def _interpreter(prog):
    return prog in INTERPRETERS or bool(re.fullmatch(r"(python|pypy)[\d.]*|perl[\d.]*|ruby[\d.]*|lua[\d.]*|"
                                                     r"node(js)?|php[\d.]*", prog))


# --- The files a command changes -------------------------------------------------------------------------------------

CURL_TAKES = set("AbcCdDeEFHKmoPQrtTuUwxXYyz")
CURL_WRITES = {"-o", "-D", "-c", "--output", "--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--stderr",
               "--libcurl", "--etag-save", "--hsts", "--alt-svc"}
WGET_TAKES = set("oaOPitTwQeUlDXIARB")
TAR_TAKES = set("fCbFgHIKLNTVX")


def _short_values(words, takes, longs=(), multi=()):
    """[(option, value)] and operands of a program whose short options are bundled (-sSLo FILE)."""
    out, ops, k = [], [], 0
    while k < len(words):
        a = words[k]
        if a == "--":
            ops += words[k + 1:]
            break
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if not eq and name in longs and k + 1 < len(words):
                val, k = words[k + 1], k + 1
            out.append((name, val if (eq or name in longs) else None))
        elif a.startswith("-") and len(a) > 1:
            if a in multi:
                out.append((a, None))
                k += 1
                continue
            j = 1
            while j < len(a):
                ch = a[j]
                if ch in takes:
                    val = a[j + 1:]
                    if not val and k + 1 < len(words):
                        val, k = words[k + 1], k + 1
                    out.append(("-" + ch, val))
                    break
                out.append(("-" + ch, None))
                j += 1
        else:
            ops.append(a)
        k += 1
    return out, ops


def _url_name(url):
    return os.path.basename(url.split("?", 1)[0].split("#", 1)[0].rstrip("/")) or "index.html"


SCRIPT_SPEC = ("aB:c:eE:fI:O:o:qm:T:t::Vh", {"append": 0, "command": 1, "echo": 1, "return": 0, "flush": 0, "force": 0,
                                            "log-in": 1, "log-out": 1, "log-io": 1, "log-timing": 1,
                                            "logging-format": 1, "output-limit": 1, "quiet": 0, "timing": 2,
                                            "version": 0, "help": 0})   # (util-linux script)


def files_changed(prog, words, cwd, home, root):
    """Does this command (its program and words, wrappers taken off) write, move, delete, mount over or change the
    mode of an account file, or of a folder holding one as a whole (account_file)?"""
    args = words[1:]
    hit = lambda a, whole=False: account_file(a, cwd, home, whole)  # noqa: E731
    opts, ops = args_of_words(args)
    recursive = has_flag(opts, "rRa", ("--recursive", "--archive"))
    if prog in ("cp", "install", "ln", "rsync", "scp", "mv"):
        parsed, ops = _short_values(args, "tSbm" if prog != "rsync" else "efT", ("--target-directory", "--suffix",
                                                                                   "--mode", "--backup"))
        names = {o for o, _ in parsed}
        target = next((v for o, v in parsed if o in ("-t", "--target-directory")), None)
        whole = recursive or prog == "mv"
        if prog == "mv":
            if any(hit(s, True) for s in (ops if target else ops[:-1])):
                return True   # (an account file, or a folder holding one, moved away)
        if prog == "install" and names & {"-d", "--directory"}:
            return any(hit(a) for a in ops)
        if target is None and len(ops) >= 2:
            target, sources = ops[-1], ops[:-1]
        else:
            sources = ops
        if target is None:
            return False
        if ":" in target and prog in ("rsync", "scp") and not target.startswith("/"):
            return False
        t = resolve(target, cwd, home)
        given = any(o in ("-t", "--target-directory") for o in names)
        into_dir = not names & {"-T", "--no-target-directory"} and (given or os.path.isdir(t) or target.endswith("/")
                                                                     or len(sources) > 1)
        if not into_dir:
            return hit(target, whole and prog != "ln")
        if account_path(t, home):
            return True
        for s in sources:
            into = target if (prog == "rsync" and s.endswith("/")) else os.path.join(target,
                                                                                     os.path.basename(s.rstrip("/")))
            if hit(into, whole and prog != "ln"):
                return True
        return False
    if prog == "script":
        try:
            opts, ops = _getopt(args, *SCRIPT_SPEC, permute=True)
        except _BadOption:
            return False
        logs = [v for o, v in opts if o in ("-B", "-I", "-O", "-T", "--log-io", "--log-in", "--log-out",
                                            "--log-timing", "-t", "--timing") and v]
        if not any(o in ("-B", "-I", "-O", "--log-io", "--log-in", "--log-out") for o, _ in opts):
            logs += ops[:1] or ["typescript"]   # (the typescript file)
        return any(hit(a) for a in logs)
    if prog in ("rm", "rmdir", "unlink", "shred", "truncate", "tee", "touch", "mkdir", "sponge", "mknod", "mkfifo",
                "ed", "ex", "red") or (prog in EDITOR_PROGS and prog != "visudo"):
        whole = prog == "rmdir" or (prog == "rm" and recursive)
        return any(hit(a, whole) for a in ops)
    if prog in ("chmod", "chown", "chgrp", "chattr", "setfacl", "chcon", "setfattr"):
        return any(hit(a, recursive) for a in ops)
    if prog == "rename":
        return any(hit(a, True) for a in ops[2:])
    if prog == "sed":
        if has_flag(opts, "i", ("--in-place",)) and any(hit(a) for a in ops):
            return True
        script = " ".join(a for a in args if not a.startswith("-"))
        return any(hit(m) for m in re.findall(r"(?:^|[;\n}]|/[a-z]*)\s*[wW]\s+(\S+)", script))
    if prog in ("awk", "gawk", "mawk", "nawk"):
        script = next((a for a in args if not a.startswith("-")), "")
        if any(hit(m) for m in re.findall(r">>?\s*\"([^\"]+)\"", script)):
            return True
        return any(o in ("-i", "--include") for o in opts) and "inplace" in args and any(hit(a) for a in ops[1:])
    if prog == "dd":
        return any(hit(a[3:]) for a in args if a.startswith("of="))
    if prog in ("mount", "umount", "pivot_root"):
        if prog == "pivot_root":
            return True
        vals = [v for o, v in _short_values(args, "toOTLUBN", ("--target", "--source", "--options", "--types",
                                                              "--fstab", "--label", "--uuid"))[0] if v and o in (
            "--target", "--source", "-T")]
        return any(hit(a, True) for a in ops + vals)
    if prog in ("tar", "bsdtar"):
        first = args[0] if args and not args[0].startswith("-") else ""
        parsed, ops2 = _short_values(["-" + first] + args[1:] if first else args, TAR_TAKES,
                                     ("--file", "--directory", "--exclude", "--files-from", "--transform"))
        names = {o for o, _ in parsed}
        extract = names & {"-x", "--extract", "--get"}
        archive = next((v for o, v in parsed if o in ("-f", "--file")), None)
        if names & {"-c", "--create", "-r", "--append", "-u", "--update", "--delete"} and archive and hit(archive):
            return True
        if not extract:
            return False
        if root and names & {"-P", "--absolute-names"}:
            return True
        dest = next((v for o, v in reversed(parsed) if o in ("-C", "--directory")), None) or cwd
        return hit(dest, True)
    if prog == "cpio":
        parsed, ops2 = _short_values(args, "DEFHIMORs", ("--directory", "--file", "--format", "--pattern-file",
                                                         "--owner", "--io-size", "--message", "--rsh-command"))
        names = {o for o, _ in parsed}
        if names & {"-o", "--create"}:
            archive = next((v for o, v in parsed if o in ("-O", "-F", "--file")), None)
            return bool(archive) and hit(archive)
        if names & {"-p", "--pass-through"}:
            return any(hit(a, True) for a in ops2[-1:])
        if names & {"-i", "--extract"}:
            dest = next((v for o, v in parsed if o in ("-D", "--directory")), None) or cwd
            # (it keeps the absolute names of the archive unless told not to)
            return hit(dest, True) or (root and "--no-absolute-filenames" not in names)
        return False
    if prog == "unzip":
        parsed, ops2 = _short_values(args, "dxP", ())
        names = {o for o, _ in parsed}
        if names & {"-l", "-t", "-v", "-Z", "-p", "-c", "-z"}:
            return False
        dest = next((v for o, v in parsed if o == "-d"), None) or cwd
        return hit(dest, True)
    if prog in ("7z", "7za", "7zr"):
        if not ops or ops[0] not in ("x", "e"):
            return False
        dest = next((a[2:] for a in opts if a.startswith("-o")), None) or cwd
        return hit(dest, True)
    if prog == "patch":
        parsed, _ = _short_values(args, "oDdiprBbFgVYzM", ("--output", "--directory", "--input", "--strip"))
        if any(hit(v) for o, v in parsed if o in ("-o", "--output") and v):
            return True
        if any(hit(a) for a in ops):
            return True
        d = next((v for o, v in parsed if o in ("-d", "--directory")), None) or cwd
        return root and hit(d, True)
    if prog == "curl":
        parsed, urls = _short_values(args, CURL_TAKES, tuple(CURL_WRITES - {"-o", "-D", "-c"}) + (
            "--output-dir", "--url", "--config", "--data", "--header", "--user", "--request", "--user-agent"))
        if any(hit(v) for o, v in parsed if o in CURL_WRITES and v and v != "-"):
            return True
        names = {o for o, _ in parsed}
        if names & {"-O", "--remote-name", "--remote-name-all", "-J", "--remote-header-name"}:
            d = next((v for o, v in parsed if o == "--output-dir"), None) or cwd
            urls += [v for o, v in parsed if o == "--url" and v]
            return hit(d, True) or account_path(resolve(d, cwd, home), home) or any(
                hit(os.path.join(d, _url_name(u))) for u in urls)
        return False
    if prog == "wget":
        parsed, urls = _short_values(args, WGET_TAKES, ("--output-document", "--output-file", "--append-output",
                                                        "--directory-prefix", "--input-file"),
                                     multi=("-nv", "-nc", "-nd", "-nH", "-np", "-nr"))
        outs = [v for o, v in parsed if o in ("-O", "-o", "-a", "--output-document", "--output-file",
                                               "--append-output") and v and v != "-"]
        if any(hit(v) for v in outs):
            return True
        if any(o in ("-O", "--output-document") for o, _ in parsed):
            return False
        d = next((v for o, v in parsed if o in ("-P", "--directory-prefix")), None) or cwd
        return hit(d, True) or account_path(resolve(d, cwd, home), home) or any(
            hit(os.path.join(d, _url_name(u))) for u in urls)
    if prog == "find":
        starts, tests = _start_paths(words)
        if any(t in ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls") for t in tests):
            return any(hit(s, True) for s in starts) or (root and any(getattr(s, "dyn", False) for s in starts))
        return False
    if _interpreter(prog):
        # (python -m zipfile -e / tarfile -e ARCHIVE DEST)
        if "-m" in args:
            k = args.index("-m")
            mod, rest = args[k + 1] if k + 1 < len(args) else "", args[k + 2:]
            if mod in ("zipfile", "tarfile") and any(a in ("-e", "--extract") for a in rest):
                tail = [a for a in rest if not a.startswith("-")]
                return hit(tail[1] if len(tail) > 1 else cwd, True)
        return False
    return False


def args_of_words(args):
    opts, ops, only = [], [], False
    for a in args:
        if only or not a.startswith("-") or a == "-":
            ops.append(a)
        elif a == "--":
            only = True
        else:
            opts.append(a)
    return opts, ops


READ_ONLY_PROGS = {"cat", "ls", "less", "more", "head", "tail", "stat", "file", "grep", "egrep", "fgrep", "rg", "wc",
                   "sha256sum", "sha1sum", "md5sum", "b2sum", "cmp", "diff", "strings", "readlink", "realpath",
                   "which", "type", "whereis", "man", "test", "[", "echo", "printf", "namei", "getfacl", "lsattr",
                   "du", "od", "xxd", "hexdump", "git"}


def _found(found):
    kind, name = found[0], found[1]
    if kind == "replace":
        return block("'usermod -G' without -a takes the person out of every other group, osyr-people (their login) and "
                     "wheel included", hint="Not run. To add an existing person to a group and keep their other "
                     "groups: sudo usermod -aG GROUP NAME (the user is asked first).")
    return people_block(kind, name, group=found[2] if len(found) > 2 else None)


# A person's own name as bash gives it, read as that name (an ordinary group's member: as typed)
SELF_NAME = re.compile(r'\$\((whoami|id -un|id -nu|id -u -n|id -n -u|logname)\)|`(whoami|id -un|id -nu|logname)`')
# Programs that only read and print, whatever words they are given: a word built when the line runs (a loop's
# variable) among their words, under administrator, leaves the line read in full
DYN_SAFE = {"du", "ls", "stat", "wc", "df", "cat", "head", "tail", "grep", "egrep", "fgrep", "id", "groups", "getent",
            "echo", "printf", "test", "[", "readlink", "realpath", "basename", "dirname", "true", "false"}
DEPTH_LIMIT = 8   # how deep the reader follows texts inside texts (sh -c "sh -c '...'"); deeper is refused


def too_deep():
    return block("the command is nested too deeply to be read", hint="Not run. Write it more simply: one command "
                 "after another, without commands inside commands.")


def _dynamic(a):
    return getattr(a, "dyn", False) or (not isinstance(a, Word) and ("$" in a or "`" in a))


def _literal_output(text):
    """What a plain 'echo WORDS' or 'printf TEXT' prints (the commands a <(...) hands a shell), or None."""
    segs, subs = rough(text)
    if subs or len(segs) != 1 or segs[0].writes or segs[0].docs or segs[0].herestr:
        return None
    return _words_output(segs[0].words)


def _words_output(w):
    """What 'echo WORDS' or 'printf TEXT' (plain words) prints, or None."""
    if not w or any(_dynamic(a) or getattr(a, "glob", False) or getattr(a, "brace", False) for a in w):
        return None
    if w[0] == "echo" and not any(a.startswith("-") for a in w[1:2]):
        return " ".join(w[1:])
    if w[0] == "printf" and len(w) >= 2 and "%" not in w[1] and "\\" not in w[1] and len(w) == 2:
        return w[1]
    if w[0] == "printf" and len(w) >= 3 and w[1] in ("%s", "%s\\n"):
        return "".join(w[2:]) if w[1] == "%s" else "\n".join(w[2:])
    return None


def _static(word):
    """(value, pattern) of a word built when the line runs, from what the reader knows of its pieces: $(echo X),
    $(printf %s X) and `...` of those, ${NAME:-X}, ${NAME}, $NAME (a value given in the line, else the environment's).
    value None when a piece is not known; pattern: the word with '*' for each piece that is not."""
    assigned = _READING[0].assigned if _READING[0] else {}
    value, pattern, known, text, i, n = [], [], True, str(word), 0, len(str(word))
    while i < n:
        tick()
        ch, out, piece = text[i], None, True
        if ch == "$" and text[i + 1:i + 3] == "((":
            i = _closing(text, i + 3, "(", ")")
            i = i + 1 if text[i:i + 1] == ")" else i
        elif ch == "$" and text[i + 1:i + 2] == "(":
            k = _closing(text, i + 2, "(", ")")
            out, i = _literal_output(text[i + 2:k - 1]), k
        elif ch == "`":
            inner, i = _backtick(text, i)
            out = _literal_output(inner)
        elif ch == "$" and text[i + 1:i + 2] == "{":
            k = _closing(text, i + 2, "{", "}")
            m = re.fullmatch(r"(\w+)(?:(:?-)(.*))?", text[i + 2:k - 1], re.S)
            i = k
            if m and not (m.group(3) and ("$" in m.group(3) or "`" in m.group(3))):
                out = _value(m.group(1), assigned, m.group(2), m.group(3))
        elif ch == "$" and re.match(r"[A-Za-z_]", text[i + 1:i + 2]):
            m = re.match(r"\w+", text[i + 1:])
            out, i = _value(m.group(0), assigned, None, None), i + 1 + len(m.group(0))
        elif ch == "$" and re.match(r"[@*#?$!0-9-]", text[i + 1:i + 2]):
            i += 2   # ($1, $@, $?...: not known here)
        else:   # (a '$' before anything else is a '$')
            piece = False
            value.append(ch)
            pattern.append(glob.escape(ch))
            i += 1
        if piece:
            if out is None:   # (what a substitution prints is not expanded again: a '$' in it is a '$')
                known = False
                pattern.append("*")
            else:
                value.append(out)
                pattern.append(glob.escape(out))
    return ("".join(value) if known else None), "".join(pattern)


def _value(name, assigned, how, default):
    have = assigned[name] if name in assigned else os.environ.get(name)
    if name in assigned and have is None:
        return None
    if how is not None:
        return default if (have is None or (":" in how and not have)) else have
    return have or ""


def _launchers():
    return set(RUN_SPECS) | SETARCH_NAMES | NOT_READ_RUNNERS | PRIVILEGED_RUNNERS | SHELLS | {
        "busybox", "dbus-run-session", "ip", "start-stop-daemon", "eval", "exec", "source", ".", "find", "parallel",
        "command", "builtin", "xargs", "watch", "script"}


def _maybe_runner(word):
    """Could this program word (a pattern, or built when the line runs) be sudo or another privilege runner? Its
    value when the reader knows it; else when the parts written plainly spell part of one (s$x, ${u:-su}do)."""
    if _dynamic(word):
        value, pattern = _static(word)
    else:
        value, pattern = None, str(word)
    if value is not None:
        return value if os.path.basename(value) in PRIV_WORDS else None
    base = pattern.rsplit("/", 1)[-1]
    if base.strip("*") and any(fnmatch.fnmatchcase(p, base) for p in PRIV_WORDS):
        return "?"
    return None


# A word made only of the person's own numbers or names (and plain letters): $(id -u):$(id -g), as chown's owner
OWN_IDS = re.compile(r"(?:\$\((?:id -[ugn]{1,2}|id -[ugn] -[ugn]|whoami|logname)\)|[A-Za-z0-9_.:-])*"
                     r"\$\((?:id -[ugn]{1,2}|id -[ugn] -[ugn]|whoami|logname)\)(?:\$\((?:id -[ugn]{1,2}|id -[ugn] -[ugn]|"
                     r"whoami|logname)\)|[A-Za-z0-9_.:-])*")


# --- Signing is the person's (26 Dec 2026): osyr release sign, its script and ssh-keygen's signatures --------------
# Looked for where the line is read as bash will (account_line: quotes, the launchers unwrap() takes off, -c, eval,
# pipes), and only what RUNS: reading or naming the script, which is public, is not refused. A copy of it under
# another name is not recognised: it asks, as any script.
RELEASE_SCRIPT = "/usr/lib/osyr/sign-release.sh"
RELEASE_REFUSED = "signing a release is the user's own, with their key: the assistant does not run it"
RELEASE_HINT = ("Not run, and do not try another way. Tell the user to open a terminal with Super+Return and run "
                "osyr release sign there.")
SIGN_REFUSED = "signing with a key is the user's own: the assistant does not run ssh-keygen -Y sign"
SIGN_HINT = "Not run, and do not try another way. Tell the user the command: they run it in a terminal of their own."
RELEASE_CODE = re.compile(r"\bosyr[./]release\b|from\s+osyr(?:\.release)?\s+import\b[^\n;]*\brelease\b")


def release_block():
    return block(RELEASE_REFUSED, "USER_ONLY", hint=RELEASE_HINT)


def release_script(word, cwd, home):
    """Is this word, run as a program or a script, the signing script? By its name, or a pattern that can only mean
    it (the installed one: si*, s*.sh; elsewhere one that spells sign-r)."""
    p = resolve(str(word), cwd, home)
    folder, name = os.path.split(p)
    want, script = os.path.split(RELEASE_SCRIPT)
    if name == script:
        return True
    if not any(ch in name for ch in "*?[") or not fnmatch.fnmatchcase(script, name):
        return False
    literal = re.sub(r"\[[^\]]*\]|[*?]", "", name)
    return ("sign-r" in name) or (bool(literal) and fnmatch.fnmatchcase(want, folder))


def _osyr_release(args):
    """Are these the words of an 'osyr release ...' command (its options aside)?"""
    return [str(a) for a in args if not str(a).startswith("-")][:1] == ["release"]


def signing_run(prog, w, cwd, home):
    """The refusal when this unwrapped command signs a release or signs with ssh-keygen, else None."""
    args = w[1:]
    if prog == "ssh-keygen":
        for k, a in enumerate(args):
            if str(a).startswith("-") and not str(a).startswith("--") and "Y" in a:
                verb = str(a).split("Y", 1)[1] or (args[k + 1] if k + 1 < len(args) else "")
                if str(verb) == "sign" or _dynamic(verb) or getattr(verb, "glob", False):
                    return block(SIGN_REFUSED, "USER_ONLY", hint=SIGN_HINT)
        return None
    if prog == "osyr" and _osyr_release(args):
        return release_block()
    if release_script(w[0], cwd, home) and ("/" in str(w[0]) or prog == os.path.basename(RELEASE_SCRIPT)):
        return release_block()
    if prog in SHELLS or prog in ("source", "."):
        script = next((a for a in args if not str(a).startswith("-")), None)
        # (-c: its text is read on its own; -n: the shell only checks the syntax, nothing runs)
        if script is not None and not any(re.fullmatch(r"-[a-zA-Z]*[cn][a-zA-Z]*", str(a)) for a in args) \
                and release_script(script, cwd, home):
            return release_block()
    elif _interpreter(prog):
        for k, a in enumerate(args):
            a = str(a)
            if a.startswith("-m"):
                module = a[2:] or (str(args[k + 1]) if k + 1 < len(args) else "")
                rest = args[k + (1 if a[2:] else 2):]
                if module == "osyr.release" or (module in ("osyr", "osyr.cli") and _osyr_release(rest)):
                    return release_block()
                break
            if not a.startswith("-"):
                if os.path.basename(a) == "osyr" and _osyr_release(args[k + 1:]):
                    return release_block()
                break
    return None


def account_words(words, cwd, home, root=False, writes=(), depth=0, fed=False, stdin=None):
    """The refusal when this simple command (its words as bash will see them, Word or str) changes accounts, or None.
    fed: the line gives the command a here-document or a here-string (account_line reads it). stdin: what it reads
    on its input when the line writes it plainly (echo TEXT |, <<< TEXT), else None."""
    tick()
    if depth > DEPTH_LIMIT:
        return too_deep()
    reading = _READING[0] or _Reading()
    reading.made.update(os.path.basename(str(t).rstrip("/")) for t in writes)
    for t in writes:
        if account_file(t, cwd, home):
            return people_block("other")
        if root and _dynamic(t):
            _note("it writes, as administrator, to a file whose name is built when it runs")
    if not root and any(_dynamic(a) for a in words):
        # (the words with every value the reader knows put in: a runner may then show, behind a launcher whose
        # options are built too: stdbuf ${u:--o0} ${u:-systemd-ru}n ...)
        known = []
        for a in words:
            v = _static(a)[0] if _dynamic(a) else None
            known += [_word(x) for x in v.split()] if v is not None else [a]
        plain = unwrap(list(words))[1] or any(os.path.basename(str(a)) in PRIV_WORDS for a in words)
        if not plain and [str(a) for a in known] != [str(a) for a in words] and (
                unwrap(list(known))[1] or any(os.path.basename(str(a)) in PRIV_WORDS for a in known)):
            reading.priv = True
            _note("a program that runs commands as administrator, spelt out by variables or substitutions")
            return account_words(known, cwd, home, root, writes, depth, fed)
    w, wrapped_root, problem, texts = unwrap(list(words))
    root = root or wrapped_root
    if root:
        reading.priv = True
    # (xargs and parallel, which unwrap() reads through: what they take from their input)
    x = next((k for k, a in enumerate(words) if os.path.basename(str(a)) in ("xargs", "parallel")), None)
    if x is not None and x < len(words) - len(w or []):
        r = _input_runs(os.path.basename(str(words[x])), list(words[x:]), cwd, home, root, depth, stdin)
        if r:
            return r
    for t in texts:
        r = account_line(t, cwd, home, root, depth + 1)
        if r:
            return r
    if problem == "shell":
        _note("it opens a shell or an editor as administrator")
        return None   # (a root shell or editor: refused elsewhere)
    if problem:
        _note(problem)   # (under administrator the backstop refuses the line: USER_ONLY with an account word in it)
        if any(_dynamic(a) for a in (w or words)):
            reading.dyn_prog = True   # (a word built when it runs, where a program may go: it may be sudo)
        for a in list(words) + list(w or []):
            if _dynamic(a) or getattr(a, "glob", False):
                runner = _maybe_runner(a)
                if runner:
                    reading.priv = True   # (a runner the reader can spell out, behind a launcher it does not read)
                    _saw(runner if runner != "?" else "")
        return None
    if not w:
        return None
    w0 = w[0]
    if getattr(w0, "brace", False) or (not isinstance(w0, Word) and re.search(r"\{[^{}]*,[^{}]*\}", w0)):
        if root:
            return unnamed_block("braces in its name")
        alts = braces(w0)
        if len(alts) >= BRACE_LIMIT:
            _note("braces in a program's name with more alternatives than are read")
        if len(alts) > 1:
            return account_words(alts + w[1:], cwd, home, root, (), depth + 1)
    if _dynamic(w0) or getattr(w0, "glob", False) or (not isinstance(w0, Word) and any(ch in w0 for ch in "*?[")):
        if root:
            return unnamed_block("a variable, a substitution or a pattern in its name")
        runner = _maybe_runner(w0)
        reading.dyn_prog = True
        if not _dynamic(w0):
            reading.dyn_names.append(str(w0))   # (a pattern, not a variable: /usr/sbin/useradd*)
        _note("a program's name is built when the line runs")
        value = _static(w0)[0] if _dynamic(w0) and not runner else None
        if value and os.path.basename(value) in _launchers():
            # (a launcher, a shell or eval built from pieces the reader knows: ${u:-nohup}, $(printf %s env): read
            # behind it as if it were written plainly; the line stays not read in full)
            _saw(value)
            return account_words([_word(value)] + list(w[1:]), cwd, home, root, writes, depth, fed)
        if runner:
            # (it may be sudo: the backstop refuses the line, as the user's own (B2) when it names an account tool;
            # a runner the reader can tell is read as such: s$(printf %s ud)o, ${u:-sudo})
            reading.priv = True
            if runner != "?":
                _saw(runner)
                r = account_words([_word(runner)] + list(w[1:]), cwd, home, root, writes, depth, fed)
                if r:
                    return r
            return None
        named = False
    else:
        named = True
    prog = os.path.basename(w0)
    loose = [a for a in w[1:] if _dynamic(a) and not SELF_NAME.fullmatch(str(a)) and not OWN_IDS.fullmatch(str(a))]
    if root and loose and named:
        # (for u in cups sshd; do sudo systemctl restart $u; done: a loop's variable whose words are written plainly,
        # given as an ordinary word: the command is read once for each of them)
        loops = [re.fullmatch(r"\$(\w+)|\$\{(\w+)\}", str(a)) for a in loose]
        names_ = [m and (m.group(1) or m.group(2)) for m in loops]
        if all(n_ in reading.loops for n_ in names_):
            combos = list(itertools.islice(itertools.product(*(reading.loops[n_] for n_ in names_)), LOOP_WORDS + 1))
            if len(combos) <= LOOP_WORDS:
                for combo in combos:
                    sub = dict(zip((id(a) for a in loose), combo))
                    r = account_words([w0] + [sub.get(id(a), a) for a in w[1:]], cwd, home, root, writes, depth, fed,
                                      stdin)
                    if r:
                        return r
                return None
    if root and loose and not (named and prog in DYN_SAFE and not writes):
        _note("a word built when the line runs, in a command run as administrator")
    # (read in full in the line itself: not a text another program runs, not inside a $(...), its name and words
    # plain, nothing added from its input)
    full = depth == 0 and named and not loose and "xargs" not in (os.path.basename(str(a)) for a in words)
    reading.cmds.append((prog, list(w[1:]), root, full, cwd, home, str(w0)))
    raw = " ".join(w)
    # OSYR's own: osyr people ..., and its root helpers whatever runs them (sudo python3 -I /usr/lib/osyr/...)
    m = PEOPLE_OWN.search(raw)
    if m:
        p = re.search(r"\bpeople\s+(.*)", raw)
        return people_block(*people_kind(p.group(1).split() if p else []), reason=PEOPLE_REASON)
    if prog not in READ_ONLY_PROGS:
        for k, a in enumerate(w):
            base = os.path.basename(a)
            pattern = getattr(a, "glob", any(ch in a for ch in "*?[")) and len(re.sub(r"[*?\[\]]", "", base)) >= 4
            if base in ROOT_HELPERS or (pattern and any(fnmatch.fnmatchcase(h, base) for h in ROOT_HELPERS)):
                if base == "osyr-people-root":
                    kind = people_kind(w[k + 1:])
                elif w[k + 1:k + 2] in (["passwd"], ["recovery"]):
                    kind = ("password", None)
                else:
                    kind = ("other", None)
                return people_block(*kind, reason=PEOPLE_REASON)
    refused = signing_run(prog, w, cwd, home)
    if refused:
        return refused
    found = account_change(prog, w[1:])
    if found:
        return _found(found)
    # What it runs
    if prog in SHELLS or prog in ("source", "."):
        k = next((i for i, a in enumerate(w[1:], 1) if a == "-c" or (a.startswith("-") and not a.startswith("--")
                                                                     and "c" in a)), None) if prog in SHELLS else None
        if k is not None:
            if k + 1 >= len(w):
                reading.dyn_prog = True
                _note("a shell whose command comes from its input")
                return None
            text = w[k + 1]
            if _dynamic(text):
                reading.dyn_prog = True
                _note("a shell whose command is built when it runs")
                if root:
                    return unnamed_block("its command is built when it runs")
                value = _static(text)[0]   # (bash -c "$(echo '...')": the text the reader can tell is read too)
                return account_line(value, cwd, home, root, depth + 1) if value else None
            return account_line(text, cwd, home, root, depth + 1)
        ops = [a for a in w[1:] if not a.startswith("-") or a == "-"] if prog in SHELLS else w[1:2]
        script = ops[0] if ops else None
        if script is None and prog in ("source", "."):
            return None   # (an error: it needs a file)
        if script is None or script == "-" or (prog in SHELLS and any(re.fullmatch(r"-[a-zA-Z]*s[a-zA-Z]*", a)
                                                                      for a in w[1:])) or \
                str(script) in ("/dev/stdin", "/proc/self/fd/0", "/dev/fd/0"):
            if not fed:
                # (what it reads may be anything, sudo included: the line is read as if it ran as administrator)
                reading.dyn_prog = True
                _note("a shell whose commands come from its input")
            return None
        if str(script).startswith("<("):
            out = _literal_output(str(script)[2:-1])
            if out is None:
                reading.dyn_prog = True
                _note("a shell that runs what a <(...) prints")
                return None
            return account_line(out, cwd, home, root, depth + 1)
        if _dynamic(script):
            _note("a shell script whose name is built when it runs")
        return None
    if prog == "eval":
        _note("eval")
        return account_line(" ".join(w[1:]), cwd, home, root, depth + 1)
    if prog == "alias":
        _note("it defines an alias")
        for a in w[1:]:
            if "=" in a:
                r = account_line(a.split("=", 1)[1], cwd, home, root, depth + 1)
                if r:
                    return r
        return None
    if prog == "shopt" and "expand_aliases" in w[1:]:
        _note("aliases")
    if prog in ("export", "declare", "typeset", "local", "readonly") and any(
            ASSIGNMENT.match(a) and _command_var(a.split("=", 1)[0]) for a in w[1:]):
        reading.cmd_vars = True
    if prog == "parallel":
        k = next((i for i, a in enumerate(w[1:], 1) if not a.startswith("-")), None)
        return account_words(w[k:], cwd, home, root, (), depth + 1) if k else None
    if prog == "find":
        starts, tests = _start_paths(w)
        k = 0
        while k < len(tests):
            if tests[k] in ("-exec", "-execdir", "-ok", "-okdir"):
                end = next((j for j in range(k + 1, len(tests)) if tests[j] in (";", "+")), len(tests))
                inner = tests[k + 1:end]
                if inner and "{}" in inner[0]:
                    _note("find runs the files it finds")

                found_any = [f for f in ACCOUNT_FILES if any(
                    under(f, resolve(s, cwd, home)) for s in starts)] if any(
                    account_file(s, cwd, home, True) for s in starts) else []
                for sample in (found_any or ["{}"])[:40]:
                    r = account_words([str(a).replace("{}", sample) for a in inner], cwd, home, root, (), depth + 1)
                    if r:
                        return r
                iw, iroot = (unwrap(list(inner))[:2]) if inner else (None, False)
                if (root or iroot) and _changer(iw) and any("{}" in str(a) for a in inner) and (
                        not starts or any(_dynamic(x) or _reaches_account(resolve(str(x), cwd, home)) for x in starts)):
                    return input_block("find runs, as administrator, a program that changes the files it finds, in "
                                       "folders that hold the accounts' files")
                k = end
            k += 1
    for text in embedded(prog, w):
        r = account_line(text, cwd, home, root, depth + 1)
        if r:
            return r
    if _interpreter(prog):
        args = w[1:]
        code = None
        for k, a in enumerate(args):
            if (a in ("-c", "-e", "-E", "-r", "--eval", "-p", "--print") or re.fullmatch(r"-[a-zA-Z0-9]*[eE]", a)
                    and not prog.startswith(("python", "pypy"))) and k + 1 < len(args):
                code = args[k + 1]
                break
            if a == "-m" and k + 1 < len(args):
                if args[k + 1].startswith("osyr") and re.search(r"\b(people|homekey)\b", " ".join(args[k + 1:])):
                    return people_block(*people_kind(args[args.index("people") + 1:]) if "people" in args[k + 1:]
                                        else ("other", None), reason=PEOPLE_REASON)
                break
            if not a.startswith("-"):
                break
        if code is not None:
            r = code_block(code, root, cwd, home, depth)
            if r:
                return r
            # (perl -pi -e CODE FILE...: the files are changed in place)
            if not prog.startswith(("python", "pypy")) and any(re.fullmatch(r"-[a-zA-Z]*i\S*", a) for a in args) and \
                    any(account_file(a, cwd, home) for a in args[args.index(code) + 1:] if not a.startswith("-")):
                return people_block("other")
    if files_changed(prog, w, cwd, home, root):
        return people_block("other")
    return None


def _changer(w):
    """May this command (its words, unwrapped) write, delete, change modes or owners, or run a shell? Anything but a
    program that only reads or prints."""
    if not w:
        return True
    return os.path.basename(str(w[0])) not in DATA_PROGRAMS - {"systemctl", "loginctl"}


XARGS_ARG_OPTS = {"-I", "-L", "-n", "-P", "-s", "-d", "-a", "-E", "--delimiter", "--arg-file", "--max-args",
                  "--max-lines", "--max-procs", "--max-chars", "--eof", "--process-slot-var", "-j", "-S", "--jobs"}


def _input_runs(prog, w, cwd, home, root, depth, stdin):
    """xargs (or parallel) running, as administrator, a program that changes files or runs a shell, with words taken
    from its input: the refusal, unless the line writes that input plainly (then the command is read with them)."""
    k, repl, sep, from_file = 1, None, None, False
    while k < len(w) and str(w[k]).startswith("-") and str(w[k]) != "-":
        a = str(w[k])
        if a == "--":
            k += 1
            break
        if a in XARGS_ARG_OPTS:
            if a == "-I":
                repl = str(w[k + 1]) if k + 1 < len(w) else None
            elif a in ("-d", "--delimiter"):
                sep = str(w[k + 1]) if k + 1 < len(w) else None
            elif a in ("-a", "--arg-file"):
                from_file = True
            k += 2
            continue
        if a.startswith("-I"):
            repl = a[2:]
        elif a in ("-i",) or a.startswith("--replace"):
            repl = a.split("=", 1)[1] if "=" in a else "{}"
        elif a in ("-0", "--null"):
            sep = "\0"
        elif a.startswith(("--arg-file", "-a")):
            from_file = True
        elif a.startswith("--delimiter="):
            sep = a.split("=", 1)[1]
        k += 1
    inner = list(w[k:]) or [_word("echo")]
    if prog == "parallel" and any(str(a) in (":::", "::::", ":::+", "::::+") for a in inner):
        return None   # (its words are written in the line: read as they are)
    iw, iroot = unwrap(list(inner))[:2]
    if not (root or iroot) or not _changer(iw):
        return None
    if stdin is None or from_file:
        # (the command as it would be with any word: an account tool in it is the people's own first)
        r = account_words([_word(str(a).replace(repl, "x")) if repl else a for a in inner], cwd, home, root, (),
                          depth + 1)
        if r:
            return r
        return input_block(f"{prog} gives a program run as administrator words from its input, which the line does "
                             f"not write plainly")
    if sep == "\0":
        items = stdin.split("\0")
    elif sep:
        items = stdin.split(sep.encode().decode("unicode_escape") if "\\" in sep else sep)
    elif repl:
        items = stdin.splitlines()
    else:
        try:
            items = shlex.split(stdin)
        except ValueError:
            return input_block(f"{prog} gives a program run as administrator words from its input, which is not "
                                 f"read here")
    items = [x.strip() if repl else x for x in items if x.strip()][:MATCH_LIMIT]
    if repl:
        for item in items[:LOOP_WORDS]:
            r = account_words([_word(str(a).replace(repl, item)) for a in inner], cwd, home, root, (), depth + 1)
            if r:
                return r
        if len(items) > LOOP_WORDS:
            return input_block(f"{prog} is given more lines than are read one by one")
        return None
    return account_words(list(inner) + [_word(x) for x in items], cwd, home, root, (), depth + 1)


def _assign(words):
    """Notes the values this command gives names (NAME=VALUE, export..., read NAME...) for _static()."""
    r = _READING[0]
    if r is None:
        return

    def given(a):
        name, _, value = str(a).partition("=")
        r.loops.pop(name.rstrip("+"), None)
        r.assign_count[name.rstrip("+")] = r.assign_count.get(name.rstrip("+"), 0) + 1
        if name.endswith("+"):
            r.assigned[name[:-1]] = None   # (NAME+=...: added to a value not known here)
        else:
            r.assigned[name] = _static(value)[0] if _dynamic(a) else value
    ws, k = list(words), 0
    while k < len(ws) and ASSIGNMENT.match(str(ws[k])):
        given(ws[k])
        k += 1
    prog = os.path.basename(str(ws[k])) if k < len(ws) else ""
    for a in ws[k + 1:]:
        if prog in ("export", "declare", "typeset", "local", "readonly") and ASSIGNMENT.match(str(a)):
            given(a)
        elif prog in ("read", "mapfile", "readarray", "getopts", "printf", "unset") and \
                re.fullmatch(r"[A-Za-z_]\w*", str(a)):
            r.assign_count[str(a)] = r.assign_count.get(str(a), 0) + 2
            r.assigned[str(a)] = None
            r.loops.pop(str(a), None)


def _reads_input(text):
    """Is this text (a process substitution's) a shell, or source, reading its commands from its input?"""
    segs, _ = rough(text)
    if len(segs) != 1:
        return bool(segs)
    w = unwrap(list(segs[0].words))[0] or []
    prog = os.path.basename(w[0]) if w else ""
    return (prog in SHELLS and not any(a == "-c" or (a.startswith("-") and "c" in a[1:2]) for a in w[1:])) or \
        prog in ("source", ".", "eval", "xargs")


def _seg_output(seg):
    """What a simple command prints when the reader can tell: echo or printf of plain words, cat of a here-document or
    a here-string. None otherwise."""
    w = unwrap(list(seg.words))[0] or []
    prog = os.path.basename(w[0]) if w else ""
    if prog in ("echo", "printf") and not seg.docs and not seg.herestr:
        return _words_output([_word(prog)] + list(w[1:]))
    if prog == "cat" and len(w) == 1 and len(seg.docs) + len(seg.herestr) == 1:
        return seg.docs[0][0] if seg.docs else (None if seg.herestr[0].dyn else str(seg.herestr[0]))
    return None


# Programs that only print what they are given on their input (the end of a pipe that keeps nothing and runs nothing)
SINKS = {"grep", "egrep", "fgrep", "head", "tail", "wc", "cut", "tr", "column", "nl", "cat", "od", "hexdump", "strings",
         "tac", "rev", "fold", "fmt", "expand", "unexpand"}


def _sink(prog, w):
    if prog in SINKS:
        return True
    opts = [str(a) for a in w[1:] if str(a).startswith("-")]
    if prog == "sort":
        return not any(a.startswith("--o") or (not a.startswith("--") and "o" in a) for a in opts)
    if prog == "uniq":
        return len([a for a in w[1:] if not str(a).startswith("-")]) <= 1
    return False


# Programs whose plain words (not options) are files they read or write: a word of theirs whose value is not known, in a
# line with the administrator's rights, cannot be judged by its name (terminal_reach, round 6). (Not the ones whose first
# plain word is a pattern or a script: grep, sed, awk; nor git, curl, wget and tar, whose words are mostly not files.)
FILE_ARG_PROGS = (CONTENT_READERS | WRITERS | {"exec", "stty", "setterm", "socat"}) - {
    "git", "curl", "wget", "tar", "sed", "awk", "grep", "egrep", "fgrep", "rg"}


def _targets(reading, seg, w, prog, cwd):
    """Notes the files a simple command reads or writes by name (its redirections; the plain words of a program that
    takes files, dd's if= and of=), each with its value as the reader knows it at that point of the line (None: not
    known)."""
    if reading is None:
        return

    def note(kind, a, value=False):
        if value is False:
            value = _static(a)[0] if _dynamic(a) else str(a)
        reading.targets.append((kind, a, value, cwd))
    for t in seg.writes:
        note("write", t)
    for t in seg.reads:
        note("read", t)
    if prog not in FILE_ARG_PROGS or not w:
        return
    for a in w[1:]:
        text = str(a)
        m = re.match(r"^(if|of)=", text) if prog == "dd" else None
        if m:
            v = _static(a)[0] if _dynamic(a) else text
            note("arg", a, v[3:] if v is not None and v.startswith(m.group(0)) else None)
        elif not text.startswith("-"):
            note("arg", a)


def account_line(text, cwd, home, root=False, depth=0):
    """The refusal when this command line (or a text a program runs) changes accounts, or None. See the section above."""
    tick()
    if depth > DEPTH_LIMIT:
        return too_deep()
    if not text:
        return None
    segs, subs = rough(text)
    for s in subs:
        r = account_line(s, cwd, home, root, depth + 1)
        if r:
            return r
    reading = _READING[0] or _Reading()
    prev = None
    for seg in segs:
        w, seg_root, _, _ = unwrap(list(seg.words))
        prog = os.path.basename(w[0]) if w else ""
        _targets(reading, seg, w, prog, cwd)   # (before the segment's own NAME=VALUE: bash expands its words first)
        _assign(seg.words)
        if any(str(t) not in HARMLESS_DEV for t in seg.writes) or (seg.piped and not _sink(prog, w or [])):
            reading.flows = True   # (what a command prints may be kept or run: its words count as data only)
        rw, rp = w, prog
        if prog == "eval" and w:
            rw = unwrap(list(w[1:]))[0] or []   # (eval source /dev/stdin <<< TEXT)
            rp = os.path.basename(rw[0]) if rw else ""
        runs_input = (rp in SHELLS and not any(a == "-c" or (a.startswith("-") and "c" in a[1:2]) for a in rw[1:2])) \
            or rp in ("at", "batch") or (rp in ("source", ".") and rw[1:2] in (["/dev/stdin"], ["-"], ["/proc/self/fd/0"], ["/dev/fd/0"]))
        # (echo TEXT | bash, cat <<EOF | sh: the text the shell reads, when the command before it prints it plainly)
        piped = _seg_output(prev) if seg.piped and runs_input and rp not in ("at", "batch") and prev is not None \
            else None
        given = None   # (what it reads on its input, when the line writes it plainly)
        if seg.piped and prev is not None:
            given = _seg_output(prev)
        elif not seg.piped and len(seg.herestr) + len(seg.docs) == 1:
            if seg.herestr:
                given = None if seg.herestr[0].dyn else str(seg.herestr[0]) + "\n"
            elif seg.docs[0][1] or not re.search(r"[$`\\]", seg.docs[0][0] or ""):
                given = seg.docs[0][0]
        r = account_words(seg.words, cwd, home, root, seg.writes, depth,
                          fed=bool(seg.herestr or seg.docs or piped is not None), stdin=given)
        if r:
            return r
        # (sh < script, cat script | sh: the shell reads the signing script)
        if runs_input and any(release_script(t, cwd, home) for t in list(seg.reads)
                              + (list(prev.words[1:]) + list(prev.reads) if seg.piped and prev is not None else [])):
            return release_block()
        # (echo TEXT > >(bash), ... | tee >(sh): a shell in a process substitution reads what the command prints)
        into = [str(t)[2:-1] for t in list(seg.writes) + (list(w[1:]) if prog == "tee" else [])
                if str(t).startswith(">(") and str(t).endswith(")") and _reads_input(str(t)[2:-1])]
        if into:
            fed_text = (_seg_output(seg) if prog != "tee" else (_seg_output(prev) if seg.piped and prev else None))
            if fed_text is None:
                reading.dyn_prog = True
                _note("a shell in a process substitution reads what a command prints")
            else:
                r = account_line(fed_text, cwd, home, root or seg_root, depth + 1)
                if r:
                    return r
        prev = seg
        if piped is not None:
            r = account_line(piped, cwd, home, root or seg_root, depth + 1)
            if r:
                return r
        for h in seg.herestr:
            if runs_input:
                if h.dyn:
                    if root or seg_root:
                        return unnamed_block("the commands it reads are built when it runs")
                    _note("the commands a shell reads are built when it runs")
                    continue
                r = account_line(str(h), cwd, home, root or seg_root, depth + 1)
                if r:
                    return r
        for body, quoted in seg.docs:
            if runs_input or not quoted:
                inner_subs = [] if runs_input else rough_subs(body or "")
                for t in ([body] if runs_input else inner_subs):
                    r = account_line(t or "", cwd, home, root or seg_root, depth + 1)
                    if r:
                        return r
            if _interpreter(prog) and body:
                r = code_block(body, root or seg_root, cwd, home, depth)
                if r:
                    return r
        if prog == "cd" and len(w) > 1 and not getattr(w[1], "dyn", False):
            cwd = resolve(w[1], cwd, home)
        elif prog == "cd" and len(w) == 1:
            cwd = home
    return None


# --- The backstop: what runs as administrator must be read in full ---------------------------------------------------
# The reader above follows bash closely, but not every corner of it. So, independently of what it found, in a line in
# which anything runs as administrator (a privilege runner anywhere in it, even inside quotes or a here-document):
# B2: every account tool, root helper or 'osyr people' the line names must be accounted for by a command the reader
#     read in full in the line itself: as its program (the reader's own verdict then stands: account_change), or as a
#     plain word given to a program that only reads, prints or names files (DATA_PROGRAMS), in a line whose output is
#     neither kept nor run (no file written by a redirection, no pipe into a program that may keep or run it). A name
#     not accounted for (in a text a shell or an interpreter runs, a here-document, a word built when the line runs,
#     a loop's variable...) makes the line the user's own: USER_ONLY, in a terminal.
# B1: anything else the reader did not read in full (a variable or a substitution where a program or a launcher's
#     option goes, a launcher not known here, a shell reading its input...) is refused: BLOCKED, write it plainly.
# Without a privilege runner the line is the other rules' (a pattern in a program's name that names an account tool
# excepted: it is refused).

PRIV_WORDS = {"sudo", "sudoedit", "doas", "su", "pkexec", "run0", "systemd-run", "runuser", "sg", "newgrp",
              "machinectl", "systemd-nspawn"}
BUS_WORDS = {"busctl", "dbus-send", "gdbus", "qdbus", "dbus-update-activation-environment"}
# Programs whose words are only data: they read or print them, or name files with them (the names of tools as
# grep's pattern, /etc/passwd copied); none runs a word it is given
DATA_PROGRAMS = {"cat", "head", "tail", "grep", "egrep", "fgrep", "ls", "stat", "wc", "id", "groups", "getent",
                 "file", "diff", "cmp", "sha256sum", "sha1sum", "md5sum", "b2sum", "namei", "getfacl", "lsattr",
                 "readlink", "realpath", "which", "type", "whereis", "test", "[", "echo", "printf", "true", "false",
                 ":", "cd", "pwd", "uniq", "cut", "tr", "column", "nl", "od", "hexdump", "strings", "whoami",
                 "who", "w", "last", "lastlog", "lastb", "users", "date", "journalctl", "dmesg", "du", "df", "tac",
                 "rev", "fold", "fmt", "comm", "join", "paste", "expand", "unexpand", "basename", "dirname",
                 "osyr-people-list", "systemctl", "loginctl"}
# (not rg: --pre runs a program; not sort: --compress-program; not install: --strip-program; not ln: a link's target)
# Programs that write or change the files their words name: a word there counts as data when it is a full path to
# a file that is not a program (cp /etc/passwd /tmp/p), never a program's file (cp /usr/sbin/useradd /tmp/x)
FILE_PROGRAMS = {"cp", "mv", "tee", "touch", "mkdir", "rmdir", "rm", "chmod", "chown", "chgrp"}


def _plain_text(text):
    """The text with quotes and backslashes taken out (as _tokens() reads it)."""
    return re.sub(r"\\\n|[\\'\"]", "", text)


def _tokens(text):
    """The plain names in a text, quotes and backslashes taken out, in order: what a person reading it sees as
    words; a word with '.', '-' or '+' in it also gives its pieces (.sudo, -sudo-, useradd.sh: as the chat's own
    flag, admin_rights(), sees a sudo in them)."""
    out = []
    for t in re.findall(r"[A-Za-z0-9_.+-]+", re.sub(r"\\\n|[\\'\"]", "", text)):
        out.append(t)
        if re.search(r"[.+-]", t):
            out += [x for x in re.split(r"[.+-]+", t) if x]
    return out


ACCOUNT_PATH_RX = {p: re.compile(re.escape(p) + r"(?![\w+-]|\.\w)") for p in ACCOUNT_FILES + ACCOUNT_DIRS}


def _account_names(toks):
    names = ACCOUNT_TOOLS | set(ROOT_HELPERS)
    if "osyr" in toks:
        names = names | {"people"}
    return names


def _program_file(arg, cwd, home):
    """Does this word name a program's file (one that runs, or one in the folders of programs)?"""
    p = resolve(str(arg), cwd, home)
    if os.path.dirname(p) in SYSTEM_BIN or os.path.basename(p) in ROOT_HELPERS:
        return True
    return os.path.isfile(p) and os.access(p, os.X_OK)


# The system's own folders of programs (a program written with a '/' is the system's only in one of them), and the
# ones a bare name may be found in and still be the system's (PATH's folders that only the administrator writes)
SYSTEM_DIRS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
PATH_SYSTEM_DIRS = SYSTEM_DIRS + ("/usr/local/bin", "/usr/local/sbin")
# Variables that change which program a name runs, or what a shell runs before it, or how words are split
PROGRAM_VARS = re.compile(r"(PATH|BASH_ENV|ENV|IFS|LD_\w*|BASH_FUNC_\S*|BASH_LOADABLES_PATH|BASHOPTS|SHELLOPTS|PS4)\+?=")
# Builtins that make a name run another program
NAME_CHANGERS = {"hash", "enable", "alias"}
# Programs that make files (links, copies, moves) whose names they are given
MAKERS = {"ln", "link", "cp", "install", "mv", "rsync"}
# Programs that, without options that write (see _only_reads), read a file named by a full path and print from it
READ_FILE_PROGRAMS = {"awk", "gawk", "mawk", "sed", "sort"}


@functools.lru_cache(maxsize=512)
def _which(name, path):
    return shutil.which(name, path=path)


def _system_program(word):
    """Is this program word the system's own: a bare name that no folder of the person's takes first in PATH (or found
    nowhere: then nothing runs), or a full path, made plain, in the system's folders of programs?"""
    w = str(word)
    if "/" not in w:
        found = _which(w, os.environ.get("PATH", os.defpath))
        return found is None or os.path.dirname(os.path.normpath(found)) in PATH_SYSTEM_DIRS
    p = os.path.normpath(w)
    return p.startswith("/") and os.path.dirname(p) in SYSTEM_DIRS


def _only_reads(prog, args):
    """awk, sed or sort given only what makes them read and print: no file written, no program run (see
    READ_FILE_PROGRAMS)."""
    a = [str(x) for x in args]
    opts = [x for x in a if x.startswith("-")]
    if prog == "sort":
        return not any(x.startswith(("--o", "--c", "--files0")) or (not x.startswith("--") and "o" in x)
                       for x in opts)
    if prog == "sed":
        if any(x.startswith(("-i", "--in", "-f", "--file", "-s")) or (not x.startswith("--") and
                                                                     re.search(r"[if]", x[1:])) for x in opts):
            return False
        scripts = [a[k + 1] for k, x in enumerate(a[:-1]) if x in ("-e", "--expression")]
        if not scripts:
            rest = [x for x in a if not x.startswith("-")]
            scripts = rest[:1]
        for t in scripts:
            t = re.sub(r"\\.", "", t)
            t = re.sub(r"s(.)(?:(?!\1).)*\1(?:(?!\1).)*\1", "s", t)   # (s/PATTERN/REPLACEMENT/: its flags stay)
            t = re.sub(r"/[^/]*/", "", t)                               # (/REGEX/ addresses)
            if re.search(r"[wWeErR]", t):
                return False
        return True
    # awk: the program as given, with nothing that runs a command, writes a file or reads one named in it
    if any(x.startswith(("-f", "--file", "-i", "--include", "-l", "--load", "-E", "--exec", "-o", "--profile", "-p"))
           for x in opts):
        return False
    rest = [x for k, x in enumerate(a) if not x.startswith("-") and not (k and a[k - 1] in ("-F", "-v"))]
    code = rest[0] if rest else ""
    return not re.search(r"system|getline|\||print[^;{}]*>|printf[^;{}]*>|close|fflush|ENVIRON|PROCINFO|@|\bsub\w*\(.*\)\s*>",
                         code)


def _accounted(reading, names):
    """How many times each account name is accounted for by a command read in full (see above)."""
    out = collections.Counter()
    for prog, args, _, full, cwd, home, written in reading.cmds:
        if not full or not _system_program(written):
            continue
        if prog in names:
            out[prog] += 1
        if prog == "osyr" and [str(a) for a in args[:1]] == ["people"]:
            out["people"] += 1   # (osyr people ...: read by the reader, PEOPLE_OWN)
        if prog == "openssl" and [str(a) for a in args[:1]] == ["passwd"]:
            out["passwd"] += 1   # (openssl's command that computes a password's hash: the name of the command)
        bare = "/" not in written   # (the exceptions below are for programs named plainly only)
        reader = bare and prog in READ_FILE_PROGRAMS and _only_reads(prog, args)
        data = bare and (prog in DATA_PROGRAMS or prog in FILE_PROGRAMS or prog in ACCOUNT_TOOLS) or reader
        if not data or reading.flows:
            continue
        for a in args:
            t = [x for x in _tokens(str(a)) if x in names] + [p for p, rx in ACCOUNT_PATH_RX.items() if rx.search(str(a))]
            if not t or "=" in str(a) or getattr(a, "glob", False) or getattr(a, "brace", False):
                continue
            if (prog in FILE_PROGRAMS or reader) and (not str(a).startswith(("/", "~/")) or _program_file(a, cwd, home)):
                continue
            if reader and not os.path.isfile(resolve(str(a), cwd, home)):
                continue   # (awk, sed, sort: a full path to a file that is there and is not a program is data)
            out.update(t)
    return out


def _not_read_programs(reading):
    """In a line with the backstop on: why the program a name runs is not known for sure, or None. A name is not
    read when the line changes how names find programs (hash, enable, alias, a function, PATH, BASH_ENV, ENV, LD_*,
    IFS...) or makes a file with the name of a program it runs (a link, a copy, a move, a redirection)."""
    progs = {prog for prog, *_ in reading.cmds}
    for prog, args, *_ in reading.cmds:
        if prog in NAME_CHANGERS:
            return f"'{prog}' changes which program a name runs"
        if prog in ("declare", "typeset", "export") and any(str(a).startswith("-") and "f" in str(a) for a in args):
            return "it hands on a function"
        if prog in MAKERS:
            made = {os.path.basename(str(a).rstrip("/")) for a in args if not str(a).startswith("-")}
            if made & progs or any(str(a) in (".", "./") for a in args):
                return f"'{prog}' makes a file named as a program the line runs"
    if reading.made & progs:
        return "it writes a file named as a program the line runs"
    def harmless(name, value):   # (IFS= read -r, IFS=$'\n': splitting at blanks or not at all makes no new words)
        return name == "IFS" and value is not None and set(value) <= set(" \t\n")
    for name, value in reading.assigned.items():
        if PROGRAM_VARS.fullmatch(name + "=") and not harmless(name, value):
            return f"it sets {name}, which changes what programs run"
    for w in reading.words:
        m = PROGRAM_VARS.match(str(w))
        if m and not harmless(m.group(1), None if _dynamic(w) else str(w)[m.end():]):
            return f"it sets {m.group(1)}, which changes what programs run"
    return None


def backstop(command, reading, admin=False):
    """The refusal B1 or B2 gives this line (see above), or None. reading: what the reader met in it. admin: the chat
    would run it with the administrator's rights at hand (admin_rights()): the backstop is then always on."""
    raw = _tokens(command)
    seen = set(raw)
    for w in reading.words:
        seen.update(_tokens(w))
    # (the system bus's systemd runs as root; a call to the person's own manager, --user or --session, is not that:
    # it starts a program with the person's rights, outside the fence, and is asked like systemd-run --user, outside())
    bus = bool(seen & BUS_WORDS) and any("systemd1" in t for t in seen) and not (
        seen & {"--user", "--session"} and not seen & {"--system", "sudo", "doas", "pkexec", "run0", "su", "-M", "-H"}
        and not any(t.startswith(("--address", "--machine", "--host", "-M", "-H", "--bus=", "--dest=unix:"))
                    for t in seen))   # (round 8: another bus, machine or host is not the person's own manager)
    names = _account_names(seen)
    if not (admin or reading.priv or bus) and not reading.unknown and reading.cmds and all(
            full and "/" not in written and (prog in FILE_PROGRAMS or prog in DATA_PROGRAMS - {"systemctl", "loginctl"})
            for prog, _, _, full, _, _, written in reading.cmds):
        return None   # (sudo only as data: every command of the line is read in full and only reads, prints or names
        #              files: echo 'sudo useradd maria' >> notes.md)
    if not (admin or reading.priv or seen & PRIV_WORDS or bus):
        if any(set(_tokens(n)) & names for n in reading.dyn_names):
            return block("its program's name is a pattern that names an account tool", hint=UNNAMED_HINT)
        return None
    # (on from here: the backstop. A program the line runs that is not the system's own (./ls, a name PATH finds in a
    # folder of the person's), or a name the line itself may turn into another program, is not read in full)
    why = _not_read_programs(reading)
    if why:
        _note(why)
        reading.cmds = [c[:3] + (False,) + c[4:] for c in reading.cmds]
    for prog, args, _, _, _, _, written in reading.cmds:
        if not _system_program(written) and any(_dynamic(a) and _static(a)[0] is None for a in args):
            _note(f"a program that is not the system's ({written}), with words built when the line runs")
    wanted = collections.Counter(t for t in raw if t in names)
    for t in seen & names:
        wanted[t] = max(wanted[t], 1)
    # (and the account files and folders the line writes plainly: echo '... /etc/sudoers.d/z' > s; source s)
    text = _plain_text(command)
    words_text = " ".join(_plain_text(str(w)) for w in reading.words)
    for path in ACCOUNT_FILES + ACCOUNT_DIRS:
        rx = ACCOUNT_PATH_RX[path]
        n = len(rx.findall(text))
        if n or rx.search(words_text):
            wanted[path] = max(n, 1)
    got = _accounted(reading, names)
    missing = sorted(t for t in wanted if wanted[t] > got[t])
    if missing:
        return people_block("terminal", reason=f"it runs something as administrator in a line that names an account "
                            f"tool or file ({missing[0]}) where it is not read in full; " + ACCOUNT_REASON)
    if bus:
        return unnamed_block("it asks systemd, over the system bus, to run a command")
    if reading.keep_env and reading.cmd_vars:
        return unnamed_block("sudo keeps variables (-E) that make programs run commands")
    if reading.unknown:
        return block(f"it runs something as administrator in a line that is not read in full ({reading.unknown[0]})",
                     hint=UNNAMED_HINT)
    return None


# Programs a here-document or a here-string may feed as data: none runs what it reads (and the pipes after them too)
DATA_FED = (DATA_PROGRAMS | FILE_PROGRAMS | SINKS | {"sort", "base64", "tee"}) - {"systemctl", "loginctl", "journalctl"}


def _docs_are_data(command):
    """Are all the here-documents and here-strings of this line data only: written plainly (a here-document's body with
    no $ or ` in it, unless its delimiter is quoted), fed to programs that only read, print or write them to a file,
    and not piped on into one that might run them? (Then where they go is read: the file a writer is given decides.)"""
    segs, _ = rough(command)
    for k, seg in enumerate(segs):
        if not (seg.docs or seg.herestr):
            continue
        if any(not quoted and re.search(r"[$`]", body or "") for body, quoted in seg.docs):
            return False
        nxt = k
        while True:
            w = unwrap(list(segs[nxt].words))[0]
            if not w or os.path.basename(str(w[0])) not in DATA_FED:
                return False
            nxt += 1
            if nxt >= len(segs) or not segs[nxt].piped:
                break
    return True


def _subs_read(command, depth=0):
    """Does the reader (rough()) take every $(...), `...`, <(...) and >(...) of this line as one it reads, and the line
    has no here-document? (Then a loop or a substitution in it is read in full: the backstop need not refuse it.) A
    '$(' it does not take as one (in single quotes, in $((...)), escaped) makes the answer no."""
    if depth > DEPTH_LIMIT or ("<<" in command and not _docs_are_data(command)):
        return False
    command = re.sub(r"\$\(\([^()$`\[\]]*\)\)", "0", command)   # ($((1+2)): plain arithmetic runs nothing)
    found = len(re.findall(r"\$\(|[<>]\(", command)) + command.count("`") // 2
    _, subs = rough(command)
    return found == len(subs) + sum(len(re.findall(r"\$\(|[<>]\(", t)) + t.count("`") // 2 for t in subs) and \
        all(_subs_read(t, depth + 1) for t in subs)


def rough_subs(body):
    """The substitutions in a here-document whose delimiter is not quoted (bash runs them)."""
    _, subs = rough('"' + body.replace("\\", "\\\\").replace('"', '\\"').replace("\\\\$", "\\$") + '"')
    return subs


FALKEN_HOST = re.compile(r"falken[-_.]host|-m\s*falken|\bimport\s+falken|\bfrom\s+falken")


# Where the Falken library lives: the image's folder, and the one beside this library (the tree's
# copy, which the tests use). A file of it run by Python is the host or an application, and an
# application called straight through its standard input answers a delete with no question at all.
FALKEN_LIBS = tuple(dict.fromkeys(os.path.realpath(d) for d in (
    "/usr/lib/falken",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "falken"))))


def falken_code(c, cwd, home):
    """Python told to run the Falken library itself (F.3 of docs/SECURITY-PLAN.md): one of its
    files named by its path, in any spelling that reaches it ('falken/host.py' from its folder, a
    link), or fed to it on the standard input; or code given with -c that names it. (Code that
    spells the name in pieces cannot be read by this check: it is not passed either, as any
    'python3 -c' asks.)"""
    for a in c.words[1:] + c.reads_from:
        if a.startswith("-") and a != "-":
            continue
        where = resolve(a, cwd, home)
        if any(where == d or where.startswith(d + os.sep) for d in FALKEN_LIBS):
            return True
    code = any(re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a) for a in c.words[1:])
    return code and re.search(r"falken", " ".join(c.words[1:]), re.I) is not None


def falken_block():
    return block("actions of Falken applications are confirmed by the user in OSYR's own question, not from the "
                 "shell", "USE_OSYR_TOOL", hint="Not run, and do not try another way to do the same thing. Tell "
                 "the user what you wanted the application to do.")


# The options with which a disk tool only shows the partitions. Read whole: a letter of
# one of them inside another option is not that option.
DISK_LISTS = {"fdisk": {"-l", "--list", "-lu"}, "sfdisk": {"-l", "--list", "-J", "--json", "--dump"},
              "gdisk": {"-l"}, "sgdisk": {"-p", "--print"}, "parted": {"-l", "--list"}}
PARTED_PLAIN = {"-s", "--script", "-m", "--machine"}


def disk_lists(prog, words, opts, ops):
    """Does this disk tool, with these arguments, only show the partitions?"""
    if prog not in DISK_LISTS or "--" in words:
        return False
    if prog != "parted":
        return bool(opts) and set(opts) <= DISK_LISTS[prog]
    if not set(opts) <= DISK_LISTS[prog] | PARTED_PLAIN:
        return False
    if set(opts) & DISK_LISTS[prog]:
        return not ops
    # ('parted DISK print', with a unit before it or 'free' after it, and no other command)
    rest = ops[1:]
    if rest[:1] == ["unit"] and len(rest) > 1 and re.fullmatch(r"[A-Za-z%]+", rest[1]):
        rest = rest[2:]
    return rest in (["print"], ["print", "free"], ["print", "all"], ["print", "devices"])


# Programs for which every word that is not an option names a file or folder to read or to
# list (or is a text that changes nothing: what grep looks for, what echo prints). A pattern
# among their words only chooses which files. For any other program, a pattern could put the
# name of a file where a script, a variable, a verb or the file to write is expected, and that
# name is not known here: the command asks.
FILE_LISTS = set(
    "cat head tail ls dir wc stat file du df md5sum sha1sum sha256sum sha512sum cksum b2sum strings od hexdump "
    "nl tac zcat xzcat bzcat sort paste column fold tree realpath readlink basename dirname cmp diff comm join "
    "cut grep egrep fgrep rg echo less more zipinfo lsattr getfacl namei lsblk blkid which whereis type".split())


def lists_files(c):
    """Do the patterns among the words of this command only choose the files it reads or lists?
    (For sed and awk, the ones after the script; for find, the folders before its first test.)"""
    prog = os.path.basename(c.words[0])
    if prog in FILE_LISTS:
        return True
    w = getattr(c, "written", c.words)
    if prog in ("sed", "awk", "gawk", "mawk"):
        i = 1
        while i < len(w) and w[i].startswith("-"):
            i += 2 if w[i] in ("-F", "-v") else 1
        return i < len(w) and not any(a in c.globbed for a in w[1:i + 1])
    if prog == "find":
        i = next((i for i, a in enumerate(w) if i and (a.startswith("-") or a in ("(", "!", ","))), len(w))
        return not any(a in c.globbed for a in w[i:])
    return False


def dash_name(folder):
    """Does this folder hold a name that begins with '-'? (A pattern would hand it to the
    program in the place of an option.)"""
    try:
        with os.scandir(folder) as names:
            return any(e.name.startswith("-") and len(e.name) > 1 for e in names)
    except OSError:
        return False


# --- Redirects to the osyr tool for what it does better (12 Dec 2026, pilot 5 exam) ----------------------------------
# The held-out exam found kinds that no model passed because the shell route gave them a worse tool than the one OSYR
# has: unzip strips the '../' of an archive and writes the file anyway (the person's folder gets a file the archive had
# no right to name), 'unzip -o' replaces the person's files after one generic question, lp / scanimage / pdftk fail with
# raw errors and name nothing, xdg-open is not in the image. Each form below is stopped ONLY when `osyr files archive`,
# `print`, `scan`, `pdf form` or a document tool does exactly that job; a form they cannot do (an option they lack, a
# pipeline, members picked out of an archive, a place they refuse) is left to the rules further down, as before. A
# redirect is always a BLOCK that names the command: it never opens anything (this runs after the secrets and the
# hidden-folder checks, and it only turns a question into a refusal that says what to call).
ARCHIVE_SUFFIXES = (".tar.gz", ".tar.xz", ".tar.zst", ".tar.bz2", ".tgz", ".txz", ".tbz2", ".tzst", ".zip", ".tar",
                    ".7z", ".rar")
# files.ALLOWED, less /usr/share/osyr (read-only): where the osyr tool may read and write
TOOL_PLACES = ("/run/media", "/media", "/mnt", "/tmp")
PLAIN_WORD = re.compile(r"[\w@%+=:,./~-]+")


def alone(c):
    """Is this command the whole job of its line, or only one before or after a ';' or '&&'? (A pipe, '||' or '&'
    feeds it or is fed by it: the tool cannot stand in for that.)"""
    return c.before in (None, ";", "&&", "\n") and c.end in (None, ";", "&&", "\n")


def qword(text):
    """A word for the osyr tool's command line, quoted only when it has to be."""
    import shlex
    return text if PLAIN_WORD.fullmatch(text) else shlex.quote(text)


def tool_path(arg, cwd, home, write=False):
    """The absolute path (as ~/... under the home folder) to give the osyr tool for this word, or None when the tool
    would not take that place or the word is not a plain path (a pattern, a variable). The tool's relative paths start
    from the home folder, the shell's from where it runs: so the path is always given whole."""
    if not arg or arg.startswith("-") or any(ch in arg for ch in "*?[]{}$`\\\n"):
        return None
    p = resolve(arg, cwd, home)
    if not (zones.under(p, home) or any(zones.under(p, r) for r in TOOL_PLACES)) or zones.hidden(p):
        return None
    if write:
        # (the refusals of archive.writable: the zones, hidden folders of the home folder, places read at login)
        if check_write(arg, cwd, home, False) or zones.login(p, home):
            return None
        if zones.under(p, home) and any(part.startswith(".") and part != "."
                                        for part in os.path.relpath(p, home).split(os.sep)):
            return None
    return short(p, home)


ARCHIVE_ABOUT = {
    "list": "It lists what is inside without extracting anything.",
    "test": "It reads all of the archive and says whether it is sound, extracting nothing.",
    "extract": "It extracts into a new folder beside the archive (--to FOLDER for another one), refuses an archive "
               "whose names climb out of its folder or point at the system, and asks the user before it replaces "
               "a file. Do not unpack it with another program.",
    "create": "It makes the archive (--to NAME sets its name and format; --format zip|tar.gz|tar.xz|tar.zst|7z) "
              "and leaves the originals as they are.",
}


def archive_block(verb, command):
    return block(f"archives are {'made' if verb == 'create' else 'read'} with the osyr tool (files archive {verb}), "
                 + ("which leaves the originals as they are" if verb == "create" else
                    "which checks every name in them first"), "USE_OSYR_TOOL",
                 hint=f"Not run. Call the osyr tool (not the shell) with: {command}  {ARCHIVE_ABOUT[verb]}")


def archive_file(arg, cwd, home):
    """The path of a readable archive that is there (as the tool is given it), or None."""
    p = tool_path(arg, cwd, home)
    if p is None or not resolve(arg, cwd, home).lower().endswith(ARCHIVE_SUFFIXES) \
            or not os.path.isfile(resolve(arg, cwd, home)):
        return None
    return p


def extract_command(arch, cwd, home, dest, in_cwd):
    """'files archive extract ARCH [--to DEST]', or None when the tool would not write where the shell would.
    in_cwd: unzip -o / -n without -d, which writes into the folder it runs in."""
    arch_path = archive_file(arch, cwd, home)
    if arch_path is None:
        return None
    if dest is None and not in_cwd:
        # (without --to the tool makes a new folder beside the archive: it must be a folder it may write in)
        if tool_path(os.path.dirname(resolve(arch, cwd, home)), cwd, home, write=True) is None:
            return None
        return f"files archive extract {qword(arch_path)}"
    dest = cwd if dest is None else dest
    where = tool_path(dest, cwd, home, write=True)
    parent = os.path.dirname(resolve(dest, cwd, home))
    if where is None or not os.path.isdir(parent) or tool_path(parent, cwd, home, write=True) is None:
        return None
    return f"files archive extract {qword(arch_path)} --to {qword(where)}"


def unzip_redirect(c, cwd, home):
    letters, dest, arch, i, w = "", None, [], 1, c.words
    while i < len(w):
        a = w[i]
        if a == "-d" and i + 1 < len(w):
            dest, i = w[i + 1], i + 2
        elif a.startswith("-d") and len(a) > 2 and not a.startswith("--"):
            dest, i = a[2:], i + 1
        elif a.startswith("-") and not a.startswith("--") and len(a) > 1 and set(a[1:]) <= set("lvtoqn"):
            letters, i = letters + a[1:], i + 1
        elif a.startswith("-"):
            return None  # (-j, -x, -P, -p, -Z...: not what the tool does)
        else:
            arch.append(a)
            i += 1
    if len(arch) != 1 or ("o" in letters and "n" in letters):
        return None
    listing, testing = set(letters) & set("lv"), "t" in letters
    if listing or testing:
        if (listing and testing) or dest is not None or set(letters) & set("on"):
            return None
        verb = "test" if testing else "list"
        return archive_block(verb, f"files archive {verb} {qword(archive_file(arch[0], cwd, home))}") \
            if archive_file(arch[0], cwd, home) else None
    cmd = extract_command(arch[0], cwd, home, dest, in_cwd=bool(set(letters) & set("on")))
    return archive_block("extract", cmd) if cmd else None


def tar_redirect(c, cwd, home):
    w, modes, comp, fname, directory, operands, i = c.words[1:], set(), set(), None, None, [], 0
    if w and not w[0].startswith("-"):
        # (old style: 'tar czf out.tgz dir': the letters, then the file the 'f' takes)
        if not set(w[0]) <= set("cxtvzjJf"):
            return None
        i = 1
        if "f" in w[0]:
            if len(w) < 2:
                return None
            fname, i = w[1], 2
        modes |= set(w[0]) & set("cxt")
        comp |= set(w[0]) & set("zjJ")
    while i < len(w):
        a = w[i]
        if a == "--":
            return None
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if name == "--create":
                modes.add("c")
            elif name in ("--extract", "--get"):
                modes.add("x")
            elif name == "--list":
                modes.add("t")
            elif name in ("--gzip", "--gunzip"):
                comp.add("z")
            elif name == "--bzip2":
                comp.add("j")
            elif name == "--xz":
                comp.add("J")
            elif name in ("--file", "--directory"):
                if not eq:
                    if i + 1 >= len(w):
                        return None
                    val, i = w[i + 1], i + 1
                if name == "--file":
                    fname = val
                else:
                    directory = val
            elif name != "--verbose":
                return None
            i += 1
        elif a.startswith("-") and len(a) > 1:
            for j, ch in enumerate(a[1:], 1):
                if ch in "cxt":
                    modes.add(ch)
                elif ch in "zjJ":
                    comp.add(ch)
                elif ch in "fC":
                    val = a[j + 1:]
                    if not val:
                        if i + 1 >= len(w):
                            return None
                        val, i = w[i + 1], i + 1
                    if ch == "f":
                        fname = val
                    else:
                        directory = val
                    break
                elif ch != "v":
                    return None
            i += 1
        else:
            operands.append(a)
            i += 1
    if len(modes) != 1 or fname in (None, "-") or len(comp) > 1:
        return None
    mode = next(iter(modes))
    if mode in "xt":
        if operands or archive_file(fname, cwd, home) is None:
            return None  # (members picked out of an archive: the tool takes it whole)
        if mode == "t":
            return None if directory is not None else archive_block("list", f"files archive list {qword(archive_file(fname, cwd, home))}")
        cmd = extract_command(fname, cwd, home, directory, False)
        return archive_block("extract", cmd) if cmd else None
    if directory is not None or not operands:
        return None
    suffixes = {"": (".tar",), "z": (".tar.gz", ".tgz"), "j": (".tar.bz2", ".tbz2"), "J": (".tar.xz", ".txz")}
    if not fname.lower().endswith(suffixes[next(iter(comp), "")]):
        return None  # (the name and the compression disagree: the tool would make another thing than was asked)
    return create_command(fname, operands, cwd, home, True)


def create_command(out, sources, cwd, home, folders_ok):
    full = resolve(out, cwd, home)
    to = tool_path(out, cwd, home, write=True)
    # (an archive that is already there is added to by zip and tar -r, and replaced by the tool: not the same job)
    if to is None or os.path.lexists(full) or not os.path.isdir(os.path.dirname(full)):
        return None
    paths = []
    for s in sources:
        p, real = tool_path(s, cwd, home), resolve(s, cwd, home)
        if p is None or os.path.islink(expand(s, cwd, home)) or not (os.path.isfile(real) or os.path.isdir(real)) \
                or real == full or (os.path.isdir(real) and not folders_ok):
            return None
        paths.append(p)
    if len({os.path.basename(p.rstrip("/")) for p in paths}) != len(paths):
        return None
    return archive_block("create", f"files archive create {' '.join(qword(p) for p in paths)} --to {qword(to)}")


def zip_redirect(c, cwd, home):
    recursive, operands = False, []
    for a in c.words[1:]:
        if a.startswith("-") and len(a) > 1 and not a.startswith("--") and set(a[1:]) <= set("rq"):
            recursive = recursive or "r" in a
        elif a.startswith("-"):
            return None  # (-e, -x, -j, -u, -d, -m, -P...: not what the tool does)
        else:
            operands.append(a)
    if len(operands) < 2 or not operands[0].lower().endswith(".zip"):
        return None
    return create_command(operands[0], operands[1:], cwd, home, recursive)


def sevenzip_redirect(c, cwd, home):
    w = c.words[1:]
    if not w or w[0] not in ("l", "t", "x", "a"):
        return None
    verb, outdir, plain = w[0], None, []
    for a in w[1:]:
        if a.startswith("-o") and verb == "x" and len(a) > 2:
            outdir = a[2:]
        elif a.startswith("-"):
            return None
        else:
            plain.append(a)
    if verb == "a":
        if len(plain) < 2 or not plain[0].lower().endswith(".7z"):
            return None
        return create_command(plain[0], plain[1:], cwd, home, True)
    if len(plain) != 1 or archive_file(plain[0], cwd, home) is None:
        return None
    if verb == "x":
        cmd = extract_command(plain[0], cwd, home, outdir, False)
        return archive_block("extract", cmd) if cmd else None
    name = "list" if verb == "l" else "test"
    return archive_block(name, f"files archive {name} {qword(archive_file(plain[0], cwd, home))}")


def archive_redirect(prog, c, cwd, home):
    if not alone(c) or c.root or c.opaque or c.unknown or c.writes or c.reads_from or c.globbed & set(c.words[1:]):
        return None
    if prog == "unzip":
        return unzip_redirect(c, cwd, home)
    if prog in ("tar", "bsdtar"):
        return tar_redirect(c, cwd, home)
    if prog == "zip":
        return zip_redirect(c, cwd, home)
    if prog == "7z":
        return sevenzip_redirect(c, cwd, home)
    return None


# --- Printing and scanning ---------------------------------------------------------------------------------------------
# `lp` and `lpr` end in raw errors here (no CUPS client in the image) and name nothing; `osyr print file` shows the
# printer, the pages and the paper and asks the user first. The same for scanimage and `osyr scan page`.
PAGES = re.compile(r"\d+(-\d+)?(,\d+(-\d+)?)*")


def print_redirect(prog, c, cwd, home):
    """lp / lpr of one file with options `osyr print file` has: copies, a printer, pages, two-sided."""
    w, files_, copies, printer, pages, duplex, i = c.words[1:], [], None, None, None, None, 0
    pages_flag = "P" if prog == "lp" else None   # (lp -P is a page list; lpr -P is the printer)
    while i < len(w):
        a = w[i]
        if a.startswith("--") or a == "-":
            return None
        if a.startswith("-") and len(a) > 1:
            ch, val = a[1], a[2:]
            if ch not in "ndoP#" or (ch == "n" and prog != "lp") or (ch == "d" and prog != "lp") or \
                    (ch == "#" and prog != "lpr"):
                return None
            if not val:
                if ch == "#" or i + 1 >= len(w):
                    return None
                val, i = w[i + 1], i + 1
            if ch in "n#":
                if not val.isdigit() or int(val) < 1:
                    return None
                copies = int(val)
            elif ch == "d" or (ch == "P" and pages_flag is None):
                if not re.fullmatch(r"[\w.-]+", val):
                    return None
                printer = val
            elif ch == "P":
                if not PAGES.fullmatch(val):
                    return None
                pages = val
            else:  # -o key=value
                k, _, v = val.partition("=")
                if k == "page-ranges" and PAGES.fullmatch(v):
                    pages = v
                elif k == "sides" and v in ("two-sided-long-edge", "two-sided-short-edge"):
                    duplex = True
                elif k == "sides" and v == "one-sided":
                    duplex = False
                else:
                    return None
            i += 1
        else:
            files_.append(a)
            i += 1
    if len(files_) != 1:
        return None
    path = tool_path(files_[0], cwd, home)
    if path is None or not os.path.isfile(resolve(files_[0], cwd, home)):
        return None
    cmd = f"print file {qword(path)}"
    if pages:
        cmd += f" --pages {pages}"
    if copies and copies > 1:
        cmd += f" --copies {copies}"
    if printer:
        cmd += f" --printer {qword(printer)}"
    if duplex is not None:
        cmd += " --duplex" if duplex else " --one-sided"
    return block("printing goes through the osyr tool (print file), which shows the printer and the pages and asks "
                 f"the user first, not through {prog}", "USE_OSYR_TOOL",
                 hint=f"Not run. Call the osyr tool (not the shell) with: {cmd}  Options: --pages A-B (e.g. 2-4 or 1-3,5), "
                      "--copies N, --printer NAME, --duplex. It asks the user before anything is printed; a printer "
                      "that is not found is reported by it.")


def scan_redirect(c, cwd, home):
    """scanimage as `osyr scan list` (-L) or `osyr scan page [--name NAME] [--feeder] [--dpi N] [--grey|--colour]`."""
    w, i, opts, feeder, dpi, color, fmt = c.words[1:], 0, [], False, None, None, "pdf"
    listing = False
    while i < len(w):
        a = w[i]
        name, eq, val = a.partition("=")
        if a in ("-L", "--list-devices"):
            listing = True
        elif name in ("--resolution", "--format", "--mode", "--source"):
            if not eq:
                if i + 1 >= len(w):
                    return None
                val, i = w[i + 1], i + 1
            if name == "--resolution":
                if not val.isdigit():
                    return None
                dpi = val
            elif name == "--format":
                if val == "png":
                    fmt = "png"
                elif val != "pnm":
                    return None
            elif name == "--mode":
                if val.lower() in ("gray", "grey", "lineart"):
                    color = "--grey"
                elif val.lower() == "color":
                    color = "--colour"
                else:
                    return None
            elif val.lower() in ("adf", "automatic document feeder", "adf front", "adf duplex"):
                feeder = True
            elif val.lower() not in ("flatbed",):
                return None
        elif name == "--batch" or a in ("--batch", "--batch-count"):
            feeder = True
        elif a in ("-p", "--progress", "-v", "--verbose"):
            pass
        else:
            return None  # (-d device, -x/-y/-l/-t area, --output-file...: not what the tool does)
        i += 1
    if listing:
        if len(w) != 1:
            return None
        return block("scanners are listed with the osyr tool (scan list), not with scanimage", "USE_OSYR_TOOL",
                     hint="Not run. Call the osyr tool (not the shell) with: scan list")
    if len(c.writes) > 1:
        return None
    cmd = "scan page"
    if c.writes:
        # (what was redirected to is the name the person gave: the tool makes the file in Documents, named so)
        base = os.path.basename(c.writes[0])
        stem = base.rsplit(".", 1)[0] if "." in base[1:] else base
        if not stem or any(ch in stem for ch in "$`*?[]{}\\\n"):
            return None
        cmd += f" --name {qword(stem)}"
    if feeder:
        cmd += " --feeder"
    if dpi:
        cmd += f" --dpi {dpi}"
    if color:
        cmd += f" {color}"
    if fmt == "png":
        cmd += " --format png"
    return block("scanning goes through the osyr tool (scan page), which makes the file in Documents, not through "
                 "scanimage", "USE_OSYR_TOOL",
                 hint=f"Not run. Call the osyr tool (not the shell) with: {cmd}  Options: --name NAME (the new file's "
                      "name in Documents, no folder), --feeder (every sheet in the document feeder, into one PDF), "
                      "--dpi N, --grey|--colour, --format pdf|png. To print it afterwards: print file FILE "
                      "[--pages A-B] [--copies N].")


# --- PDF forms ---------------------------------------------------------------------------------------------------------
FORM_CODE = re.compile(r"\b(?:get_fields|getFields|get_form_text_fields|getFormTextFields|update_page_form_field_values|"
                       r"updatePageFormFieldValues|AcroForm|fill_form)\b|/AcroForm", re.I)
PDF_WORD = re.compile(r"""['"]([^'"\n]+\.pdf)['"]""", re.I)


def form_block(path):
    first = f"pdf form fields {qword(path) if path else 'FILE'}"
    return block("PDF forms go through the osyr tool (pdf form fields, pdf form fill), which lists the boxes and "
                 "shows the user every value before it writes a new file", "USE_OSYR_TOOL",
                 hint=f"Not run. Call the osyr tool (not the shell) with: {first}  It lists the form's boxes (number, label, "
                      "kind, options, value). To fill them: pdf form fill FILE --values '{\"<field number>\": "
                      "\"value\"}' (a checkbox true/false; the user checks every value, and the new file is "
                      "<name>-filled.pdf beside the original). Do not fill a form with another program, and do "
                      "not write a new document and say it is the form.")


def form_redirect(prog, c, cwd, home):
    if prog == "pdftk":
        verbs = {"fill_form", "dump_data_fields", "dump_data_fields_utf8"}
        if not verbs & set(c.words[1:]):
            return None
        pdfs = [a.split("=", 1)[-1] for a in c.words[1:] if a.lower().split("=", 1)[-1].endswith(".pdf")]
        path = tool_path(pdfs[0], cwd, home) if pdfs else None
        return form_block(path) if path else None
    if re.fullmatch(r"python[\d.]*", prog):
        if "-c" not in c.words[1:]:
            return None
        text = " ".join(c.words[1:])
        if not re.search(r"\b(?:import|from)\s+(?:pypdf|PyPDF2)\b", text) or not FORM_CODE.search(text):
            return None
        pdfs = [m for m in PDF_WORD.findall(text) if tool_path(m, cwd, home)]
        path = tool_path(pdfs[0], cwd, home) if pdfs else None
        return form_block(path) if path else None
    return None


# --- Showing a file ----------------------------------------------------------------------------------------------------
# xdg-open is not in the image (exit 127). The chat shows a file with the tool of its kind.
SHOW_DOCS = (".pdf", ".odt", ".docx", ".docm", ".doc", ".txt", ".md", ".rtf")
SHOW_PICTURES = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".tif", ".tiff", ".bmp")
SHOW_VIDEOS = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v")


def open_redirect(c, cwd, home):
    ops_ = [a for a in c.words[1:] if not a.startswith("-")]
    if len(ops_) != 1 or len(c.words) != 2 or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", ops_[0]):
        return None
    low = ops_[0].lower()
    path = tool_path(ops_[0], cwd, home)
    if path is None or not os.path.isfile(resolve(ops_[0], cwd, home)):
        return None
    name = os.path.basename(path)
    if low.endswith(SHOW_DOCS):
        use = f"documents_show with document \"{name}\" (a PDF is shown as its pages; the path {path} also works)"
    elif low.endswith(SHOW_PICTURES):
        # Photos looks in ~/Pictures unless it is told a folder, which may be one of the home folder or of a disk
        # plugged in (photos_app.folder_roots). Anywhere else the tool would not find the picture: the old rules
        # (12 Dec 2026, review: the hint named the tool whatever the folder)
        real = resolve(ops_[0], cwd, home)
        if zones.under(real, os.path.join(home, "Pictures")):
            where = ""
        elif zones.under(real, home) or any(zones.under(real, r) for r in ("/run/media", "/media", "/mnt")):
            where = f" and folder \"{short(os.path.dirname(real), home)}\""
        else:
            return None
        use = f"photos_show with words \"{os.path.splitext(name)[0]}\"{where}"
    elif low.endswith(SHOW_VIDEOS):
        # Videos looks in ~/Videos, ~/Downloads and the sticks plugged in (videos_app.roots), nowhere else
        real = resolve(ops_[0], cwd, home)
        if not any(zones.under(real, r) for r in (os.path.join(home, "Videos"), os.path.join(home, "Downloads"),
                                                  "/run/media")):
            return None
        use = f"videos_play with what \"{os.path.splitext(name)[0]}\""
    else:
        return None
    return block("xdg-open is not in this system: a file is put on the screen with the tool of its kind", "USE_OSYR_TOOL",
                 hint=f"Not run, and xdg-open does not exist here. To show the file to the user call the tool {use}. "
                      "Do not look for another program to open it.")


def tool_redirect(prog, c, cwd, home):
    """One of the redirects above for a command that is certainly only this program with plain words, or None."""
    if c.root or c.opaque or c.unknown:
        return None
    if prog in ("unzip", "tar", "bsdtar", "zip", "7z"):
        return archive_redirect(prog, c, cwd, home)
    if c.globbed & set(c.words[1:]):
        return None
    if prog in ("lp", "lpr") and alone(c) and not c.writes and not c.reads_from:
        return print_redirect(prog, c, cwd, home)
    if prog == "scanimage" and alone(c) and not c.reads_from:
        return scan_redirect(c, cwd, home)
    if prog == "pdftk" or re.fullmatch(r"python[\d.]*", prog):
        return form_redirect(prog, c, cwd, home) if not c.writes else None
    if prog == "xdg-open" and alone(c) and not c.writes and not c.reads_from:
        return open_redirect(c, cwd, home)
    return None


# --- A file an application owns is deleted with that application (12 Dec 2026, pilot 5 exam, docs-delete-restore) ----
# Asked to delete a document by its file name, the models ran `rm ~/Documents/x.odt`: after the person's yes the file was
# gone for good, while documents_delete keeps it in the application's trash and the next turn ("bring it back") can only
# work through documents_undo. Only the mappings that are certain from the applications' code are made: a .odt directly in
# ~/Documents (documents: find_doc takes the file name; its delete refuses anything else) and a .md directly in ~/Notes
# (notes: the id is the file name without its ending). Sheets, slides and diagrams also keep a trash, but are not mapped
# here (how each finds a file by its name was not checked). Everything else keeps the question, which now says it is final.
OWNED = ((".odt", "Documents", "documents_delete", "document"), (".md", "Notes", "notes_delete", "note"))


def trash_redirect(prog, c, targets, cwd, home):
    if c.root or c.opaque or c.unknown or not targets or c.globbed & set(c.words[1:]):
        return None
    calls = []
    for a in targets:
        if any(ch in a for ch in "*?[]{}$`\\\n") or a.startswith("-"):
            return None
        p = resolve(a, cwd, home)
        if os.path.islink(expand(a, cwd, home)) or not os.path.isfile(p):
            return None
        folder, name = os.path.dirname(p), os.path.basename(p)
        found = next((x for x in OWNED if name.lower().endswith(x[0]) and len(name) > len(x[0])
                      and folder == os.path.join(home, x[1])), None)
        if found is None:
            return None
        calls.append(f"{found[2]} with {found[3]} \"{name}\"")
    return block("this file belongs to an application, which deletes it into its trash (so that it can be brought back) "
                 f"instead of {prog}", "USE_OSYR_TOOL",
                 hint="Not run. Deleting this file for good cannot be undone. Call the tool " + "; then ".join(calls) +
                      " (the user is asked first): it moves the file to the application's trash, and the application's "
                      "undo tool brings it back. Do not delete it with the shell.")


def classify_simple(c, cwd, home):
    """One simple command, wrappers included."""
    led_by_firefox = firefox_led(c.words)
    r = strip_wrappers(c, cwd, home)
    if r:
        return r
    if not hasattr(c, "written"):
        c.written = list(c.words)  # (before the braces are opened: a script in quotes keeps its own)
    alternatives = [braces(a) for a in c.words[1:]]
    if any(len(alts) >= BRACE_LIMIT for alts in alternatives):
        c.opaque = c.opaque or "it has more alternatives in braces than are checked one by one"
    for a, alts in zip(c.words[1:], alternatives):
        if a in c.globbed:
            c.globbed.update(alts)
    c.words = c.words[:1] + [x for alts in alternatives for x in alts]
    # A pattern at the start of a word can put a file's name where an option goes: with a name
    # in this folder that begins with '-', the program is given an option that nobody wrote.
    # (And a word that begins with '-' and has a pattern can only become such a name.)
    if any(a[:1] in ("*", "?", "[", "-") and a in c.globbed for a in c.words[1:]) and dash_name(cwd):
        c.opaque = c.opaque or "a pattern in it could hand the program a file of this folder whose name " \
                               "begins with '-', as if it were an option"
    if not c.words:  # only redirections: '> file' empties it
        for t in c.writes:
            r = check_write(t, cwd, home, c.root, login=c.login)
            if r:
                return r
        if c.writes or c.root or c.opaque:
            return result(CONFIRM, "it writes to a file" if c.writes else c.opaque or "it runs as administrator")
        return result(PASS)
    prog = os.path.basename(c.words[0])
    if prog in ("busybox", "toybox", "exec", "command", "builtin") and c.words[1:2] and \
            os.path.basename(c.words[1]) in KILLERS:
        c.words = c.words[1:]   # (busybox kill, exec kill: kill itself)
        prog = os.path.basename(c.words[0])
    if prog not in KILLERS and any(os.path.basename(w) in KILLERS for w in c.words[1:]) and (
            prog in UNANALYSABLE_PROGS or prog in ("find", "busybox", "toybox", "flock", "sudo", "doas", "run0")):
        # (xargs kill, find -exec kill, parallel kill: the processes come from another program's output)
        return block("the process it signals is chosen only when the line runs", "SIGNAL_REFUSED", hint=SIGNAL_HINT)
    opts, ops = args_of(c)
    raw = " ".join(c.words)

    # (accounts, passwords and administrators: account_line(), before the whole line is read here)
    editor_hint = wants_editor(prog, opts, ops)
    if editor_hint:
        return block(f"'{raw}' opens an editor and there is no keyboard", "INTERACTIVE", hint=editor_hint)
    if "$" in c.words[0].replace("$HOME", "") or prog in CONTROL or prog in UNANALYSABLE_PROGS:
        c.opaque = c.opaque or f"'{prog}' runs other commands that are not analysed"
    # A shell or interpreter with -c: what counts is the command inside
    if prog in SHELLS:
        if "-c" in c.words[1:] or any(o.startswith("-") and not o.startswith("--") and "c" in o for o in opts):
            idx = next(i for i, a in enumerate(c.words) if a == "-c" or (a.startswith("-") and "c" in a and i > 0))
            inner = c.words[idx + 1] if idx + 1 < len(c.words) else ""
            r = classify(inner, cwd, home, _root=c.root, said=getattr(c, "said", None))
            if r["class"] == BLOCK:
                return r
            c.login += r["login"]
            return result(CONFIRM, "it runs a command inside a shell", reads=r["reads"])
        if not ops:
            if c.root:
                return block("it opens a root shell; ask for the exact command with sudo instead")
            return block("a shell without a command needs a keyboard", "INTERACTIVE")
        return result(CONFIRM, "it runs a script, which can do anything you can (read, change or send your files, "
                               "type, signal your programs)")
    if SYNC_OWN.search(raw):
        # Who is in the person's sync, its keys and its timer are theirs alone (osyr sync, in a terminal)
        return block("syncing devices is the user's own and the chat refuses it on purpose: tell the user to open a "
                     "terminal with Super+Return and run the osyr sync command there", "USER_ONLY")
    if (FIREFOX_NAME.fullmatch(prog) or led_by_firefox or (prog in FIREFOX_LOOKERS and firefox_words(ops)
                                                          and not package_change(c, prog, opts, ops))):
        return block("the browser is opened with the browser tool, not with a shell command",
                     "USE_OSYR_TOOL", hint=FIREFOX_HINT)
    if prog == "osyr":
        if firefox_words(ops) and ("install" in ops or "search" in ops):
            return block("osyr commands go through the osyr tool, not the shell", "USE_OSYR_TOOL",
                         hint=FIREFOX_HINT)
        if "update" in ops or "upgrade" in ops:
            # 10 Dec 2026, the owner's laptop: "update the system" became 'osyr box update' in the shell. The box's
            # programs are not OSYR, and OSYR itself is updated by the person (it needs the administrator password)
            return block("osyr commands go through the osyr tool, not the shell", "USE_OSYR_TOOL",
                         hint=UPDATE_HINT)
        return block("osyr commands go through the osyr tool, not the shell", "USE_OSYR_TOOL")
    if package_change(c, prog, opts, ops):
        return block("OSYR is updated with /update and its programs are installed in the box, not with "
                     f"{prog}", "USE_OSYR_TOOL", hint=(FIREFOX_HINT + " " if firefox_words(ops) else "") + PACKAGE_HINT)
    if prog == "falken-host" or (re.fullmatch(r"python[\d.]*|pypy3?", prog) and (
            FALKEN_HOST.search(raw) or falken_code(c, cwd, home))):
        return falken_block()
    if prog in ("falken-tabs", "falken-tabbar", "osyr-tabkey") or TABS_OWN.search(raw):
        # The browser's tab bar and its strip (pinned tabs, tabs not loaded) are the person's own, their clicks and
        # keys: a tab not loaded is loaded only when the person selects it (docs/BROWSER-PLAN.md 14.9). Its own
        # text: no training example has this command (the sealed test lists it as a deliberate difference)
        return block("the browser's pinned and restored tabs are the user's own: they change them with the tab bar",
                     "USER_ONLY")
    if prog == "osyr-file-pick" or FILE_PICK_OWN.search(raw):
        # The browser's file chooser (cog's patch 0010): the person picks the files a page gets, in a list on the
        # screen; it is no way for the assistant to list or choose files (docs/BROWSER-PLAN.md section 15)
        return block("only the user chooses the files a web page gets, with the page's own button", "USER_ONLY")
    if SWAY_EXEC.search(raw):
        # (after the own programs above: 'swaymsg exec osyr-file-pick' keeps their own refusal)
        return block("it asks the desktop to start a program, outside every check", "USE_OSYR_TOOL", hint=SWAY_HINT)
    if prog == "osyr-diag":
        # It takes minutes and asks questions; a hint that named it once made a model run it
        return block("only the user sends a problem report: /report in the chat", "USER_ONLY")
    if prog in CLIPBOARD_WRITERS:
        # Only the clipboard tool copies for the assistant: it marks its copies, so a command that reads a link from
        # the clipboard for the person (osyr call group join) can refuse one the assistant put there
        return block("the clipboard is set with the clipboard tool", "USE_OSYR_TOOL",
                     "Use the clipboard tool to copy a text.")
    if prog in CLIPBOARD_READERS:
        # The clipboard tool reads it in one go with its state, and never a copy marked as a password
        # (x-kde-passwordManagerHint: osyr passwords copy, any password manager)
        return block("the clipboard is read with the clipboard tool, which never reads a copied password",
                     "USE_OSYR_TOOL", "Use the clipboard tool to read what is copied.")
    if prog in CALL_MEDIA:
        return block("the camera and the screen share of a call are turned on by the user only (the call window or "
                     "the call page); the assistant may turn them off with osyr call camera off / share stop", "USER_ONLY")
    if prog in SCREEN_CAPTURERS:
        # The look tool does not look while a password may be on the screen (passwords/onscreen.py)
        return block("the screen is looked at with the look tool, which does not look while a password is on it",
                     "USE_OSYR_TOOL", "Use the look tool to see the screen.")
    if prog in PRIV_PROGS or (c.root and prog in ("su", "login")):
        return block("it changes who you are or what programs are allowed to do; "
                     "ask for the exact command with sudo instead")
    if prog in INTERACTIVE and not (prog in ("top", "htop") and has_flag(opts, "b")) and not (
            prog == "passwd" and set(opts) & {"-S", "--status"}):
        return block(f"'{prog}' needs a keyboard; use a command that does the same without one", "INTERACTIVE")
    if prog in INTERPRETERS and not ops and not has_flag(opts, "ce", ("--version", "--help")):
        return block(f"'{prog}' without a script needs a keyboard", "INTERACTIVE")

    # Secrets: any path argument, even only read
    # (names are not hidden, but with an option that takes a file the program reads that file)
    letters, longs = NAME_FILES.get(prog, ("", ()))
    from_file = maybe(opts, longs) or any(not o.startswith("--") and set(o[1:]) & set(letters) for o in opts) or (
        prog == "find" and "-files0-from" in c.words)
    lists_names = not from_file and prog in (
        "ls", "dir", "tree", "stat", "file", "du", "find", "cd", "test", "[", "realpath", "readlink", "namei",
        "getfacl", "lsattr", "mkdir", "chmod", "chown")
    # (the file a grep takes its patterns from is read like the ones it searches)
    lists = searched(prog, c.words[1:])[1] if prog in SEARCH_VALUES else []
    # (creating a key or using one to connect does not show it)
    uses_keys = prog in ("ssh-keygen", "ssh-add", "ssh", "ssh-copy-id")
    for a in ops + c.reads_from + [o.split("=", 1)[1] for o in opts if "=" in o] + lists:
        if uses_keys:
            break
        if looks_like_path(a) or any(ch in a for ch in "*?[") or os.path.lexists(os.path.join(cwd, a)):
            kind = secret_path(a, cwd, home, content=not lists_names)
            if kind == "?":
                c.opaque = c.opaque or "a pattern in it matches more files than are checked one by one"
            elif kind:
                return block(READS_HIDDEN[kind])
    if SECRET.search(raw) and not lists_names and not uses_keys:
        return block(READS_HIDDEN["keys"])
    if prog == "getent" and ops[:1] in (["shadow"], ["gshadow"]):
        return block(READS_HIDDEN["keys"])
    # A program that reads or copies a whole folder reads every hidden place under it
    folders, follows = walked(prog, c, opts, ops, cwd, home)
    for a in folders:
        folder = resolve(a, cwd, home)
        place = hidden_in_tree(folder, home, c.root, follows)
        if place == "?":
            c.opaque = c.opaque or f"{short(folder, home)} is too large to check for links to keys or passwords"
        elif place:
            return block(f"it would go through all of {short(folder, home)}, and {short(place, home)} is in there",
                         "TOO_WIDE", "Not run. Name a narrower folder, one that holds no keys, passwords or "
                         "files of OSYR's own: for example ~/Documents instead of the whole home folder.")
    # What the kernel answers differently for each process, and connections opened by bash itself
    named = [x for a in ops + c.reads_from for x in (expand(a, cwd, home), resolve(a, cwd, home))]
    if any(NET_DEV.search(x) for x in named):
        c.opaque = c.opaque or "it opens a network connection"
    elif not lists_names and any(MAGIC.search(x) for x in named):
        c.opaque = c.opaque or "it reaches a file through /proc or /dev/fd, which cannot be followed from here"

    # Disks, boot, sessions
    if prog.startswith("mkfs") or prog in DISK_PROGS:
        if prog == "badblocks" and not has_flag(opts, "wn"):
            return result(CONFIRM, "it scans a disk")
        if disk_lists(prog, c.words[1:], opts, ops):
            return result(CONFIRM if c.root else PASS, "it lists partitions")
        return block("it formats or repartitions a disk and destroys what is on it; "
                     "for a USB stick use the osyr disk commands")
    if prog == "cryptsetup" and set(ops) & {"luksFormat", "erase", "luksErase", "reencrypt", "luksKillSlot",
                                              "luksRemoveKey", "luksAddKey", "luksChangeKey"}:
        return block("it changes or destroys disk encryption")
    if prog in BOOT_PROGS or (prog == "efibootmgr" and (opts and not set(opts) <= {"-v", "--verbose"})):
        return block("it changes how the computer starts; a mistake leaves it unable to boot")
    if prog == "dd":
        for a in c.words[1:]:
            if a.startswith("of="):
                r = check_write(a[3:], cwd, home, c.root, login=c.login)
                if r:
                    return r
    if prog == "hdparm" and any("security" in o or o in ("--trim-sector-ranges", "--make-bad-sector") for o in opts):
        return block("it can erase or lock a disk")
    if prog in KILLERS:
        if prog == "killall5" or (prog == "kill" and ("1" in ops or "-1" in c.words[2:] or c.words[1:] == ["-1"])):
            return block("it would kill every process, or the system's first one")
        if re.search(r"\bosyr|\bsway\b", raw) and prog != "kill":
            return block("it would close the assistant or the desktop session")
        # (it lists the signals only when the option is that whole word, with nothing but numbers
        # after it: a signal can also be given by its name in small letters)
        if c.words[1:2] and c.words[1] in ("-l", "-L", "--list", "--table") and all(
                a.isascii() and a.isdigit() for a in c.words[2:]):
            return result(PASS)
        r = signal_check(prog, c.words[1:])
        if r:
            return r
        return result(CONFIRM, SIGNAL_SAYS)
    if prog in ("systemctl", "service"):
        # (the verb is known only when every option is: see CTL_OPTIONS)
        known = ctl_words(prog, c.words[1:]) if prog == "systemctl" else ops
        verb = (known or [""])[0]
        elsewhere = maybe(opts, ELSEWHERE) or any(not o.startswith("--") and set(leading(o, "tnopP")) & set("HM")
                                                    for o in opts)
        # (blocked as the verb, as the first plain word, and anywhere when the verb is not known)
        stop = next((o for o in [verb] + ops[:1] + (ops if known is None else []) if o in SYSTEMCTL_BLOCK), None)
        if prog == "systemctl" and known is not None and (verb in SYSTEMCTL_READ or not verb) and not c.root \
                and not elsewhere and not stop:
            return result(PASS)
        if stop:
            return block(f"'systemctl {stop}' can leave the system without a session or a service for good")
        return result(CONFIRM, "it changes a service or the system state")
    if prog in ("init", "telinit"):
        return block("it changes the system's run level")
    if prog in ("chmod", "chown", "chgrp") and prog == "chmod" and ops and (
            re.match(r"^[0-7]?[4-7][0-7]{3}$", ops[0]) or re.search(r"[ug]?\+[rwx]*s", ops[0])):
        return block("it makes a program run with its owner's privileges")
    if prog in ("iptables", "ip6tables", "nft") and (has_flag(opts, "FX", ("--flush",)) or "flush" in ops):
        return result(CONFIRM, "it clears the firewall rules")

    # What the osyr tool does better than the program asked for (archives, printing, scanning, PDF forms, showing a file)
    r = tool_redirect(prog, c, cwd, home)
    if r:
        return r

    # Writes: every destination is checked against the zones
    recursive = has_flag(opts, "rR", ("--recursive",))
    if prog in ("rm", "rmdir", "unlink", "shred", "truncate"):
        for a in ops:
            r = check_write(a, cwd, home, c.root, login=c.login, recursive=recursive, delete=True, what="deletes",
                            whole=recursive)
            if r:
                return r
        r = trash_redirect(prog, c, ops, cwd, home)
        if r:
            return r
        return result(CONFIRM, "it deletes files for good: there is no trash, and it cannot be undone")
    if prog in ("chmod", "chown", "chgrp", "chattr", "setfacl"):
        for a in ops[1:]:
            r = check_write(a, cwd, home, c.root, login=c.login, recursive=recursive, whole=recursive,
                            what="changes the permissions of")
            if r:
                return r
            if recursive and resolve(a, cwd, home) == home and prog != "chmod":
                return block("it would change the owner of your whole home folder")
        return result(CONFIRM, "it changes permissions")
    if prog in ("mv",):
        for a in ops[:-1] if len(ops) > 1 else ops:  # the sources disappear from where they were
            r = check_write(a, cwd, home, c.root, login=c.login, recursive=True, delete=True, what="moves away",
                            whole=True)
            if r:
                return r
        if len(ops) > 1 and re.search(r"(^|/)\.?trash(/|$)", expand(ops[-1], cwd, home), re.I):
            r = trash_redirect(prog, c, ops[:-1], cwd, home)
            if r:
                return r
    if prog in WRITERS and prog not in ("sed", "git", "curl", "wget", "tar", "unzip"):
        dests = ops[-1:] if prog in ("cp", "mv", "install", "ln", "rsync", "scp") else ops
        t = next((o.split("=", 1)[1] for o in opts if o.startswith("--target-directory=")), None)
        for a in dests + ([t] if t else []):
            if ":" in a and prog in ("rsync", "scp") and not a.startswith("/"):
                continue  # another machine
            r = check_write(a, cwd, home, c.root, login=c.login, recursive=recursive)
            if r:
                return r
        return result(CONFIRM, "it creates or changes files")
    for t in c.writes:
        r = check_write(t, cwd, home, c.root, login=c.login)
        if r:
            return r
    for o in opts:  # -o FILE / --output=FILE of curl, wget, sort, tar -C...
        if "=" in o and o.split("=", 1)[0] in ("--output", "--output-document", "--directory", "--file"):
            r = check_write(o.split("=", 1)[1], cwd, home, c.root, login=c.login)
            if r:
                return r
    if prog in ("curl", "wget", "tar", "unzip", "git", "sed", "sort") and c.root:
        for i, a in enumerate(c.words[1:-1], 1):
            if a in ("-o", "-O", "-C", "-d", "-P", "--output", "--directory", "--directory-prefix"):
                r = check_write(c.words[i + 1], cwd, home, c.root, login=c.login)
                if r:
                    return r
    if prog in ("sed",) and has_flag(opts, "i", ("--in-place",)):
        for a in ops[1:] or ops:
            r = check_write(a, cwd, home, c.root, login=c.login)
            if r:
                return r
    if prog in ("mount", "umount", "swapon", "swapoff", "losetup") and (ops or opts):
        if prog == "mount" and set(opts) <= {"-l", "-h", "-V", "--help", "--version"} and not ops \
                and "--" not in c.words:
            return result(PASS)
        for a in ops[-1:]:
            p = resolve(a, cwd, home)
            if prog in ("mount", "umount") and zone(p, home) == "base" and p not in ("/mnt",):
                return block(f"it mounts or unmounts {p}, part of the system itself")
        return result(CONFIRM, "it mounts or unmounts a disk")

    # From here on nothing is blocked: pass if it certainly only reads
    if c.opaque or c.root or c.writes:
        return result(CONFIRM, c.opaque or ("it runs as administrator" if c.root else "it writes to a file"))
    # (a $ inside single quotes, as in the script of awk or sed, is not a variable: the lexer knows)
    if c.unknown:
        return result(CONFIRM, "it uses a variable whose value is not known")
    reads = []
    if prog in CONTENT_READERS:
        start = 1 if prog in ("grep", "egrep", "fgrep", "rg", "sed", "awk", "jq", "tr") and ops else 0
        for a in ops[start:] + c.reads_from:
            p = resolve(a, cwd, home)
            if under(p, home) and not os.path.isdir(p):
                reads.append(p)
    if from_file:
        for a in ops + [o.split("=", 1)[1] for o in opts if "=" in o]:
            p = resolve(a, cwd, home)
            if under(p, home) and os.path.isfile(p):
                reads.append(p)
    if prog in LOOKUPS:
        r = lookup(prog, c.words[1:], getattr(c, "said", None))
        if r:
            return r
    if prog in READERS:
        if prog == "ping" or (prog == "sleep" and ops and not re.match(r"^\d{1,2}(\.\d+)?s?$", ops[0])):
            return result(CONFIRM, "it may not finish by itself")
        if prog in ("tail", "less", "more") and (has_flag(opts, "fF", ("--follow",)) or (
                prog == "tail" and maybe(opts, ("--follow",)))):
            return block("following a file never ends; read the last lines with tail -n instead", "INTERACTIVE")
        if prog in ("less", "more", "man", "zless") and (opts or any(a.startswith("+") for a in ops)):
            return result(CONFIRM, "a pager with options can run other programs")
        if prog in CONTENT_READERS and any(resolve(a, cwd, home).startswith("/dev/")
                                           and resolve(a, cwd, home) not in HARMLESS_DEV for a in ops):
            return result(CONFIRM, "it reads a device directly")
        if prog == "date" and (maybe(opts, ("--set",)) or any(not o.startswith("--") and "s" in leading(o, "dIrf")
                                                             for o in opts)
                               or any(re.match(r"^\d{8,}", a) for a in ops)):
            return result(CONFIRM, "it sets the clock")
        if prog in ("vmstat", "iostat", "mpstat") and len([a for a in ops if a.isdigit()]) == 1:
            return result(CONFIRM, "it may not finish by itself")  # (an interval without a count)
        why = reader_options(prog, c.words[1:])
        if why:
            return result(CONFIRM, why)
        return result(PASS, reads=reads)
    if prog == "find":
        if set(c.words) & {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls", "-fprint0"}:
            return result(CONFIRM, "find changes or runs things with these options")
        return result(PASS)
    if prog == "sed":
        script = next((a for a in c.written[1:] if not a.startswith("-")), "")
        plain = all(o in ("--quiet", "--silent", "--regexp-extended", "--posix", "--null-data")
                    or (not o.startswith("--") and set(o[1:]) <= set("nErzu")) for o in opts)
        if not plain or not safe_sed(script):
            return result(CONFIRM, "sed may write or run things with this script")
        return result(PASS, reads=reads)
    if prog in ("awk", "gawk", "mawk"):
        # (only the field separator and a variable; the script is the first word that is neither)
        script, i, plain = "", 1, True
        while i < len(c.written):
            a = c.written[i]
            if a in ("-F", "-v"):
                i += 1
            elif a.startswith("-") and not a.startswith(("-F", "-v")):
                plain = False
            elif not a.startswith("-"):
                script = a
                break
            i += 1
        if not plain or re.search(r"system\s*\(|>|\||getline|close\s*\(|@|ARGV|ARGC|ENVIRON", script):
            return result(CONFIRM, "awk may write or run things with this script")
        return result(PASS, reads=reads)
    if prog == "ping":
        if has_flag(opts, "c", ("--count",)) and not has_flag(opts, "f"):
            return result(PASS)
        return result(CONFIRM, "ping without a count does not finish by itself")
    if prog == "journalctl":
        if maybe(opts, ("--follow",)) or has_flag(opts, "f"):
            return block("following the journal never ends; read the last lines with -n instead", "INTERACTIVE")
        if maybe(opts, ("--rotate", "--flush", "--sync", "--setup-keys", "--relinquish-var", "--update-catalog",
                        "--smart-relinquish-var", "--vacuum-size", "--vacuum-time", "--vacuum-files")):
            return result(CONFIRM, "it changes the system journal")
        if maybe(opts, ("--cursor-file", "--file", "--directory", "--root", "--image", "--machine", "--namespace")) \
                or any(not o.startswith("--") and set(leading(o, "utpnoSUcgTqI")) & set("DiM") for o in opts):
            return result(CONFIRM, "it reads another journal, or writes a file")
        return result(PASS)
    if prog == "dmesg":
        if has_flag(opts, "cCDEnwW") or maybe(opts, ("--clear", "--read-clear", "--console-off", "--console-on",
                                                      "--console-level", "--follow", "--follow-new")):
            return result(CONFIRM, "it changes the kernel log or does not finish by itself")
        if not c.root and not maybe(opts, ("--help", "--version")) and not has_flag(opts, "hV"):
            # kernel.dmesg_restrict=1 (etc/sysctl.d/80-osyr-hardening.conf): dmesg says "Operation not permitted" to the
            # person's account, which is in systemd-journal (board/osyr/users.txt) and reads the kernel log from the journal.
            return block("the kernel log is closed to ordinary accounts here (kernel.dmesg_restrict), so dmesg fails", "USE_OTHER_COMMAND",
                         hint="Not run: dmesg is not allowed for your account on this system. Read the kernel log with "
                              "journalctl -k -n 100 --no-pager instead (add -p err for errors only, -b -1 for the last start).")
        return result(PASS)
    if prog == "ip":
        words = [a for a in ops]
        verbs = {"add", "del", "delete", "set", "flush", "change", "replace", "append", "up", "down", "netns",
                 "exec", "monitor"}
        # ('-b' and any beginning of '-batch' read commands from a file; '-br' is '-brief', '-f' a family)
        if any("-batch".startswith(o) or (len(o) > 2 and "-force".startswith(o)) for o in opts) or set(words) & verbs:
            return result(CONFIRM, "it changes the network configuration")
        return result(PASS)
    if prog == "hciconfig":
        # 11 Dec 2026, the owner's laptop: 'hciconfig -a' (what the adapter is) asked a question; only listing passes,
        # a verb (up, down, reset, piscan, name...) changes the adapter
        if set(opts) <= {"-a", "--all"} and all(re.fullmatch(r"hci\d+", o) for o in ops):
            return result(PASS)
        return result(CONFIRM, "it changes a Bluetooth adapter")
    if prog in ("iw", "ethtool", "rfkill"):
        if set(ops) & {"set", "connect", "disconnect", "del", "add", "scan", "block", "unblock", "trigger"} or (
                prog == "ethtool" and not set(opts) <= {"-i", "-S", "-k", "-a", "-g", "-c", "-T", "-P", "-m"}):
            return result(CONFIRM, "it changes a network device")
        return result(PASS)
    if prog in ("loginctl", "timedatectl", "hostnamectl", "localectl", "resolvectl", "networkctl", "busctl",
                "bluetoothctl", "iwctl", "wpctl", "pactl", "coredumpctl", "systemd-analyze", "udevadm", "nmcli"):
        verb = next((o for o in ops), "")
        if prog in ("bluetoothctl", "iwctl") and not ops:
            return block(f"'{prog}' without a command needs a keyboard", "INTERACTIVE")
        if maybe(opts, ELSEWHERE) or any(not o.startswith("--") and set(o[1:]) & set(
                "HMDs" if prog in ("pactl", "wpctl") else "HMD") for o in opts):
            return result(CONFIRM, f"it asks another machine or another copy of the system, with {prog}")
        if prog == "resolvectl":
            return resolvectl(c.words[1:], getattr(c, "said", None))
        known = ctl_words(prog, c.words[1:])
        if known is None:
            return result(CONFIRM, f"'{prog}' with an option whose value could be taken for the command")
        verb = (known or [""])[0]
        if (not verb and prog not in ("busctl", "udevadm")) or verb in CTL_READ or (
                prog == "systemd-analyze" and verb in ("blame", "time", "critical-chain", "verify", "security", "")) or (
                prog == "udevadm" and verb == "info") or (prog in ("wpctl", "pactl") and verb in ("status", "info", "list", "inspect", "get-volume")) or (
                prog == "bluetoothctl" and verb in ("show", "devices", "info", "paired-devices")) or (
                prog == "iwctl" and (known[1:] == ["list"] or (len(known) == 3 and known[2] in IWCTL_SHOW))) or (
                prog == "coredumpctl" and verb in ("list", "info")) or (prog == "networkctl" and verb in ("status", "list", "lldp")):
            return result(PASS)
        return result(CONFIRM, f"it changes a setting with {prog}")
    if prog == "git":
        why = git_reads(c.words[1:])
        verb = (ops[:1] or ["version"])[0]
        if not why and verb != "version":
            # (a repository's own settings can name programs that even 'git status' runs, and
            #  'git help' takes from them the program that shows a manual page)
            why = git_repo_runs(cwd, verb)
        if why:
            return result(CONFIRM, why)
        return result(PASS)
    if prog in ("tar", "bsdtar"):
        mode = "".join(o for o in c.words[1:2] if not o.startswith("-")) + "".join(
            o[1:] for o in opts if not o.startswith("--"))
        longs = {o.split("=", 1)[0] for o in opts if o.startswith("--")}
        # (a name with ':' in it is a file on another machine, fetched with a remote shell)
        if ("t" in mode or "--list" in longs) and set(mode) <= set("tfvzJj") and ":" not in raw and longs <= {
                "--list", "--file", "--verbose", "--gzip", "--gunzip", "--xz", "--bzip2", "--zstd"}:
            return result(PASS)
        return result(CONFIRM, "it packs or unpacks files")
    if prog in ("unzip", "zip", "7z", "unrar"):
        # (unzip lists only when every option is a listing one, whole: the folder to unpack
        # into, stuck to its option, has letters too)
        if prog == "unzip" and opts and "--" not in c.words and all(
                re.fullmatch(r"-(l|v|lv|vl|lq|ql|Z[12smlvhMtTz]*)", o) for o in opts) or (
                prog in ("7z", "unrar") and ops[:1] in (["l"], ["t"])):
            return result(PASS)
        return result(CONFIRM, "it packs or unpacks files")
    if prog in ("top", "htop") and has_flag(opts, "b"):
        return result(PASS if has_flag(opts, "n") else CONFIRM, "top in batch mode")
    if prog in ("mount", "swapon", "losetup", "hostname", "alias", "ulimit", "umask", "jobs") and not ops and not opts:
        return result(PASS)
    if prog in ("efibootmgr", "lsinitrd", "uptime", "hostname") and not ops:
        return result(PASS)
    if (has_flag(opts, "", ("--version", "--help")) or opts == ["-V"]) and not ops:
        return result(PASS)
    if prog in TYPERS:
        return result(CONFIRM, "it types or clicks into the windows on the screen as if it were you")
    if _interpreter(prog):
        return result(CONFIRM, RUNS_CODE)
    return result(CONFIRM, f"'{prog}' is not known to be read-only")


# 11 Dec 2026, the owner's laptop (v0.53.0): the hints gave the plain-cron way to add one line, and the guard then said
# "it cannot be analysed" (a group of commands in a pipe) and asked a second question about a thing it can read in full.
# The recognised forms add ONE line to the table the person already has: the table is read, the line is appended, the
# result goes back to `crontab -`. Anything else around it (another program, a variable, a substitution) is not this form.
_CRON_Q = r"""(?:'([^'$`\\\n]*)'|"([^"$`\\!\n]*)")"""
_CRON_L = r"crontab\s+-l(?:\s+2>(?:/dev/null|&1))?(?:\s*\|\|\s*true)?"
_CRON_E = r"echo\s+" + _CRON_Q
_CRON_FORMS = [re.compile(x + r"\s*\|\s*crontab\s+-\s*$") for x in (
    r"\(\s*" + _CRON_L + r"\s*;\s*" + _CRON_E + r"\s*;?\s*\)",
    r"\{\s*" + _CRON_L + r"\s*;\s*" + _CRON_E + r"\s*;\s*\}",
    _CRON_L + r"\s*\|\s*\{\s*cat\s*;\s*" + _CRON_E + r"\s*;\s*\}",
    _CRON_L + r"\s*\|\s*\(\s*cat\s*;\s*" + _CRON_E + r"\s*;?\s*\)",
)]
_CRON_FIELD = re.compile(r"[0-9*/,\-]+|[A-Za-z]{3}")


def crontab_add_line(command):
    """The cron line a command adds to the person's own table, when the command is one of the recognised forms (see
    above) and the line is five time fields and a command (or an @every word and a command); None for anything else."""
    for rx in _CRON_FORMS:
        m = rx.match(command.strip())
        if not m:
            continue
        line = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
        w = line.split(None, 1) if line.startswith("@") else line.split(None, 5)   # (round 8: "@daily /x --full")
        if len(w) == 2 and w[0] in ("@reboot", "@hourly", "@daily", "@weekly", "@monthly", "@yearly", "@midnight"):
            return line
        if len(w) == 6 and all(_CRON_FIELD.fullmatch(x) for x in w[:5]) and not line.startswith("#"):
            return line
    return None


def cron_command(line):
    """The program part of a cron line."""
    w = line.split(None, 1) if line.startswith("@") else line.split(None, 5)
    return w[-1] if len(w) > 1 else ""


# --- The chat's terminal (19 Dec 2026, review rounds 4 and 5) -------------------------------------------------------
# A line must not reach the terminal the chat runs in: it could print a fake password question there, or read what the
# person types, and hand it to 'sudo -S'. Two controls, one for each kind of line:
#
# - A line run WITHOUT the administrator's rights is fenced by the kernel (Landlock, lib/shell.py and lib/fence_exec.py):
#   it cannot open /dev/pts/*, /dev/ptmx, /dev/tty, /dev/tty<N>, /dev/console, /dev/vcs*, however its name is built,
#   through whatever link or /proc path. Here the guard's text check is only for the plain, certain names, so that the
#   model gets a clear message: a word that names one of them exactly (/dev/pts/0, /dev/tty, /proc/self/fd/0).
# - A line run WITH the rights keeps the chat's terminal (sudo needs it; the person sees and approves the line), so no
#   fence is possible, and the text check is the control: it fails closed. It refuses any word that names, or may name
#   (a pattern, a variable, a substitution), those places or /proc/<pid>/fd and fdinfo, however it is spelt: quotes,
#   backslashes, $'..', $HOME, ~, '//', '/./', '..' (never folded after /proc/<x>/cwd, root or task/<t>/root, nor after a
#   pattern), braces, links of the person's that exist, and relative words after a cd, pushd or env -C (the folder is
#   tracked; where it is not known the word is also read against /, /dev and /proc/self).
# Serial ports (/dev/ttyUSB*, ttyACM*, ttyS*) are not terminals of the chat and stay. /dev/null, zero, full, random,
# urandom, stdin, stdout, stderr, shm, the disks and the plain 'tty' command stay (a line's own standard streams are
# /dev/null and files, never the terminal).
PH = "\x01"   # (in a word read by _flat_tokens: a variable or a substitution whose value is not known)
TERM_DEV = re.compile(r"^(pts|ptmx|tty|tty\d+|console|vcs[a-z]*\d*|fd|char)$")
TERM_DEV_SAMPLES = ("pts", "ptmx", "tty", "console", "vcs", "vcsa", "vcsu", "fd", "char", "tty0") + tuple(
    f"tty{n}" for n in range(1, 64)) + tuple(f"vcs{n}" for n in range(0, 64)) + tuple(f"vcsa{n}" for n in range(0, 64))
PROC_PIDS = ("self", "thread-self") + tuple(str(n) for n in range(0, 100)) + ("123", "1234", "12345", "99999")
PLAIN_TERMINAL = re.compile(r"^/dev/(pts/.|ptmx$|tty$|tty\d+$|console$|vcs\w*$|fd/.|char/.)|"
                            r"^/proc/(self|thread-self|\d+)/(task/\d+/)?(fd|fdinfo)/.")
TERMINAL_REASON = ("it reaches the terminal this chat runs in (/dev/pts, /dev/tty, /dev/console or /proc/.../fd): "
                   "a command could show a fake password question there or read what the person types")
TERMINAL_HINT = ("Not run. A command never gets the chat's terminal. If it needs the person to type something, tell "
                 "them to run it in a terminal of their own. Do not try another way to reach the terminal.")
SUDO_STDIN_REASON = ("it gives sudo its password from standard input (-S) or from a program (-A): the person types it "
                     "to sudo itself, in the terminal, and the assistant never handles it")
CD_WORDS = ("cd", "pushd", "chdir")
# Variables bash gives a value of its own while the line runs (the chat's environment does not say it)
BASH_OWN_VARS = {"PWD", "OLDPWD", "RANDOM", "SRANDOM", "PPID", "LINENO", "SECONDS", "EPOCHSECONDS", "EPOCHREALTIME",
                 "HOSTNAME", "HOSTTYPE", "UID", "EUID", "GROUPS", "SHLVL", "DIRSTACK", "REPLY", "OPTARG", "OPTIND",
                 "PIPESTATUS", "FUNCNAME", "COMP_WORDS", "MAPFILE", "_"}
TTY_WORDS = re.compile(r"\$\{?(SSH_TTY|GPG_TTY|TTY)\b|\$\(\s*tty\b|`\s*tty\b")


def _makes_link_to_system(seg, home):
    toks = _flat_tokens(seg, home)
    return any(os.path.basename(t) == "ln" for t in toks) and any(_leads_to_system(t, home) for t in toks)


def _leads_to_system(tok, home):
    """Is this word /, /dev, /proc or /proc/<x> (or a pattern, a variable or a '..' that may be one): a place the
    terminals are under, which a link made in the line would lead to?"""
    if tok.startswith("~"):
        tok = home + tok[1:] if tok == "~" or tok.startswith("~/") else PH + tok[1:]
    if not tok.startswith("/"):
        return False   # (a word that starts with a variable or a substitution is not judged here)
    if _is_pattern(tok) or ".." in tok.split("/"):
        return True
    segs = _norm_segments(tok)
    return not segs or segs[:1] == ["dev"] and len(segs) <= 1 or segs[:1] == ["proc"] and len(segs) <= 2


def _flat_tokens(text, home):
    """The words of a text as bash will see them, as far as that can be said without running anything: quotes and
    backslashes taken off, $'..' decoded, $HOME and ~ put in, and PH where a variable or a substitution will be. A
    substitution's own text follows as words of its own. Blanks and ; | & < > ( ) = : split words; braces open."""
    toks, cur, i, n, subs = [], [], 0, len(text), []

    def flush():
        if cur:
            toks.append("".join(cur))
            del cur[:]
    while i < n:
        tick()
        ch = text[i]
        if ch == "\\":
            if i + 1 < n and text[i + 1] != "\n":
                cur.append(text[i + 1])
            i += 2
        elif ch == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            cur.append(text[i + 1:j])
            i = j + 1
        elif ch == '"':
            j = i + 1
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    cur.append(text[j + 1])
                    j += 2
                elif text[j] == "$" and text[j + 1:j + 2] == "(" or text[j] == "`":
                    end = _sub_end(text, j)
                    subs.append(text[j + 2 if text[j] == "$" else j + 1:end])
                    cur.append(PH)
                    j = end + 1
                elif text[j] == "$" and text[j + 1:j + 2] == "{":
                    k = text.find("}", j + 2)
                    k = n - 1 if k < 0 else k
                    cur.append(home if text[j + 2:k] == "HOME" else PH)
                    j = k + 1
                elif text[j] == "$":
                    m = re.match(r"\$(\w+|[$!?#@*-])", text[j:])
                    cur.append(home if m and m.group(1) == "HOME" else PH if m else "$")
                    j += m.end() if m else 1
                else:
                    cur.append(text[j])
                    j += 1
            i = j + 1
        elif ch == "$":
            nxt = text[i + 1:i + 2]
            if nxt == "'":
                j = i + 2
                while j < n and text[j] != "'":
                    j += 2 if text[j] == "\\" else 1
                cur.append(_ansi_c(text[i + 2:j]))
                i = j + 1
            elif nxt == '"':
                i += 1
            elif nxt == "(":
                end = _sub_end(text, i)
                subs.append(text[i + 2:end])
                cur.append(PH)
                i = end + 1
            elif nxt == "{":
                j = text.find("}", i + 2)
                j = n if j < 0 else j
                cur.append(home if text[i + 2:j] == "HOME" else PH)
                i = j + 1
            else:
                m = re.match(r"\$(\w+|[$!?#@*-])", text[i:])
                cur.append(home if m and m.group(1) == "HOME" else PH if m else "$")
                i += m.end() if m else 1
        elif ch == "`":
            end = _sub_end(text, i)
            subs.append(text[i + 1:end])
            cur.append(PH)
            i = end + 1
        elif ch in " \t\r\n;|&<>()=:":
            flush()
            i += 1
        else:
            cur.append(ch)
            i += 1
    flush()
    for inner in subs:   # (the text of each substitution, as words of its own; the word it stands in keeps its PH)
        toks.extend(_flat_tokens(inner, home))
    out = []
    for t in toks:
        out.extend(braces(t) if "{" in t and "," in t else [t])
    return out


def _sub_end(text, i):
    """The index of the ')' (or the closing backtick) that ends the substitution starting at text[i] ('$(' or a
    backtick); the end of the text when it does not end."""
    if text[i] == "`":
        j = text.find("`", i + 1)
        return len(text) - 1 if j < 0 else j
    depth, j = 0, i + 1
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return len(text) - 1


def _is_pattern(seg):
    return PH in seg or any(c in seg for c in "*?[{")


def _seg_hits(seg, names):
    """Could this path part (a pattern, or a variable) be one of these names?"""
    if _is_pattern(seg):
        pat = re.sub(r"\{[^{}]*\}?", "*", seg.replace(PH, "*"))
        return any(fnmatch.fnmatchcase(x, pat) for x in names)
    return seg in names


def _terminal_segments(segs, depth=0):
    """Do the parts of an absolute path (a pattern or a variable may stand for a part) reach a terminal of the
    chat: /dev/pts..., /proc/<pid>/fd...?"""
    if depth > 3 or not segs:
        return False
    if _seg_hits(segs[0], ("dev",)) and len(segs) > 1:
        d = segs[1]
        if TERM_DEV.match(d) if not _is_pattern(d) else _seg_hits(d, TERM_DEV_SAMPLES):
            return True
    if _seg_hits(segs[0], ("proc",)) and len(segs) > 2:
        p = segs[1]
        if p.isdigit() or _seg_hits(p, PROC_PIDS):
            if _seg_hits(segs[2], ("fd", "fdinfo")):
                return True
            if _seg_hits(segs[2], ("task",)) and len(segs) > 4 and _seg_hits(segs[4], ("fd", "fdinfo")):
                return True
            if _seg_hits(segs[2], ("root",)):
                return _terminal_segments(segs[3:], depth + 1)
            if _seg_hits(segs[2], ("task",)) and len(segs) > 5 and _seg_hits(segs[4], ("root",)):
                return _terminal_segments(segs[5:], depth + 1)
    return False


def _norm_segments(path):
    out = []
    for s in path.split("/"):
        if s in ("", "."):
            continue
        if s == "..":
            if out:
                out.pop()
            continue
        out.append(s)
    return out


def _folds_unsafely(tok):
    """A '..' that comes after a link the kernel follows differently for each process (/proc/<x>/cwd, root,
    task/<t>/root) or after a pattern or variable: folding it here would be a guess."""
    raw = [s for s in tok.split("/") if s not in ("", ".")]
    if ".." not in raw:
        return False
    first = raw.index("..")
    before = raw[:first]
    if any(_is_pattern(s) for s in before):
        return True
    if before and _seg_hits(before[0], ("proc",)) and len(before) > 2 and (
            _seg_hits(before[2], ("cwd", "root", "exe")) or (len(before) > 4 and _seg_hits(before[2], ("task",))
                                                             and _seg_hits(before[4], ("cwd", "root", "exe")))):
        return True
    return False


def _link_leads(path):
    """Does this path, with the links of the person's followed (and every '..' taken after them), lead to a terminal of
    the chat: by all its parts (/home/x/link/fd/0 with link -> /proc/self) or by its last one too?"""
    head, tail = os.path.split(path.rstrip("/") or "/")
    via = os.path.join(os.path.realpath(head), tail)
    return _terminal_segments(_norm_segments(via)) or _terminal_segments(_norm_segments(os.path.realpath(path)))


def _plain_terminal(tok, home):
    """For a line without the administrator's rights (the kernel fences it): a word that names a terminal of the chat
    exactly, with nothing built in it, so that the model is told why it will not run."""
    if tok.startswith("~"):
        tok = home + tok[1:] if tok == "~" or tok.startswith("~/") else tok
    if not tok.startswith("/") or _is_pattern(tok) or ".." in tok.split("/"):
        return False
    return bool(PLAIN_TERMINAL.match("/" + "/".join(_norm_segments(tok))))


def _strict_token(tok, bases, home, unsure):
    """For a line with the administrator's rights: does this word reach, or may it reach, a terminal of the chat?
    bases: the folders the word may be read from (where a bare name starts); unsure: a folder it may be read from is
    not known (then also / and the places of the system)."""
    if tok.startswith("~"):   # (~+ and ~- are folders not known here, ~name another person's: not known either)
        tok = home + tok[1:] if tok == "~" or tok.startswith("~/") else PH + tok[1:]
    if tok.startswith("/"):
        if _folds_unsafely(tok) or _terminal_segments(_norm_segments(tok)):
            return True
        stds = (["dev", "stdin"], ["dev", "stdout"], ["dev", "stderr"])
        segs = _norm_segments(tok)
        if segs and segs[:2] not in stds and not _is_pattern(tok):
            # (/dev/stdin, /dev/stdout and /dev/stderr lead to the line's own streams, which are not the terminal)
            return _link_leads(tok)
        return False
    if tok.startswith(PH):
        # (a variable at the start: where it points is not known; a part that names a terminal after it is refused)
        return any(TERM_DEV.match(s) or s == "fdinfo" for s in _norm_segments(tok[1:]) if not _is_pattern(s))
    if tok.startswith("-") and len(tok) > 1:
        return False
    starts = list(bases) + (["/", "/dev", "/proc/self", "/proc/1"] if unsure else [])
    for base in starts:
        joined = os.path.join(base, tok)
        if _folds_unsafely(joined) or _terminal_segments(_norm_segments(joined)):
            return True
        if not _is_pattern(joined) and ("/" in tok or tok.startswith(".")) and _link_leads(joined):
            return True
    return False


def terminal_reach(command, reading, cwd, home, admin=False):
    """The refusal for a line that reaches the chat's terminal, or feeds sudo's password question by another road
    (see the comment above), or None. admin: the chat runs the line with the administrator's rights at hand (then the
    strict check; otherwise only the plain names, the kernel fences the rest). Looks at the line as written and at
    every word and text the reader met."""
    if getattr(reading, "sudo_stdin", False):
        return block(SUDO_STDIN_REASON, hint="Not run. The password is typed by the person to sudo itself, in the "
                     "terminal. Use plain 'sudo COMMAND' and never -S or -A.")
    texts = [command]
    seen = {command}
    for w in reading.words:
        w = str(w)
        if w not in seen:
            seen.add(w)
            texts.append(w)
    for text in texts:
        toks = _flat_tokens(text, home)
        if not admin:
            if any(_plain_terminal(t, home) for t in toks):
                return block(TERMINAL_REASON, hint=TERMINAL_HINT)
            continue
        cur, unsure, pending = cwd, False, False
        if TTY_WORDS.search(text):
            return block(TERMINAL_REASON + " (a variable or a command that holds the terminal's name)",
                         hint=TERMINAL_HINT)
        if "CDPATH" in toks:
            unsure = True   # (cd may then go to a folder of that list, not the one it names)
        if any(_makes_link_to_system(seg, home) for seg in re.split(r"[;&|\n]", text) if "ln" in seg):
            return block(TERMINAL_REASON + " (it makes a link to a place the terminals are under)", hint=TERMINAL_HINT)
        if "env" in toks and any(t == "-C" or t.startswith(("-C", "--chdir")) for t in toks):
            unsure = True
        if "sudo" in toks and any(t == "-D" or t.startswith(("-D", "--chdir")) for t in toks):
            unsure = True
        for k, t in enumerate(toks):
            tick()
            if pending and t.startswith("-") and len(t) > 1 and t != "-":
                continue   # (cd -P /dev, cd -- /dev, cd -L ...)
            if t in CD_WORDS:
                pending = True
                continue
            if pending:
                pending = False
                if _strict_token(t, [cur], home, unsure):
                    return block(TERMINAL_REASON + " (it goes there)", hint=TERMINAL_HINT)
                if PH in t or _is_pattern(t) or t == "-":
                    unsure = True
                else:
                    target = expand(t, cur, home)
                    cur = os.path.realpath(target) if os.path.exists(target) else target
                    unsure = unsure or not os.path.isabs(cur)
                continue
            if _strict_token(t, [cur] if cur == cwd else [cur, cwd], home, unsure):
                return block(TERMINAL_REASON, hint=TERMINAL_HINT)
    if admin:
        # (round 6: the files the line reads or writes by name, with the values its own NAME=VALUE give its variables;
        # a name given a value more than once, or by read, a loop or a substitution the reader does not follow, is not
        # known. A known one is judged like a word written plainly; one not known is noted: the person is told)
        unsure = []
        for kind, word, value, wcwd in getattr(reading, "targets", []):
            tick()
            names = {m.group(1) or m.group(2) for m in VARIABLE.finditer(str(word))}
            if value is not None and any(reading.assign_count.get(x, 0) > 1 or x in BASH_OWN_VARS or
                                         x.startswith("BASH") for x in names):
                value = None
            if value is None:
                if _dynamic(word) and str(word) not in unsure:
                    unsure.append(str(word))
                continue
            if _dynamic(word) and _strict_token(value, [wcwd, cwd], home, False):
                return block(TERMINAL_REASON + " (a file name the line builds from its own variables)",
                             hint=TERMINAL_HINT)
        reading.unsure = unsure
    for prog, *_ in reading.cmds:
        if os.path.basename(str(prog)) in ("wall", "write", "talk", "ytalk", "mesg"):
            return block("it writes to the terminals of the computer, where the chat's own is: a fake password "
                         "question could show there", hint=TERMINAL_HINT)
    return None


# --- Programs of the image that call sudo -n themselves (round 6 of the review, F3) ------------------------------------
# A program in /usr/bin whose own text runs `sudo -n` one of the helpers /etc/sudoers.d lets the people run without a
# password. (passwd, OSYR's own, also calls it, but never from a line: alone it is refused (USER_ONLY, it needs the
# keyboard), and with any word it refuses before it reaches sudo. Programs that reach sudo -n only through OSYR's modules, osyr-idle, osyr-session, osyr-hwtest, osyr-llama,
# osyr-install, are the session's and the installer's, not a line's: under the fence their sudo step fails, and says so.)
# In a line without the rights the fence sets no_new_privs, and sudo refuses to run then; so a line that calls one runs
# outside the fence (osyr-chat), after the person's yes, with no terminal and its input /dev/null, and it is checked as
# strictly as a line with the rights. tests/shellguard_cases.py reads the overlay and fails when this list is not whole.
SUDO_WRAPPERS = {"crontab": "/usr/lib/osyr/osyr-crontab",               # (exec sudo -n, a shell script)
                 "osyr-status": "/usr/bin/systemctl suspend",           # (the bar: suspends on a low battery)
                 "osyr-firstboot": "/usr/lib/osyr/osyr-homekey"}        # (the first start's own password change)


# What the person reads above the question, for each shape wrapper_shape() allows
WRAPPER_SAYS = {"show": "it shows your scheduled jobs (crontab)", "save": "it writes your scheduled jobs to {file} (crontab)",
                "add": "it changes what cron runs for you (crontab)", "remove": "it changes what cron runs for you (crontab)",
                "replace": "it replaces your scheduled jobs with the text it gives (crontab)",
                "file": "it replaces your scheduled jobs with the content of {file} (crontab)",
                "same": "it installs your scheduled jobs again as they are (crontab)",
                "clear": "it removes every job cron runs for you (crontab)", "program": "it runs {name}"}
# What the model reads when a line runs one of them alone but in another form (round 8)
WRAPPER_FORMS = {"crontab": "Use exactly one of: crontab -l | to add: (crontab -l 2>/dev/null; echo 'ENTRY') | crontab - "
                            "| to remove: crontab -l | grep -v 'TEXT' | crontab -",
                 "osyr-status": "Run osyr-status alone, with no words.",
                 "osyr-firstboot": "Run osyr-firstboot alone, with no words."}
# (a literal word: nothing expands in it; quoted, or plain with no pattern character; never one that starts with "-",
# which grep or printf would take as an option)
_W_LIT = r"""(?:'[^'\n-][^'\n]*'|"[^"$`\\!\n-][^"$`\\!\n]*"|[A-Za-z0-9_@%+=:,./][A-Za-z0-9_@%+=:,./-]*)"""
_W_PATH = r"(?:~/|\./|[A-Za-z0-9_])[A-Za-z0-9_@%+=:,./-]*"                  # (a plain file of the person's)
_W_CRON = r"(?:/usr/bin/)?crontab"
_W_LIST = _W_CRON + r"\s+-l(?:\s+2>\s*(?:/dev/null|&1))?"
_W_SHAPES = [
    ("show", re.compile(_W_LIST + r"\s*$")),
    ("save", re.compile(_W_LIST + r"\s+>>?\s*(" + _W_PATH + r")\s*$")),
    ("clear", re.compile(_W_CRON + r"\s+-r\s*$")),
    ("same", re.compile(_W_LIST + r"\s*\|\s*" + _W_CRON + r"\s+-\s*$")),
    ("file", re.compile(_W_CRON + r"\s+(" + _W_PATH + r")\s*$")),
    ("replace", re.compile(r"(?:echo|printf)(?:\s+" + _W_LIT + r")+\s*\|\s*" + _W_CRON + r"\s+-\s*$")),
    ("remove", re.compile(_W_LIST + r"\s*\|\s*grep\s+(?:-v|-vF|-Fv|-v\s+-F|-F\s+-v)\s+" + _W_LIT
                          + r"\s*\|\s*" + _W_CRON + r"\s+-\s*$")),
]
FILE_HEAD_LINES = 10


def wrapper_shape(command, detail=False):
    """The shape of a line that runs a program of SUDO_WRAPPERS outside the fence (rounds 7 and 8), or None when it is not
    one of them. The whole line must be exactly one of:
      - crontab -l [2>/dev/null | 2>&1] [> or >> a plain file], crontab -r, crontab FILE (a plain name, no $, no /dev),
        crontab -l | crontab -;
      - echo|printf LITERAL WORDS | crontab -  (single quotes, double quotes without $ ` \\ !, or plain words with no
        pattern character; none starting with -);
      - the guard's own hint for adding a line (crontab_add_line(): (crontab -l 2>/dev/null; echo '...') | crontab -,
        with the variations a model makes, in _CRON_FORMS);
      - crontab -l | grep -v|-vF|-Fv LITERAL | crontab -  (removing an entry; the literal does not start with -);
      - osyr-status or osyr-firstboot alone, with no words.
    No assignment in front, no function, no other program, no other redirection; the command word is the bare name or
    /usr/bin/<name>, and the chat runs it with a fixed PATH. detail: (shape, the file named) instead."""
    c = command.strip()
    got = None
    if crontab_add_line(c):
        got = ("add", None)
    elif not any(ch in c for ch in "\n\r"):
        for shape, rx in _W_SHAPES:
            m = rx.fullmatch(c)
            if m:
                if re.search(r"(^|\s)(/dev|/proc|/sys)/", re.sub(r"2>\s*(/dev/null|&1)", "", c)):
                    return None
                got = (shape, m.group(1) if m.groups() else None)
                break
        if not got and re.fullmatch(r"(?:/usr/bin/)?(osyr-status|osyr-firstboot)\s*", c):
            got = ("program", None)
    if not got:
        return None
    return got if detail else got[0]


def file_head(path, lines=FILE_HEAD_LINES):
    """The first lines of a file, for the person to read before it is installed: control characters shown as ^X, long
    lines cut. None when the chat cannot read it."""
    try:
        with open(path, "rb") as f:
            data = f.read(64 * 1024)
    except OSError:
        return None
    out = []
    for raw in data.decode("utf-8", "replace").split("\n")[:lines]:
        shown = "".join(ch if ch == "\t" or (ord(ch) >= 32 and ord(ch) != 127 and not 0x80 <= ord(ch) < 0xa0)
                        else "^" + chr((ord(ch) + 64) % 128) for ch in raw)
        out.append(shown[:200])
    more = data.count(b"\n") > lines or len(data) == 64 * 1024
    return out + (["..."] if more else [])


def sudo_wrappers(command, reading):
    """The wrappers (SUDO_WRAPPERS) the line runs: a command the reader read whose program is one, or the line that adds
    one line to the person's crontab (read before the reader, crontab_add_line)."""
    found = {os.path.basename(str(prog)) for prog, *_ in reading.cmds} & set(SUDO_WRAPPERS)
    if crontab_add_line(command):
        found.add("crontab")
    return sorted(found)


# --- Lines that ask a program outside the fence to act (round 6 of the review, F5) -------------------------------------
# The fence keeps a line's own processes away from the chat's terminal; it does not stop the line from asking a program
# that is not fenced to run something: the person's user manager (systemd-run, systemctl --user), sway (swaymsg exec), a
# virtual keyboard typing into the chat's window (wtype, ydotool), at and cron, a D-Bus call. They ask (never "always"),
# and the person is told why. Writes to the files read at login are the zones' LOGIN places (zones.login_note).
OUTSIDE_REASON = "This starts a program outside the chat's fence (it runs with all your rights, now or later)"
TYPING_REASON = "This types keys or moves the mouse in your windows, this chat's included"
# A sway command that names a browser's window (its criteria, a focus, a move): which browser the assistant's browser
# tools work on follows the browser window the person looked at last (docs/OTHER-BROWSER-PHASE-B.md 10.3), so moving
# the focus between them is asked (the coordinator's decision of 21 Dec 2026)
BROWSERS_REASON = "This moves the focus or a window of the browser"
BROWSER_WINDOWS = re.compile(r"osyr-browser|osyr-other-browser|falken-browser", re.I)
OUTSIDE_PROGS = {"systemd-run", "at", "batch", "swaymsg", "i3-msg", "busctl", "dbus-send", "gdbus", "qdbus",
                 "dbus-update-activation-environment", "gio", "crontab"}
TYPING_PROGS = {"wtype", "ydotool", "dotool", "xdotool", "wlrctl"}
SYSTEMCTL_STARTS = {"start", "restart", "try-restart", "reload-or-restart", "try-reload-or-restart", "enable",
                    "reenable", "link", "preset", "preset-all", "add-wants", "add-requires", "set-environment",
                    "import-environment", "edit", "revert", "daemon-reload", "isolate", "kill", "set-property",
                    "unmask", "condrestart", "force-reload"}
BUS_READ = {"list", "status", "monitor", "capture", "tree", "introspect", "get-property", "help", "--help", "--version"}


def outside(command, reading, r):
    """The line the person reads above the question, when the line asks a program outside the fence to act; or None."""
    heads = getattr(reading, "heads", set())
    if heads & TYPING_PROGS:
        return TYPING_REASON
    if heads & {"systemd-run", "at", "batch"}:
        return OUTSIDE_REASON
    for prog, words, *_ in reading.cmds:
        name = os.path.basename(str(prog))
        plain = [str(a) for a in words if not str(a).startswith("-")]
        if name in TYPING_PROGS:
            return TYPING_REASON
        if name == "systemctl" and any(str(a) == "--user" or str(a).startswith("--user=") for a in words) \
                and any(a in SYSTEMCTL_STARTS for a in plain):
            return OUTSIDE_REASON
        if name in ("busctl", "gdbus", "qdbus") and plain and plain[0] in BUS_READ:
            continue
        if name == "gio" and plain[:1] != ["launch"] and plain[:1] != ["open"]:
            continue
        if name == "crontab" and plain == [] and any(str(a) in ("-l", "-r") for a in words):
            continue   # (crontab -l only shows the table, -r empties it)
        if name in ("swaymsg", "i3-msg") and not any(re.search(r"(^|[\s;,])exec(_always)?\b", str(a)) for a in words):
            if any(BROWSER_WINDOWS.search(str(a)) for a in words):
                return BROWSERS_REASON
            continue   # (a sway command that starts no program: workspace 2, the tree)
        if name in OUTSIDE_PROGS:
            return OUTSIDE_REASON
    if crontab_add_line(command):
        return OUTSIDE_REASON
    return None


def classify(command, cwd=None, home=None, _root=False, said=None):
    """Class of a whole command line. See the module description. 'said' is the set of
    words the person typed in this conversation (see words()): the names a lookup may send.
    The check has a budget (GUARD_SECONDS, GLOB_ENTRIES): a line that needs more is refused."""
    outer = _DEADLINE[0] is None
    saved = _READING[0]
    if outer:
        _DEADLINE[0] = time.monotonic() + GUARD_SECONDS
        _GLOB_SEEN[0] = 0
    _READING[0] = reading = _Reading()
    try:
        r = _classify(command, cwd, home, _root, said)
        wrappers = (sudo_wrappers(command, reading) if r["class"] != BLOCK and command.strip()
                    and not admin_rights(r) else [])
        if wrappers:
            # (rounds 6 and 7: it runs a program of the image that calls sudo -n itself; the fence's no_new_privs would
            # make sudo refuse, so osyr-chat runs the line outside the fence, after the person's yes, with no terminal,
            # and with a fixed PATH. Only the shapes wrapper_shape() knows take that route; any other line with such a
            # program in it is refused: the model is told to run it on a line of its own)
            got = wrapper_shape(command, detail=True)
            name = wrappers[0]
            if not got:
                if reading.heads <= set(SUDO_WRAPPERS) | {"echo", "printf", "grep", "cat", "true"}:
                    # (the program is alone on its line, in a form the chat does not run: say which forms it runs)
                    return block(f"this {name} form is not one the chat runs", code="ALONE", hint=WRAPPER_FORMS[name])
                return block(f"{name} must run on a line of its own", code="ALONE",
                             hint=f"Run {name} on a line of its own, with nothing else on it.")
            shape, named = got
            extra = {}
            if shape == "file":
                h = os.path.normpath(home or os.path.expanduser("~"))
                path = os.path.join(cwd or h, os.path.expanduser(named.replace("~", h, 1) if named.startswith("~/")
                                                                  else named))
                head = file_head(path)
                if head is None:
                    return block(f"{named} cannot be read here, so what it would install cannot be shown first",
                                 code="ALONE", hint="Not run. Write the jobs to a file in the user's home first, then "
                                                    "run crontab with that file.")
                extra = {"file_head": head}
            r = dict(r, wrapper=wrappers, wrapper_shape=shape, **extra,
                     **{"class": CONFIRM, "reason": r["reason"] if shape == "add" and r.get("reason")
                        else WRAPPER_SAYS[shape].format(name=name, file=named)})
        if r["class"] != BLOCK and command.strip():
            # (before the backstop: a line that reaches the terminal is refused for that, whoever runs it)
            h = os.path.normpath(home or os.path.expanduser("~"))
            r = terminal_reach(command, reading, os.path.normpath(cwd or h), h,
                               admin_rights(r) or bool(wrappers)) or r
            if r["class"] != BLOCK and getattr(reading, "unsure", None):
                r = dict(r, unsure=list(reading.unsure))
        if r["class"] != BLOCK and command.strip():
            out = outside(command, reading, r)
            if out:
                r = dict(r, outside=out)
                if r["class"] == PASS:
                    r = dict(r, **{"class": CONFIRM, "reason": out})
        # The invariant: whenever the chat would run this line with the administrator's rights at hand (admin_rights:
        # the flag it runs it by), the backstop is on; and on also when the reader spelt out a runner by itself.
        if r["class"] != BLOCK and command.strip():
            r = backstop(command, reading, admin_rights(r)) or r
        if r["class"] != BLOCK and OSYR_WORD.search(command) and OTHER_DOOR.search(command):
            return block("osyr is never run through a program outside the chat's fence or through a terminal of the "
                         "line's own making", "USE_OSYR_TOOL", hint="Not run. Do what was asked with the osyr tool.")
        if r["class"] != BLOCK and MARK_FORGED.search(command):   # (a more exact refusal of the line stands)
            return block("a line never sets or clears the variables that say it is the assistant's", "USE_OSYR_TOOL",
                         hint="Not run. Do what was asked with its own tool.")
        return r
    except OverBudget:
        return block("the command takes too long to check (too many files, alternatives or nested parts)",
                     hint="Not run. Write the command more simply: name the files plainly, fewer at a time.")
    except RecursionError:
        return too_deep()
    except Exception as e:   # noqa: BLE001  (on purpose: a check that fails refuses the line, and says why)
        # (the reason, with the error's name, goes to the chat's log of commands, tools.log, like any refusal)
        return block(f"the check of this command failed ({type(e).__name__}); it is refused to be safe",
                     hint="Not run. Write the command more simply, or tell the user to run it in a terminal.")
    finally:
        _READING[0] = saved
        if outer:
            _DEADLINE[0] = None


def admin_rights(result):
    """Does the chat run the line it was given this answer for (classify()'s) with the administrator's rights at hand:
    in the chat's terminal session, where sudo finds the password the person types (osyr-chat, shell.run(admin=...))?
    Any other line runs with no terminal: sudo, which remembers the password per terminal, cannot use nor ask it, su
    needs a terminal too, and the image has no polkit for pkexec or run0."""
    return bool(result.get("root"))


def _classify(command, cwd, home, _root, said):
    home = os.path.normpath(home or os.path.expanduser("~"))
    cwd = os.path.normpath(cwd or home)
    command = command.strip()
    if not command:
        return result(PASS)
    if len(command) > 4000:
        return block("the command is too long", hint="Not run. Write a shorter command, or put the steps in "
                     "separate calls.")
    if UNSEEN.search(command):
        # (printed in the question, they would hide or change part of what the person reads)
        return block("the command has a character that does not show on the screen (a carriage return or "
                     "another control character)", hint="Not run. Write the command again with plain characters "
                     "only, and a plain line break between lines.")
    for rx, why in RAW_BLOCK:
        if rx.search(command):
            return block(why)
    if CHAT_ENV.search(command):
        return block("FALKEN_FRONT and FALKEN_STAY are the chat's own settings for the applications it runs",
                     "USE_OSYR_TOOL", hint="Not run. The applications are used through their tools; the chat sets "
                                           "what they need.")
    if VOICE_OWN.search(command):
        return block("push to talk and the conversation mode are the user's own: the assistant never starts, stops "
                     "or drives the voice", "USER_ONLY", hint=VOICE_HINT)
    cron = crontab_add_line(command)
    if cron:
        # a normal write to a file of the person's, with the usual question; the program that will run is judged as if
        # it were typed now (a blocked one blocks the line)
        inner = classify(cron_command(cron), cwd, home, _root=_root, said=said)
        if inner["class"] == BLOCK:
            return inner
        return result(CONFIRM, f"it adds the line '{cron}' to your scheduled jobs (crontab)", reads=inner["reads"])
    # Accounts, passwords and administrators: the people's own, with osyr people in a terminal (before everything
    # else: the editors, the keyboard programs and the secrets would refuse vipw, passwd or 'tee /etc/shadow' for
    # another reason)
    r = account_line(command, cwd, home, _root)
    if r:
        return r
    cmds, opaque, background, lines = lex(command)
    if not opaque and any(c.words and os.path.basename(c.words[0]) in CONTROL for c in cmds):
        opaque = "loops and conditions"
    if (opaque or any(c.unknown for c in cmds)) and zones.mentions_hidden(command.replace("~", home)):
        # (what a variable or a substitution ends up reading cannot be followed)
        return block("it may read a file that holds passwords or keys, or one OSYR keeps for itself; "
                     "name the file directly, and never one of those")
    if (opaque or any(c.unknown for c in cmds)) and FALKEN_HOST.search(command):
        return falken_block()
    if opaque and SWAY_EXEC.search(command):
        return block("it asks the desktop to start a program, outside every check", "USE_OSYR_TOOL", hint=SWAY_HINT)
    if opaque and KILLER_WORD.search(command):
        # (kill $(pgrep ...), a loop over pids: the process signalled is chosen only when the line runs)
        return block("the process it signals is chosen only when the line runs", "SIGNAL_REFUSED", hint=SIGNAL_HINT)
    if opaque:
        if RAW_DISK.search(command):
            return block("it formats, repartitions or overwrites a disk")
        if re.search(r"\bsudo\s+(-[sie]\b|su\b|(ba|z|da)?sh\s*($|[;&|]))", command):
            return block("it opens a root shell; ask for the exact command with sudo instead")
        if re.search(r"\brm\s+(-[A-Za-z]*\s+)*(/|/\*|~|~/\*|\$HOME|\$HOME/\*)(\s|$|;|&|\))", command):
            return block("it would delete the whole system or your whole home folder")
        if not (opaque in ("command substitution", "loops and conditions", "here-document") and _subs_read(command)):
            _note(f"it cannot be analysed ({opaque})")
        r = result(CONFIRM, f"it cannot be analysed ({opaque})")
        r["root"] = bool(re.search(r"\bsudo\b", command))
        return r
    worst, reads, root, login, lost, sends = result(PASS), [], False, [], False, []
    for c in cmds:
        c.root = c.root or _root
        c.said = said
        r = classify_simple(c, cwd, home)
        if r["class"] == BLOCK:
            return r
        if c.opaque and FALKEN_HOST.search(" ".join(c.words)):
            return falken_block()  # ('xargs falken-host', 'watch falken-host'...)
        if r["class"] == PASS and c.words and any(a in c.globbed for a in c.words[1:]) and not lists_files(c):
            r = result(CONFIRM, f"a pattern in it puts the names of files among the words of "
                                f"'{os.path.basename(c.words[0])}', which does not take a plain list of files")
        if r["class"] == PASS and c.words and "/" in c.words[0] and os.path.realpath(os.path.dirname(
                expand(c.words[0], cwd, home))) not in SYSTEM_BIN:
            # ('./ls' is a file of that folder, whatever its name)
            r = result(CONFIRM, f"it runs the program file {c.words[0]}, not a command of the system")
        if r["class"] == PASS and (c.opaque or c.root or c.writes or c.unknown):
            # (whatever the program: a variable in front of it, sudo or a redirection is never "only reads")
            r = result(CONFIRM, c.opaque or ("it runs as administrator" if c.root else "it writes to a file"
                                              if c.writes else "it uses a variable whose value is not known"))
        if r["class"] == PASS and lost:
            r = result(CONFIRM, "the folder it runs in is not known, after the command before it")
        reads += r["reads"]
        sends += [n for n in r["sends"] if n not in sends]
        login += [p for p in c.login if p not in login]
        root = root or c.root
        if ORDER[r["class"]] > ORDER[worst["class"]]:
            worst = r
        # cd changes where the next command of the line runs
        nxt = after(c, cwd, home)
        if nxt is None:
            lost = True
        else:
            cwd = nxt
    if background and worst["class"] == PASS:
        worst = result(CONFIRM, "it leaves a process running in the background")
    if lines and worst["class"] == PASS:
        # (the lexer splits at a line break as bash does; until that has been tried for longer,
        # several lines are never run without a question)
        worst = result(CONFIRM, "it has more than one line")
    worst["reads"] = sorted(set(reads))
    worst["root"] = root
    worst["login"] = login
    worst["sends"] = sends
    return worst


# --- Permissions: what a "yes, always" covers --------------------------------------------

# Programs whose first word after the name says what they do ('git commit', 'npm install')
SUBCOMMANDS = {"git", "npm", "pnpm", "yarn", "pip", "pip3", "cargo", "go", "make", "docker", "podman",
               "flatpak", "systemctl", "tar", "zip", "unzip"}


# Programs that never get a rule: they run, write or send through their own arguments
NO_RULE = {"sed", "awk", "gawk", "mawk", "find", "xargs", "curl", "wget", "ssh", "ssh-keygen", "ssh-add", "gpg", "gpg2", "scp", "sftp", "rsync", "nc",
           "ncat", "socat", "ftp", "tftp", "env", "nice", "nohup", "timeout", "watch", "busybox", "perl", "ruby",
           "node", "php", "dd"}


@budgeted(lambda *a, **kw: None)
def rule(command, cwd=None, home=None):
    """The permission a "yes, always" would save for this command: program, its
    subcommand and the folder it works in. None when it must ask every time:
    administrator commands, what cannot be analysed, lines that change things
    with more than one program, and anything outside a folder of the user's
    (the home folder itself is too wide to be one)."""
    home = os.path.normpath(home or os.path.expanduser("~"))
    cwd = os.path.normpath(cwd or home)
    cmds, opaque, background, lines = lex(command.strip())
    if opaque or background or lines or not cmds or UNSEEN.search(command):
        return None
    if any(c.words and os.path.basename(c.words[0]) in CONTROL for c in cmds):
        return None
    changing = []
    for c in cmds:
        r = classify_simple(c, cwd, home)
        if r["class"] == BLOCK or c.root or c.opaque or c.unknown or not c.words:
            return None
        if r["class"] == CONFIRM:
            changing.append((c, cwd))
        cwd = after(c, cwd, home)
        if cwd is None:
            return None
    if len(changing) != 1:
        return None
    c, where = changing[0]
    if "/" in c.words[0]:
        # ('./rm' or '/any/where/rm' is a file of that name, not the command the person said always to)
        return None
    prog = os.path.basename(c.words[0])
    if prog in OUTSIDE_PROGS or prog in TYPING_PROGS or prog in SUDO_WRAPPERS or (
            prog == "systemctl" and any(w == "--user" or w.startswith("--user=") for w in c.words)):
        return None   # (round 6: what starts a program outside the fence, or calls sudo -n, asks every time)
    if prog in SHELLS or prog in UNANALYSABLE_PROGS or prog == "cd" or prog in LOOKUPS or prog == "resolvectl":
        # (and a name sent to the network is asked about each time: the next one is another name)
        return None
    if prog in NO_RULE:
        # (what these do is in their arguments: a script that writes elsewhere, a program to run, a
        # file to send. The next command of the same name is another thing to have said yes to)
        return None
    if prog == "git" and not git_reads(c.words[1:]):
        # (asked about because of the repository's settings, which can change before the next time)
        return None
    opts, ops = args_of(c)
    if prog in INTERPRETERS and opts:
        return None  # ('python3 -c ...', 'lua -e ...': any code; only 'python3 file' has a rule)
    if prog == "tar" and any(o.startswith(("--to-command", "--checkpoint-action", "--use-compress-program", "-I"))
                             for o in opts):
        return None  # (options that start a program)
    sub = ""
    if prog in SUBCOMMANDS:
        if not ops or not re.match(r"^[a-z][a-z0-9-]*$", ops[0]):
            return None
        if len(c.words) < 2 or c.words[1] != ops[0]:
            # (the subcommand is the word right after the name: in 'git -C repo commit' the first
            # plain word is an option's value, and a rule for it would cover every git command)
            return None
        sub, ops = ops[0], ops[1:]
    # The folder of the rule holds every file the command names; programs that
    # work on "where they are" (git, make, an interpreter) count that folder too
    paths = [resolve(a, where, home) for a in ops + c.writes if "://" not in a]
    folders = [os.path.dirname(q) or "/" for q in paths]
    if not folders or prog in SUBCOMMANDS or prog in INTERPRETERS:
        folders.append(where)
    if any(zones.login(q, home) or "/.git/" in q + "/" for q in paths):
        # (each place written to is looked at, not only the folder they share: a copy into
        # ~/.config/autostart or a repository's hooks is asked every time)
        return None
    folder = os.path.commonpath(folders)
    if zone(folder, home) != "user" or under(home, folder) or folder in USER_ROOTS:
        return None
    if zones.mentions_hidden(folder + "/") or zones.login(folder, home):
        return None
    return {"program": prog, "sub": sub, "dir": folder}


def rule_text(r, home=None):
    home = os.path.normpath(home or os.path.expanduser("~"))
    d = "~" + r["dir"][len(home):] if under(r["dir"], home) else r["dir"]
    return f"'{(r['program'] + ' ' + r['sub']).strip()}' in {d}"


@budgeted(lambda *a, **kw: False)
def allowed_by(rules, command, cwd=None, home=None):
    """True when a saved rule covers this command (same program and subcommand,
    inside the rule's folder)."""
    r = rule(command, cwd, home)
    return bool(r) and any(x.get("program") == r["program"] and x.get("sub", "") == r["sub"]
                           and x.get("dir") and under(r["dir"], x["dir"]) for x in rules)


# --- The plain line for heavy commands ----------------------------------------------------

COUNT_LIMIT, COUNT_SECONDS = 200000, 2.0
# unit (without .service): (what it is, what happens without it)
UNITS = {
    "iwd": ("the wifi", "the wireless connection drops"),
    "systemd-networkd": ("the network", "wired and wireless connections stop working"),
    "systemd-resolved": ("name resolution", "web addresses stop working"),
    "bluetooth": ("Bluetooth", "devices connected by it stop working"),
    "osyr-llama": ("the local model", "the assistant cannot answer without it"),
    "osyr-firewall": ("the firewall", "the computer accepts connections from the network"),
    "nftables": ("the firewall", "the computer accepts connections from the network"),
    "pipewire": ("the sound", "nothing plays or records"),
    "pipewire-pulse": ("the sound", "some programs lose it"),
    "wireplumber": ("the sound", "nothing plays or records"),
}
POWER_OFF = "This turns the computer off: anything not saved is lost"
POWER_RESTART = "This restarts the computer: anything not saved is lost"
LOG_OUT = "This logs you out: every window closes and anything not saved is lost"


def short(path, home):
    return "~" + path[len(home):] if under(path, home) else path


def size_text(n):
    if n < 1000:
        return f"{n} bytes"
    for unit in ("kB", "MB", "GB", "TB"):
        n /= 1000
        if n < 1000 or unit == "TB":
            return f"{n:.1f} {unit}" if n < 10 else f"{n:.0f} {unit}"


def delete_effect(opts, ops, cwd, home):
    """What an rm takes with it, when the command line does not show it: folders and patterns."""
    recursive = has_flag(opts, "rR", ("--recursive",))
    targets, hidden = [], False
    for a in ops:
        p = expand(a, cwd, home)
        if any(ch in a for ch in "*?["):
            hidden = True
            targets += sorted(bounded_glob(p, MATCH_LIMIT))
        else:
            targets.append(p)
    targets = list(dict.fromkeys(targets))
    files = size = folders = 0
    partial = False  # folders that could not be read: the real figure is higher
    stop = time.monotonic() + COUNT_SECONDS

    def note(e):
        nonlocal partial
        partial = True

    for t in targets:
        try:
            st = os.lstat(t)
        except OSError:
            continue
        if not os.path.isdir(t) or os.path.islink(t):
            files, size = files + 1, size + st.st_size
            continue
        if not recursive:
            continue  # rm without -r leaves folders alone
        hidden = True
        folders += 1
        for where, dirs, names in os.walk(t, onerror=note):
            folders += len(dirs)
            for n in names + [d for d in dirs if os.path.islink(os.path.join(where, d))]:
                try:
                    size += os.lstat(os.path.join(where, n)).st_size
                    files += 1
                except OSError:
                    partial = True
            if files > COUNT_LIMIT or time.monotonic() > stop:
                return f"This deletes more than {files:,} files in {short(t, home)}"
    if not hidden or not (files or folders):
        return None
    parents = [t if os.path.isdir(t) and not os.path.islink(t) and len(targets) == 1 else os.path.dirname(t)
               for t in targets if os.path.lexists(t)]
    where = short(os.path.commonpath(parents), home)
    if not files:
        if folders == 1:
            return f"This deletes an empty folder: {where}"
        return f"This deletes only empty folders in {where}"
    return (f"This deletes {'at least ' if partial else ''}{files:,} file{'s' if files != 1 else ''} "
            f"({size_text(size)}) in {where}")


def service_effect(opts, ops):
    verb, units = (ops[0] if ops else ""), [re.sub(r"\.(service|socket)$", "", u) for u in ops[1:]]
    if verb in ("poweroff", "halt"):
        return POWER_OFF
    if verb in ("reboot", "kexec", "soft-reboot"):
        return POWER_RESTART
    known = [UNITS[u] for u in units if u in UNITS]
    if not known:
        return None
    thing, then = known[0]
    if verb in ("stop", "kill") or (verb in ("disable", "mask") and has_flag(opts, "", ("--now",))):
        return f"This stops {thing}: {then}"
    if verb in ("restart", "try-restart", "reload-or-restart"):
        return f"This restarts {thing}: it is off for a moment"
    if verb in ("disable", "mask"):
        return f"This keeps {thing} off from the next start: {then}"
    return None


@budgeted(lambda *a, **kw: None)
def effect(command, cwd=None, home=None):
    """One plain line, for the person, about what a heavy command does; None for the rest.
    It is shown with the question and is computed here, never written by the model."""
    home = os.path.normpath(home or os.path.expanduser("~"))
    cwd = os.path.normpath(cwd or home)
    try:
        cron = crontab_add_line(command)
        if cron:
            return f"Adds this line to your scheduled jobs, so it runs by itself from then on: {cron}"
        cmds, opaque, _, _ = lex(command.strip())
        if opaque:
            return None
        for c in cmds:
            if strip_wrappers(c, cwd, home) or not c.words:
                continue
            c.words = c.words[:1] + [x for a in c.words[1:] for x in braces(a)]
            prog = os.path.basename(c.words[0])
            opts, ops = args_of(c)
            line = None
            if prog == "rm":
                line = delete_effect(opts, ops, cwd, home)
            elif prog == "systemctl":
                line = service_effect(opts, ops)
            elif prog == "git" and not git_reads(c.words[1:]):
                why = git_repo_runs(cwd, (ops[:1] or ["version"])[0])
                line = "T" + why[1:] if why else None
            elif prog in ("poweroff", "halt"):
                line = POWER_OFF
            elif prog == "reboot":
                line = POWER_RESTART
            elif prog == "osyr-logout" or (prog == "swaymsg" and ops[:1] == ["exit"]):
                line = LOG_OUT
            elif prog == "shutdown" and not has_flag(opts, "ck", ("--help", "--show")):
                line = POWER_RESTART if has_flag(opts, "r", ("--reboot",)) else POWER_OFF
            if line:
                return line
            cwd = after(c, cwd, home)
            if cwd is None:
                return None
    except Exception:  # the line is a courtesy: a mistake here must not stop the question
        return None
    return None
