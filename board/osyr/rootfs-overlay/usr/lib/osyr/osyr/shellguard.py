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
import glob
import ipaddress
import itertools
import os
import re
import stat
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
HARMLESS_DEV = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "/dev/zero", "/dev/urandom", "/dev/random")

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
    return os.path.normpath(a) if norm else a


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
    matches = list(itertools.islice(glob.iglob(p), MATCH_LIMIT + 1))
    if len(matches) > MATCH_LIMIT:
        return "?"
    return next((k for k in (zones.hidden(os.path.realpath(x)) for x in matches) if k), None)


BRACE_LIMIT = 64


def braces(word, limit=BRACE_LIMIT):
    """bash brace expansion of the comma form: a{b,c}d -> abd, acd (bounded: a word that gives
    as many as the limit may have more, and the command asks)."""
    m = re.search(r"\{([^{}]*,[^{}]*)\}", word)
    if not m:
        return [word]
    out = []
    for alt in m.group(1).split(","):
        out += braces(word[:m.start()] + alt + word[m.end():], limit)
        if len(out) > limit:
            break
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
        matches = glob.glob(p)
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
            w = w[1:]
            while w and w[0].startswith("-"):
                f = w[0]
                if f in ("-s", "-i", "--shell", "--login", "-e", "--edit") or (
                        not f.startswith("--") and set(f[1:]) & set("sie")):
                    return block("it opens a root shell or editor; ask for the exact command with sudo instead")
                takes = f in ("-u", "-g", "-U", "-h", "-p", "-C", "-D", "-R", "-T", "--user", "--group")
                w = w[2:] if takes else w[1:]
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


def check_write(path_arg, cwd, home, root, recursive=False, delete=False, what="writes to", login=None,
                whole=False):
    """Block result for changing this path, or None when it only needs confirmation.
    login: a list that gets the path when it is one of the places read at login.
    whole: the command takes the folder with everything under it (rm -r, mv, chmod -R)."""
    p = resolve(path_arg, cwd, home)
    base = os.path.basename(p)
    if p in HARMLESS_DEV:
        return None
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


def classify_simple(c, cwd, home):
    """One simple command, wrappers included."""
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
    opts, ops = args_of(c)
    raw = " ".join(c.words)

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
        return result(CONFIRM, "it runs a script")
    if SYNC_OWN.search(raw):
        # Who is in the person's sync, its keys and its timer are theirs alone (osyr sync, in a terminal)
        return block("syncing devices is the user's own and the chat refuses it on purpose: tell the user to open a "
                     "terminal with Super+Return and run the osyr sync command there", "USER_ONLY")
    if prog == "osyr":
        if "update" in ops or "upgrade" in ops:
            # 10 Dec 2026, the owner's laptop: "update the system" became 'osyr box update' in the shell. The box's
            # programs are not OSYR, and OSYR itself is updated by the person (it needs the administrator password)
            return block("osyr commands go through the osyr tool, not the shell", "USE_OSYR_TOOL",
                         hint=UPDATE_HINT)
        return block("osyr commands go through the osyr tool, not the shell", "USE_OSYR_TOOL")
    if package_change(c, prog, opts, ops):
        return block("OSYR is updated with /update and its programs are installed in the box, not with "
                     f"{prog}", "USE_OSYR_TOOL", hint=PACKAGE_HINT)
    if prog == "falken-host" or (re.fullmatch(r"python[\d.]*|pypy3?", prog) and (
            FALKEN_HOST.search(raw) or falken_code(c, cwd, home))):
        return falken_block()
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
    if prog in ("kill", "pkill", "killall", "killall5", "skill"):
        if prog == "killall5" or (prog == "kill" and ("1" in ops or "-1" in c.words[2:] or c.words[1:] == ["-1"])):
            return block("it would kill every process, or the system's first one")
        if re.search(r"\bosyr|\bsway\b", raw) and prog != "kill":
            return block("it would close the assistant or the desktop session")
        # (it lists the signals only when the option is that whole word, with nothing but numbers
        # after it: a signal can also be given by its name in small letters)
        if c.words[1:2] and c.words[1] in ("-l", "-L", "--list", "--table") and all(
                a.isascii() and a.isdigit() for a in c.words[2:]):
            return result(PASS)
        return result(CONFIRM, "it stops a process")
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

    # Writes: every destination is checked against the zones
    recursive = has_flag(opts, "rR", ("--recursive",))
    if prog in ("rm", "rmdir", "unlink", "shred", "truncate"):
        for a in ops:
            r = check_write(a, cwd, home, c.root, login=c.login, recursive=recursive, delete=True, what="deletes",
                            whole=recursive)
            if r:
                return r
        return result(CONFIRM, "it deletes files")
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
    return result(CONFIRM, f"'{prog}' is not known to be read-only")


