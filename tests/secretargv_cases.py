#!/usr/bin/env python3
"""OSYR — no secret on a command line: the guard of the rule in docs/SECURITY.md ("Secrets never in argv").

A command line is readable by every user of the computer (/proc/PID/cmdline, ps): /proc is not mounted with
hidepid and will not be (decided 13 Dec 2026). The draw.io editor put a token address in cog's argv and another
local user read and used it. So OSYR's own programs hand a secret to another program on its stdin, through an
inherited descriptor, in a 0600 file of the user's runtime folder, or in its environment (readable by the same
user only), never in its arguments.

Two parts:
- a scan of the tree (git's files: the image's overlay, packages, scripts, sfu, sandbox, bench): Python through its
  syntax tree (the argv of every process started, and every list that starts with a known program), shell scripts,
  units, sway's config and Go flags through patterns. It fails on a finding that is not in ALLOW, each entry of
  which says why it was reviewed and left;
- real processes: the places fixed on 13 Dec 2026 are run with stand-in programs that write down their own
  command line (and their parent's), and the secret must not be in any of them while it still reaches the program.

Usage: tests/secretargv_cases.py     prints the cases that fail; exit code 1 if any. No root needed.
"""
import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


# --- The scan -------------------------------------------------------------------------------------------------

SCANNED = ("board/", "package/", "scripts/", "sfu/", "sandbox/", "bench/", "configs/", "Makefile")
SKIPPED = re.compile(r"(^|/)(vendor|node_modules|__pycache__)/|^bench/(solutions|wordings|method|tasks)/"
                     r"|\.(md|json|txt|html|js|mjs|css|png|svg|jpg|wav|gz|xz|pem|patch|hash)$")

# A name that holds a secret: what flows into an argv through it is a finding
SECRET_NAME = re.compile(r"(?i)(^|_)(pass(word|wd|phrase)?|pw|pwd|secrets?|tokens?|api_?key|apikey|psk|credentials?|"
                         r"private_?key|master_?key|file_?key|room_?secret|link_secret|codes?|pin|otp|invite|links?|"
                         r"cookies?|session(_?id)?|auth|keys?|boot)$")
NOT_SECRET_NAME = re.compile(r"(?i)(max|prompt|completion|n|num|count|input|output|total|cache\w*)_tokens?$|^tokens$"
                             r"|^secrets$"   # (the module: secrets.token_hex)
                             r"|(exit|return|status|err|error|http|lang|language|country|key|char|lang_?code)_?codes?$"
                             r"|^(sort|hot|dict|sym|xkb|map)_?keys?$|_link$(?<=sym_link)")
# Options that take a secret as their value
SECRET_OPTION = re.compile(r"^(--?(password|passwd|passphrase|pass|api-?key|apikey|token|secret|psk|credentials?|"
                           r"auth-token|access-token|bearer)|-passin|-passout|-k)(=.*)?$")
SECRET_TEXT = re.compile(r"(^|[^\w])pass:|Authorization:|Bearer |://[^/\s:@]+:[^/\s@]+@"
                         r"|\{(token|secret|password|key)\}")   # (a placeholder filled in later: "{token}")
# Programs that print or keep what they are given: any data they get goes on stdin, never in argv
DATA_SINKS = {"qrencode", "wl-copy", "espeak", "espeak-ng", "notify-send"}
# Programs that open, show or run what they are given (an address, a file, a command): any argument that is not a
# constant is reviewed (an ALLOW entry with its reason). The draw.io editor's token address went to cog this way
LAUNCHERS = {"cog", "cogctl", "xdg-open", "gio", "foot", "footclient", "sh", "bash", "dash", "systemd-run", "firefox",
             "chromium", "mpv"}
LAUNCHER_CALLS = {"cog", "cogctl", "engine", "engine_command", "terminal", "foot_command"}   # (functions that name such a program)
# Programs whose -u/--user takes user:password
USER_PASS = {"curl", "wget"}
PROGRAMS = DATA_SINKS | USER_PASS | LAUNCHERS | {
    "openssl", "gpg", "sshpass", "ssh", "scp", "rsync", "mysql", "psql", "cryptsetup", "iwctl", "nmcli", "wpa_cli",
    "wpa_passphrase", "baresip", "cog", "cogctl", "busctl", "foot", "sh", "bash", "systemd-run", "git", "7z", "zip",
    "unzip", "smbclient", "keepassxc-cli", "age", "sudo", "wtype", "mpv", "chpasswd", "passwd", "htpasswd", "rclone",
    "restic", "borg", "secret-tool", "pass", "python3"}
