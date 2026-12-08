"""What the agent's core needs from whoever shows the chat: the terminal of the laptop (osyr-chat) or
the phone's screen. The core never prints and never reads a key itself; every line it says and every
question it asks goes through one of these.

Every string the core gives to say, text, ask and ask_yes can carry text the model wrote or that came
from outside (a note's title, a mail's subject, a web page, the name of a wifi network): clean() it before
it is drawn. On a terminal a control character can move the cursor or erase a line, and a direction mark
can show one command and run another; on a screen, an invisible or reversed text can mislead the same way.

A UI that speaks the answer and listens while it does (the laptop's conversation mode, osyr/talk.py; a
phone's own speech later) does it through the voice methods at the end of UI: the core never speaks and
never listens itself. What it hears is the person's request only as far as turn(heard=True) says.
"""
import contextlib
import unicodedata

# What is shown comes in part from outside: the characters that move the cursor, erase lines or turn the
# writing direction would let it show one command and run another. None of them is shown; each is a mark.
# A line break and a tab stay.
MARK = "\ufffd"


def clean(text):
    """The text without characters that drive a terminal or hide what is written (control, direction,
    invisible). osyr-chat cleans everything it writes with it; a UI on another screen does the same."""
    out = []
    for c in str(text):
        if c in "\n\t":
            out.append(c)
            continue
        kind = unicodedata.category(c)
        if kind in ("Cc", "Zl", "Zp") or (kind == "Cf" and c != "\u200d"):  # (U+200D joins emoji)
            out.append(MARK if kind != "Cf" else "")
        else:
            out.append(c)
    return "".join(out)


class Bold:
    """The '**words**' of an answer as it streams in, for a terminal: bold where it can show it, the stars taken
    out where it cannot (demo of 8 Dec 2026: the chat showed '**General:** El País, ...' as it was written). A pair
    of stars split between two pieces is waited for; bold never runs past the end of a line, nor of the answer.
    A single star stays as it is ('5 * 3', a list's '* item')."""

    def __init__(self, on="\033[1m", off="\033[22m"):
        self.on_mark, self.off_mark = on, off
        self.on, self.held = False, ""

    def feed(self, piece):
        text, self.held = self.held + str(piece), ""
        out, i = [], 0
        while i < len(text):
            if text.startswith("**", i):
                out.append(self.off_mark if self.on else self.on_mark)
                self.on = not self.on
                i += 2
                continue
            if text[i] == "*" and i == len(text) - 1:
                self.held = "*"   # (perhaps the first of two: the next piece says)
                break
            if text[i] == "\n" and self.on:
                out.append(self.off_mark)
                self.on = False
            out.append(text[i])
            i += 1
        return "".join(out)

    def end(self):
        """What is still owed when the answer ends: a star held back, the end of a bold left open."""
        out = self.held + (self.off_mark if self.on else "")
        self.on, self.held = False, ""
        return out


class BargeIn(Exception):
    """The person spoke over the answer (a UI that listens): UI.text raises it, and the answer stops
    where it is. What was written stays; a tool call it was writing does not run."""


class UI:
    """The default: nobody to ask. Every question is answered "no" (nothing that asks runs) and
    nothing is shown. A program that shows the chat subclasses it.

    DIM, RESET  marks around the chat's own lines (the terminal: dim text; elsewhere nothing)
    say(line)   a line of the chat's own: what runs ('[osyr notes add]'), what was refused, what changed
    text(piece) the model's answer, as it arrives (a piece may be a word; "\\n" ends the answer)
    ask(question, always=None) -> (answer, said)
                answer is "yes", "always" or "no"; said is what the person wrote instead of an answer
                (what to do instead), for the model, or "". 'always' is the saved-permission rule the
                question offers (osyr/shell.py), or None: "always" is an answer only when it is
                given, and the UI keeps the rule itself (osyr.shell.add(always)) before answering it.
    ask_yes(question) -> bool
                a question that has no "always" (deleting, sending, what came from outside)
    interactive() -> bool
                is someone there to ask now? (a question that can wait is not asked otherwise)
    event(kind, **data)
                what happened, for a screen that draws more than lines ('tool', 'result', 'answer');
                the default ignores it

    The voice (a UI that says the answer as it is written and listens while it does; the default
    neither speaks nor listens):
    turn_starts(heard), turn_ends()
                a turn begins (heard: its words came from a microphone that hears the room) and ends
    request_starts()
                a request to the model begins (one turn makes several; a retried one too): what was
                half said of the one before is dropped
    text(piece) may raise BargeIn: the person spoke over the answer
    text_ends(written)
                the answer of one request is complete (written: it had text): the rest is said; the
                default ends it with text("\n"). Not called when the answer was spoken over
    interrupted() -> bool
                did the person speak while the tools ran? The turn then ends before its next request
    working()   a context around each tool call ("one moment" when it is slow)
    """

    DIM = ""
    RESET = ""

    def say(self, line):
        pass

    def text(self, piece):
        pass

    def ask(self, question, always=None):
        return "no", ""

    def ask_yes(self, question):
        return False

    def interactive(self):
        return False

    def event(self, kind, **data):
        pass

    def turn_starts(self, heard=False):
        pass

    def turn_ends(self):
        pass

    def request_starts(self):
        pass

    def text_ends(self, written):
        if written:
            self.text("\n")

    def interrupted(self):
        return False

    def working(self):
        return contextlib.nullcontext()
