"""The floating prompt (docs/VOICE-ANYWHERE.md section 8): Super+A, over any window, opens a small window where the
person types to the assistant and reads its answers, for when they cannot speak or cannot hear. The conversation is
the chat's: this module is the chat's side (Server) and the words both sides show; the window is usr/bin/osyr-ask.

    Server(chat_queue_add, wake, freeze, history)   one per chat; .install() starts its thread and its signal
        .open()            starts the window (or focuses the one open); never while the screen is locked
        .is_open()         the window the chat started is up
        .window_pid        that window's pid (foot), or None: the window in front leaves it out (osyr/front.py)
        .send(event)       one event to the window (8.2), every text cleaned first
        .ask(text, choices) a consent question with the vault's key rule: "yes" | "always" | "site" | "no" | "none"
        .note(key)         one of the fixed lines of WORDS ("password", "vault") in the person's language
        .close()           closes it
    notice_heard(text, lang), notice_answer(text, lang, looked)   the away voice turn's two calm notices (9.4)

Who is answered: only the window this chat started. The socket is in the hidden runtime folder ($XDG_RUNTIME_DIR/osyr,
0700; the socket 0600), the window's token is in its environment only (never its command line), and the one peer
taken must be this user's, a process under the foot the chat started, and say the token (compared in constant time).
Anything else is closed and traced. Typed lines are the person's own words; a line that looks like a password is
refused and never sent. A consent question is answered only by one random letter per choice, pressed alone, after the
window had the focus and 2 s without keys (passwords/prompt.wait_alone, used as the vault uses it); Esc is no, 60 s is
no answer. Nothing is shown or taken while the screen is locked, and the window closes when the lock comes up.

Traces (the chat's log function): codes and counts only, never a word typed, said or answered.
"""
import json
import os
import secrets
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
import unicodedata

ASK_SIGNAL = signal.SIGRTMIN + 7          # osyr-voice ask -> the chat: open the prompt (Super+A)
TOKEN_ENV = "OSYR_ASK_TOKEN"              # (no longer used: the token is in a file, TOKEN_FILE_ENV)
TOKEN_FILE_ENV = "OSYR_ASK_TOKEN_FILE"    # the path of a 0600 file in the hidden runtime folder with the window's token:
                                          # the window reads it and removes it at once, so nothing foot starts later
                                          # (its URL launcher) has the token (review of 22 Dec 2026, LOW f)
QUESTION_LINES = 8                        # lines of a question's model-written part drawn at most (LOW g)
QUESTION_PREFIX = "│ "                     # every line of that part starts with it; the choices never do
APP_ID = "osyr-ask"
KEYS = "ACDEFGHJKLMPRTUVWXZ"              # the letters a question asks for (passwords/daemon.KEYS: not Y N Q S O I B)
QUESTION_WAIT = 60                        # seconds: no answer by then is no answer
CONNECT_WAIT = 10                         # seconds for the window to come up and say its token
CLOSE_GRACE = 4                           # seconds the window has to show "The chat closed." before it is ended
DEPTH = 8                                 # parents walked up from the peer to the window the chat started
LINE_MAX = 64 * 1024                      # bytes of one message from the window
TEXT_MAX = 4000                           # characters of a typed line
SHOWN_MAX = 16000                         # characters of one text sent to the window
HISTORY_EXCHANGES = 3
WINDOW_SIZE = "90x18"
CLIENT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                      "bin", "osyr-ask")  # (/usr/bin/osyr-ask, or the same place in the tree)

# The chat's commands that run from the prompt as typed in the chat; every other one needs the chat's own window (a
# password, a key, the terminal itself: /model, /gpu, /update, /install, /pair, /mail, /exit, ...)
SLASH_OK = ("/new", "/clear", "/talk", "/speak", "/look", "/stop", "/history", "/resume", "/help", "/permissions",
            "/ai", "/report")
EVENTS = ("history", "you", "piece", "line", "end", "note")   # what .send() passes (question/unquestion/closed: here)
CHOICES = ("yes", "always", "site")

