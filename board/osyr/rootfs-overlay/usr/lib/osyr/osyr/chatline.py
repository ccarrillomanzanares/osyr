"""The chat's input line and status line while a turn runs (osyr-chat; rule of 8 Dec 2026: the person must always
be able to type or speak, also while the assistant reads, thinks or runs tools, and always see what is happening).

    Queue       what was typed, heard (conversation mode) or dictated (push to talk) during a turn: answered right
                after it, a run of lines of the same kind joined into one message. Traced as counts, never words.
    TypeAhead   the keyboard during a turn: a thread reads it (the terminal without echo and without line mode;
                Ctrl+C still interrupts), keeps the line being written and hands each finished line over. A pasted
                text is never sent by its own line breaks (they become spaces): it waits for the person's Enter. It
                stops reading while something else needs the terminal (a question, a password, the shell).
    StatusLine  one line under the chat that says what is happening ("Leyendo las instrucciones 47%, unos 6 min",
                "Usando Notas...", "Escribiendo...", "En cola: 2"), redrawn in place. It wraps sys.stdout during the
                turn: whatever the chat prints goes above it. Cleared when the answer's text starts.

Only on a real terminal (stdin and stdout a tty, TERM not "dumb": the bench drives the chat through a dumb pty)
and unless OSYR_TYPEAHEAD=0. Standard library only.
"""
import codecs
import contextlib
import os
import select
import signal
import shutil
import sys
import threading
import time

from . import editkeys

try:
    import termios
except ImportError:  # (not on every system the library is imported on)
    termios = None

WORDS = {
    "es": {"reading": "Leyendo las instrucciones", "reading_more": "Leyendo", "using": "Usando {app}…",
           "writing": "Escribiendo…", "queued": "En cola: {n}", "left": "unos {n} min", "under": "menos de un minuto",
           "typed": "escribe y Enter: se envía después"},
    "en": {"reading": "Reading the instructions", "reading_more": "Reading", "using": "Using {app}…",
           "writing": "Writing…", "queued": "Queued: {n}", "left": "about {n} min", "under": "under a minute",
           "typed": "type and Enter: sent afterwards"},
    "fr": {"reading": "Lecture des instructions", "reading_more": "Lecture", "using": "J'utilise {app}…",
           "writing": "J'écris…", "queued": "En attente : {n}", "left": "environ {n} min", "under": "moins d'une minute",
           "typed": "tape et Entrée : envoyé ensuite"},
    "ca": {"reading": "Llegint les instruccions", "reading_more": "Llegint", "using": "Fent servir {app}…",
           "writing": "Escrivint…", "queued": "A la cua: {n}", "left": "uns {n} min", "under": "menys d'un minut",
           "typed": "escriu i Retorn: s'envia després"},
    "de": {"reading": "Lese die Anweisungen", "reading_more": "Lese", "using": "Nutze {app}…",
           "writing": "Schreibe…", "queued": "Wartet: {n}", "left": "etwa {n} Min.", "under": "unter einer Minute",
           "typed": "tippen und Enter: wird danach gesendet"},
    "it": {"reading": "Leggo le istruzioni", "reading_more": "Leggo", "using": "Uso {app}…",
           "writing": "Scrivo…", "queued": "In coda: {n}", "left": "circa {n} min", "under": "meno di un minuto",
           "typed": "scrivi e Invio: si invia dopo"},
    "pt": {"reading": "A ler as instruções", "reading_more": "A ler", "using": "A usar {app}…",
           "writing": "A escrever…", "queued": "Em fila: {n}", "left": "cerca de {n} min", "under": "menos de um minuto",
           "typed": "escreve e Enter: é enviado depois"},
}
# The applications' names as the status line says them (the tool's own name otherwise)
APP_NAMES = {"es": {"notes": "Notas", "agenda": "Agenda", "music": "Música", "photos": "Fotos", "mail": "Correo",
                    "news": "Noticias", "browser": "el navegador", "documents": "Documentos", "sheets": "Hojas",
                    "slides": "Presentaciones", "shell": "la terminal", "osyr": "el sistema", "look": "la pantalla"},
             "en": {"notes": "Notes", "agenda": "Agenda", "music": "Music", "photos": "Photos", "mail": "Mail",
                    "news": "News", "browser": "the browser", "documents": "Documents", "sheets": "Sheets",
                    "slides": "Slides", "shell": "the shell", "osyr": "the system", "look": "the screen"},
             "fr": {"notes": "Notes", "agenda": "Agenda", "music": "Musique", "photos": "Photos", "mail": "Courrier",
                    "news": "Actualités", "browser": "le navigateur", "documents": "Documents", "sheets": "Tableur",
                    "slides": "Présentations", "shell": "le terminal", "osyr": "le système", "look": "l'écran"},
             "ca": {"notes": "Notes", "agenda": "Agenda", "music": "Música", "photos": "Fotos", "mail": "Correu",
                    "news": "Notícies", "browser": "el navegador", "documents": "Documents", "sheets": "Fulls",
                    "slides": "Presentacions", "shell": "el terminal", "osyr": "el sistema", "look": "la pantalla"},
             "de": {"notes": "Notizen", "agenda": "Kalender", "music": "Musik", "photos": "Fotos", "mail": "Mail",
                    "news": "Nachrichten", "browser": "den Browser", "documents": "Dokumente", "sheets": "Tabellen",
                    "slides": "Präsentationen", "shell": "das Terminal", "osyr": "das System", "look": "den Bildschirm"},
             "it": {"notes": "Note", "agenda": "Agenda", "music": "Musica", "photos": "Foto", "mail": "Posta",
                    "news": "Notizie", "browser": "il browser", "documents": "Documenti", "sheets": "Fogli",
                    "slides": "Presentazioni", "shell": "il terminale", "osyr": "il sistema", "look": "lo schermo"},
             "pt": {"notes": "Notas", "agenda": "Agenda", "music": "Música", "photos": "Fotos", "mail": "Correio",
                    "news": "Notícias", "browser": "o navegador", "documents": "Documentos", "sheets": "Folhas",
                    "slides": "Apresentações", "shell": "o terminal", "osyr": "o sistema", "look": "o ecrã"}}


