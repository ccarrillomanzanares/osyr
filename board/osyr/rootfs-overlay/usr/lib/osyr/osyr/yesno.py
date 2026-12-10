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