WORDS = {
    "en": {"title": "OSYR", "real": "OSYR — the bar shows ● ASK while this is the real one.",
           "hint": "Type and press Enter to ask. Esc closes this window.", "you": "You", "osyr": "OSYR",
           "yes": "yes, this time", "always": "always", "site": "yes, for this site", "press": "press",
           "paste_late": "The paste did not end: what you type counts now.",
           "no": "no", "typing": "Typing does not answer: press one key alone.",
           "none": "No answer in time: taken as no.",
           "needs_chat": "This one needs the chat window: Super+1, then type it there.",
           "password": "A password is needed: type it in the chat window (Super+1).",
           "secret": "That looks like a password: it was not sent.", "closed": "The chat closed.",
           "vault": "A question is waiting in the vault's window.",
           "no_chat": "The assistant's chat is not open: Super+C opens it.",
           "not_ready": "The assistant's chat is still starting: try again in a moment.",
           "you_said": "You said", "shows_all": "Super+A shows all of it.",
           "answer_ready": "Answer ready: Super+A shows it.", "other": "any other key",
           "heard": "OSYR heard you.", "question_waiting": "A question is waiting: answer it first (its letter, or Esc)."},
    "es": {"title": "OSYR", "real": "OSYR — la barra muestra ● ASK mientras esta sea la de verdad.",
           "hint": "Escribe y pulsa Enter para preguntar. Esc cierra esta ventana.", "you": "Tú", "osyr": "OSYR",
           "yes": "sí, esta vez", "always": "siempre", "site": "sí, para este sitio", "press": "pulsa",
           "paste_late": "El pegado no ha terminado: lo que teclees cuenta ahora.",
           "no": "no", "typing": "Escribir no responde: pulsa una sola tecla.",
           "none": "Sin respuesta a tiempo: se toma como no.",
           "needs_chat": "Esto necesita la ventana del chat: Super+1 y escríbelo allí.",
           "password": "Hace falta una contraseña: escríbela en la ventana del chat (Super+1).",
           "secret": "Eso parece una contraseña: no se ha enviado.", "closed": "El chat se ha cerrado.",
           "vault": "Hay una pregunta esperando en la ventana del almacén de contraseñas.",
           "no_chat": "El chat del asistente no está abierto: Super+C lo abre.",
           "not_ready": "El chat del asistente aún se está abriendo: prueba otra vez en un momento.",
           "you_said": "Has dicho", "shows_all": "Super+A lo muestra entero.",
           "answer_ready": "Respuesta lista: Super+A la muestra.", "other": "cualquier otra tecla",
           "heard": "OSYR te ha oído.", "question_waiting": "Hay una pregunta esperando: respóndela primero (su letra, o Esc)."},
    "fr": {"title": "OSYR", "real": "OSYR — la barre affiche ● ASK tant que celle-ci est la vraie.",
           "hint": "Tape et appuie sur Entrée pour demander. Échap ferme cette fenêtre.", "you": "Toi",
           "osyr": "OSYR", "yes": "oui, cette fois", "always": "toujours", "site": "oui, pour ce site",
           "paste_late": "Le collage ne s'est pas terminé : ce que tu tapes compte maintenant.",
           "press": "appuie sur", "no": "non", "typing": "Taper ne répond pas : appuie sur une seule touche.",
           "none": "Pas de réponse à temps : c'est non.",
           "needs_chat": "Ceci demande la fenêtre du chat : Super+1, puis tape-le là-bas.",
           "password": "Un mot de passe est nécessaire : tape-le dans la fenêtre du chat (Super+1).",
           "secret": "Cela ressemble à un mot de passe : il n'a pas été envoyé.", "closed": "Le chat s'est fermé.",
           "vault": "Une question attend dans la fenêtre du coffre à mots de passe.",
           "no_chat": "Le chat de l'assistant n'est pas ouvert : Super+C l'ouvre.",
           "not_ready": "Le chat de l'assistant démarre encore : réessaie dans un instant.",
           "you_said": "Tu as dit", "shows_all": "Super+A montre tout.",
           "answer_ready": "Réponse prête : Super+A la montre.", "other": "toute autre touche",
           "heard": "OSYR vous a entendu.", "question_waiting": "Une question attend : répondez-y d'abord (sa lettre, ou Échap)."},
    "ca": {"title": "OSYR", "real": "OSYR — la barra mostra ● ASK mentre aquesta sigui la de veritat.",
           "hint": "Escriu i prem Retorn per preguntar. Esc tanca aquesta finestra.", "you": "Tu", "osyr": "OSYR",
           "yes": "sí, aquesta vegada", "always": "sempre", "site": "sí, per a aquest lloc", "press": "prem",
           "paste_late": "L'enganxat no ha acabat: el que teclegis compta ara.",
           "no": "no", "typing": "Escriure no respon: prem una sola tecla.",
           "none": "Sense resposta a temps: es pren com un no.",
           "needs_chat": "Això necessita la finestra del xat: Super+1 i escriu-ho allà.",
           "password": "Cal una contrasenya: escriu-la a la finestra del xat (Super+1).",
           "secret": "Això sembla una contrasenya: no s'ha enviat.", "closed": "El xat s'ha tancat.",
           "vault": "Hi ha una pregunta esperant a la finestra del magatzem de contrasenyes.",
           "no_chat": "El xat de l'assistent no és obert: Super+C l'obre.",
           "not_ready": "El xat de l'assistent encara s'està obrint: torna-ho a provar d'aquí a un moment.",
           "you_said": "Has dit", "shows_all": "Super+A ho mostra sencer.",
           "answer_ready": "Resposta a punt: Super+A la mostra.", "other": "qualsevol altra tecla",
           "heard": "L'OSYR t'ha sentit.", "question_waiting": "Hi ha una pregunta esperant: respon-la primer (la seva lletra, o Esc)."},
    "de": {"title": "OSYR", "real": "OSYR — die Leiste zeigt ● ASK, solange dies das echte Fenster ist.",
           "hint": "Tippen und Enter drücken, um zu fragen. Esc schließt dieses Fenster.", "you": "Du",
           "osyr": "OSYR", "yes": "ja, dieses Mal", "always": "immer", "site": "ja, für diese Seite",
           "paste_late": "Das Einfügen wurde nicht beendet: Was du jetzt tippst, zählt.",
           "press": "drücke", "no": "nein", "typing": "Tippen antwortet nicht: drücke eine einzelne Taste.",
           "none": "Keine Antwort rechtzeitig: gilt als nein.",
           "needs_chat": "Dafür braucht es das Chatfenster: Super+1, dann dort eintippen.",
           "password": "Ein Passwort wird gebraucht: tippe es im Chatfenster ein (Super+1).",
           "secret": "Das sieht wie ein Passwort aus: es wurde nicht gesendet.",
           "closed": "Der Chat wurde geschlossen.",
           "vault": "Eine Frage wartet im Fenster des Passworttresors.",
           "no_chat": "Der Chat des Assistenten ist nicht offen: Super+C öffnet ihn.",
           "not_ready": "Der Chat des Assistenten startet noch: versuche es gleich noch einmal.",
           "you_said": "Du hast gesagt", "shows_all": "Super+A zeigt alles.",
           "answer_ready": "Antwort bereit: Super+A zeigt sie.", "other": "jede andere Taste",
           "heard": "OSYR hat dich gehört.", "question_waiting": "Eine Frage wartet: beantworte sie zuerst (ihr Buchstabe oder Esc)."},
    "it": {"title": "OSYR", "real": "OSYR — la barra mostra ● ASK finché questa è quella vera.",
           "hint": "Scrivi e premi Invio per chiedere. Esc chiude questa finestra.", "you": "Tu", "osyr": "OSYR",
           "yes": "sì, questa volta", "always": "sempre", "site": "sì, per questo sito", "press": "premi",
           "paste_late": "L'incollaggio non è terminato: ora conta quello che digiti.",
           "no": "no", "typing": "Scrivere non risponde: premi un solo tasto.",
           "none": "Nessuna risposta in tempo: vale come no.",
           "needs_chat": "Questo richiede la finestra della chat: Super+1, poi scrivilo lì.",
           "password": "Serve una password: scrivila nella finestra della chat (Super+1).",
           "secret": "Sembra una password: non è stata inviata.", "closed": "La chat si è chiusa.",
           "vault": "Una domanda aspetta nella finestra dell'archivio delle password.",
           "no_chat": "La chat dell'assistente non è aperta: Super+C la apre.",
           "not_ready": "La chat dell'assistente si sta ancora avviando: riprova tra un momento.",
           "you_said": "Hai detto", "shows_all": "Super+A la mostra tutta.",
           "answer_ready": "Risposta pronta: Super+A la mostra.", "other": "qualsiasi altro tasto",
           "heard": "OSYR ti ha sentito.", "question_waiting": "C'è una domanda in attesa: rispondi prima (la sua lettera, o Esc)."},
    "pt": {"title": "OSYR", "real": "OSYR — a barra mostra ● ASK enquanto esta for a verdadeira.",
           "hint": "Escreve e carrega em Enter para perguntar. Esc fecha esta janela.", "you": "Tu", "osyr": "OSYR",
           "yes": "sim, desta vez", "always": "sempre", "site": "sim, para este site", "press": "carrega em",
           "paste_late": "A colagem não terminou: o que escreveres agora conta.",
           "no": "não", "typing": "Escrever não responde: carrega numa só tecla.",
           "none": "Sem resposta a tempo: conta como não.",
           "needs_chat": "Isto precisa da janela do chat: Super+1 e escreve-o lá.",
           "password": "É precisa uma palavra-passe: escreve-a na janela do chat (Super+1).",
           "secret": "Isso parece uma palavra-passe: não foi enviada.", "closed": "O chat fechou-se.",
           "vault": "Há uma pergunta à espera na janela do cofre de palavras-passe.",
           "no_chat": "O chat do assistente não está aberto: Super+C abre-o.",
           "not_ready": "O chat do assistente ainda está a abrir: tenta outra vez daqui a pouco.",
           "you_said": "Disseste", "shows_all": "Super+A mostra tudo.",
           "answer_ready": "Resposta pronta: Super+A mostra-a.", "other": "qualquer outra tecla",
           "heard": "O OSYR ouviu-te.", "question_waiting": "Há uma pergunta à espera: responde-lhe primeiro (a sua letra, ou Esc)."},
}