def enabled(stdin=None, stdout=None, env=None):
    """Type-ahead and the status line: a real terminal only."""
    env = os.environ if env is None else env
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        tty = stdin.isatty() and stdout.isatty()
    except (AttributeError, ValueError):
        tty = False
    return bool(tty and termios is not None and env.get("TERM", "dumb") not in ("", "dumb")
                and env.get("OSYR_TYPEAHEAD", "1") != "0")


def status_text(lang, state, pct=None, left_s=None, app=None, queued=0, first=True):
    """The status line's words: what is happening, how long is left when it is known, what waits."""
    w = WORDS.get((lang or "en")[:2], WORDS["en"])
    parts = []
    if state == "reading":
        t = w["reading" if first else "reading_more"]
        if pct is not None:
            t += f" {max(0, min(99, int(pct)))}%"
        if left_s is not None:
            t += ", " + (w["under"] if left_s < 60 else w["left"].format(n=max(1, round(left_s / 60))))
        parts.append(t + ("" if pct is not None or left_s is not None else "…"))
    elif state == "using":
        names = APP_NAMES.get((lang or "en")[:2], APP_NAMES["en"])
        parts.append(w["using"].format(app=names.get(app, app or "?")))
    elif state == "writing":
        parts.append(w["writing"])
    if queued:
        parts.append(w["queued"].format(n=queued))
    return " · ".join(parts)


