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
    """The '**words**' of an answer as it streams in, in bold on a terminal (demo of 8 Dec 2026: the chat showed
    '**General:** El País, ...' as written). Only a pair that is Markdown's: '**' opens before a non-space and not
    after a word character, closes after a non-space and before a non-word character or the end of the line, on the
    same line. Code is left exactly as written: inside ``` fences (the fence is remembered from piece to piece) and
    `backticks`, so 'def f(*args, **kwargs)', '2**10' and 'a ** b' stay as they are; so does a pair that is never
    closed. The bold is written with its end in one go, so it is never left on: only the text after an opening
    '**' waits (until its line ends or MAX_WAIT characters), and a few stars or backticks at the end of a piece."""
    MAX_WAIT = 400

    def __init__(self, on="\033[1m", off="\033[22m"):
        self.on_mark, self.off_mark = on, off
        self.fence = self.tick = False
        self.buf, self.prev = "", "\n"

    def feed(self, piece):
        self.buf += str(piece)
        return self._run(final=False)

    def end(self):
        """The rest, as written, when the answer ends."""
        out = self._run(final=True)
        self.tick, self.prev = False, "\n"
        return out

    def drop(self):
        """An answer cut short (spoken over, Ctrl+C, a line of the chat's own in between): what waits is dropped,
        never written later in the wrong place."""
        self.buf, self.tick, self.prev = "", False, "\n"

    def _closing(self, i, final):
        """Where the '**' that closes the one at i is (its index), -1 if there is none, None to wait for more."""
        b, j = self.buf, i + 2
        while j < len(b):
            c = b[j]
            if c in "\n`":
                return -1
            if b.startswith("**", j) and j > i + 2 and not b[j - 1].isspace():
                if j + 2 >= len(b):
                    return j if final else None
                after = b[j + 2]
                if after != "*" and not (after.isalnum() or after == "_"):
                    return j
            j += 1
        if final or j - i > self.MAX_WAIT:
            return -1
        return None

    def _run(self, final):
        b, out, i = self.buf, [], 0
        while i < len(b):
            c = b[i]
            if c == "`":
                k = i
                while k < len(b) and b[k] == "`":
                    k += 1
                if k == len(b) and not final:
                    break                          # (perhaps a fence still coming)
                if k - i >= 3:
                    self.fence = not self.fence
                elif not self.fence:
                    self.tick = not self.tick
                out.append(b[i:k])
                self.prev, i = "`", k
                continue
            if self.fence or self.tick:
                if c == "\n":
                    self.tick = False
                out.append(c)
                self.prev, i = c, i + 1
                continue
            if b.startswith("**", i):
                if i + 2 >= len(b) and not final:
                    break
                nxt = b[i + 2] if i + 2 < len(b) else " "
                if nxt.isspace() or nxt == "*" or self.prev.isalnum() or self.prev == "_":
                    out.append("**")
                    self.prev, i = "*", i + 2
                    continue
                j = self._closing(i, final)
                if j is None:
                    break                          # (the text after it waits)
                if j < 0:
                    out.append("**")
                    self.prev, i = "*", i + 2
                    continue
                out.append(self.on_mark + b[i + 2:j] + self.off_mark)
                self.prev, i = "*", j + 2
                continue
            if c == "*" and i + 1 == len(b) and not final:
                break                              # (perhaps the first of two)
            out.append(c)
            self.prev, i = c, i + 1
        self.buf = b[i:]
        return "".join(out)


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
    ask_send(question) -> "yes", "site" or "no"
                after a fill of the password vault: send what the browser answered to the remote model?
                question: {"provider", "site" (or None), "via" (another application, or None), "offer_site"
                (a third answer, yes for this site until the vault locks, may be offered), "text"}. The default
                asks question["text"] with ask_yes; the laptop's chat asks in a window of its own
                (passwords/sendask.py)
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
    reading(info), progress(info), tool_starts(name)
                what is happening during a turn, for a status line (the default shows nothing)
    answer_arrives()
                the server has started answering the request (until then it was reading the prompt: words
                heard then wait for the answer, they do not stop it)
    notice(line, lang)
                the first word is slow to come (the server is reading): shown, and said in conversation mode;
                the default shows it as one of the chat's lines
    interrupted() -> bool
                did the person speak while the tools ran? The turn then ends before its next request
    working()   a context around each tool call ("one moment" when it is slow)

    Where the person is (the laptop, docs/VOICE-ANYWHERE.md 8): a UI decides itself where ask, ask_yes and ask_send
    are answered. The laptop's chat asks in its terminal while its window has the focus, and otherwise in the floating
    prompt (one random letter per choice, pressed alone; never a yes by voice, typed text, a page or a tool result),
    and mirrors say, text and notice there while it is open. Nothing new is asked of other UIs: turn(front=, away=)
    are the agent's (Session.front, Session.away), not the UI's.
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

    def ask_send(self, question):
        return "yes" if self.ask_yes(question["text"]) else "no"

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

    def answer_arrives(self):
        pass

    def reading(self, info):
        """A request went to the model: info = {unread (tokens it may have to read, or None), tps (the speed
        measured on that server, or None), first (the chat's first request), lang}."""

    def progress(self, info):
        """What the server has read so far (llama.cpp's prompt_progress: total, cache, processed, time_ms)."""

    def tool_starts(self, name):
        """A tool call starts: the application's name (notes, mail...), or the tool's."""

    def notice(self, line, lang=None):
        self.say(f"{getattr(self, 'DIM', '')}[{line}]{getattr(self, 'RESET', '')}")

    def still_waiting(self, line, lang=None):
        """A remote provider has not answered for a while ("Still waiting for X... 10 s so far."): always shown."""
        self.notice(line, lang)

    def interrupted(self):
        return False

    def working(self):
        return contextlib.nullcontext()