def words(lang=None):
    """The fixed lines in `lang` (two letters), English for any other."""
    return WORDS.get(str(lang or "")[:2].lower(), WORDS["en"])


def person_language():
    """The person's language: the one they speak to OSYR (voice.usual_language), else the system's."""
    try:
        from . import voice
        return voice.usual_language()
    except Exception:  # noqa: BLE001 (English then)
        return (os.environ.get("LANG") or "en")[:2]


# --- Cleaning: what is drawn never drives a terminal ---------------------------------------------------------------

MARK = "�"


def clean(text, limit=SHOWN_MAX):
    """agent.ui.clean (control, direction and invisible characters out; a line break stays) and a tab as a space: the
    chat's side of the double cleaning (the window cleans again before it draws)."""
    out = []
    for c in str(text if text is not None else "")[:limit]:
        if c == "\n":
            out.append(c)
            continue
        if c == "\t":
            out.append(" ")
            continue
        kind = unicodedata.category(c)
        if kind in ("Cc", "Zl", "Zp", "Cs", "Co", "Cn"):
            out.append(MARK)
        elif kind == "Cf" and c != "‍":
            continue
        else:
            out.append(c)
    return "".join(out)


def one_line(text, limit=TEXT_MAX):
    """A typed line: printable characters only, no line breaks, trimmed."""
    return "".join(c for c in str(text or "")[:limit] if c.isprintable()).strip()


def clean_event(event):
    """The event with every text in it cleaned (8.2); None for an event the window does not take."""
    if not isinstance(event, dict) or event.get("t") not in EVENTS:
        return None
    out = {"t": event["t"]}
    if "text" in event:
        out["text"] = clean(event.get("text"))
    if event["t"] == "you":
        out["how"] = event.get("how") if event.get("how") in ("typed", "voice", "heard", "prompt") else "typed"
    if event["t"] == "history":
        out["items"] = [{"who": "you" if i.get("who") == "you" else "osyr", "text": clean(i.get("text"))}
                        for i in (event.get("items") or []) if isinstance(i, dict)][-2 * HISTORY_EXCHANGES:]
    return out