class Queue:
    """Messages that came during a turn, in order: (text, kind, lang, front), kind "typed", "heard", "voice" or
    "prompt" (the floating prompt: the person's typed words, never joined with the chat's own typed lines). front is
    the window in front frozen when that message started (osyr/front.py Snapshot, or None)."""

    def __init__(self, trace=None):
        self.items = []
        self.lock = threading.Lock()
        self.trace = trace or (lambda event, **kw: None)

    def __len__(self):
        return len(self.items)

    def add(self, text, kind="typed", lang=None, front=None):
        text = (text or "").strip()
        if not text:
            return len(self.items)
        with self.lock:
            self.items.append((text, kind, lang, front))
            n = len(self.items)
        self.trace("queue", what="queued", kind=kind, n=n)
        return n

    def clear(self, kind=None):
        with self.lock:
            self.items = [i for i in self.items if kind is not None and i[1] != kind]

    @staticmethod
    def alone(kind, text):
        """A chat command (a line starting with '/', typed in the chat or in the prompt) always goes alone."""
        return kind in ("typed", "prompt") and text.startswith("/")

    def take(self, front=False):
        """The next message: the oldest item and those of the same kind right after it, joined by line (a chat
        command goes alone). (text, kind, lang, count), or with front=True (text, kind, lang, count, front): the
        first item's front (when the request began). None when there is none."""
        with self.lock:
            if not self.items:
                return None
            text, kind, lang, *more = self.items.pop(0)
            snap = more[0] if more else None
            got = [text]
            if not self.alone(kind, text):
                while self.items and self.items[0][1] == kind and not self.alone(kind, self.items[0][0]):
                    got.append(self.items.pop(0)[0])
            left = len(self.items)
        if len(got) > 1:
            self.trace("queue", what="joined", kind=kind, n=len(got))
        self.trace("queue", what="sent", kind=kind, n=len(got), left=left)
        if front:
            return "\n".join(got), kind, lang, len(got), snap
        return "\n".join(got), kind, lang, len(got)


class StatusLine:
    """One line at the bottom while a turn runs. Use as sys.stdout (write, flush, fileno...): what the chat
    writes is put above the status line, which is drawn again after each finished line."""

    def __init__(self, real, dim="\033[2m", reset="\033[0m", width=None):
        self.real, self.dim, self.reset = real, dim, reset
        self.lock = threading.RLock()
        self.text = ""
        self.typed = ""
        self.hidden = True
        self.shown = False
        self.paused = False  # something else has the terminal (a question, a password, the shell): nothing drawn
        self.at_bol = True
        self.width = width

    # what sys.stdout must have
    def write(self, s):
        with self.lock:
            self._erase()
            n = self.real.write(s)
            if s:
                self.at_bol = s.endswith("\n")
            self._draw()
            return n

    def flush(self):
        with self.lock:
            self.real.flush()

    def __getattr__(self, name):  # fileno, isatty, encoding... (input() needs fileno to use readline)
        return getattr(self.real, name)

    # the status itself
    def set(self, text):
        with self.lock:
            self.text, self.hidden = text, False
            self._erase()
            self._draw()

    def type(self, typed):
        with self.lock:
            self.typed = typed
            self._erase()
            self._draw()

    def pause(self):
        """A question, a password or the shell has the terminal: nothing is drawn until resume()."""
        with self.lock:
            self._erase()
            self.paused = True
            self.real.flush()

    def resume(self):
        with self.lock:
            self.paused = False
            self._draw()

    def hide(self):
        """Away until set() again (what is being typed comes back after the next finished line)."""
        with self.lock:
            self._erase()
            self.hidden, self.text = True, ""
            self.real.flush()

    def line(self):
        """What is drawn: the status, then what is being typed."""
        t = self.text
        if self.typed:
            t = (t + " · " if t else "") + "> " + self.typed
        return t

    def _draw(self):
        if self.paused:
            return
        t = self.line()
        if (self.hidden and not self.typed) or not t or not self.at_bol:
            return
        cols = self.width or shutil.get_terminal_size((80, 24)).columns
        if len(t) > cols - 1:
            t = "…" + t[-(cols - 2):]
        self.real.write(self.dim + t + self.reset)
        self.real.flush()
        self.shown = True

    def _erase(self):
        if self.shown:
            self.real.write("\r\033[K")
            self.shown = False


