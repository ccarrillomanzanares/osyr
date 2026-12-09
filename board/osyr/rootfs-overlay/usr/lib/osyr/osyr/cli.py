"""Entry point of `osyr`: dispatches to the spaces (net, ui...)."""
import argparse
import re
import sys
import time

from . import trace
from . import a11y, ai, app, audio, backup, box, bt, camera, clipboard, disk, doc, falkencli, files, memory, net, printing, remind, \
    scan, screen, share, sys as osyr_sys, ui, update, web
from .result import REPORT, fail
from .passwords import cli as passwords_cli
from .sync import cli as sync_cli
from .call import cli as call_cli


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def build_parser():
    p = Parser(prog="osyr", description="OSYR system command line")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="space", required=True)
    for space in (a11y, ai, app, audio, backup, box, bt, call_cli, camera, clipboard, disk, doc, files, memory, net,
                  passwords_cli, printing, remind, scan, screen, share, sync_cli, osyr_sys, ui, update, web):
        space.register(sub)
    p.spaces = set(sub.choices)
    return p


def falken_app(p, words):
    """The Falken application a command is for, or None: `osyr notes ...`. Its commands are
    not in the parser: each application declares its own (falkencli). A space of osyr's
    own always wins over an application of the same name."""
    if words and not words[0].startswith("-") and words[0] not in p.spaces and words[0] in falkencli.names():
        return words[0]
    return None


def application(argv):
    """The Falken application a command is for, or None (what falken_app says, for a caller
    that has no parser at hand: the chat)."""
    return falken_app(build_parser(), [a for a in argv if a != "--json"])


def validate(argv):
    """None if the command exists and its arguments are valid; otherwise, the error.
    The agent uses it before asking for confirmation: nobody is asked about
    commands that do not exist, and the model gets the error to correct itself."""
    try:
        p = build_parser()
        if falken_app(p, [a for a in argv if a != "--json"]):
            return None  # the application itself says what is wrong with its arguments
        p.parse_args([a for a in argv if a != "--json"])
        return None
    except UsageError as e:
        return str(e)
    except SystemExit:  # --help and the like
        return "help requested"


def help_for(words, limit=1500):
    """A command's own help, for the assistant ('screen record --help', or a mistyped command): its usage
    line, its subcommands and its options, each with the parser's help. The fixed prompt names the
    commands; their options and the words of each are read here, only when used (9 Dec 2026: the prompt
    was over its limit). None when the first word is not a command of osyr's own."""
    p = build_parser()
    words = [w for w in words if w not in ("--json", "--help", "-h")]
    if not words or words[0] not in p.spaces:
        return None
    about = None
    for w in words:
        subs = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
        if w.startswith("-") or not subs or w not in subs[0].choices:
            break
        p = subs[0].choices[w]
        about = next((c.help for c in subs[0]._choices_actions if c.dest == w), None)
    # (--confirm and --elevated are never the assistant's to write: osyr-chat refuses them; not shown)
    usage = re.sub(r" \[--(?:confirm|elevated)(?: [A-Z_]+)?\]", "", " ".join(p.format_usage().split()))
    lines = [usage.replace("usage: ", "Usage: ", 1).replace(" [-h]", "")]
    lines += [" ".join(t.split()) for t in (about, p.description) if t and t != argparse.SUPPRESS]
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            lines += [f"- {c.dest}: {c.help}" if c.help else f"- {c.dest}" for c in a._choices_actions
                      if c.help != argparse.SUPPRESS]
        elif (a.option_strings and a.help not in (argparse.SUPPRESS, None) and a.dest != "help"
              and not {"--confirm", "--elevated"} & set(a.option_strings)):
            lines.append(f"{'/'.join(a.option_strings)}: {a.help}")
        elif not a.option_strings and a.help not in (argparse.SUPPRESS, None):
            lines.append(f"{a.dest}: {a.help}")
    text = "\n".join(lines).replace("%(default)s", "")
    return text if len(text) <= limit else text[:limit] + " ..."


def command_words(p, words):
    """The command's own words ("box install"), read from the parser: only names of its
    subcommands, never an argument (a program's name, a text, an address)."""
    out = []
    for w in words:
        if w.startswith("-"):
            continue
        subs = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
        if not subs or w not in subs[0].choices or len(out) == 4:
            break
        out.append(w)
        p = subs[0].choices[w]
    return " ".join(out) or "?"


def traced_tool(p, words, application, result, crashed=False):
    """The tool's name in tools.log: osyr's command words, or an application and its capability
    (the capability only when the application knew it: an unknown word may be the person's).
    When the application is broken (APP_BROKEN, APP_ERROR, a crash, Ctrl+C) its capability list was
    never read, so only the words every application has (GENERIC_CAPS) are kept; any other is '?'."""
    if not application:
        return command_words(p, words)
    cap = words[1] if len(words) > 1 else "help"
    if not re.fullmatch(trace.WORD, cap):
        return application
    if result is None or crashed or result.code in ("USAGE", "APP_BROKEN", "APP_ERROR"):
        return f"{application} {cap}" if cap in GENERIC_CAPS else f"{application} ?"
    return f"{application} {cap}"


GENERIC_CAPS = ("help", "undo", "hide", "account")  # known without asking the application


def main(argv=None):
    p = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv  # valid in any position: osyr net status --json
    words = [a for a in argv if a != "--json"]
    start = time.monotonic()
    try:
        application = falken_app(p, words)
        args = None if application else p.parse_args(words)
    except UsageError as e:
        trace.record(command_words(p, words), "fail", "USAGE", time.monotonic() - start)
        return fail("USAGE", "Run: osyr --help", {"error": str(e)}, text=str(e)).emit(as_json)
    crashed = None
    try:
        if application:
            result = falkencli.run(application, words[1:], as_json)
        else:
            args.json = as_json
            result = args.func(args)
    except KeyboardInterrupt:
        trace.record(traced_tool(p, words, application, None), "interrupted", None, time.monotonic() - start)
        print()
        return 130
    except Exception as e:  # the JSON contract holds even if something fails
        crashed = trace.crash(e)
        result = fail("INTERNAL_ERROR", "A fault in OSYR itself, not something to try again. " + REPORT,
                      {"error": f"{type(e).__name__}: {e}"})
    # Every command leaves a trace (tools.log, sent by osyr-diag): its words, its result code,
    # how long it took and, when it crashed, where (never its arguments or what it answered); a command may
    # add counts and fixed words of its own (Result.trace: osyr a11y read's source and characters, never the text)
    tool = traced_tool(p, words, application, result, bool(crashed))
    if tool == "clipboard record" and result.ok and not crashed:
        pass  # every copy runs it: only a failure is a trace (and what was skipped is never counted one by one)
    else:
        trace.record(tool, "crash" if crashed else "ok" if result.ok else "fail", result.code,
                     time.monotonic() - start, crashed or getattr(result, "trace", None))
    return result.emit(as_json)


if __name__ == "__main__":
    sys.exit(main())