def history_items(messages, n=HISTORY_EXCHANGES):
    """The last n exchanges of the conversation: the person's words and the assistant's answers (text only, never a
    tool's result or a system message), from the chat's messages ({"role", "content"}) or items ({"who", "text"})."""
    items = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        if "who" in m:
            who, text = m.get("who"), m.get("text")
        else:
            who = {"user": "you", "assistant": "osyr"}.get(m.get("role"))
            text = m.get("content")
        if who in ("you", "osyr") and isinstance(text, str) and text.strip():
            items.append({"who": who, "text": text.strip()[:SHOWN_MAX]})
    starts = [i for i, it in enumerate(items) if it["who"] == "you"]
    if len(starts) > n:
        items = items[starts[-n]:]
    return items[-2 * n:]


def slash_name(line):
    """'/speak on' -> '/speak'; '' for a line that is not a command."""
    if not line.startswith("/"):
        return ""
    return line.split(None, 1)[0].lower()


# --- The processes: who is at the other end ------------------------------------------------------------------------

def peer(sock):
    pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return pid, uid


def parent(pid):
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def start_time(pid):
    """When a process started (clock ticks since boot), or None: with its number, it names one process."""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def running(pid):
    """The process runs (it exists and is not a zombie waiting to be reaped)."""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, ValueError, IndexError):
        return False


def descends(pid, ancestor, depth=DEPTH):
    for _ in range(depth):
        if pid == ancestor:
            return True
        pid = parent(pid)
        if not pid or pid <= 1:
            return False
    return False


def handles(pid, sig):
    """Whether process pid catches signal sig (its bit in SigCgt): a real-time signal's default ends a process, so a
    chat that does not handle it yet (still starting, or an older one) is never sent it."""
    try:
        with open(f"/proc/{int(pid)}/status") as fh:
            for line in fh:
                if line.startswith("SigCgt:"):
                    return bool(int(line.split()[1], 16) & (1 << (int(sig) - 1)))
    except (OSError, ValueError, IndexError):
        pass
    return False


def signal_chat(sig):
    """Sends sig to the open chat: "OK", "NO_CHAT" (none open) or "NOT_READY" (open, but not handling it)."""
    from . import voice
    pid = voice.alive(voice.paths()["chat"], "osyr-chat")
    if not pid:
        return "NO_CHAT"
    if not handles(pid, sig):
        return "NOT_READY"
    try:
        os.kill(pid, sig)
    except OSError:
        return "NO_CHAT"
    return "OK"


# --- Where its files are --------------------------------------------------------------------------------------------