PROCESS_CALLS = {"Popen", "run", "call", "check_call", "check_output", "getoutput", "getstatusoutput", "system",
                 "popen", "execv", "execve", "execvp", "execvpe", "execl", "execle", "execlp", "execlpe", "spawnv",
                 "spawnve", "spawnvp", "spawnvpe", "spawnl", "create_subprocess_exec", "create_subprocess_shell"}

# Reviewed findings: (path, a regular expression the source line matches, why it stays). An entry that matches
# nothing any more fails too (stale-allow): the list says only what is true.
ALLOW = [
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/tabkey.py",
     r'run\(\["wtype", "-M", "ctrl", "-k", KEYS\[way\], "-m", "ctrl"\]\)',
     "KEYS is the names of two keyboard keys (Page Up and Page Down): no secret"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py",
     r'subprocess\.run\(\["/bin/sh", SCRIPT, \*args\.words\], env=env\)',
     "the signing script and its arguments: a version, a commit and a sha256 (public); the key's path goes in the "
     "environment and its passphrase is typed into ssh-keygen"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ask.py",
     r'words_ = a11y\.terminal\("--log-level=error", f"--app-id=\{APP_ID\}", "--title", words\(lang\)\["title"\],',
     "the floating prompt's window: foot is given its app id, the fixed title, its size, the client's path and the "
     "socket's path; the token is in a 0600 file of the hidden runtime folder (only its path in the environment), "
     "read and removed by the window at once"),
    ("board/osyr/rootfs-overlay/usr/bin/osyr-chat",
     r"""return \["sh", "-c", '"\$@"; trap "" INT; printf "\\\\n%s " "\$0"; read _; :', line, \*argv\]""",
     "held_command: the words are the fixed command of the window (osyr mail account) and the fixed, translated "
     "'Press Enter to close this window' line; no address, password or text of the person goes in"),
    ("board/osyr/rootfs-overlay/usr/bin/osyr-chat",
     r'\[\*a11y\.foot_command\(\), "--title", "Mail account", "-e", \*held_command\(',
     "the mail account window: foot is given the fixed words of held_command(['osyr', 'mail', 'account']); the "
     "account's address and password are typed inside that window and never pass on a command line"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py",
     r'(?m)^\s*return done\(\["sh", "-c", (text\]\)|v\[1\] if len\(v\) > 1 else ""\]\)|" "\.join\(v\)\] if "-x" not in '
     r'names and "--exec" not in names else v\))$',
     "not a program started: the four return lines of shellguard.unwrap() that rewrite 'su -c TEXT', 'sg', "
     "'flock -c' and 'watch' as the words sh -c TEXT, so that the account check reads the text the line would run; "
     "nothing is executed"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py", r'add_argument\("--password"',
     "the person's own choice on their command line, kept for compatibility; its help says it is visible to "
     "other programs and --password-stdin or the question are the way; nothing of OSYR's passes it"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ai.py", r'add_argument\("--api-key"',
     "the person's own choice on their command line, kept for compatibility; its help says it is visible to "
     "other programs and --api-key-stdin, the question or osyr ai pair are the way; nothing of OSYR's passes it"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py", r'add_argument\("code", nargs="\?"',
     "optional: the code is asked when left out (the way osyr sync add shows); one given anyway is taken off the "
     "command line at once (code_of)"),
    ("board/osyr/rootfs-overlay/usr/bin/osyr-diag", r"printf 'Authorization: Bearer %s",
     "printf is the shell's own (no process, no command line): the line goes into a 0600 header file that curl "
     "reads with -H @file"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py', '\\[sys.executable, \\"-I\\", \\"-B\\", LINK\\]',
     "LINK is the path of the browser's link program, not a link"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py', 'add_argument\\("--session"',
     "the conversation's name (to keep undo apart), not a session secret"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py', '"--ocr", g\\] \\+ \\(\\["--from-key"\\] if from_key',
     'from_key is a yes/no: the reading was started by a key'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py', 'lg.add_argument\\("code"\\)',
     'a language code (es, en...)'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py', '\\[sys.executable, "-I", "-c", code, LIB',
     "code is the child's Python source, a constant string"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py', '"xkb_layout", code\\]',
     'a keyboard layout code'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py', 'add_argument\\("keys", nargs="\\+"',
     'keyboard keys to press (ctrl+s, enter)'),
    ('scripts/image-manifest.py', '"-f", key, "-n", "osyr-image"|add_argument\\("--key"',
     "the path of the release signing key file (ssh-keygen -f), not the key; owner's machine"),
    ('board/osyr/rootfs-overlay/usr/bin/osyr-firstboot', 'sudo\\(\\["sh", "-c", f"cat > \\{path\\}"\\]',
     "a root file's path; its content goes on stdin"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py', 'cmd = \\[cog\\(\\)|proc = subprocess.Popen\\(cmd, stdin',
     "the browser tab: app id, folders and the address the person or the agent opens. An address of a website may carry the site's own token; OSYR never opens one of its own secrets here (left to the browser work, SECURITY.md 12c)"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py', 'cmd = \\[cogctl\\(\\)|return subprocess.run\\(cmd, stdin',
     "cogctl's app id, object path, action and the address to open: as cog's above"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py', 'subprocess.Popen\\(\\[\\*engine_command\\(',
     "the editor's one-time address (/open/<token>: used once at start, useless after), the throw-away profile's path or "
     "cog's loopback proxy (SECURITY.md 1b)"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/apps/music/music_app.py', '\\["systemd-run", "--user"',
     'unit name, state folder and the MUSIC_PLAY* settings: no secret'),
    ('board/osyr/rootfs-overlay/usr/lib/falken/apps/videos/videos_app.py', '\\["systemd-run", "--user"',
     "unit name, VIDEOS_* settings and the player's command (files, the state folder): no secret"),
    ('board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py', 'words = \\["foot", "--log-level=error", "--app-id=falken-view"',
     "the view window: an application's name and title"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter', 'cmd = \\["foot", "-c", FOOT_INI\\]|foot\\[:-2\\] \\+ \\["-C"\\]|foot = \\["foot", "-c", FOOT_INI\\] \\+ foot',
     "the login screen's look options (-o) and its own program"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root', '\\["/usr/bin/systemd-run", "--quiet"',
     'a delay and a unit name with a timestamp'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/a11y.py', 'return \\[\\*foot_command\\(\\), \\*args\\]|return \\["foot", "-c", FOOT_INI, \\*(args|ov)\\]|\\["foot", "-C", "-c", FOOT_INI, \\*ov\\]',
     "the terminal builder: look and accessibility options, then its callers' words (each caller is scanned and reviewed itself)"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py', 'cmd = \\[\\*a11y.foot_command\\(\\), "--title", app\\["name"\\]|p = subprocess.Popen\\(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE',
     'a box program in a terminal: its name and its own command'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py', 'cmd = a11y.terminal\\("--app-id=" \\+ onscreen.SECRET_APP_ID',
     'the link window: the path of a 0600 file it deletes at once, never the link'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py', '\\["/usr/bin/foot", "--app-id=osyr-call"',
     'the call window: a title and a constant Python line'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py', '\\[\\*a11y.foot_command\\(\\), "--log-level=error", "--app-id=falken-view"',
     "the view window: an application's name and title"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py', 'cmd = a11y.terminal\\("--app-id", ASK_APP_ID|subprocess.Popen\\(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\\n *start_new_session=True, env=wayland_env',
     'a question window: constant words'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py', 'words = a11y.terminal\\("--log-level=error", "--app-id=falken-passwords"',
     "the vault's window: the socket's path only; its token goes in its environment"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py', '\\["sh", "-c", \'"\\$@" </dev/null',
     "the voice server's own program path"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py', '\\["systemd-run", "--user", "--quiet", (?:"--collect", )?f"--unit=',
     "a unit name, a time, the agenda files' paths and a reminder's id: no text, no secret (the agenda timers, 22 Dec 2026, share this entry)"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py', '\\["systemd-run", "--user", "--quiet", f"--unit=|p = subprocess.run\\(cmd, capture_output=True, text=True, timeout=15\\)',
     "a unit name, a time and a routine's id"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py', 'cmd = a11y.terminal\\("--title", WINDOW_TITLE',
     'the QR window: the path of a 0600 file, never the address'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py', '\\["bash", "-c", script, "osyr-shell"\\]',
     "the assistant's own command (it never holds a secret: passwords go on stdin, asked by the chat)"),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py', 'cmd = a11y.terminal\\("--log-level=error", "--app-id=osyr-translation"|subprocess.Popen\\(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\\n *start_new_session=True\\)\\n *except OSError:\\n *os.unlink\\(path\\)',
     'the translation window: the path of its 0600 text file'),
    ('board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py', '\\["sh", "-c", f"exec 3<&0;',
     "the voice's shell: Piper's list-file path or nothing; espeak's text comes on fd 3"),
    ("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py", r'run\(\["espeak", "-v", args.voice, "-w", wav, text\]',
     "osyr audio test's sentence: the person's own test text, already on osyr's own command line (--text)"),
]


def files():
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    for f in out:
        if f and f.startswith(SCANNED) and not SKIPPED.search(f) and os.path.isfile(os.path.join(ROOT, f)):
            yield f


def is_python(path, head):
    return path.endswith(".py") or head.startswith("#!") and "python" in head.split("\n", 1)[0]


def is_shell(path, head):
    first = head.split("\n", 1)[0]
    return path.endswith((".sh", ".service", ".timer", ".socket", ".rules", ".conf", ".mk", "config", ".desktop",
                          "Makefile")) or (first.startswith("#!") and re.search(r"\b(ba|da|a)?sh\b", first))


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def names_in(node):
    """The identifiers a value is made of: names, attributes and constant subscript keys (job["secret"]). A name
    whose attribute is taken (code.SRC: a module) is not the value itself, its attribute is."""
    bases = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Attribute)}
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and id(n) not in bases:
            yield n.id
        elif isinstance(n, ast.Attribute):
            yield n.attr
        elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str):
            yield n.slice.value
        elif isinstance(n, ast.Call) and dotted(n.func) in ("get", "pop") and n.args \
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            yield n.args[0].value


def secret_name(name):
    return bool(SECRET_NAME.search(name)) and not NOT_SECRET_NAME.search(name)


def program_of(elts):
    """The program a list starts with: a constant, or a function that names a launcher (cog(), shutil.which(engine()),
    *a11y.foot_command())."""
    if not elts:
        return None
    first = elts[0].value if isinstance(elts[0], ast.Starred) else elts[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return os.path.basename(first.value)
    while isinstance(first, ast.Call):
        name = dotted(first.func)
        if name in LAUNCHER_CALLS:
            return "foot" if name in ("terminal", "foot_command") else "cog" if name in ("engine", "engine_command") else name
        if name == "which" and first.args:
            first = first.args[0]
            continue
        break
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return os.path.basename(first.value)
    return None


def argv_findings(node, program=None):
    """What in an argv (a list, a tuple, a + of them, a starred list) puts a secret on the command line."""
    found = []
    parts = []

    def flatten(n):
        if isinstance(n, (ast.List, ast.Tuple)):
            for e in n.elts:
                flatten(e.value if isinstance(e, ast.Starred) else e)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            flatten(n.left)
            flatten(n.right)
        else:
            parts.append(n)
    flatten(node)
    if program is None:
        program = program_of(parts)
    for i, p in enumerate(parts):
        if isinstance(p, ast.Constant) and isinstance(p.value, str):
            v = p.value
            if SECRET_OPTION.match(v) and not v.endswith(("-stdin", "-file", "-fd")) and v != "-k" \
                    or (v == "-k" and program == "curl"):
                found.append(f"the option {v!r} takes a secret on the command line")
            elif v in ("-u", "--user") and program in USER_PASS:
                found.append(f"{program} {v} takes user:password on the command line")
            elif SECRET_TEXT.search(v):
                found.append(f"{v[:40]!r} puts a secret on the command line")
            continue
        if program in LAUNCHERS and i > 0 and not (isinstance(p, ast.Call) and dotted(p.func) in LAUNCHER_CALLS):
            found.append(f"data in {program}'s argv (an address, a path, a command): reviewed in ALLOW")
            continue
        if isinstance(p, ast.JoinedStr):
            for c in p.values:
                if isinstance(c, ast.Constant) and isinstance(c.value, str) and (
                        SECRET_OPTION.match(c.value.split("=")[0] if "=" in c.value else "~")
                        or SECRET_TEXT.search(c.value)):
                    found.append(f"{c.value[:40]!r} with a value puts a secret on the command line")
        bad = sorted({n for n in names_in(p) if secret_name(n)})
        if bad:
            found.append(f"{', '.join(bad)} on the command line")
        elif program in DATA_SINKS and i > 0 and not (isinstance(parts[i - 1], ast.Constant)
                                                      and str(parts[i - 1].value).startswith("-")
                                                      and parts[i - 1].value != "--"):
            found.append(f"data in {program}'s argv: it goes on its stdin")
    return found


def assigned_lists(fn):
    """name -> the list literals assigned to it in a function (cmd = [...]), and what is added to it later
    (cmd.append(x), cmd.extend(y), cmd += y), for a call that passes the name."""
    out = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) \
                and isinstance(n.value, (ast.List, ast.Tuple, ast.BinOp, ast.Call)):
            out.setdefault(n.targets[0].id, []).append(n.value)
        elif isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add) and isinstance(n.target, ast.Name):
            out.setdefault(n.target.id, []).append(n.value)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) \
                and n.func.attr in ("append", "extend", "insert") and n.args:
            v = n.args[-1]
            out.setdefault(n.func.value.id, []).append(ast.List(elts=[v], ctx=ast.Load()) if n.func.attr != "extend"
                                                       else v)
    return out


def scan_python(path, text):
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [(getattr(e, "lineno", 0) or 0, f"does not parse: {e.msg}")]
    found = []
    seen = set()
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [tree]
    for scope in scopes:
        lists = assigned_lists(scope)
        for n in ast.walk(scope):
            if not isinstance(n, ast.Call) or id(n) in seen:
                continue
            name = dotted(n.func)
            flag = any(k.arg == "action" and isinstance(k.value, ast.Constant)
                       and k.value.value in ("store_true", "store_false", "count") for k in n.keywords)
            if name == "add_argument" and n.args and isinstance(n.args[0], ast.Constant) \
                    and isinstance(n.args[0].value, str) and not flag:
                opt = n.args[0].value
                if SECRET_OPTION.match(opt) or secret_name(opt.lstrip("-").replace("-", "_")) \
                        or (opt == "code" and "sync" in path):
                    seen.add(id(n))
                    found.append((n.lineno, f"a command-line option for a secret: {opt}"))
                continue
            if name not in PROCESS_CALLS:
                continue
            argv = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg == "args"), None)
            if name.startswith("exec") or name.startswith("spawn"):
                argv = n.args[1] if len(n.args) > 1 else None
            if argv is None:
                continue
            seen.add(id(n))
            nodes = [argv] + (lists.get(argv.id, []) if isinstance(argv, ast.Name) else [])
            program = None
            for a in nodes:
                if isinstance(a, ast.Call) and dotted(a.func) in LAUNCHER_CALLS:   # cmd = a11y.terminal(...)
                    a = ast.List(elts=[a] + list(a.args), ctx=ast.Load())
                elif isinstance(a, ast.Call):
                    continue
                elif program is not None and not isinstance(a, ast.Name):
                    a = ast.List(elts=[ast.Constant(program)] + ([a] if not isinstance(a, (ast.List, ast.Tuple))
                                                                 else list(a.elts)), ctx=ast.Load())
                parts_program = program_of(a.elts) if isinstance(a, (ast.List, ast.Tuple)) else None
                program = program or parts_program
                for why in argv_findings(a):
                    found.append((n.lineno, why))
    # Lists that start with a known program, wherever they are (an argv built for a wrapper: sh(), run()...)
    for n in ast.walk(tree):
        if isinstance(n, ast.List) and program_of(n.elts) in PROGRAMS:
            for why in argv_findings(n):
                found.append((n.lineno, why))
        elif isinstance(n, ast.Call) and dotted(n.func) in ("terminal", "foot_command") and n.args:
            for why in argv_findings(ast.List(elts=[ast.Constant("foot")] + list(n.args), ctx=ast.Load())):
                found.append((n.lineno, why))
    return sorted(set(found))


SHELL_RISKS = [
    (re.compile(r"\bcurl\b[^#\n]*\s(-u|--user)\s"), "curl -u/--user puts user:password on the command line"),
    (re.compile(r"\b(curl|wget)\b[^#\n]*-H\s*[\"']?Authorization"), "an Authorization header on the command line"),
    (re.compile(r"\bsshpass\b"), "sshpass takes the password on the command line"),
    (re.compile(r"\bpass:"), "openssl pass: puts the password on the command line"),
    (re.compile(r"--(password|passphrase|api-key|token|secret)[= ]+[\"']?\$"), "a secret option with a value"),
    (re.compile(r"\bwpa_passphrase\b|\bnmcli\b[^#\n]*\bpassword\b|\biwctl\b[^#\n]*--passphrase"),
     "a wifi password on the command line"),
    (re.compile(r"\bmysql\b[^#\n]*\s-p\S"), "mysql -pPASSWORD"),
    (re.compile(r"\bgpg\b[^#\n]*--passphrase\s"), "gpg --passphrase"),
    (re.compile(r"Authorization: Bearer"), "a bearer token in a command"),
    (re.compile(r"\b(qrencode|wl-copy)\b[^#|\n<]*\"\$"), "data in qrencode's or wl-copy's argv: it goes on stdin"),
]
GO_FLAG = re.compile(r'flag\.(String|StringVar)\([^"]*"([\w-]+)"')


def scan_text(path, text):
    found = []
    for i, line in enumerate(text.split("\n"), 1):
        code = line.split("#", 1)[0] if not path.endswith(".go") else line.split("//", 1)[0]
        if path.endswith(".go"):
            m = GO_FLAG.search(code)
            if m and secret_name(m.group(2).replace("-", "_")):
                found.append((i, f"a command-line flag for a secret: {m.group(2)}"))
            continue
        for rx, why in SHELL_RISKS:
            if rx.search(code) or (why.startswith("a bearer") and rx.search(line)):
                found.append((i, why))
    return found


def allowed(path, line):
    for i, (p, rx, _why) in enumerate(ALLOW):
        if (path == p or (p.endswith("/") and path.startswith(p))) and re.search(rx, line):
            return i
    return None


def scan_cases():
    findings, used = [], set()
    scanned = 0
    for f in files():
        full = os.path.join(ROOT, f)
        try:
            text = open(full, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        head = text[:200]
        if is_python(f, head):
            got = scan_python(f, text)
        elif f.endswith(".go") or is_shell(f, head):
            got = scan_text(f, text)
        else:
            continue
        lines = text.split("\n")
        for lineno, why in got:
            # (a finding on a call that spans lines: its first lines are looked at for the allow entry)
            near = "\n".join(lines[max(0, lineno - 1):lineno + 3])
            k = allowed(f, near)
            if k is None:
                findings.append(f"{f}:{lineno}: {why}")
            else:
                used.add(k)
    check("scan: the tree was read", scanned > 500, scanned)
    check("scan: no secret on a command line (fix it: stdin, an inherited fd, a 0600 file in the runtime folder, "
          "the environment; or, once reviewed, an ALLOW entry with its reason)", not findings,
          "\n    " + "\n    ".join(findings))
    stale = [f"{ALLOW[k][0]} /{ALLOW[k][1]}/" for k in range(len(ALLOW)) if k not in used]
    check("scan: every ALLOW entry still matches something (remove the stale ones)", not stale,
          "\n    " + "\n    ".join(stale))


def scanner_cases():
    """The scanner itself finds what it is for (and not what it is not)."""
    def hits(src, path="x.py"):
        return scan_python(path, src)
    check("finds a password in a Popen argv", hits('import subprocess\nsubprocess.Popen(["x", password])'))
    check("finds a token through a list assigned first",
          hits('def f(tok):\n    cmd = ["cog", url, api_token]\n    subprocess.run(cmd)'))
    check("finds a job's secret by its key", hits('subprocess.run(["helper", job["secret"]])'))
    check("finds a --password= f-string", hits('subprocess.run(["tool", f"--password={p}"])'))
    check("finds openssl pass:", hits('subprocess.run(["openssl", "enc", "-pass", "pass:" + x])'))
    check("finds curl -u", hits('subprocess.run(["curl", "-u", who, url])'))
    check("finds data in qrencode's argv", hits('subprocess.run(["qrencode", "-t", "ANSIUTF8", line])'))
    check("finds a wl-copy argument", hits('run(["wl-copy", "--", text])'))
    check("finds a secret option of argparse", hits('p.add_argument("--token")'))
    # The cases found on 13 Dec 2026, as they were
    check("finds the old vault window's {token}", hits('w = a11y.terminal("--title", "x", PROMPT, "{sock}", "{token}")\n'
                                                       'subprocess.Popen(w)\nx = ["foot", PROMPT, "{sock}", "{token}"]'))
    check("finds the old pairing QR", hits('subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "1", s["url"]])'))
    check("finds the old sync QR", hits('subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "1", line])'))
    check("finds the old chat copy", hits('p = subprocess.run(["wl-copy", "--", text], capture_output=True)'))
    check("finds the draw.io bug: a token address in cog's argv",
          hits('def f(port, token):\n    url = f"http://127.0.0.1:{port}/open/{token}"\n'
               '    subprocess.Popen(["cog", "--gapplication-app-id=x", url])'))
    check("finds the address in cog's argv through shutil.which(engine())",
          hits('subprocess.Popen([shutil.which(engine()), "--x", srv.address()])'))
    check("finds the address in the editor's engine command (cog or OSYR Browser)",
          hits('subprocess.Popen([*engine_command(kind), srv.url()])'))
    check("finds a code given to sh -c", hits('subprocess.run(["sh", "-c", "osyr sync join $1", "sh", code])'))
    check("finds a code by a wider name", hits('subprocess.run(["helper", invite_code])')
          and hits('subprocess.run(["helper", otp])') and hits('subprocess.run(["helper", session_id])'))
    check("follows .append", hits('def f(pw):\n    cmd = ["tool"]\n    cmd.append(pw)\n    subprocess.run(cmd)'))
    check("follows +=", hits('def f(link):\n    cmd = ["tool"]\n    cmd += ["--to", link]\n    subprocess.run(cmd)'))
    check("finds a terminal's argument", hits('cmd = a11y.terminal("--title", "x", "sh", "-c", "s", "sh", url)'))
    check("leaves exit codes and modules alone", not hits('subprocess.run(["tool", str(exit_code), code.SRC])'))
    check("leaves a yes/no option alone", not hits('p.add_argument("--from-key", action="store_true")'))
    check("leaves stdin alone", not hits('subprocess.run(["qrencode", "-t", "ANSIUTF8"], input=line.encode())'))
    check("leaves --password-stdin alone", not hits('subprocess.run(["osyr", "net", "--password-stdin"], input=pw)'))
    check("leaves model token counts alone", not hits('subprocess.run(["x", str(max_tokens)])'))
    check("finds curl -u in a script", scan_text("a.sh", 'curl -u "$u:$p" https://x\n'))
    check("finds sshpass in a script", scan_text("a.sh", "sshpass -p x ssh h\n"))
    check("finds a secret Go flag", scan_text("m.go", 'k := flag.String("api-key", "", "")\n'))
    check("leaves a -file Go flag alone", not scan_text("m.go", 'k := flag.String("secret-file", "", "")\n'))


# --- Real processes -------------------------------------------------------------------------------------------

TMP = tempfile.mkdtemp(prefix="osyr-secretargv-")
BIN = os.path.join(TMP, "bin")
LOG = os.path.join(TMP, "seen.jsonl")
SECRET = "S3cr3t-" + os.urandom(6).hex()

# A stand-in that writes down its own command line, its parent's (an sh -c that started it) and what it read
STAND_IN = r'''#!/usr/bin/env python3
import json, os, sys, time
def cmdline(pid):
    try:
        return open(f"/proc/{pid}/cmdline", "rb").read().decode("utf-8", "replace")
    except OSError:
        return ""
data = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["SEEN_LOG"], "a") as f:
    f.write(json.dumps({"name": os.path.basename(sys.argv[0]), "argv": cmdline(os.getpid()),
                        "parent": cmdline(os.getppid()), "stdin": data}) + "\n")
'''


def stand_ins(*names):
    os.makedirs(BIN, exist_ok=True)
    for n in names:
        p = os.path.join(BIN, n)
        with open(p, "w") as f:
            f.write(STAND_IN)
        os.chmod(p, 0o755)


def seen(wait_for=None, seconds=10):
    end = time.monotonic() + seconds
    while True:
        try:
            rows = [json.loads(x) for x in open(LOG) if x.strip()]
        except OSError:
            rows = []
        if not wait_for or any(r["name"] == wait_for for r in rows) or time.monotonic() > end:
            return rows
        time.sleep(0.1)


def real_cases():
    stand_ins("wl-copy", "qrencode", "espeak", "pw-play")
    os.environ.update(SEEN_LOG=LOG, PATH=BIN + os.pathsep + os.environ["PATH"], XDG_RUNTIME_DIR=TMP,
                      HOME=os.path.join(TMP, "home"), XDG_STATE_HOME=os.path.join(TMP, "state"),
                      XDG_CONFIG_HOME=os.path.join(TMP, "config"), WAYLAND_DISPLAY="wayland-test")
    os.makedirs(os.environ["HOME"], exist_ok=True)
    sys.path.insert(0, LIB)

    # The chat's clipboard tool: the text goes to wl-copy on stdin
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("osyr_chat_argv", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_argv", loader))
    try:
        loader.exec_module(chat)
        out = io.StringIO()
        sys.stdout, old = out, sys.stdout
        try:
            r = chat._run_clipboard({"action": "set", "text": SECRET}, None)
        finally:
            sys.stdout = old
        rows = [x for x in seen("wl-copy") if x["name"] == "wl-copy"]
        check("chat clipboard: the text reaches wl-copy", r.get("ok") and rows and rows[-1]["stdin"] == SECRET,
              (r, rows))
        check("chat clipboard: never in wl-copy's command line", rows and all(SECRET not in x["argv"] for x in rows),
              rows)
    except Exception as e:  # noqa: BLE001
        check("chat clipboard: runs", False, repr(e))

    # The voice without Piper (espeak): the text goes through a 0600 file, never sh's or espeak's argv
    try:
        from osyr import voice
        voice.piper_voice = lambda *_a, **_k: None
        voice.recording = lambda: False
        voice.tts_engine = lambda *_a, **_k: ("espeak", "test")
        open(LOG, "w").close()
        code = voice.speak(SECRET + ".", lang="en")
        check("voice (espeak): starts", code is None, code)
        rows = [x for x in seen("espeak") if x["name"] == "espeak"]
        check("voice (espeak): the text reaches espeak", rows and SECRET in rows[-1]["stdin"], rows)
        check("voice (espeak): never in a command line (espeak's or its sh's)",
              rows and all(SECRET not in x["argv"] and SECRET not in x["parent"] for x in rows), rows)
        time.sleep(0.5)
        left = [f for f in os.listdir(os.path.join(TMP, "osyr")) if f.startswith("say-") and f.endswith(".txt")
                and "err" not in f] if os.path.isdir(os.path.join(TMP, "osyr")) else []
        check("voice (espeak): the text's file is gone once read", not left, left)

        def text_files():
            d = os.path.join(TMP, "osyr")
            return [f for f in os.listdir(d) if f.startswith("say-") and f.endswith(".txt") and "err" not in f] \
                if os.path.isdir(d) else []
        # Stopped at once (stop_speaking's SIGTERM to the group): no file was ever left to delete
        voice.speak(SECRET + " stopped.", lang="en")
        files_now = text_files()
        voice.stop_speaking()
        time.sleep(0.3)
        check("voice (espeak): no file while it speaks, nor after a stop", not files_now and not text_files(),
              (files_now, text_files()))
        # The voice does not start at all: no file left either
        real_popen = voice.subprocess.Popen

        def broken(*_a, **_k):
            raise OSError("no sh")
        voice.subprocess.Popen = broken
        try:
            code = voice.speak(SECRET + " never.", lang="en")
        finally:
            voice.subprocess.Popen = real_popen
        check("voice (espeak): a voice that cannot start leaves no file", code == "VOICE_NO_START"
              and not text_files(), (code, text_files()))
    except Exception as e:  # noqa: BLE001
        check("voice (espeak): runs", False, repr(e))

    # The vault's window: the token in its environment, not its command line
    try:
        from osyr.passwords import daemon, prompt
        os.environ.pop("OSYR_TEST_PASSWORDS_PROMPT", None)
        words = daemon.prompt_command(os.path.join(TMP, "p.sock"))
        check("vault window: its command line has the socket only", words[-1].endswith("p.sock")
              and "{token}" not in " ".join(words), words)
        os.environ.pop(prompt.TOKEN_ENV, None)
        check("vault window: refuses to start without its token in the environment",
              prompt.main([os.path.join(TMP, "p.sock")]) == 2)
        check("vault window: refuses a token in argv (the old form)", prompt.main(["/x.sock", "abc"]) == 2)
        check("vault window: one name for the variable", daemon.PROMPT_TOKEN_ENV == prompt.TOKEN_ENV)
    except Exception as e:  # noqa: BLE001
        check("vault window: runs", False, repr(e))

    # osyr sync on/join: the code is asked; one given on the command line is taken off it
    try:
        import argparse
        from osyr.sync import cli as sync_cli
        asked = []
        code = sync_cli.code_of(argparse.Namespace(code=None), "Code: ",
                                ask=lambda q: asked.append(q) or ("" if len(asked) == 1 else " ABCD-1234 "))
        check("sync: the code is asked when left out (again while empty)", code == "ABCD-1234" and len(asked) == 2,
              (code, asked))
        child = subprocess.run([sys.executable, "-I", "-c", (
            "import sys, argparse; sys.path.insert(0, sys.argv[1]); from osyr import procname; "
            "procname.own('osyr'); from osyr.sync import cli; "
            "cli.code_of(argparse.Namespace(code=sys.argv[-1]), 'x'); "
            "print(open('/proc/self/cmdline','rb').read().decode())"), LIB, "sync", "join", "https://s", SECRET],
            capture_output=True, text=True, timeout=30)
        warned = []
        real = sync_cli.sys.argv
        from osyr import procname
        real_cmdline = procname.cmdline

        def cannot(_argv):
            raise OSError("no /proc/self/mem")
        procname.cmdline = cannot
        try:
            sync_cli.code_of(argparse.Namespace(code="ZZ-" + SECRET), "x", warn=warned.append)
        finally:
            procname.cmdline = real_cmdline
        check("sync: told when the code could not be taken off the command line",
              len(warned) == 1 and "visible" in warned[0] and SECRET not in warned[0], warned)
        check("sync: (argv kept)", sync_cli.sys.argv is real)
        check("sync: a code on the command line is taken off it at once",
              child.returncode == 0 and SECRET not in child.stdout and "join" in child.stdout,
              (child.returncode, child.stdout, child.stderr[-300:]))
    except Exception as e:  # noqa: BLE001
        check("sync: runs", False, repr(e))

    # osyr share's folder: never a name of its own in the shared /tmp
    try:
        from osyr import share
        d = share.runtime_dir()
        check("share: its folder is in the runtime folder, 0700", d.startswith(TMP)
              and (os.stat(d).st_mode & 0o777) == 0o700, d)
        old = os.environ["XDG_RUNTIME_DIR"]
        os.environ["XDG_RUNTIME_DIR"] = "/proc/no-such-runtime"
        try:
            try:
                share.runtime_dir()
                said = None
            except share.ShareError as e:
                said = e
            check("share: no private runtime folder is a clear refusal, not a traceback",
                  said is not None and said.code == "SHARE_NO_RUNTIME" and said.hint, said)
            r = share.stop(argparse.Namespace(json=False))
            check("share: stop without a runtime folder does not break", r is not None, r)
        finally:
            os.environ["XDG_RUNTIME_DIR"] = old
    except Exception as e:  # noqa: BLE001
        check("share: runs", False, repr(e))


def main():
    scanner_cases()
    scan_cases()
    real_cases()
    total = COUNT[0]
    print(f"{total - len(FAILED)}/{total} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
