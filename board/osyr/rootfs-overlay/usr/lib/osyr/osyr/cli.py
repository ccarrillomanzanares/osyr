"""Entry point of `osyr`: dispatches to the spaces (net, ui...)."""
import argparse
import contextlib
import errno
import io
import os
import re
import sys
import time
import traceback

from . import trace
from . import a11y, ai, app, audio, backup, box, brief, bt, camera, clipboard, disk, doc, falkencli, files, meeting, memory, net, pdfform, printing, release, remind, routine, \
    scan, schedule, screen, secstatus, share, sys as osyr_sys, translate, ui, update, version
from .result import FILE_ERRNOS, REPORT, fail, why_not
from .passwords import cli as passwords_cli
from .sync import cli as sync_cli
from .call import cli as call_cli
import importlib
import importlib.util
# `osyr people` (multi-user, v0.60.0): lib/people.py has register(subparsers). Only a missing file is skipped: an error
# inside the module must show.
people = importlib.import_module(__package__ + ".people") if importlib.util.find_spec(__package__ + ".people") else None


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    usage_hint = None   # what to say after the error when the words are the usual mistake (set by the command's register)

    def error(self, message):
        raise UsageError(f"{self.prog}: {message}" + (f". {self.usage_hint}" if self.usage_hint else ""))


def build_parser():
    p = Parser(prog="osyr", description="OSYR system command line")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="space", required=True)
    for space in (a11y, ai, app, audio, backup, box, brief, bt, call_cli, camera, clipboard, disk, doc, files, meeting, memory, net,
                  passwords_cli, pdfform, printing, release, remind, routine, scan, schedule, screen, secstatus, share, sync_cli, osyr_sys, translate, ui, update, version):
        space.register(sub)
    if people is not None:
        people.register(sub)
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


def _for_assistant(p, message):
    """A usage error without the maintainer's commands in its list of choices (argparse lists every command)."""
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            for c in a._choices_actions:
                if str(c.help or "").startswith(MAINTAINER):
                    name = re.escape(c.dest)
                    message = re.sub(rf", maybe you meant '?{name}'?\?", "", message)
                    message = re.sub(rf"'?\b{name}\b'?, |, '?\b{name}\b'?(?=\))", "", message)
    return message


def validate(argv):
    """None if the command exists and its arguments are valid; otherwise, the error.
    The agent uses it before asking for confirmation: nobody is asked about
    commands that do not exist, and the model gets the error to correct itself."""
    try:
        p = build_parser()
        if falken_app(p, [a for a in argv if a != "--json"]):
            return None  # the application itself says what is wrong with its arguments
        # (argparse prints its help and errors itself: never on the chat's screen)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            p.parse_args([a for a in argv if a != "--json"])
        return None
    except UsageError as e:
        return _for_assistant(p, str(e))
    except SystemExit:  # --help and the like
        return "help requested"


# Never shown to the assistant in a command's help: options that carry or skip a secret or a question
# (a password, a key, a token; --insecure, --yes) and the steps the system runs by itself at boot
HIDDEN_OPTION = re.compile(r"password|key|secret|token|insecure|yes|confirm|elevated")
HIDDEN_STEP = ("(at boot)", "(emergency", "(desktop start)")
# The maintainer's own commands: listed for a person (osyr --help, completion), never in the help the assistant reads
MAINTAINER = "(maintainer)"


def _hidden_step(help_text):
    return help_text == argparse.SUPPRESS or str(help_text or "").startswith(HIDDEN_STEP)


def _not_for_assistant(help_text):
    return _hidden_step(help_text) or str(help_text or "").startswith(MAINTAINER)


def _walk(words):
    """The parser the command's leading words reach, its own help, and how many words were its names."""
    p, about, n = build_parser(), None, 0
    for w in words:
        subs = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
        if w.startswith("-") or not subs or w not in subs[0].choices:
            break
        helped = next((c.help for c in subs[0]._choices_actions if c.dest == w), None)
        if _not_for_assistant(helped):
            break
        p, about, n = subs[0].choices[w], helped, n + 1
    return p, about, n


def help_request(words):
    """Is this command a request for help ('screen record --help', a bare '--help')? Only when every word
    before -h or --help is the name of a command or subcommand: in 'box run du -h x' the -h is du's."""
    words = [w for w in words if w != "--json"]
    at = next((i for i, w in enumerate(words) if w in ("-h", "--help")), None)
    if at is None:
        return False
    return _walk(words[:at])[2] == at


def help_for(words, limit=1500):
    """A command's own help, for the assistant ('screen record --help', or a mistyped command): its usage
    line, its subcommands and its options, each with the parser's help. The fixed prompt names the
    commands; their options and the words of each are read here, only when used (9 Dec 2026: the prompt
    was over its limit). With no words, the list of commands. None when the first word is not a command
    of osyr's own. Options that carry a secret or skip a question, and the steps run at boot, are left out."""
    words = [w for w in words if w not in ("--json", "--help", "-h")]
    if words and words[0] not in build_parser().spaces:
        return None
    p, about, _ = _walk(words)
    for a in p._actions:  # (a fresh parser each time: hiding changes nothing anyone else sees)
        if a.option_strings and any(HIDDEN_OPTION.search(o) for o in a.option_strings):
            a.help = argparse.SUPPRESS
    usage = " ".join(p.format_usage().split()).replace("usage: ", "Usage: ", 1).replace(" [-h]", "")
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            hidden = {c.dest for c in a._choices_actions if _not_for_assistant(c.help)}
            shown = [name for name in a.choices if name not in hidden]
            if hidden:
                usage = re.sub(r"\{[^{}]*\}", lambda m: "{" + ",".join(shown) + "}"
                               if set(m.group(0)[1:-1].split(",")) >= hidden else m.group(0), usage)
    lines = [usage]
    lines += [" ".join(t.split()) for t in (about, p.description) if t and t != argparse.SUPPRESS]
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            lines += [f"- {c.dest}: {c.help}" if c.help else f"- {c.dest}" for c in a._choices_actions
                      if not _not_for_assistant(c.help)]
        elif a.option_strings and a.help not in (argparse.SUPPRESS, None) and a.dest != "help":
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