def runtime():
    """$XDG_RUNTIME_DIR/osyr: private to this user (0700), in the hidden zone (zones.HIDDEN_RUNTIME) and under the
    shell's socket rule. Raises OSError when it is not a private folder of this user."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        raise OSError("no XDG_RUNTIME_DIR")
    d = os.path.join(base, "osyr")
    try:
        os.mkdir(d, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
        raise OSError(f"{d} is not a private folder")
    return d


def up_path():
    """There while the prompt the chat started is up: {"pid": the window's, "start", "chat": the chat's pid,
    "chat_start"}. The bar shows ● ASK only when all four still name live processes, the window under the chat."""
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent", "osyr", "ask.up")


def live_window(path=None):
    """The window pid of a real, live, chat-started prompt (ask.up checked against /proc), or None."""
    path = path or up_path()
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return None
        with open(path) as fh:
            up = json.loads(fh.read(4096))
        pid, chat = int(up["pid"]), int(up["chat"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if pid <= 1 or chat <= 1:
        return None
    if start_time(pid) is None or start_time(pid) != up.get("start") or start_time(chat) != up.get("chat_start"):
        return None
    if parent(pid) != chat or not running(pid) or not running(chat):
        return None
    try:
        with open(f"/proc/{chat}/cmdline", "rb") as fh:
            argv = fh.read().split(b"\0")[:2]
    except OSError:
        return None
    if not any(a.endswith(b"osyr-chat") for a in argv):
        return None
    return pid


def bar_redraw():
    """Asks the bar (osyr-status) to draw again now: ● ASK comes or goes at once."""
    try:
        from . import voice
        pid = voice.alive(voice.paths()["status"], "osyr-status")
        if pid:
            os.kill(pid, signal.SIGUSR1)
    except Exception:  # noqa: BLE001 (the bar catches up in 5 s)
        pass


# --- sway -----------------------------------------------------------------------------------------------------------

def swaymsg(*args):
    """(returncode, parsed JSON or None)."""
    try:
        p = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return 1, None
    try:
        return p.returncode, json.loads(p.stdout) if p.stdout.strip() else None
    except ValueError:
        return p.returncode, None


def _nodes(n):
    return [c for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []) if isinstance(c, dict)]


def walk(tree, ws=None):
    """(node, its workspace's name) for every node under tree."""
    stack = [(tree, ws)]
    while stack:
        n, w = stack.pop()
        if n.get("type") == "workspace":
            w = n.get("name")
        yield n, w
        stack.extend((c, w) for c in _nodes(n))


def visible_workspaces(sway):
    rc, ws = sway("-t", "get_workspaces", "-r")
    if rc != 0 or not isinstance(ws, list):
        return set()
    return {w.get("name") for w in ws if isinstance(w, dict) and w.get("visible")}


def end_fullscreen(sway):
    """Every window fullscreen on a workspace on show goes back to its place: the bar shows again, and a page that drew
    a fake prompt over the whole screen is a page in a window again (8.4). Returns how many."""
    rc, tree = sway("-t", "get_tree", "-r")
    if rc != 0 or not isinstance(tree, dict):
        return 0
    shown = visible_workspaces(sway)
    n = 0
    for node, ws in walk(tree):
        if node.get("type") in ("con", "floating_con") and node.get("fullscreen_mode") in (1, 2) \
                and (ws in shown or node.get("fullscreen_mode") == 2) and isinstance(node.get("id"), int):
            sway(f"[con_id={node['id']}]", "fullscreen", "disable")
            n += 1
    return n


def focused_con(sway):
    """(id, workspace) of sway's focused window, or (None, None)."""
    rc, tree = sway("-t", "get_tree", "-r")
    if rc != 0 or not isinstance(tree, dict):
        return None, None
    for node, ws in walk(tree):
        if node.get("focused"):
            return node.get("id"), ws
    return None, None


def con_on_show(sway, con):
    rc, tree = sway("-t", "get_tree", "-r")
    if rc != 0 or not isinstance(tree, dict):
        return False
    shown = visible_workspaces(sway)
    return any(node.get("id") == con and ws in shown for node, ws in walk(tree))


# --- The server: the chat's side ------------------------------------------------------------------------------------

def _locked():
    from . import lockscreen
    return lockscreen.is_locked()


def _command(sock, lang):
    """The window: a foot of its own (app id osyr-ask; the person's look and accessibility options), running the
    client with the socket's path only. The token goes in its environment."""
    from . import a11y
    words_ = a11y.terminal("--log-level=error", f"--app-id={APP_ID}", "--title", words(lang)["title"],
                           f"--window-size-chars={WINDOW_SIZE}", sys.executable, "-I", "-B", CLIENT, "{sock}")
    return [str(w).replace("{sock}", sock) for w in words_]


class Server:
    """The floating prompt of one chat. chat_queue_add(text, kind, lang, front=...) queues a typed line as the chat's
    QUEUE.add does ("prompt"); wake() tells the chat (SIGUSR1); freeze(how) returns the window in front now
    (front.Watcher.freeze); history() returns the conversation (messages, or {"who","text"} items).
    Optional: log(event, **fields) (the chat's dbg), lang (a code or a function giving one), sway, locked, runner."""

    def __init__(self, chat_queue_add, wake, freeze, history, log=None, lang=None, sway=None, locked=None,
                 runner=subprocess.Popen, command=None):
        self.queue_add, self.wake, self.freeze, self.history = chat_queue_add, wake, freeze, history
        self.log = log or (lambda event, **kw: None)
        self._lang = lang
        self.sway = sway or swaymsg
        self.locked = locked or _locked
        self.runner = runner
        self.command = command or _command
        self._lock = threading.RLock()
        self._send_lock = threading.Lock()
        self._rpipe, self._wpipe = os.pipe()
        os.set_blocking(self._wpipe, False)
        os.set_blocking(self._rpipe, False)
        self.proc = None
        self.srv = self.conn = None
        self.path = self.token = None
        self.snapshot = None
        self.buf = b""
        self.question = None          # {"q", "letters": {letter: choice}, "event", "answer", "by", "at"}
        self.refused = set()          # questions answered no by a wrong key or no answer in time: not asked again
        self.token_path = None        # this turn (new_turn() forgets them)
        self.opened_at = None
        self.is_locked = False
        self.thread = None

    def new_turn(self):
        """A new request of the person's: a question refused in the turn before may be asked again."""
        self.refused = set()

    # -- language
    def lang(self):
        lang = self._lang() if callable(self._lang) else self._lang
        return (lang or person_language() or "en")[:2]

    def w(self, key):
        return words(self.lang())[key]

    # -- the thread
    def install(self):
        """Starts the thread and, from the main thread, the signal (ASK_SIGNAL: Super+A through osyr-voice ask)."""
        self.start()
        signal.signal(ASK_SIGNAL, self.on_signal)

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.loop, name="osyr-ask", daemon=True)
            self.thread.start()

    def on_signal(self, *_):
        """The signal handler: one byte to the thread's pipe, nothing else (no lock, no I/O but that write)."""
        try:
            os.write(self._wpipe, b"o")
        except OSError:
            pass

    def _poke(self):
        try:
            os.write(self._wpipe, b".")
        except OSError:
            pass

    def loop(self):
        last_lock_check = 0.0
        while True:
            try:
                self.step(0.5)
                now = time.monotonic()
                if self.is_open() and now - last_lock_check >= 1.0:
                    last_lock_check = now
                    self.check_lock()
            except Exception as e:  # noqa: BLE001 (the thread never dies: the chat goes on)
                self.log("ask", what="error", error=type(e).__name__)
                time.sleep(0.5)

    def step(self, timeout=0.5):
        """One round of the thread: a request to open, a peer coming, a message from the window, the window gone."""
        with self._lock:
            watch = [self._rpipe] + [s for s in (self.srv, self.conn) if s is not None]
        try:
            ready = select.select(watch, [], [], timeout)[0]
        except (OSError, ValueError):
            ready = []
        if self._rpipe in ready:
            try:
                data = os.read(self._rpipe, 512)
            except OSError:
                data = b""
            if b"o" in data:
                self.open()
        with self._lock:
            if self.srv is not None and self.srv in ready:
                self.accept()
            if self.conn is not None and self.conn in ready:
                self.receive()
            if self.proc is not None and self.proc.poll() is not None:
                self._closed("window")
            q = self.question
            if q and q["event"] is not None and not q["event"].is_set() and time.monotonic() - q["at"] > QUESTION_WAIT:
                self._answer("none", "timeout")

    def check_lock(self):
        try:
            locked = bool(self.locked())
        except Exception:  # noqa: BLE001 (fails closed)
            locked = True
        self.is_locked = locked
        if locked:
            self.close("locked")

    # -- open / close
    @property
    def window_pid(self):
        p = self.proc
        return p.pid if p is not None and p.poll() is None else None

    def is_open(self):
        return self.window_pid is not None

    def open(self):
        """Opens the prompt, or focuses the one open. False when it cannot be (the screen locked, no window)."""
        with self._lock:
            try:
                locked = bool(self.locked())
            except Exception:  # noqa: BLE001
                locked = True
            self.is_locked = locked
            if locked:
                self.log("ask", what="refused", reason="locked")
                return False
            if self.is_open():
                self.sway(f"[pid={self.proc.pid}]", "focus")
                self.log("ask", what="focus")
                return True
            self._cleanup()
            try:
                self.snapshot = self.freeze("prompt")
            except Exception:  # noqa: BLE001 (no front then)
                self.snapshot = None
            try:
                ended = end_fullscreen(self.sway)
            except Exception:  # noqa: BLE001
                ended = 0
            try:
                d = runtime()
                self.path = os.path.join(d, f"ask-{secrets.token_hex(8)}.sock")
                srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                old = os.umask(0o077)
                try:
                    srv.bind(self.path)
                finally:
                    os.umask(old)
                os.chmod(self.path, 0o600)
                srv.listen(2)
                srv.setblocking(False)
                self.srv = srv
                self.token = secrets.token_hex(16)
                self.token_path = os.path.join(d, f"ask-{secrets.token_hex(8)}.tok")
                fd = os.open(self.token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(self.token)
                lang = self.lang()
                env = {k: v for k, v in os.environ.items() if k not in (TOKEN_ENV, TOKEN_FILE_ENV)}
                env[TOKEN_FILE_ENV] = self.token_path
                self.proc = self.runner(self.command(self.path, lang), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                                        start_new_session=True, env=env)
            except (OSError, ValueError) as e:
                self.log("ask", what="open", ok=False, error=type(e).__name__)
                self._cleanup()
                return False
            self.opened_at = time.monotonic()
            self._write_up()
            bar_redraw()
            self.log("ask", what="open", ok=True, front=self.snapshot is not None, fullscreen_ended=ended)
            self._poke()
            return True

    def _write_up(self):
        try:
            d = runtime()
            tmp = os.path.join(d, f".ask.up.{secrets.token_hex(4)}")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as fh:
                json.dump({"pid": self.proc.pid, "start": start_time(self.proc.pid), "chat": os.getpid(),
                           "chat_start": start_time(os.getpid())}, fh)
            os.replace(tmp, up_path())
        except OSError:
            pass

    def _remove_up(self):
        try:
            with open(up_path()) as fh:
                up = json.loads(fh.read(4096))
            if self.proc is None or up.get("pid") == self.proc.pid:
                os.unlink(up_path())
        except (OSError, ValueError, AttributeError):
            pass

    def close(self, why="chat"):
        """Closes the prompt: the window is told (it shows "The chat closed." when the chat ends) and ended a moment
        later; a question waiting is no answer; the focus goes back to the window that was in front when it is on the
        workspace on show."""
        with self._lock:
            if self.proc is None and self.srv is None:
                return
            proc = self.proc
            self._send_raw({"t": "closed"} if why == "chat" else {"t": "bye"})
            self._answer("none", "closed" if why != "locked" else "locked")
            self._cleanup()
            self.log("ask", what="close", by=why, seconds=self._seconds())
        if proc is not None and proc.poll() is None:
            if why == "chat":
                t = threading.Timer(CLOSE_GRACE, self._end, (proc,))
                t.daemon = True
                t.start()
            else:
                self._end(proc)
        self._focus_back()

    def _closed(self, why):
        """The window went away (Escape, its close button, killed): the same as close, without telling it."""
        proc = self.proc
        self._answer("none", "closed")
        self._cleanup()
        self.log("ask", what="close", by=why, seconds=self._seconds())
        if proc is not None:
            self._end(proc)
        self._focus_back()

    def _seconds(self):
        s = round(time.monotonic() - self.opened_at, 1) if self.opened_at else None
        self.opened_at = None
        return s

    @staticmethod
    def _end(proc):
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                try:
                    proc.terminate()
                except OSError:
                    pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass

    def _drop_token_file(self):
        if self.token_path:
            try:
                os.unlink(self.token_path)
            except OSError:
                pass
            self.token_path = None

    def _cleanup(self):
        self._drop_token_file()
        for s in (self.conn, self.srv):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        self.conn = self.srv = None
        if self.path:
            try:
                os.unlink(self.path)
            except OSError:
                pass
        self._remove_up()
        if self.proc is not None:
            bar_redraw()
        self.path = self.token = None
        self.proc = None
        self.buf = b""

    def _focus_back(self):
        """sway gives the focus back by itself when a floating window closes; when it did not, and the window that was
        in front is on a workspace on show, it is focused again. The workspace is never changed."""
        s = self.snapshot
        self.snapshot = None
        con = getattr(s, "con", None)
        if not isinstance(con, int):
            return
        try:
            for _ in range(10):
                focused, _ws = focused_con(self.sway)
                if focused == con:
                    return
                time.sleep(0.05)
            if con_on_show(self.sway, con):
                self.sway(f"[con_id={con}]", "focus")
                self.log("ask", what="focus_back")
        except Exception:  # noqa: BLE001
            pass

    # -- the peer
    def accept(self):
        try:
            conn, _ = self.srv.accept()
        except (OSError, AttributeError):
            return
        reason = None
        try:
            pid, uid = peer(conn)
            if self.conn is not None:
                reason = "second"
            elif uid != os.getuid():
                reason = "uid"
            elif self.proc is None or not descends(pid, self.proc.pid):
                reason = "pid"
            else:
                conn.settimeout(2)
                got = b""
                while b"\n" not in got and len(got) < 4096:
                    more = conn.recv(4096 - len(got))
                    if not more:
                        break
                    got += more
                first, _, rest = got.partition(b"\n")
                hello = json.loads(first.decode("utf-8"))
                if not isinstance(hello, dict) or hello.get("t") != "hello" or not isinstance(hello.get("token"), str) \
                        or not self.token or not secrets.compare_digest(hello["token"].encode(), self.token.encode()):
                    reason = "token"
        except (OSError, ValueError, UnicodeDecodeError):
            reason = "hello"
        if reason:
            self.log("ask", what="refused", reason=reason)
            try:
                conn.close()
            except OSError:
                pass
            return
        conn.settimeout(2)
        self.conn = conn
        self.buf = rest
        self._drop_token_file()   # (the window read it; whatever reads it later finds nothing)
        self.log("ask", what="connected")
        try:
            items = history_items(self.history() or [])
        except Exception:  # noqa: BLE001
            items = []
        self._send_raw({"t": "history", "items": [{"who": i["who"], "text": clean(i["text"])} for i in items],
                        "lang": self.lang()})
        q = self.question
        if q and not q["event"].is_set():
            self._send_question(q)
        self.drain()

    def receive(self):
        try:
            data = self.conn.recv(65536)
        except (BlockingIOError, socket.timeout):
            return
        except OSError:
            data = b""
        if not data:
            self._closed("window")
            return
        self.buf += data
        if len(self.buf) > LINE_MAX and b"\n" not in self.buf:
            self.log("ask", what="refused", reason="size")
            self._closed("window")
            return
        self.drain()

    def drain(self):
        while b"\n" in self.buf and self.conn is not None:
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                msg = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(msg, dict):
                self.handle(msg)

    def handle(self, msg):
        t = msg.get("t")
        if t == "bye":
            self._closed("esc")
        elif t == "key":
            self.key(msg)
        elif t == "line":
            self.line(msg.get("text"))

    def line(self, text):
        """A line typed in the prompt: the person's own words, queued for the chat as "prompt"."""
        if self.is_locked or self.question is not None:
            # (nothing is taken behind the lock; typing never answers a question, and is not kept for later either:
            # the window says so, LOW e)
            self.log("ask", what="dropped", reason="locked" if self.is_locked else "question")
            if not self.is_locked:
                self._send_raw({"t": "note", "text": self.w("question_waiting")})
            return
        text = one_line(text if isinstance(text, str) else "")
        if not text:
            return
        try:
            from . import clipboard
            secret = clipboard.looks_secret(text)
        except Exception:  # noqa: BLE001 (fails closed: not sent)
            secret = True
        if secret:
            self.log("ask", what="secret", chars=len(text))
            self._send_raw({"t": "note", "text": self.w("secret")})
            return
        name = slash_name(text)
        if name and name not in SLASH_OK:
            self.log("ask", what="slash", slash="other", ok=False)
            self._send_raw({"t": "note", "text": self.w("needs_chat")})
            return
        try:
            self.queue_add(text, "prompt", None, front=self.snapshot)
            self.wake()
        except Exception as e:  # noqa: BLE001
            self.log("ask", what="line", ok=False, error=type(e).__name__)
            return
        if name:
            self.log("ask", what="slash", slash=name, ok=True)
        else:
            self.log("ask", what="line", chars=len(text))

    # -- sending
    def _send_raw(self, event):
        conn = self.conn
        if conn is None or self.is_locked:
            return False
        try:
            data = json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n"
            with self._send_lock:
                conn.sendall(data)
            return True
        except (OSError, ValueError):
            return False

    def send(self, event):
        """One event to the window (history, you, piece, line, end, note), its texts cleaned. False when nothing was
        sent (no window, the screen locked, an event it does not take)."""
        ev = clean_event(event)
        if ev is None or self.is_locked:
            return False
        try:
            from . import lockscreen
            if os.path.lexists(lockscreen.marker()):
                return False
        except Exception:  # noqa: BLE001
            return False
        return self._send_raw(ev)

    def note(self, key):
        """One of the fixed lines ("password", "vault", "needs_chat", ...) in the person's language."""
        return self._send_raw({"t": "note", "text": self.w(key)}) if key in WORDS["en"] else False

    # -- questions
    def ask(self, question_text, choices=("yes",)):
        """A consent question in the prompt (opened, with the focus, when it is not): one random letter per choice
        (yes; always or site when offered), Esc for no, a letter counts only pressed alone after the window had the
        focus and 2 s without keys. Returns "yes", "always", "site", "no" (Esc, another key) or "none" (no answer in
        60 s, the window closed, the screen locked, no window could be opened)."""
        choices = [c for c in choices if c in CHOICES] or ["yes"]
        pool = list(KEYS)
        letters = {}
        for c in choices:
            k = secrets.choice(pool)
            pool.remove(k)
            letters[k] = c
        q = {"q": secrets.token_hex(4), "letters": letters, "event": threading.Event(), "answer": "none",
             "by": None, "at": time.monotonic(), "text": clean(question_text, 2000)}
        if q["text"] in self.refused:
            # (answered no by a wrong key or not answered in time in this turn: not put to the person again; MED2)
            self.log("ask", what="question", ok=False, reason="refused before")
            return "no"
        before = None                # the window that had the focus when the chat took it for this question
        with self._lock:
            if self.question is not None:
                return "none"        # (one question at a time: the chat asks one after another)
            if self.is_open():
                self.check_lock()    # (behind the lock: closed, and no question)
            opened_here = not self.is_open()
            if not opened_here:
                try:
                    before = focused_con(self.sway)[0]
                except Exception:  # noqa: BLE001
                    before = None
                self.sway(f"[pid={self.proc.pid}]", "focus")   # (the question goes where the person can answer it)
            elif not self.open():
                self.log("ask", what="question", ok=False)
                return "none"
            self.question = q
            self.log("ask", what="question", choices=len(letters))
            if self.conn is not None:
                self._send_question(q)
            else:
                self._poke()
        # (the window may still be coming up: it is sent the question when it connects)
        connected_by = time.monotonic() + CONNECT_WAIT
        while not q["event"].wait(0.25):
            if self.conn is None and time.monotonic() > connected_by:
                with self._lock:
                    self._answer("none", "no_window")
                break
            if self.thread is None:           # (no thread: the caller's own loop, for tests and a chat without one)
                self.step(0)
            if time.monotonic() - q["at"] > QUESTION_WAIT:
                with self._lock:
                    self._answer("none", "timeout")
        self._after_question(opened_here, before)
        return q["answer"]

    def _after_question(self, opened_here, before):
        """The keys typed next must not land in the prompt (LOW b): a prompt the chat opened for the question is
        closed (the focus goes back to the window in front); one that was open gives the focus back to the window
        that had it, when that is on a workspace on show."""
        try:
            if opened_here:
                if self.is_open():
                    self.close("question")
                return
            if isinstance(before, int) and self.proc is not None:
                mine = None
                try:
                    rc, tree = self.sway("-t", "get_tree", "-r")
                    mine = next((n.get("id") for n, _ws in walk(tree) if n.get("pid") == self.proc.pid), None) \
                        if rc == 0 and isinstance(tree, dict) else None
                except Exception:  # noqa: BLE001
                    mine = None
                if before != mine and con_on_show(self.sway, before):
                    self.sway(f"[con_id={before}]", "focus")
                    self.log("ask", what="focus_back")
        except Exception:  # noqa: BLE001 (the answer stands)
            pass

    def _send_question(self, q):
        self._send_raw({"t": "question", "q": q["q"], "text": q["text"],
                        "choices": [{"label": c, "key": k} for k, c in q["letters"].items()]})

    def key(self, msg):
        q = self.question
        if not q or msg.get("q") != q["q"]:
            return
        k = msg.get("key")
        if k is None:
            self._answer("no", "esc")
        elif isinstance(k, str) and k in q["letters"]:
            self._answer(q["letters"][k], "key")
        else:
            self._answer("no", "other")

    def _answer(self, answer, by):
        q = self.question
        if not q:
            return
        self.question = None
        q["answer"], q["by"] = answer, by
        if by in ("other", "timeout"):
            self.refused.add(q["text"])
        self.log("ask", what="answer", answer=answer, by=by, seconds=round(time.monotonic() - q["at"], 1))
        if by in ("timeout", "no_window"):
            self._send_raw({"t": "unquestion", "q": q["q"], "text": self.w("none")})
        q["event"].set()


# --- The notices of an away voice turn (9.4) ------------------------------------------------------------------------

NOTICE_TAG = "osyr-voice-answer"
NOTICE_APP = "OSYR assistant"


def hidden():
    """Nothing of the conversation in a notice: a call shows video or shares the screen, a screen recording runs, or
    the screen is locked. Fails closed."""
    try:
        from . import lockscreen
        if lockscreen.is_locked():
            return True
        from .passwords import onscreen
        if onscreen.call_video():
            return True
        from . import screen
        s = screen.read_state()
        if s and s.get("phase") in ("starting", "recording", "finishing"):
            return True
    except Exception:  # noqa: BLE001
        return True
    return False


def markup_safe(text):
    """mako draws pango markup: a body is plain text, never markup or a link."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def cut(text, n):
    text = " ".join(clean(text).split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def looked_word(app, lang=None):
    """The front tool's look for a notice: only an application of OSYR's own list (its fixed name), never a title."""
    try:
        from . import front
        if isinstance(app, str) and (app in front.FALKEN_APPS or app == "firefox"):
            return front.app_said(app, lang)
    except Exception:  # noqa: BLE001
        pass
    return None


def notice_heard(text, lang):
    """At delivery of an away voice turn: "OSYR heard you." and nothing of what was said: a notice goes to the
    notification server on a command line (busctl), which every local account can read (no secrets in argv; review
    of 22 Dec 2026, MED3). Nothing while the screen is shared, recorded or locked."""
    if hidden():
        return False
    from . import notify
    return notify.send("OSYR", words(lang)["heard"], "low", timeout_ms=10000, replace=NOTICE_TAG, app=NOTICE_APP)


def notice_answer(text, lang, looked=None):
    """At the end of an away voice turn: "Answer ready: Super+A shows it.", nothing of the answer (MED3); looked: the
    front tool's application code (front.trace_fields' "app"), shown only as OSYR's own name for it ("[Mail]")."""
    from . import notify
    w = words(lang)
    body = w["answer_ready"]
    name = None if hidden() else looked_word(looked, lang)
    if name:
        body += f" [{name}]"
    return notify.send("OSYR", markup_safe(body), "low", timeout_ms=10000, replace=NOTICE_TAG, app=NOTICE_APP)
