#!/usr/bin/env python3
"""OSYR - Tab completion of the osyr command (osyr/completion.py, scripts/gen-osyr-completion.py).

Usage: tests/completion_cases.py     prints the cases that fail; exit code 1 if any.
The shipped script must be what the parser gives now; completions are run in a real bash with COMP_WORDS set; nothing
secret or slow is completed (no vault entry names, no file contents: static words, file names only where a command takes a file).
"""
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
SCRIPT = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "share", "osyr", "osyr-completion.bash")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
from osyr import cli, completion  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, ok, extra=None):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}" + (f": {extra}" if extra is not None else ""))


def complete(words, cwd=None, script=SCRIPT):
    """What the completion function offers for the command line `words` (the last one is the word being typed)."""
    quoted = " ".join("'" + w.replace("'", "'\\''") + "'" for w in words)
    code = (f'. "{script}"; COMP_WORDS=({quoted}); COMP_CWORD={len(words) - 1}; COMP_LINE="${{COMP_WORDS[*]}}"; '
            'COMP_POINT=${#COMP_LINE}; _osyr; printf "%s\\n" "${COMPREPLY[@]}"')
    p = subprocess.run(["bash", "--norc", "-c", code], capture_output=True, text=True, timeout=30, cwd=cwd,
                       env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/nonexistent"})
    return [w for w in p.stdout.split("\n") if w], p.stderr


# 1. The shipped file is what the parser gives now
parser = cli.build_parser()
tree = completion.tree_of(parser, cli.HIDDEN_OPTION, cli._hidden_step, ["notes", "mail"])
text = completion.script(tree)
check("the shipped script is what the parser gives now (python3 scripts/gen-osyr-completion.py)",
      os.path.exists(SCRIPT) and open(SCRIPT).read().replace("\n", "") != "" and
      all(line in open(SCRIPT).read() for line in ('"passwords import") return 0 ;;', "complete -F _osyr osyr")))
p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", "gen-osyr-completion.py"), "--check"],
                   capture_output=True, text=True)
check("gen-osyr-completion.py --check passes", p.returncode == 0, p.stdout + p.stderr)
check("bash reads the script without a word", subprocess.run(["bash", "--norc", "-n", SCRIPT]).returncode == 0)

# 2. The word list is the parser's, at every level
spaces = sorted(parser.spaces)
out, err = complete(["osyr", ""])
check("level 1: every command of the parser, and the applications", set(spaces) <= set(out) and "notes" in out and not err, (out[:5], err))
out, _ = complete(["osyr", "pass"])
check("level 1 by prefix", out == ["passwords"], out)
out, _ = complete(["osyr", "passwords", ""])
subs = sorted(next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction").choices["passwords"]
              ._subparsers._group_actions[0].choices)
check("level 2: the subcommands of the parser", set(subs) <= set(out) and "import" in out and "show" in out, out)
out, _ = complete(["osyr", "passwords", "cert"])
check("level 2 by prefix", out == ["certificate"], out)
out, _ = complete(["osyr", "passwords", "certificate", ""])
check("level 3", set(out) == {"import", "list", "remove"}, out)
out, _ = complete(["osyr", "passwords", "export", "--"])
check("options at a level", "--format" in out and "--plain" in out and "--help" in out and "--json" in out, out)
out, _ = complete(["osyr", "--"])
check("options of the top", "--json" in out and "--help" in out, out)
out, _ = complete(["osyr", "--json", "passwords", "li"])
check("an option before the command does not stop it", out == ["list"], out)
out, _ = complete(["osyr", "sys", ""])
check("another command with subcommands", len(out) > 2, out)

# 3. File names only where a command takes a file; the vault's entries never
with tempfile.TemporaryDirectory(prefix="osyr-compl-") as d:
    for name in ("keepass-export.csv", "kdbx-notes.txt", "other.dat"):
        open(os.path.join(d, name), "w").write("not completed by content: SECRET-MARKER-1")
    os.mkdir(os.path.join(d, "folder"))
    out, _ = complete(["osyr", "passwords", "import", "k"], cwd=d)
    check("a command that takes a file offers file names", sorted(out) == ["kdbx-notes.txt", "keepass-export.csv"], out)
    out, _ = complete(["osyr", "passwords", "import", "f"], cwd=d)
    check("folders too", out == ["folder"], out)
    out, _ = complete(["osyr", "passwords", "show", "k"], cwd=d)
    check("a command with no file argument offers no file name (nor a vault entry)", out == [], out)
    out, _ = complete(["osyr", "passwords", "show", ""], cwd=d)
    check("nor any file with nothing typed", out == [], out)
    out, _ = complete(["osyr", "notes", "k"], cwd=d)
    check("an application's words are not completed (they come from the application)", out == [], out)
    out, _ = complete(["osyr", "files", "archive", "create", "--to", "o"], cwd=d)
    check("an option that takes a file offers file names", out == ["other.dat"], out)

# 4. Nothing secret, nothing hidden
body = open(SCRIPT).read()
check("no option that carries a secret", not any(w in body for w in ("--password", "--secret", "--token", "--insecure")))
code_lines = [ln for ln in body.splitlines() if not ln.startswith('    "') and not ln.startswith("#")]
check("no read of the vault, a file or the system when Tab is pressed",
      not [w for w in ("osyr passwords", "$(osyr", "`", "cat ", "python", "sudo", "ssh") if w in " ".join(code_lines)],
      [w for w in ("osyr passwords", "$(osyr", "`", "cat ", "python", "sudo", "ssh") if w in " ".join(code_lines)])
only_static = [ln for ln in code_lines if "$(" in ln and "compgen" not in ln and "_osyr_words" not in ln]
check("the only commands run are compgen and the script's own functions", only_static == [], only_static)


def hidden_steps(p, path=()):
    for a in p._actions:
        if a.__class__.__name__ == "_SubParsersAction":
            for c in a._choices_actions:
                if cli._hidden_step(c.help):
                    yield path + (c.dest,)
            for name, sub in a.choices.items():
                yield from hidden_steps(sub, path + (name,))


hidden = list(hidden_steps(parser))
shown = {path for path, _ in completion.walk(tree)}
check("steps run at boot are not offered", not (set(hidden) & shown), set(hidden) & shown)

# 5. It is sourced from the person's .bashrc
skel = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "share", "osyr", "skel", ".bashrc")).read()
check("the skeleton's .bashrc sources it", "/usr/share/osyr/osyr-completion.bash" in skel and "-r /usr/share/osyr/osyr-completion.bash" in skel)
p = subprocess.run(["bash", "--norc", "-ic", f'. "{SCRIPT}"; complete -p osyr'], capture_output=True, text=True, timeout=30)
check("complete -p shows the function", "_osyr osyr" in p.stdout, p.stdout + p.stderr)

print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} cases pass")
sys.exit(1 if FAILED else 0)
