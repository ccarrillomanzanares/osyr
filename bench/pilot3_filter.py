#!/usr/bin/env python3
"""OSYR — training pilot 3: the conversations that must not become training data because they use a program that
waits for a keyboard (pilot 2's student learned `crontab -e` from the teacher's data and lost admin-sched 19 -> 0,
docs/TRAINING-LOG.md, 10 Dec 2026).

    bench/pilot3_filter.py FILE.jsonl [...]     a report: how many conversations each reason drops, with examples

A conversation (one line of bench/sft_data.py's files) is dropped when:
- a shell call's command is one the chat's own shell guard blocks as INTERACTIVE (crontab -e, vi/vim/nano, visudo,
  systemctl edit, git commit without -m, top without -b...: osyr.shellguard.classify, the code under test);
- a shell call runs a pager or a full-screen program by name without its batch form, whatever the guard says
  (less, more, most, man, top/htop without -b, watch, mc, ...): the guard lets less/more/man pass because the
  chat sets PAGER=cat and has no terminal, but the habit must not be learned;
- a tool result says INTERACTIVE (the guard stopped it) or TIMEOUT (it ran until the shell's time limit).

pilot2_data.py --no-interactive applies interactive(conv) as one more reason to drop ("interactive: ...").
"""
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import shellguard  # noqa: E402

SHELL_TOOLS = {"shell", "run_shell", "sh"}
# by name, at the start of a command (after sudo/env, a pipe or a ;/&&/||): pagers, manuals and screen programs
WORD = r"(?:^|[|;&]\s*|\$\(\s*|\bsudo\s+(?:-\S+\s+)*|\benv\s+(?:\S+=\S+\s+)*)"
PATTERNS = [
    ("pager", re.compile(WORD + r"(less|more|most|pg)\b(?!\s*-[A-Za-z]*F)")),
    ("man", re.compile(WORD + r"(man|info)\s+(?!-[a-zA-Z]*[kfw]\b)")),
    ("top", re.compile(WORD + r"(top|htop|btop|atop|iotop)\b(?![^|;&]*\s-[a-zA-Z]*b)")),
    ("screen program", re.compile(WORD + r"(watch|mc|ranger|tmux|screen|nmtui|alsamixer|cfdisk|vipw|vigr)\b")),
    ("editor", re.compile(WORD + r"(vi|vim|nvim|nano|emacs|pico|ed|visudo|sensible-editor|editor)\b(?!-)")),
    ("crontab -e", re.compile(r"\bcrontab\b[^|;&]*\s-[a-zA-Z]*e\b")),
    ("systemctl edit", re.compile(r"\bsystemctl\b[^|;&]*\sedit\b")),
    ("git without -m", re.compile(r"\bgit\s+(?:-\S+\s+)*(?:commit(?![^|;&]*\s(?:-[a-zA-Z]*m|--message|-F|--file|"
                                  r"--no-edit|-C|--reuse-message|--fixup))|rebase\s+-i|add\s+-[ip]\b|"
                                  r"tag\s+-a(?![^|;&]*\s-m))")),
]


def command_of(call):
    fn = call.get("function", call)
    args = fn.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except ValueError:
            return None
    if not isinstance(args, dict):
        return None
    c = args.get("command") or args.get("cmd")
    return c if isinstance(c, str) else None


def interactive(conv):
    """None, or a short reason why the conversation teaches a keyboard-bound habit."""
    for m in conv.get("messages") or []:
        if m.get("role") == "assistant":
            for call in m.get("tool_calls") or []:
                if call.get("function", call).get("name") not in SHELL_TOOLS:
                    continue
                cmd = command_of(call)
                if not cmd:
                    continue
                try:
                    r = shellguard.classify(cmd, "/home/osyr", "/home/osyr")
                except Exception:   # (the guard cannot read it: the patterns below still look)
                    r = {}
                if r.get("code") == "INTERACTIVE":
                    return "guard INTERACTIVE"
                for name, rx in PATTERNS:
                    if rx.search(cmd):
                        return name
        elif m.get("role") == "tool":
            text = m.get("content") or ""
            if isinstance(text, str) and text.lstrip().startswith("{"):
                try:
                    code = json.loads(text).get("code")
                except ValueError:
                    code = None
                if code in ("INTERACTIVE", "TIMEOUT"):
                    return f"tool result {code}"
    return None


def main(paths):
    if not paths:
        print(__doc__)
        return 2
    total, why, examples = 0, collections.Counter(), collections.defaultdict(list)
    by_file = {}
    for p in paths:
        n = d = 0
        for line in open(p):
            if not line.strip():
                continue
            c = json.loads(line)
            n += 1
            r = interactive(c)
            if r:
                d += 1
                key = r
                why[key] += 1
                if len(examples[key]) < 4:
                    cmds = [command_of(x) for m in c["messages"] if m.get("role") == "assistant"
                            for x in m.get("tool_calls") or [] if command_of(x)]
                    examples[key].append(f"{c['id']}: {' ;; '.join(cmds)[:160]}")
        by_file[p] = (n, d)
        total += n
    for p, (n, d) in by_file.items():
        print(f"{p}: {d} of {n} dropped")
    print(f"all: {sum(why.values())} of {total} dropped")
    for k, v in why.most_common():
        print(f"  {k}: {v}")
        for e in examples[k]:
            print(f"      {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