class TypeAhead:
    """The keyboard during a turn. on_line(line) gets each line ended with Enter; on_change(buffer) the line being
    written. Only an Enter pressed by itself ends a line: a line break inside a paste (between the terminal's marks,
    or in a burst of characters no person types) is a space. Keys: letters, Backspace, Ctrl+U (the whole line), Ctrl+W (a word), Ctrl+Z and Ctrl+Y (undo, redo);
    escape sequences (arrows) are skipped. Ctrl+C is not read here: the terminal still makes it the interrupt."""

    BURST = 0.05   # seconds: several characters read at once are a paste (or a stall), and so is what follows this soon

    def __init__(self, on_line, on_change=None, fd=None):
        self.on_line, self.on_change = on_line, on_change or (lambda buf: None)
        self.fd = sys.stdin.fileno() if fd is None else fd
        self.buf = ""
        self.lock = threading.Lock()  # held while reading: paused() waits for it
        self.held = False
        self.running = False
        self.thread = None
        self.saved = None
        self.escape = None
        self.paste = editkeys.Paste()
        self.burst_at = 0.0
        self.history = editkeys.History()
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    @property
    def pasting(self):
        """Between the marks of a paste."""
        return self.paste.open

    def _late(self):
        """A paste whose end mark did not come in time is over: what comes now is typed."""
        if self.paste.expired():
            self.escape = None
            print(editkeys.PASTE_LATE, flush=True)

    def _raw(self):
        if termios is None:
            return
        try:
            self.saved = termios.tcgetattr(self.fd)
            attrs = termios.tcgetattr(self.fd)
            attrs[3] &= ~(termios.ICANON | termios.ECHO)  # (ISIG stays: Ctrl+C interrupts the turn as before)
            attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 1, 0
            attrs[6][termios.VSUSP] = b"\0"  # (Ctrl+Z is the undo here, not "suspend")
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        except (termios.error, OSError, ValueError):
            self.saved = None
        self._mark_pastes(True)

    def _mark_pastes(self, on):
        """The terminal says what is a paste (bracketed paste): on while this reads, off (as it was) afterwards."""
        if self.saved is not None:
            try:
                os.write(self.fd, b"\x1b[?2004h" if on else b"\x1b[?2004l")
            except OSError:   # (a terminal open only for reading: the burst rule is left)
                pass

    def _restore(self, marks=False):
        if self.saved is not None and termios is not None:
            if not marks:
                self._mark_pastes(False)
            try:
                termios.tcsetattr(self.fd, termios.TCSANOW, self.saved)
            except (termios.error, OSError, ValueError):
                pass

    def start(self, buf=""):
        self.buf, self.running, self.held = buf, True, False
        self._raw()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        if buf:
            self.on_change(buf)

    def stop(self):
        """Stops reading and gives back the terminal; returns the line left half written."""
        self.running = False
        if self.thread is not None:
            self.thread.join(1)
            self.thread = None
        with self.lock:
            lines = self._collect()
            self._restore()
        for line in lines:
            self.on_line(line)
        return self.buf

    @contextlib.contextmanager
    def paused(self):
        """Something else reads the terminal now (a question, a password, the shell): the terminal as it was.
        The line left half typed waits here and comes back afterwards: what was typed or pasted before a question
        never answers it (25 Dec 2026; it used to start the question's own line)."""
        if not self.running:
            yield
            return
        with self.lock:
            lines = self._collect()
            self.held = True
            self._restore()
            self.on_change("")
        try:
            for line in lines:
                self.on_line(line)
            yield
        finally:
            with self.lock:
                if self.running:
                    self._raw()
                self.held = False
                self.on_change(self.buf)

    def _collect(self, enter=True):
        """What is waiting, and the rest of a paste cut in the middle, into the line; the finished lines out. The lock
        is held and the terminal is still ours."""
        lines, pressed = [], []
        end = time.monotonic() + 2
        # Ctrl+C ends the wait for a paste at once, then does what it does where this was called from (nothing while a
        # turn is cleaned up, which holds it off)
        before = None
        if threading.current_thread() is threading.main_thread():
            before = signal.getsignal(signal.SIGINT)
            if before is not None:
                signal.signal(signal.SIGINT, lambda *_: pressed.append(1))
        try:
            while self.saved is not None and not pressed and (self.pasting or time.monotonic() < end):
                self._late()
                try:
                    wait = min(self.paste.left(), 0.1) if self.pasting else 0.03
                    if not select.select([self.fd], [], [], wait)[0]:
                        if self.pasting:
                            continue
                        break
                    data = os.read(self.fd, 1024)
                except (OSError, ValueError):
                    break
                if not data:
                    break
                lines += self.feed(data, enter)
        finally:
            if before is not None:
                signal.signal(signal.SIGINT, before)
        self.paste.end()
        self.escape = None
        if pressed and before is not None and before != signal.SIG_IGN:
            signal.raise_signal(signal.SIGINT)
        return lines

    def _loop(self):
        while self.running:
            try:
                ready, _, _ = select.select([self.fd], [], [], 0.1)
            except (OSError, ValueError):
                return
            if not ready:
                continue
            with self.lock:
                if self.held or not self.running:
                    time.sleep(0.02)
                    continue
                try:
                    data = os.read(self.fd, 1024)
                except OSError:
                    return
                if not data:
                    return
                lines = self.feed(data)
            for line in lines:
                self.on_line(line)

    def feed(self, data, enter=True):
        """Keys in (bytes, one read); the finished lines out. The line being written is in self.buf. enter=False: no
        line is finished, whatever comes."""
        done = []
        self._late()
        chars = self.decoder.decode(data)
        self.paste.last = time.monotonic()
        now = time.monotonic()
        alone = enter and len(chars) == 1 and now - self.burst_at >= self.BURST
        if len(chars) > 1:
            self.burst_at = now
        for ch in chars:
            if ch == "\x1b":   # (it always starts anew: a sequence left unfinished never hides a paste's mark)
                self.escape = ""
                continue
            if self.escape is not None:
                # ESC [ ... final (arrows, Home, Delete...) or ESC O x; a lone ESC ends at the next key, which counts
                if self.escape == "" and ch not in "[O":
                    self.escape = None
                elif self.escape == "O":
                    self.escape = None
                    continue
                else:
                    self.escape += ch
                    if len(self.escape) > 1 and (ch.isalpha() or ch == "~") or len(self.escape) > 8:
                        if self.escape in ("[200~", "[201~"):
                            self.paste.begin() if self.escape == "[200~" else self.paste.end()
                            self.history.typing = False   # (a paste is one step for Ctrl+Z)
                        self.escape = None
                    continue
            was = self.buf
            if ch in "\r\n" and (self.pasting or not alone):
                if self.buf and not self.buf.endswith(" "):
                    self.buf += " "
            elif self.pasting and (ch < " " or ch == "\x7f") and ch != "\t":
                continue   # (a pasted control character is not a key)
            elif ch in (editkeys.UNDO, editkeys.REDO):
                self.buf = (self.history.undo if ch == editkeys.UNDO else self.history.redo)(self.buf)
                continue
            elif ch in "\r\n":
                if self.buf.strip():
                    done.append(self.buf)
                self.buf = ""
                self.history.clear()
                continue
            elif ch in ("\x7f", "\b"):
                self.buf = self.buf[:-1]
            elif ch == "\x15":
                self.buf = ""
            elif ch == "\x17":
                self.buf = self.buf.rstrip()
                self.buf = self.buf[:self.buf.rfind(" ") + 1] if " " in self.buf else ""
            elif ch >= " " or ch == "\t":
                self.buf += " " if ch == "\t" else ch
            if self.buf != was:
                self.history.changed(was, letter=self.pasting or (ch > " " and ch != "\x7f" and len(self.buf) > len(was)))
        self.on_change(self.buf)
        return done


def waiting(prefill):
    """Just before the chat's prompt: what was typed or pasted while nothing was reading goes into the line that waits
    there (prefill: a list with that line, or empty), instead of being sent by its own line breaks. The terminal is
    left marking pastes: the prompt's readline asks for the same and turns it off at the end of the line."""
    ta = TypeAhead(lambda line: None)
    ta.buf = prefill[0] if prefill else ""
    ta._raw()
    try:
        ta._collect(enter=False)
    finally:   # (a signal may wake the prompt here: nothing typed is lost)
        ta._restore(marks=True)
        prefill[:] = [ta.buf] if ta.buf else []