# An OSError that fell through a command is the person's FILE_ERROR only when it is about the person's own files.
# These errors are always about the disk or the rights where the file is (when it names a file that is not a program
# being started)...
DISK_ERRNOS = frozenset({errno.EROFS, errno.ENOSPC, errno.EDQUOT, errno.EACCES, errno.EPERM, errno.EIO, errno.ENODEV})
# ...and these (no such file, not a folder, a link that goes nowhere, a folder...) only for a full path outside OSYR's
# own places: a missing file under /usr/share/osyr or in ~/.config/osyr is a fault in OSYR itself
SYSTEM_PLACES = ("/usr", "/etc", "/proc", "/sys", "/run")


def _osyr_places():
    home = os.path.expanduser("~")
    return (os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "osyr"),
            os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state"), "osyr"),
            os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "osyr"),
            os.path.join(home, ".config", "osyr"), os.path.join(home, ".local", "state", "osyr"),
            os.path.join(home, ".local", "share", "osyr"))


def _starting_a_program(e):
    """The error came from starting a program (subprocess, os.exec*): its filename is the program, OSYR's to have."""
    for fs in traceback.extract_tb(e.__traceback__):
        if os.path.basename(fs.filename) in ("subprocess.py", "os.py") and (
                fs.name in ("_execute_child", "_fork_exec") or fs.name.startswith(("exec", "_exec", "spawn", "_spawn"))):
            return True
    return False


def persons_file_error(e):
    """True when an OSError that no command caught is about the person's own file or folder (FILE_ERROR, with the
    reason in plain words); False for a fault in OSYR itself (INTERNAL_ERROR): a program that is missing or cannot be
    started, a missing file of OSYR's own (/usr, /etc, /run, ~/.config/osyr...), an error with no file named."""
    code, name = getattr(e, "errno", None), getattr(e, "filename", None)
    if code not in FILE_ERRNOS or isinstance(name, (int, bool)) or not name:
        return False
    try:
        name = os.fsdecode(name)
    except (TypeError, ValueError):
        return False
    if _starting_a_program(e):
        return False
    if code in DISK_ERRNOS:
        return True
    if not name.startswith("/"):
        return False
    path = os.path.normpath(name)
    inside = lambda top: path == top or path.startswith(top.rstrip("/") + "/")  # noqa: E731
    return not any(inside(top) for top in SYSTEM_PLACES + _osyr_places())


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
        said = _for_assistant(p, str(e)) if os.environ.get("OSYR_CHAT_SESSION") else str(e)
        return fail("USAGE", "Run: osyr --help", {"error": said}, text=said).emit(as_json)
    crashed = None
    try:
        if application:
            result = falkencli.run(application, words[1:], as_json)
            if application == "notes" and words[1:2] == ["delete"] and result.ok:
                said = meeting.note_deleted((result.data or {}).get("note") or result.data)
                if said:  # a meeting's note: its recording is still there (asked about, never deleted with it)
                    result.hint = ((result.hint or "") + " " + said).strip()
        else:
            args.json = as_json
            result = args.func(args)
    except KeyboardInterrupt:
        trace.record(traced_tool(p, words, application, None), "interrupted", None, time.monotonic() - start)
        print()
        return 130
    except OSError as e:
        if persons_file_error(e):
            # a file or folder that cannot be used (read-only disk, no permission, full disk...): the person's
            # problem, not a fault in OSYR; a command that knows better has already said so itself. The place is
            # still traced as a crash (tools.log), so that a command that should have caught it is found.
            crashed = trace.crash(e)
            result = fail("FILE_ERROR", f"{e.filename}: {why_not(e)}.", {"file": str(e.filename), "reason": why_not(e)})
        else:
            crashed = trace.crash(e)
            result = fail("INTERNAL_ERROR", "A fault in OSYR itself, not something to try again. " + REPORT,
                          {"error": f"{type(e).__name__}: {e}"})
    except Exception as e:  # the JSON contract holds even if something fails
        crashed = trace.crash(e)
        result = fail("INTERNAL_ERROR", "A fault in OSYR itself, not something to try again. " + REPORT,
                      {"error": f"{type(e).__name__}: {e}"})
    # Every command leaves a trace (tools.log, sent by osyr-diag): its words, its result code,
    # how long it took and, when it crashed, where (never its arguments or what it answered); a command may
    # add counts and fixed words of its own (Result.trace: osyr a11y read's source and characters, never the text)
    tool = traced_tool(p, words, application, result, bool(crashed))
    if (tool == "clipboard record" or getattr(result, "quiet", False)) and result.ok and not crashed:
        pass  # every copy runs it: only a failure is a trace (and what was skipped is never counted one by one)
    else:
        trace.record(tool, "crash" if crashed else "ok" if result.ok else "fail", result.code,
                     time.monotonic() - start, crashed or getattr(result, "trace", None))
    return result.emit(as_json)


if __name__ == "__main__":
    sys.exit(main())
