"""Tab completion of `osyr` in bash, made from the command's own parser (argparse): the words of every level and the
options, and file names only where a command takes a file. Static words only: nothing is read from the vault, the
files or the system when Tab is pressed, so it is instant and cannot give a secret away.

    python3 -I scripts/gen-osyr-completion.py     writes board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash

The image's bash has programmable completion built in but not the bash-completion package, so the script is
self-contained (`complete -F`) and the person's .bashrc sources it (usr/share/osyr/skel/.bashrc). Options that carry
a secret or skip a question and the steps run at boot are left out, as in the assistant's own help (cli.HIDDEN_OPTION).
"""
import argparse
import re

FILE_TOKENS = {"file", "files", "path", "paths", "dir", "dirs", "folder", "folders", "image", "archive", "csv", "kdbx", "pdf"}
SECRET_FILE = re.compile(r"password|secret|token", re.I)


def is_file(action):
    """Does this argument (by its name or its metavar, as whole words) take a file name?"""
    return bool(FILE_TOKENS & set(re.split(r"[^a-z]+", f"{action.dest} {action.metavar or ''}".lower())))
SCRIPT = "board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash"


def node(parser, hidden_option, hidden_step):
    """{"subs": {name: node}, "opts": [...], "file_opts": [...], "files": bool} for a parser and everything under it."""
    out = {"subs": {}, "opts": ["--help"], "file_opts": [], "files": False}
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            hidden = {c.dest for c in a._choices_actions if hidden_step(c.help)}
            for name, sub in a.choices.items():
                if name not in hidden:
                    out["subs"][name] = node(sub, hidden_option, hidden_step)
        elif a.option_strings:
            if a.dest == "help" or any(hidden_option.search(o) for o in a.option_strings) or a.help == argparse.SUPPRESS:
                continue
            out["opts"] += [o for o in a.option_strings if o.startswith("--")]
            if a.nargs != 0 and is_file(a) and not SECRET_FILE.search(a.dest):
                out["file_opts"] += [o for o in a.option_strings if o.startswith("--")]
        elif a.help != argparse.SUPPRESS and is_file(a):
            out["files"] = True
    out["opts"] = sorted(set(out["opts"]))
    return out


def walk(tree, path=()):
    yield path, tree
    for name in sorted(tree["subs"]):
        yield from walk(tree["subs"][name], path + (name,))


def tree_of(parser, hidden_option, hidden_step, apps=()):
    """The whole tree; `apps` are the names of the installed applications (`osyr notes ...`), words of the first level only."""
    t = node(parser, hidden_option, hidden_step)
    for name in apps:
        t["subs"].setdefault(name, {"subs": {}, "opts": [], "file_opts": [], "files": False})
    return t


def words_of(tree, path):
    """What Tab offers after these command words: the subcommands first, then the options (only once - is typed)."""
    n = tree
    for w in path:
        n = n["subs"][w]
    return sorted(n["subs"]), n["opts"]


def script(tree):
    """The bash text."""
    lines = ["# OSYR: Tab completion for the osyr command. Made by scripts/gen-osyr-completion.py from the command's own",
             "# parser (osyr/completion.py): do not edit it by hand. Static words and file names only; nothing is read from",
             "# the vault or the system when Tab is pressed.",
             "_osyr_words() {", '    case "$1" in']
    files, fopts = [], []
    for path, n in walk(tree):
        key = " ".join(path)
        subs, opts = words_of(tree, path)
        lines.append(f'    "{key}") echo "{" ".join(subs)}" ;;')
        lines.append(f'    "{key}:opts") echo "{" ".join(opts)}" ;;')
        if n["files"]:
            files.append(key)
        if n["file_opts"]:
            fopts.append((key, n["file_opts"]))
    lines += ["    esac", "}", "_osyr_takes_files() {", '    case "$1" in']
    lines += [f'    "{k}") return 0 ;;' for k in files]
    lines += ["    esac", "    return 1", "}", "_osyr_file_option() {", '    case "$1" in']
    lines += [f'    "{k}:{o}") return 0 ;;' for k, os_ in fopts for o in os_]
    lines += ["    esac", "    return 1", "}",
              "_osyr() {",
              "    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD-1]} path=\"\" i w subs known",
              "    for ((i = 1; i < COMP_CWORD; i++)); do",
              "        w=${COMP_WORDS[i]}",
              '        case "$w" in -*) continue ;; esac',
              '        subs=" $(_osyr_words "$path") "',
              '        [[ $subs == *" $w "* ]] && path=${path:+$path }$w',
              "    done",
              "    COMPREPLY=()",
              '    if [[ $prev == --* ]] && _osyr_file_option "$path:$prev"; then',
              "        compopt -o filenames 2>/dev/null",
              '        COMPREPLY=($(compgen -f -- "$cur"))',
              "        return 0",
              "    fi",
              '    if [[ $cur == -* ]]; then',
              '        COMPREPLY=($(compgen -W "$(_osyr_words "$path:opts") --json" -- "$cur"))',
              "        return 0",
              "    fi",
              '    COMPREPLY=($(compgen -W "$(_osyr_words "$path")" -- "$cur"))',
              '    if _osyr_takes_files "$path"; then',
              "        compopt -o filenames 2>/dev/null",
              '        COMPREPLY+=($(compgen -f -- "$cur"))',
              "    fi",
              "    return 0",
              "}",
              "complete -F _osyr osyr", ""]
    return "\n".join(lines)
