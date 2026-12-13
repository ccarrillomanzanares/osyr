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
                         r"private_?key|master_?key|file_?key|room_?secret|link_secret)$")
NOT_SECRET_NAME = re.compile(r"(?i)(max|prompt|completion|n|num|count|input|output|total|cache\w*)_tokens?$|^tokens$"
                             r"|^secrets$")   # (the module: secrets.token_hex)
# Options that take a secret as their value
SECRET_OPTION = re.compile(r"^(--?(password|passwd|passphrase|pass|api-?key|apikey|token|secret|psk|credentials?|"
                           r"auth-token|access-token|bearer)|-passin|-passout|-k)(=.*)?$")
SECRET_TEXT = re.compile(r"(^|[^\w])pass:|Authorization:|Bearer |://[^/\s:@]+:[^/\s@]+@"
                         r"|\{(token|secret|password|key)\}")   # (a placeholder filled in later: "{token}")
# Programs that print or keep what they are given: any data they get goes on stdin, never in argv
DATA_SINKS = {"qrencode", "wl-copy", "espeak", "espeak-ng", "notify-send"}
# Programs whose -u/--user takes user:password
USER_PASS = {"curl", "wget"}
PROGRAMS = DATA_SINKS | USER_PASS | {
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
    ("bench/run.py", r'add_argument\("--until-pass"', "a flag (run until a variant passes), not a password"),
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
    """The identifiers a value is made of: names, attributes and constant subscript keys (job["secret"])."""
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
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
    if elts and isinstance(elts[0], ast.Constant) and isinstance(elts[0].value, str):
        return os.path.basename(elts[0].value)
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
    if program is None and parts and isinstance(parts[0], ast.Constant) and isinstance(parts[0].value, str):
        program = os.path.basename(parts[0].value)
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
    """name -> the list literals assigned to it in a function (cmd = [...]), for a call that passes the name."""
    out = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) \
                and isinstance(n.value, (ast.List, ast.Tuple, ast.BinOp)):
            out.setdefault(n.targets[0].id, []).append(n.value)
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
            if name == "add_argument" and n.args and isinstance(n.args[0], ast.Constant) \
                    and isinstance(n.args[0].value, str):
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
            for a in nodes:
                for why in argv_findings(a):
                    found.append((n.lineno, why))
    # Lists that start with a known program, wherever they are (an argv built for a wrapper: sh(), run()...)
    for n in ast.walk(tree):
        if isinstance(n, ast.List) and program_of(n.elts) in PROGRAMS:
            for why in argv_findings(n):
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
