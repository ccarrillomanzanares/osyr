"""OSYR — a yes or a no typed in answer to a question ([y/N], [Y/n]), in the seven languages OSYR serves.

Every question of OSYR's commands and of the chat reads its answer here (10 Dec 2026: "oui", "ja", "sì" and "sim"
were taken as a no; osyr-diag, a shell script, has the same words in its case patterns and tests/yesno_cases.py
checks they agree).
"""

YES = ("y", "yes", "s", "si", "sí", "sì", "o", "oui", "j", "ja", "sim")
NO = ("n", "no", "non", "nein", "não", "nao")
ALWAYS = ("a", "always", "siempre", "toujours", "sempre", "immer")


def word(answer):
    if isinstance(answer, (bytes, bytearray)):
        answer = bytes(answer).decode("utf-8", "replace")
    return str(answer or "").strip().lower().rstrip(".!")


def yes(answer, default=False):
    """True for a yes in any of the seven languages; an empty answer is the question's default ([Y/n]: True)."""
    w = word(answer)
    return default if w == "" else w in YES


def no(answer, default=False):
    """True for a no in any of the seven languages; an empty answer is the default."""
    w = word(answer)
    return default if w == "" else w in NO


def always(answer):
    return word(answer) in ALWAYS


def typed(prompt="", stuck=""):
    """The answer to a question of an `osyr` command, instead of input(): only what is typed after the question is on
    the screen. What was typed or pasted before is dropped (editkeys.fresh; `stuck` when keys do not stop coming: "",
    a no where the default is no; a [Y/n] gives stuck="n"), and
    a paste at the question does not answer it by its own line break: it waits for Enter (readline asks the terminal
    to mark pastes). Without a terminal it is input()."""
    import os
    import sys
    from . import editkeys
    if not editkeys.fresh():
        print(f"{prompt}\n[keys kept coming before the question: taken as a no]", file=sys.stderr)
        return stuck
    if "readline" not in sys.modules:
        was = os.environ.get("INPUTRC")
        os.environ["INPUTRC"] = "/etc/osyr/inputrc"   # (never the home's: tests/inputrc_cases.py)
        try:
            import readline  # (input() uses it from here on)
            editkeys.mark_pastes(readline)
        except ImportError:
            pass
        finally:   # (a program this command starts keeps the person's own)
            os.environ.pop("INPUTRC") if was is None else os.environ.__setitem__("INPUTRC", was)
    with editkeys.no_suspend():
        return input(prompt)