# 11 Dec 2026, the owner's laptop (v0.53.0): the hints gave the plain-cron way to add one line, and the guard then said
# "it cannot be analysed" (a group of commands in a pipe) and asked a second question about a thing it can read in full.
# The recognised forms add ONE line to the table the person already has: the table is read, the line is appended, the
# result goes back to `crontab -`. Anything else around it (another program, a variable, a substitution) is not this form.
_CRON_Q = r"""(?:'([^'$`\\\n]*)'|"([^"$`\\!\n]*)")"""
_CRON_L = r"crontab\s+-l(?:\s+2>/dev/null)?(?:\s*\|\|\s*true)?"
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
        w = line.split(None, 5)
        if len(w) == 2 and w[0] in ("@reboot", "@hourly", "@daily", "@weekly", "@monthly", "@yearly", "@midnight"):
            return line
        if len(w) == 6 and all(_CRON_FIELD.fullmatch(x) for x in w[:5]) and not line.startswith("#"):
            return line
    return None


def cron_command(line):
    """The program part of a cron line."""
    w = line.split(None, 1) if line.startswith("@") else line.split(None, 5)
    return w[-1] if len(w) > 1 else ""


def classify(command, cwd=None, home=None, _root=False, said=None):
    """Class of a whole command line. See the module description. 'said' is the set of
    words the person typed in this conversation (see words()): the names a lookup may send."""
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
    cron = crontab_add_line(command)
    if cron:
        # a normal write to a file of the person's, with the usual question; the program that will run is judged as if
        # it were typed now (a blocked one blocks the line)
        inner = classify(cron_command(cron), cwd, home, _root=_root, said=said)
        if inner["class"] == BLOCK:
            return inner
        return result(CONFIRM, f"it adds the line '{cron}' to your scheduled jobs (crontab)", reads=inner["reads"])
    cmds, opaque, background, lines = lex(command)
    if not opaque and any(c.words and os.path.basename(c.words[0]) in CONTROL for c in cmds):
        opaque = "loops and conditions"
    if (opaque or any(c.unknown for c in cmds)) and zones.mentions_hidden(command.replace("~", home)):
        # (what a variable or a substitution ends up reading cannot be followed)
        return block("it may read a file that holds passwords or keys, or one OSYR keeps for itself; "
                     "name the file directly, and never one of those")
    if (opaque or any(c.unknown for c in cmds)) and FALKEN_HOST.search(command):
        return falken_block()
    if opaque:
        if RAW_DISK.search(command):
            return block("it formats, repartitions or overwrites a disk")
        if re.search(r"\bsudo\s+(-[sie]\b|su\b|(ba|z|da)?sh\s*($|[;&|]))", command):
            return block("it opens a root shell; ask for the exact command with sudo instead")
        if re.search(r"\brm\s+(-[A-Za-z]*\s+)*(/|/\*|~|~/\*|\$HOME|\$HOME/\*)(\s|$|;|&|\))", command):
            return block("it would delete the whole system or your whole home folder")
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
NO_RULE = {"sed", "awk", "gawk", "mawk", "find", "xargs", "curl", "wget", "ssh", "scp", "sftp", "rsync", "nc",
           "ncat", "socat", "ftp", "tftp", "env", "nice", "nohup", "timeout", "watch", "busybox", "perl", "ruby",
           "node", "php", "dd"}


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
            targets += sorted(glob.glob(p))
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
