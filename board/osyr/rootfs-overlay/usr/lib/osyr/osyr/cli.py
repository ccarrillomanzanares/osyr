"""Entry point of `osyr`: dispatches to the spaces (net, ui...)."""
import argparse
import sys

from . import ai, app, audio, backup, box, bt, disk, doc, falkencli, files, memory, net, remind, sys as osyr_sys, ui, update, web
from .result import REPORT, fail
from .sync import cli as sync_cli


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def build_parser():
    p = Parser(prog="osyr", description="OSYR system command line")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="space", required=True)
    for space in (ai, app, audio, backup, box, bt, disk, doc, files, memory, net, remind, sync_cli, osyr_sys, ui,
                  update, web):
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


def main(argv=None):
    p = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv  # valid in any position: osyr net status --json
    words = [a for a in argv if a != "--json"]
    try:
        application = falken_app(p, words)
        args = None if application else p.parse_args(words)
    except UsageError as e:
        return fail("USAGE", "Run: osyr --help", {"error": str(e)}, text=str(e)).emit(as_json)
    try:
        if application:
            result = falkencli.run(application, words[1:], as_json)
        else:
            args.json = as_json
            result = args.func(args)
    except KeyboardInterrupt:
        print()
        return 130
    except Exception as e:  # the JSON contract holds even if something fails
        result = fail("INTERNAL_ERROR", "A fault in OSYR itself, not something to try again. " + REPORT,
                      {"error": f"{type(e).__name__}: {e}"})
    return result.emit(as_json)


if __name__ == "__main__":
    sys.exit(main())
