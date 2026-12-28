"""The agent itself: one turn of the conversation (the model's answers and the tools they call), the
requests to the provider, the applications' calls with who is asked and when, what a remote provider
may read, and the note about the last conversation. Moved from osyr-chat (7 Dec 2026, decision D1 of
the phone's plan) so that the laptop's chat and the phone's app keep one copy of every rule.

Nothing here writes on a terminal or reads a key: every line and every question goes through the UI
it is given (ui.py). What only one of them has (the laptop's shell, its osyr command, the screen, the
sudo password; the phone's own tools) comes in as `handlers` (a tool's name -> a function) and as the
methods a program overrides (Agent's hooks, at the end of the class).
"""
import collections
import json
import os
import re
import secrets
import shlex
import threading
import unicodedata
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import ai as aiconf
from .. import appcall
from .. import claude
from .. import falkencli
from .. import memory
from .. import warmup
from .. import shell as oshell
from .. import shellguard
from .apps import APP_CALL, Applications
from .rules import (ASKS, LATER, OUTSIDE_NOTE, RISK, TAINTED_SAID, TYPED_KEPT, app_words, capability_meta,  # noqa: F401
                    confirm_failed, declined, falken_outside, gives_consent, handover_view, http_error_body,
                    kept_for_later_by, model_said, msg_chars, pinfo, sealed, undoable, words_of)
from .ui import UI, BargeIn

MAX_REPLY = 2048     # maximum reply tokens
HISTORY_SHARE = 0.75  # the conversation fits in 75% of the context
MAX_STEPS = 12       # answers of the model within one turn (each may ask for tools): a diagnosis needs them
MAX_REPEATS = 2      # the same call with the same result this many times ends the turn
TOOL_OUTPUT = 4000   # characters of tool output the model sees (~1,000 tokens)
APP_TIMEOUT = 180    # seconds an application's command may take
SHRUNK = 600         # characters an earlier result of the turn keeps when the request would not fit
# Forgetting older turns changes the start of the conversation, so the server reads all of it again (9 Dec 2026: every
# model this chat uses is hybrid, and llama.cpp keeps nothing of a prompt that changed before its end). Once the
# conversation is over its share, older turns go until it is at TRIM_TO of it, so that the next full read is many
# turns away, not the next turn; and since everything is read again then anyway, the older turns' long results
# (a browser page, a list of news) keep only their first OLD_RESULT characters, with the cut said
TRIM_TO = 0.6
OLD_RESULT = 1200
KEPT_MIN = 300       # and the last ones, cut only as the last resort
# Giving up (9 Dec 2026, a real session with the 35B: asked to add a local newspaper that is not in the catalogue,
# it guessed some eight feed addresses of the same site in the browser, every one "page not found", and called
# news.add again and again with the same SITE_ERROR, until the step limit). The REPEATED check catches only the
# same call twice; this catches the same failure with other arguments. Counted within a turn; nothing is added to
# the prompt: the words go in the tool's result, and only when it happens (Agent.give_up_*)
GIVE_UP_FAILS = 3    # failures with one code (the application or tool, and the code) before the model is told to stop
GIVE_UP_TRIES = 5    # failures of one capability, whatever their codes (a model that rotates between errors)
GIVE_UP_SITE = 4     # browser pages of one site in a row that brought nothing new (an error status or title, or a
                     # title already seen on the site in this turn); a new real page starts the count again
# (not failures of the attempt: the person's no, a confirmation, the checks' own answers, a source already there, a
# call written wrong (USAGE: its hint says how); and a shell command that exits non-zero, which is how grep says "not
# there": several in a diagnosis are its normal work)
GIVE_UP_IGNORED = {"USER_DECLINED", "NOT_SENT", "CONFIRM_FAILED", "CONFIRM_REQUIRED", "REPEATED", "GIVE_UP", "INTERRUPTED",
                   "EXIT_NONZERO", "OK", "ALREADY_THERE", "USAGE", "APP_NOT_OPENED"}
# App-hopping (22 Dec 2026, the owner's 2019 PC with the 4B: asked to open the browser, it called use_browser,
# use_slides, use_notes, use_photos and use_mail in a row and never a tool of any of them; under "named" each opening
# changes the tool list, so the whole prompt was read again five times, 90+542+690+813+991 s; another day use_mail then
# use_notes, 17 minutes, for a request about the calendar). Agent.hop_refusal: under "named" and "choose", while an
# application opened for this message (named by the person, or opened with use_) has had none of its tools called, a
# use_ of another one is not opened; it is answered here, naming the open one (the one the person's words point to
# first) and its tools. It opens when the person's words name it, when the request's words point to it (LIKELY_APP,
# or a hint of hop_notice), when the model asks for that same one again (it may really need it), or once a tool of the
# open one was called. Under "fixed" an opening adds its tools at the end and reads nothing again: only the cap. Never
# more than MAX_APP_OPENS applications opened by the model for one message of the person.
MAX_APP_OPENS = 3
# The title of a page that says it is not there (most sites answer a wrong address with a page of their own, with
# status 200 for some: the HTTP status is read first when the browser gives it). The title only: a story about a
# film called "Not Found" has its own title, and an article's text may say anything
NOT_FOUND_TITLE = re.compile(
    r"\b(404|410)\b|not found|page (does not|doesn't|no longer) exists?|no such page|"
    r"p[aá]gina no (encontrada|existe|disponible)|no se (ha )?(podido )?encontr|no existe|"
    r"page introuvable|introuvable|nicht gefunden|non trovat", re.I)
# Two-part endings under which a site's own name is the third label from the right (news.example.co.uk is
# example.co.uk), for grouping the browser's addresses by site: not the whole public-suffix list, the common ones
TWO_PART_TLDS = {"co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk", "net.uk", "com.es", "org.es",
                 "nom.es", "gob.es", "edu.es", "com.au", "net.au", "org.au", "gov.au", "edu.au", "co.nz", "org.nz",
                 "co.jp", "or.jp", "ne.jp", "ac.jp", "co.za", "org.za", "com.br", "org.br", "gov.br", "com.mx",
                 "org.mx", "gob.mx", "com.ar", "org.ar", "gob.ar", "com.co", "gov.co", "com.pe", "gob.pe", "cl.cl",
                 "com.uy", "com.ve", "co.in", "org.in", "gov.in", "com.cn", "com.tw", "com.hk", "co.kr", "com.sg",
                 "com.tr", "co.il", "com.pt", "co.at", "or.at", "com.pl", "co.id", "com.my", "com.ph", "co.th"}
GIVE_UP_HINT = ("Stop trying variations: {what} has now failed {n} times in this turn. Tell the user plainly what "
                "you tried and what failed, once, and ask how they want to go on.")
GIVE_UP_REFUSED = ("Not run: you were told to stop trying variations of this ({what}). Do not try it again in this "
                   "turn: tell the user what failed and ask how they want to go on.")
# What the person reads when a turn is stopped (repeats, giving up) and the model's last word could not be had
# A turn stopped because the model kept asking for other applications (Agent.hop_refusal): nothing failed, so the
# words say what happened and ask which application (review of 23 Dec 2026: STOPPED_SAID said "it kept failing")
HOPS_SAID = {"es": "No he sabido con qué aplicación hacerlo. ¿Me dices cuál uso?",
             "en": "I wasn't sure which application to use for this. Can you tell me which one?",
             "fr": "Je n'ai pas su quelle application utiliser pour cela. Tu me dis laquelle ?",
             "ca": "No he sabut amb quina aplicació fer-ho. Em dius quina faig servir?",
             "de": "Ich wusste nicht, mit welcher Anwendung ich das machen soll. Sagst du mir, welche?",
             "it": "Non ho capito con quale applicazione farlo. Mi dici quale uso?",
             "pt": "Não percebi com que aplicação fazer isto. Dizes-me qual uso?"}
STOPPED_SAID = {"es": "No he podido terminarlo: lo intenté varias veces y fallaba igual. ¿Cómo quieres seguir?",
                "en": "I couldn't finish it: I tried several times and it kept failing the same way. How do you want "
                      "to go on?",
                "fr": "Je n'ai pas pu le terminer : j'ai essayé plusieurs fois et ça échouait de la même façon. "
                      "Comment veux-tu continuer ?",
                "ca": "No ho he pogut acabar: ho he provat diverses vegades i fallava igual. Com vols continuar?",
                "de": "Ich konnte es nicht abschließen: Ich habe es mehrmals versucht, und es scheiterte jedes Mal "
                      "gleich. Wie möchtest du weitermachen?",
                "it": "Non sono riuscito a finirlo: ho provato più volte e falliva sempre allo stesso modo. Come vuoi "
                      "procedere?",
                "pt": "Não consegui terminar: tentei várias vezes e falhava sempre da mesma forma. Como queres "
                      "continuar?"}
# The turn reached its limit of steps: said in words too (until 12 Dec 2026 only a dim line on the screen, so nothing
# was heard, and the conversation kept no answer: in pilot 5's exam 1 % of the 35B's conversations and 3.5 % of the
# 4B's ended that way).
# OSYR's note at the end of the person's last message while a call rings (outgoing)
RINGING_NOTE = ("[a call is ringing now: only if this message asks to answer it or to refuse it, osyr call answer or "
                "osyr call hangup; otherwise leave it]")
# An ordinary reply that is a tool call written as words (not run): what is left of it, then this line
CALL_SAID = {"es": "No he podido dar el paso siguiente. Pídemelo otra vez.",
             "en": "I could not take the next step. Ask me again.",
             "fr": "Je n'ai pas pu faire l'étape suivante. Redemande-le-moi.",
             "ca": "No he pogut fer el pas següent. Torna-m'ho a demanar.",
             "de": "Ich konnte den nächsten Schritt nicht ausführen. Bitte frag noch einmal.",
             "it": "Non sono riuscito a fare il passo successivo. Chiedimelo di nuovo.",
             "pt": "Não consegui dar o passo seguinte. Pede-me outra vez."}
STEPS_SAID = {"es": "Esto me está llevando muchos pasos y aún no he terminado. Di «sigue» y continúo.",
              "en": "This is taking me many steps and I have not finished yet. Say \"go on\" and I will continue.",
              "fr": "Cela me demande beaucoup d'étapes et je n'ai pas encore fini. Dis « continue » et je poursuis.",
              "ca": "Això m'està portant molts passos i encara no he acabat. Digues «continua» i segueixo.",
              "de": "Das braucht viele Schritte, und ich bin noch nicht fertig. Sag „weiter“, dann mache ich weiter.",
              "it": "Mi sta richiedendo molti passaggi e non ho ancora finito. Di' «continua» e vado avanti.",
              "pt": "Isto está a levar-me muitos passos e ainda não terminei. Diz «continua» e eu prossigo."}
# A reply that stops arriving (12 Dec 2026, the owner's laptop: the 35B was busy, the reply never reached the chat and
# it waited 9 minutes until Esc; the only limit was a 600 s socket timeout). No data at all for this long ends the
# wait, and the person is told. Before the answer begins the limit follows what is to be read: SILENT_FACTOR times
# the estimated read time (unread tokens at the speed measured on that server) plus SILENT_EXTRA_S, never under
# SILENT_FLOOR_S; with no estimate (a local server, or no speed measured yet) the old 600 s. Once the answer is
# flowing a gap of SILENT_ANSWER_S is a stall (the 35B writes about 9 tokens a second; its progress chunks and
# tokens each count as data). A first reply that legitimately took 407 s (9 Dec) is far inside its own limit.
# The floor is 300 s (12 Dec 2026, review): on the shared remote server a request queued behind another client gets no
# data at all until that one is done, and 150 s cut it off; a local server has no estimate and keeps SILENT_UNKNOWN_S.
SILENT_FLOOR_S = 300
SILENT_EXTRA_S = 90
SILENT_FACTOR = 2.5
SILENT_UNKNOWN_S = 600
SILENT_ANSWER_S = 120
SILENT_SAID = {"es": "El servidor no ha respondido a tiempo y he dejado de esperar. Repite la petición, por favor.",
               "en": "The server did not answer in time and I stopped waiting. Please repeat the request.",
               "fr": "Le serveur n'a pas répondu à temps et j'ai arrêté d'attendre. Répète la demande, s'il te plaît.",
               "ca": "El servidor no ha respost a temps i he deixat d'esperar. Repeteix la petició, si us plau.",
               "de": "Der Server hat nicht rechtzeitig geantwortet, und ich habe aufgehört zu warten. Bitte wiederhole die Anfrage.",
               "it": "Il server non ha risposto in tempo e ho smesso di aspettare. Ripeti la richiesta, per favore.",
               "pt": "O servidor não respondeu a tempo e deixei de esperar. Repete o pedido, por favor."}


# A remote provider (21 Dec 2026, the owner's laptop: the first message after an update got no answer for 5 minutes,
# the SILENT_FLOOR_S, and nothing told the person). The real complaint was the silence, so the person is now told while
# it lasts (REMOTE_NOTE_S: "Still waiting for X... n s so far."), and the limits stay generous (review of 21 Dec: shorter
# ones cut healthy requests). A shared llama.cpp server batches other clients' long prompts with ours (gaps of 55 s
# and more in the middle of an answer), a busy single-slot server queues the request with nothing sent back, a proxy
# may buffer, and a reasoning model may think in silence after its first chunk.
# REMOTE_START_S: no data at all before the answer begins (connecting, the headers, the first piece of the answer),
# when nothing better is known; a remote llama.cpp server with a measured speed gets the estimate of its read
# (silent_limit), never less than this. Between the events of a stream: each event (a progress chunk, a ping) starts
# the count again.
# REMOTE_ANSWER_S: the gap between pieces once the answer flows: the same as the model of this computer.
# REMOTE_NOTE_S: after these many seconds without an answer the person is told, once at each (still_waiting), counted
# from the turn's first attempt when the request was tried again.
REMOTE_START_S = 180
REMOTE_ANSWER_S = 120
REMOTE_NOTE_S = (10, 45, 120)
STILL_WAITING = {"es": "Sigo esperando a {name}... {n} s hasta ahora.",
                 "en": "Still waiting for {name}... {n} s so far.",
                 "fr": "J'attends toujours {name}... {n} s déjà.",
                 "ca": "Continuo esperant {name}... {n} s fins ara.",
                 "de": "Ich warte weiter auf {name}... schon {n} s.",
                 "it": "Sto ancora aspettando {name}... {n} s finora.",
                 "pt": "Continuo à espera de {name}... {n} s até agora."}
LOCAL_RESTARTING = {"es": "El modelo de este ordenador se está reiniciando; espero a que termine y lo intento otra vez.",
                    "en": "The model on this computer is restarting; waiting for it and trying again.",
                    "fr": "Le modèle de cet ordinateur redémarre ; j'attends qu'il soit prêt et je réessaie.",
                    "ca": "El model d'aquest ordinador s'està reiniciant; espero que acabi i ho torno a provar.",
                    "de": "Das Modell dieses Computers startet neu; ich warte darauf und versuche es noch einmal.",
                    "it": "Il modello di questo computer si sta riavviando; aspetto che sia pronto e riprovo.",
                    "pt": "O modelo deste computador está a reiniciar; espero que fique pronto e tento outra vez."}
LOCAL_BACK_S = 300   # the longest wait for the local model to answer /health again after a restart


def local_back(p, limit=LOCAL_BACK_S, sleep=time.sleep):
    """True when the local model answers /health again (a restart of it, as /gpu or /model make, takes minutes). The
    guard wakes it for this look; a request that got an empty answer or a 502/503 meanwhile never reached a model."""
    root = p["url"].rstrip("/")
    root = root[:-3] if root.endswith("/v1") else root
    end = time.monotonic() + limit
    while True:
        try:
            with urllib.request.urlopen(root + "/health", timeout=5) as r:
                if r.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        if time.monotonic() >= end:
            return False
        sleep(3)


RETRYING = {"es": "{name} no ha respondido; lo intento una vez más.",
            "en": "{name} has not answered; trying once more.",
            "fr": "{name} n'a pas répondu ; j'essaie encore une fois.",
            "ca": "{name} no ha respost; ho torno a provar una vegada.",
            "de": "{name} hat nicht geantwortet; ich versuche es noch einmal.",
            "it": "{name} non ha risposto; riprovo ancora una volta.",
            "pt": "{name} não respondeu; tento mais uma vez."}
REMOTE_SILENT_SAID = {
    "es": "{name} no ha respondido a tiempo y he dejado de esperar. Prueba de nuevo en un momento, o cambia al modelo de este ordenador con /ai local.",
    "en": "{name} did not answer in time and I stopped waiting. Try again in a moment, or switch to this computer's own model with /ai local.",
    "fr": "{name} n'a pas répondu à temps et j'ai arrêté d'attendre. Réessaie dans un instant, ou passe au modèle de cet ordinateur avec /ai local.",
    "ca": "{name} no ha respost a temps i he deixat d'esperar. Prova-ho de nou d'aquí a una estona, o canvia al model d'aquest ordinador amb /ai local.",
    "de": "{name} hat nicht rechtzeitig geantwortet, und ich habe aufgehört zu warten. Versuch es gleich noch einmal oder wechsle mit /ai local zum Modell dieses Computers.",
    "it": "{name} non ha risposto in tempo e ho smesso di aspettare. Riprova tra un momento, oppure passa al modello di questo computer con /ai local.",
    "pt": "{name} não respondeu a tempo e deixei de esperar. Tenta de novo daqui a pouco, ou muda para o modelo deste computador com /ai local."}


def is_remote(sess):
    """A remote provider (not the model of this computer, which is what a fallback also uses). A provider without the
    "local" key is a remote one, as everywhere else in the chat (not p.get("local")); no provider is not."""
    p = getattr(sess, "provider", None)
    return bool(p) and not p.get("local")


def silent_limit(unread, tps, remote=False):
    """Seconds without any data from the server before its answer begins, after which the wait ends."""
    if unread is None or not tps:
        return REMOTE_START_S if remote else SILENT_UNKNOWN_S
    return max(REMOTE_START_S if remote else SILENT_FLOOR_S, SILENT_FACTOR * unread / tps + SILENT_EXTRA_S)


def answer_limit(sess):
    """Seconds without data between the pieces of an answer that is flowing."""
    return REMOTE_ANSWER_S if is_remote(sess) else SILENT_ANSWER_S


class Timers:
    """Several threading.Timers cancelled together (wait_notice returns one of these)."""

    def __init__(self, timers):
        self.timers = timers

    def cancel(self):
        for t in self.timers:
            t.cancel()


class ServerSilent(TimeoutError):
    """The server sent nothing for longer than silent_limit allows (before its answer, or in the middle of it).
    limit: the seconds that applied; heard: something came back (the headers, a byte) before the silence."""

    def __init__(self, seconds, phase, limit=None, heard=False):
        super().__init__(f"no data for {seconds:.0f} s ({phase})")
        self.seconds, self.phase, self.limit, self.heard = seconds, phase, limit, heard


def answer_began(sess):
    """The answer has begun (sess.arrived): decided under the request's wait lock, so that a "still waiting" note is
    either printed whole before the first word or not at all (wait_notice). An answer after a resume also proves that
    the connections work again (warmup.first_byte_limit)."""
    try:
        sess.resume_proved = warmup.resumed_at(warmup.uptime())
    except Exception:  # noqa: BLE001 (only a hint)
        pass
    lock = getattr(sess, "wait_lock", None)
    if lock is None:
        sess.arrived = True
        return
    with lock:
        sess.arrived = True


def ran_steps(messages, start):
    """A tool result of this turn that came from a call of the model: the listings written after the person's own
    words under "fixed" (open_named: ids open_<app>) are not steps, nothing was run."""
    return any(m.get("role") == "tool" and not (m.get("listing") and str(m.get("tool_call_id") or "").startswith("open_"))
               for m in messages[start + 1:])


# A tool call written as words. A request that allows no call (last_word: tool_choice none) is answered by some
# models with their call all the same, written out in the text: `<tool_call>\n<function=shell>...`. 12 Dec 2026,
# pilot 5's exam: 159 of the 35B's 7,128 conversations and 529 of the fine-tuned 4B's 6,442 ended with those words as
# the answer, every one after "[stopped: the assistant kept repeating the same step]". They are never run, shown or
# spoken: what the person gets is the text before them and the fixed line.
CALL_MARKS = ("<tool_call>", "<function=")
CALL_TEXT = re.compile(r"<tool_call>.*?(?:</tool_call>|\Z)|<function=.*?(?:</function>|\Z)|</tool_call>|</function>", re.S)


def without_call_text(text):
    """The text with every tool call written as words taken out."""
    return CALL_TEXT.sub("", text or "").strip()


class CallTextGate:
    """What may be shown of a reply's text as it arrives: everything up to the first tool call written as words,
    nothing after it. The end of a piece that may be the start of such a mark waits for the next piece."""

    def __init__(self):
        self.held, self.shut = "", False

    def feed(self, piece):
        if self.shut:
            return ""
        text = self.held + piece
        found = [i for i in (text.find(m) for m in CALL_MARKS) if i >= 0]
        if found:
            self.shut, self.held = True, ""
            return text[:min(found)]
        cut = len(text)
        for i in range(max(0, len(text) - max(map(len, CALL_MARKS)) + 1), len(text)):
            if text[i] == "<" and any(m.startswith(text[i:]) for m in CALL_MARKS):
                cut = i
                break
        self.held = text[cut:]
        return text[:cut]

    def end(self):
        out, self.held = ("" if self.shut else self.held), ""
        return out


# The words that tell a question's language apart: each language's own words, those far more typical of it than of
# the other six (nothing two Romance languages share: "les", "per", "para", "el", "l'" and "d'" count for nobody;
# "l'oreal" is no evidence of Catalan). detect_language scores all seven and picks one only by a clear margin.
TURN_WORDS = {
    "es": "los las mis añade añadir añádele pon ponme quiero quieres qué también recuérdame recuerdame recuerda "
          "llama llamar llámame cuánto cuál cómo dónde hoy tiempo tengo hay hace batería estoy puedes dime "
          "muéstrame muestrame enséñame mañana",
    "en": "the my to and please add what what's whats is it of i remind call weather battery how much tomorrow today "
          "list shopping show open can you do have stock set are for with tell me about on",
    "fr": "le ma mon mes ajoute ajouter mets mettre veux voudrais rappelle appelle appeler quelle quel est je pour avec "
          "du des plaît météo meteo demain aujourd'hui peux vous dis montre ouvre courses ça et pas "
          "combien batterie",
    "ca": "els amb meu meva meus aquest aquesta vull voldria afegeix posa esborra també què és avui demà bateria "
          "llista truca trucar recorda recordar tinc puc pots quin quina quant obre digues estic dona",
    "de": "der die das und ich mein meine meinen bitte ist nicht mit erinnere erinnern rufe anrufen ruf wetter akku "
          "morgen heute einkaufsliste füge hinzu wie viel zeig zeige öffne kannst du mir was wann zu auf von "
          "brauche habe",
    "it": "gli della nella dello mio mia mie miei voglio vorrei aggiungi metti favore grazie anche questo questa ricordi "
          "ricorda ricordami chiamare chiama domani oggi batteria meteo spesa quale come mostrami apri dimmi "
          "sono posso puoi ho di delle dei",
    "pt": "não nao uma meu minha minhas você voce quero põe poe acrescenta também obrigado obrigada lembra lembrar "
          "lembre ligar liga amanhã hoje previsão estou tenho pode mostra diz os as do da dos das são ao pra "
          "compras",
}
# a letter (or sign) only one of the seven writes counts twice
TURN_CHARS = {"es": "ñ¿¡", "pt": "ãõ", "de": "äöüß", "fr": "œ", "ca": "·"}
_TURN_INDEX = {}
for _lang, _words in TURN_WORDS.items():
    for _w in _words.split():
        _TURN_INDEX.setdefault(_w, set()).add(_lang)
# (a word listed by two languages counts for neither)
_TURN_INDEX = {w: next(iter(ls)) for w, ls in _TURN_INDEX.items() if len(ls) == 1}
TURN_MIN_SCORE = 2   # evidence the best language needs...
TURN_MARGIN = 2      # ...and its lead over the second best


def detect_language(text):
    """The language of a typed request from its words, one of es, en, fr, ca, de, it, pt; None when it is not
    clear (short, brand names, greetings, words the languages share): the caller then uses its own fallback."""
    t = str(text or "").lower()
    score = {}
    for w in re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", t):   # (an apostrophe's first part: l', d', qu': no evidence)
        lang = _TURN_INDEX.get(w)
        if lang is None and "'" in w:   # (recorda'm: the word before it; l'ajoute: the word after it)
            before, after = w.split("'", 1)
            lang = _TURN_INDEX.get(before) or _TURN_INDEX.get(after)
        if lang:
            score[lang] = score.get(lang, 0) + 1
    for lang, chars in TURN_CHARS.items():
        if any(c in t for c in chars):
            score[lang] = score.get(lang, 0) + 2
    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    if not ranked or ranked[0][1] < TURN_MIN_SCORE:
        return None
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < TURN_MARGIN:
        return None
    return ranked[0][0]


# A remote llama.cpp server with at least this context is given every application's tools from the start
# (all_tools: opening one would change the tools, which its template writes before everything else). All the
# tools are some 14,000 tokens (the applications' 11,601 more than their use_ tools, 8 Dec 2026): with 32,768 the
# history would keep about 7,000 and be trimmed every turn, which breaks the saved prefix anyway. A fixed size,
# not a share of the context: one rule that is easy to check against the one server there is (65,536)
FULL_TOOLS_CTX = 65536
# ...and only when reading all of that fixed prompt with nothing kept (a server just started, or a prompt that
# changed with an update) takes at most this many seconds at the prompt-reading speed measured on that server
# (Speeds). 8 Dec 2026: on the VPS's CPU (33 tokens/s) the ~22,500 tokens were 11 minutes before a first word,
# and the warm-up meant to read them ahead was cut by the proxy. Otherwise the applications' use_ tools, as before.
COLD_READ_S = 30
# Under "fixed": a context smaller than this gets an application's tools in fewer words (Agent.open_listing)
COMPACT_CTX = 12288
FIRST_NOTICE_S = 8   # no first word after this many seconds: the person is told once in the turn (wait_notice)
NOTICE_MIN_S = 15    # ...when what is left to read is estimated at this or more (or cannot be estimated, first request)
# What is said then, in the person's language, one short sentence per cause with the time inside it: (the first
# request of the chat: the instructions; the tool list changed because an application was opened: {app}; the tool
# list changed, app unknown; any other), the time ("{n}" minutes, under a minute, "a while" when it cannot be
# estimated) and the advice. 9 Dec 2026: an 8-minute wait after opening News said only "reading": the person now
# hears why and what helps (/new, only when it would help).
NOTICES = {
    "es": ("Leyendo mis instrucciones: la primera respuesta tarda {t}.",
           "Al abrir {app} tengo que releer la conversación: tardaré {t}.",
           "Al cambiar mis herramientas tengo que releer la conversación: tardaré {t}.",
           "Estoy leyendo: la respuesta tarda {t}.",
           "unos {n} min", "menos de un minuto", "un poco", "Con /new irá más rápido."),
    "en": ("Reading my instructions: the first answer takes {t}.",
           "Opening {app} means re-reading the conversation: it will take {t}.",
           "My tools changed, so I have to re-read the conversation: it will take {t}.",
           "Reading: the answer takes {t}.",
           "about {n} min", "under a minute", "a while", "/new makes it faster."),
    "fr": ("Je lis mes instructions : la première réponse prend {t}.",
           "En ouvrant {app}, je dois relire la conversation : cela prend {t}.",
           "Mes outils ont changé, je dois relire la conversation : cela prend {t}.",
           "Je lis : la réponse prend {t}.",
           "environ {n} min", "moins d'une minute", "un moment", "Avec /new, ce sera plus rapide."),
    "ca": ("Llegint les meves instruccions: la primera resposta triga {t}.",
           "En obrir {app} haig de rellegir la conversa: trigaré {t}.",
           "En canviar les meves eines haig de rellegir la conversa: trigaré {t}.",
           "Estic llegint: la resposta triga {t}.",
           "uns {n} min", "menys d'un minut", "una estona", "Amb /new anirà més de pressa."),
    "de": ("Ich lese meine Anweisungen: Die erste Antwort dauert {t}.",
           "Beim Öffnen von {app} muss ich das Gespräch neu lesen: Das dauert {t}.",
           "Meine Werkzeuge haben sich geändert, ich muss das Gespräch neu lesen: Das dauert {t}.",
           "Ich lese: Die Antwort dauert {t}.",
           "etwa {n} Minuten", "weniger als eine Minute", "einen Moment", "Mit /new geht es schneller."),
    "it": ("Sto leggendo le mie istruzioni: la prima risposta richiede {t}.",
           "Aprendo {app} devo rileggere la conversazione: richiede {t}.",
           "I miei strumenti sono cambiati e devo rileggere la conversazione: richiede {t}.",
           "Sto leggendo: la risposta richiede {t}.",
           "circa {n} min", "meno di un minuto", "un po'", "Con /new sarà più veloce."),
    "pt": ("A ler as minhas instruções: a primeira resposta demora {t}.",
           "Ao abrir {app} tenho de reler a conversa: demora {t}.",
           "As minhas ferramentas mudaram e tenho de reler a conversa: demora {t}.",
           "A ler: a resposta demora {t}.",
           "cerca de {n} min", "menos de um minuto", "um pouco", "Com /new será mais rápido."),
}
NEW_HINT_S = 120       # the advice to start over (/new) is given at this estimate or more...
NEW_HINT_TOKENS = 4000  # ...and when this many tokens of the conversation are to be read
# The applications' names in the person's language (no table existed: the manifests and the status line have only
# es and en for some); an application not listed shows its id
APP_NAMES = {
    "es": {"agenda": "Agenda", "browser": "el Navegador", "contacts": "Contactos", "diagrams": "Diagramas",
           "documents": "Documentos", "mail": "Correo", "maps": "Mapas", "music": "Música", "news": "Noticias",
           "notes": "Notas", "photos": "Fotos", "sheets": "Hojas de cálculo", "slides": "Presentaciones",
           "videos": "Vídeos", "weather": "el tiempo"},
    "en": {"agenda": "Agenda", "browser": "the Browser", "contacts": "Contacts", "diagrams": "Diagrams",
           "documents": "Documents", "mail": "Mail", "maps": "Maps", "music": "Music", "news": "News",
           "notes": "Notes", "photos": "Photos", "sheets": "Sheets", "slides": "Slides", "videos": "Videos",
           "weather": "Weather"},
    "fr": {"agenda": "l'Agenda", "browser": "le Navigateur", "contacts": "Contacts", "diagrams": "Diagrammes",
           "documents": "Documents", "mail": "Courrier", "maps": "Cartes", "music": "Musique", "news": "Actualités",
           "notes": "Notes", "photos": "Photos", "sheets": "Tableur", "slides": "Présentations", "videos": "Vidéos",
           "weather": "Météo"},
    "ca": {"agenda": "Agenda", "browser": "el Navegador", "contacts": "Contactes", "diagrams": "Diagrames",
           "documents": "Documents", "mail": "Correu", "maps": "Mapes", "music": "Música", "news": "Notícies",
           "notes": "Notes", "photos": "Fotos", "sheets": "Fulls de càlcul", "slides": "Presentacions",
           "videos": "Vídeos", "weather": "El temps"},
    "de": {"agenda": "Kalender", "browser": "Browser", "contacts": "Kontakte", "diagrams": "Diagramme",
           "documents": "Dokumente", "mail": "E-Mail", "maps": "Karten", "music": "Musik", "news": "Nachrichten",
           "notes": "Notizen", "photos": "Fotos", "sheets": "Tabellen", "slides": "Präsentationen",
           "videos": "Videos", "weather": "Wetter"},
    "it": {"agenda": "Agenda", "browser": "il Browser", "contacts": "Contatti", "diagrams": "Diagrammi",
           "documents": "Documenti", "mail": "Posta", "maps": "Mappe", "music": "Musica", "news": "Notizie",
           "notes": "Note", "photos": "Foto", "sheets": "Fogli di calcolo", "slides": "Presentazioni",
           "videos": "Video", "weather": "Meteo"},
    "pt": {"agenda": "Agenda", "browser": "o Navegador", "contacts": "Contactos", "diagrams": "Diagramas",
           "documents": "Documentos", "mail": "Correio", "maps": "Mapas", "music": "Música", "news": "Notícias",
           "notes": "Notas", "photos": "Fotos", "sheets": "Folhas de cálculo", "slides": "Apresentações",
           "videos": "Vídeos", "weather": "Meteorologia"},
}


class Speeds:
    """How fast each provider reads a prompt (tokens a second), from the timings a llama.cpp server returns
    with every answer, kept between chats in the state folder (prefill.json, one line per provider: no words).
    A read of fewer than BIG tokens says little next to a big one (small batches run slower), so it only
    counts while nothing bigger was measured."""
    BIG = 256

    def __init__(self, path=None):
        self.path = path

    def file(self):
        return self.path or os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                                         "osyr", "prefill.json")

    @staticmethod
    def key(p):
        return f"{p.get('name')}|{p.get('url')}|{p.get('model') or ''}"

    def load(self):
        try:
            with open(self.file()) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, p):
        v = self.load().get(self.key(p)) if p else None
        try:
            return float(v["tps"]) if isinstance(v, dict) and float(v.get("tps") or 0) > 0 else None
        except (TypeError, ValueError):
            return None

    def record(self, p, n, ms):
        """One read measured: n tokens in ms milliseconds. Returns its speed (None if it says nothing)."""
        try:
            n, ms = int(n or 0), float(ms or 0)
        except (TypeError, ValueError):
            return None
        if n < 16 or ms <= 0:
            return None
        tps = n * 1000.0 / ms
        data = self.load()
        old = data.get(self.key(p)) if isinstance(data.get(self.key(p)), dict) else None
        old_n = int(old.get("n") or 0) if old else 0
        if old and old_n >= self.BIG > n:
            return tps
        new = tps if not old or old_n < self.BIG <= n else 0.5 * float(old.get("tps") or tps) + 0.5 * tps
        data[self.key(p)] = {"tps": round(new, 1), "n": n, "t": int(time.time())}
        try:
            os.makedirs(os.path.dirname(self.file()), exist_ok=True)
            tmp = self.file() + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, self.file())
        except OSError:
            pass
        return tps


def answers(chunk):
    """Has this streamed chunk anything of the answer (text, a tool call, reasoning)? A role alone, a null content,
    the prompt's progress, usage or timings are not: the server is still reading."""
    for c in chunk.get("choices") or []:
        d = c.get("delta") or {}
        if d.get("content") or d.get("tool_calls") or d.get("reasoning_content") or d.get("reasoning"):
            return True
    return False


def notice_line(lang, case, seconds, app=None, unread=None):
    """The words said when the first word is slow to come (wait_notice): the cause, the time in the sentence, and
    /new when starting over would help (the wait is NEW_HINT_S or more and NEW_HINT_TOKENS or more are to be read).
    case: "first" (the instructions), "tools" (the tool list changed: app, if known) or "other"."""
    lang = (lang or "en")[:2]
    w = NOTICES.get(lang, NOTICES["en"])
    if case == "tools":
        name = (APP_NAMES.get(lang, APP_NAMES["en"]).get(app) or str(app).replace("_", " ").title()) if app else None
        line = w[1].replace("{app}", name) if name else w[2]
    else:
        line = w[0] if case == "first" else w[3]
    t = w[6] if seconds is None else w[5] if seconds < 60 else w[4].format(n=max(1, round(seconds / 60)))
    line = line.replace("{t}", t)
    if case != "first" and seconds is not None and seconds >= NEW_HINT_S and (unread or 0) >= NEW_HINT_TOKENS:
        line += " " + w[7]
    return line


def spoken_notice(line, lang):
    """The notice as the hands-free voice says it: without the advice to type /new (a heard "/new" is never run as a
    command: osyr-chat takes heard words as words), which stays on the screen, where it can be typed."""
    w = NOTICES.get((lang or "en")[:2], NOTICES["en"])
    return line[:-len(w[7]) - 1] if line.endswith(" " + w[7]) else line


# Under "fixed", an application named in the person's language is listed after their message as one named in
# English is (Agent.open_named; 9 Dec 2026, bench ft1: "borra la nota entera de Ideas para el viaje" listed nothing,
# and the 35B answered "La nota está en la papelera" without a call). The words that name each application in the
# seven languages, singular and plural (APP_NAMES alone gave only the plurals: "öffne das Dokument", "apri la
# mappa" listed nothing), with the one-word names of APP_NAMES. Listing an extra application costs only tokens and
# missing one let the model make up an answer, so they lean to finding it; but a word that names an application
# only in some phrases is taken out of those (APP_TRAPS: "la carte bancaire" is no map, "ponte en contacto" no
# contact, "la nota del examen" no note). A word with a space is matched as a phrase (the weather's "qué tiempo":
# "tiempo" alone is everyday time). apps_named compares them without accents and in lower case.
# App-hopping (pilot 3, 11 Dec 2026, news-addsite: "add this paper to my news" went use_notes, notes_find "paper", then
# use_slides, and so on, never to the news). After two different applications have answered a search with nothing in
# one turn, the result of that second search says where the request most likely belongs: the first of these whose
# words are in the question and which the model has not already searched. Words, without accents, of the seven languages
# Days and clock words of the seven languages (accents removed): "Monday at 10", "lunes a las 10", "montag um 10",
# "lundi a 10h", "lunedi alle 10", "segunda as 10", "dilluns a les 10:00": a request that puts something at a day and
# an hour is about the calendar, whatever the noun (a physio, a class, a dinner)
_DAYS = (r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|lunes|martes|miercoles|jueves|"
         r"viernes|sabado|domingo|manana|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|demain|montag|dienstag|"
         r"mittwoch|donnerstag|freitag|samstag|sonntag|morgen|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica|"
         r"domani|segunda|terca|quarta|quinta|sexta|amanha|dilluns|dimarts|dimecres|dijous|divendres|dissabte|diumenge|dema)")
_CLOCK = (r"(\d{1,2}[:h.]\d\d|\d{1,2} ?(am|pm|h|uhr|horas?|heures?|ore|hores)\b|"
          r"\b(at|a las?|a les|um|alle|as|as|a|ab|vers) \d{1,2}\b|\b(en punto|o.?clock|ten|noon|midday|mediodia|midi|mittag)\b)")
_WHEN = _DAYS + r"\b.{0,30}?" + _CLOCK
_WHEN_BACK = _CLOCK + r".{0,30}?\b" + _DAYS + r"\b"
LIKELY_APP = (
    ("news", r"\b(papers?|newspapers?|news|news ?sites?|rss|feeds?|bbc|headlines?|periodicos?|noticias?|noticies|"
             r"actualites?|actus?|infos|journaux|quotidien|zeitung|nachrichten|giornale|notizie|jornal)\b"
             r"|alert(a|e|s)?\b.*\b(news|noticias)"),
    ("mail", r"\b(e-?mails?|mails?|correos?|correus?|courriels?|mensajes?|messages?|mensagens?|missatges?|inbox|bandeja|"
             r"posta|nachricht\w*|notify|notifica\w*|prevenir|avisa\w*|escribe a|write to|ecris a|schreib\w* (an|ihm|ihr)|"
             r"scrivi a|dile|digues|avvisa\w*|previens|informe\w*)\b"
             r"|\b(tell|inform|warn) (?!me\b|us\b|it\b|the\b|my\b|a\b|if\b|what\b)\w+|\blet (?!me\b|us\b|it\b)\w+ know\b"
             r"|\bsag\w* \w+ bescheid\b"),
    ("agenda", r"\b(appointments?|meetings?|citas?|reuniones?|reunions?|rendez-vous|termine?|appuntamenti?|"
               r"agenda|calendars?|calendarios?|calendriers?|calendaris?|kalender|compromissos?|reschedul\w*|re-?book\w*|"
               r"postpon\w*|reprogram\w*|aplaz\w*|pospon\w*|reagend\w*|remarc\w*|ajorn\w*|verleg\w*|verschieb\w*|"
               r"rinvi\w*|rimand\w*|diary|schedule)\b|" + _WHEN + "|" + _WHEN_BACK),
    ("contacts", r"\b(contacts?|contactos?|contactes?|contatti?|kontakte?|phone numbers?|telefono|telefon)\b"),
    ("music", r"\b(songs?|music|canciones|cancion|cancons?|musica|musique|lieder|canzoni|playlists?|musik|chansons?|"
              r"cancao|cancoes)\b"),
    ("maps", r"\b(map|maps|route|directions?|mapa|ruta|itinerari[oe]?|landkarte|stadtplan|mappa)\b"),
    ("weather", r"\b(weather|forecast|rain|clima|lluvia|meteo|wetter|pluie|pioggia|el tiempo|el temps|il tempo|o tempo|"
                r"temperatures?|snow|nieve|neige|schnee|neve|umbrella|paraguas|parapluie|regen)\b"),
    ("diagrams", r"\b(diagrams?|flowcharts?|diagramas?|diagrames|diagrammes?|organigram\w*|mind ?maps?|mapas? mentai?l(es)?|"
                 r"cartes? mentales?|mapes? mentals?|mappe? mentali?|mindmaps?)\b"),
    ("documents", r"\b(documents?|documentos?|dokument\w*|documenti|docs?|letters?|essays?|cartas?|lettres?)\b"),
    ("sheets", r"\b(spreadsheets?|sheets?|hojas?|hojas? de calculo|planillas?|planilhas?|folhas?|tableur|tableurs?|"
               r"feuilles?|fulls? de calcul|tabelle|tabellen|foglio|fogli|arbeitsblat\w*)\b"),
    ("slides", r"\b(slides?|presentations?|presentacion(es)?|diapositivas?|diapos?|diapositives|decks?|powerpoints?|"
               r"folien|prasentation\w*|presentazion\w*|apresentac\w*)\b"),
    ("photos", r"\b(photos?|pictures?|fotos?|fotografias?|bilder|images?|imagenes?|imatges?|imagens?|immagini)\b"),
    ("notes", r"\b(notes?|notas?|notizen?|apuntes?|memos?|appunti|apunts?)\b"),
)
# (a web address says little: it is only guessed when no application's own word is in the request)
LIKELY_WEAK = ("browser", r"\b(websites?|web pages?|urls?|https?|www|pagina web|sitio web|browser|navegador|navigateur|"
                          r"navigatore|internet)\b|\b[\w-]+\.(com|org|net|es|fr|de|it|pt|uk|cat)\b")
EMPTY_FIND_CAPS = {"find", "search", "list"}


def empty_find(res):
    """Did this result answer a search with nothing? (ok, and its 'total' is 0 or every list in it is empty)"""
    data = res.get("data") if isinstance(res, dict) else None
    if not isinstance(res, dict) or res.get("ok") is not True or not isinstance(data, dict):
        return False
    if data.get("total") == 0:
        return True
    lists = [v for v in data.values() if isinstance(v, list)]
    return bool(lists) and not any(lists)


def likely_apps(question):
    """Every application whose LIKELY_APP words are in the request (hop_refusal: a request may point to two, "a mind
    map", "the weather in the news")."""
    text = "".join(c for c in unicodedata.normalize("NFD", str(question or "").lower()) if unicodedata.category(c) != "Mn")
    return {app for app, pattern in LIKELY_APP + (LIKELY_WEAK,) if re.search(pattern, text)}


def likely_app(question, skip):
    """The application a request most likely belongs to by its words, not in skip; None if none shows."""
    text = "".join(c for c in unicodedata.normalize("NFD", str(question or "").lower()) if unicodedata.category(c) != "Mn")
    for app, pattern in LIKELY_APP + (LIKELY_WEAK,):
        if app not in skip and re.search(pattern, text):
            return app
    return None


APP_WORDS_BY_APP = {
    "agenda": "agenda agendas calendar calendars calendario calendarios calendrier calendriers calendari calendaris "
              "kalender termin termine calendário calendários appointment appointments cita citas",
    "browser": "browser browsers navegador navegadores navegadors navigateur navigateurs navigatore web "
               "bookmark bookmarks bookmarked marcador marcadores marcadors lesezeichen segnalibri "
               "segnalibro history historial historique verlauf cronologia historico navigationsverlauf browserverlauf|marque pages|marque page",
    "contacts": "contact contacts contacto contactos contacte contactes kontakt kontakte contatto contatti",
    "diagrams": "diagram diagrams diagrama diagramas diagrames diagramme diagrammes diagramm diagramma diagrammi "
                "flowchart flowcharts organigrama organigramme organigrammes logigramme logigrammes flussdiagramm "
                "flussdiagramme ablaufdiagramm fluxograma fluxogramas",
    "documents": "document documents documento documentos dokument dokumente documenti doc docs",
    "mail": "mail mails email emails correo correos correu correus courrier courriel courriels posta "
            "correio correios nachricht",
    "maps": "map maps mapa mapas mapes carte cartes karte karten mappa mappe",
    "music": "music musica musicas musique musik song songs cancion canciones chanson chansons cancao cancoes "
             "canco cancons lied lieder canzone canzoni",
    "news": "news noticia noticias noticies actualite actualites actu actus nachrichten notizia notizie headlines "
            "titulares|les nouvelles",
    "notes": "note notes nota notas notiz notizen",
    "photos": "photo photos foto fotos fotografia fotografias fotografie fotografies picture pictures bild bilder",
    "sheets": "sheet sheets spreadsheet spreadsheets tableur tabelle tabellen excel calculo calcul calcolo",
    "slides": "slide slides presentacion presentaciones presentacio presentacions presentation presentations "
              "prasentation prasentationen presentazione presentazioni apresentacao apresentacoes diapositiva "
              "diapositivas diapositives diapo diapos folie folien foliensatz",
    "videos": "video videos",
    "weather": "weather forecast clima wetter wettervorhersage meteo meteorologia meteorologie pronostico "
               "previsao|qué tiempo|que tiempo|el tiempo en|el tiempo de|el tiempo para|el tiempo mañana|"
               "el tiempo hoy|tiempo hace|tiempo hará|tiempo va a hacer|quel temps|el temps a|el temps de|"
               "quin temps|che tempo|il tempo a|il tempo di|que tempo|o tempo em|o tempo para|tempo faz|"
               "esta el tiempo|estara el tiempo|temps qu il fait|quin temps|va a llover|va a nevar|will it rain|will it snow|is it going to rain",
}
# Phrases in which a word above names no application (taken out of the text before the words are looked for)
APP_TRAPS = (
    r"\b(?:en|in|em|im|nel|am)\s+(?:contact[eo]?|kontakt|contatto)\b",
    r"\bcontact(?:ar|e|er|ez|o|a)?\s+(?:con|with|avec|amb|com)\b", r"\bkontakt\s+(?:mit|zu|auf)\b",
    r"\bcartes?\s+(?:bancaire|de\s+cr[eé]dit|bleue|vitale|d'identit[eé]|de\s+visite|grise|cadeau|sim|postale|"
    r"de\s+fid[eé]lit[eé]|de\s+paiement|de\s+d[eé]bit)s?", r"\b[aà]\s+la\s+carte\b",
    r"\b(?:mit|per)\s+(?:der\s+)?karte\b", r"\bkarten?\s+(?:zahlen|bezahlen|spielen|für|fürs|zum|kaufen|"
    r"reservieren)\b", r"\bkarten\s+(?:gespielt|gekauft)\b",
    r"\bdocumentos?\s+(?:de\s+identi\w+|nacional|oficial(?:es)?|del\s+coche)\b", r"\bdocument\s+d'identit[eé]",
    r"\bdocumento\s+d'identit[aà]", r"\bnot[ae]s?\s+(?:del|de\s+la|de|en\s+el|dell'|del\s+l')?\s*"
    r"(?:examen|ex[aá]menes|esame|esami|exame|exames|selectividad|evaluaci[oó]n|asignatura|curso|trimestre)\b",
    r"\bnot[ae]s?\s+(?:media|final|finales|medias)\b", r"\b(?:sacar|saqu[eé]|sacado|sac[oó])\s+(?:una|buena|mala)?\s*nota\b",
    r"\bnota\s+bene\b",
    # The history of the clipboard is no history of the browser (12 Dec 2026, pilot 5, browser-history: "historial" took
    # the clipboard's history_list). The browser's history words (fixed form) leave these phrases alone
    r"\b(?:clipboard|portapapeles|presse[ -]papiers?|zwischenablage|appunti|area\s+de\s+transferencia|"
    r"porta[ -]?retalls)\s+(?:history|historial|historique|verlauf|cronologia|historico|historic)\b",
    r"\b(?:history|historial|historique|verlauf|cronologia|historico|historic)\s+(?:of\s+|del?\s+|du\s+|des\s+|di\s+|"
    r"della\s+|degli\s+|delle\s+|dei\s+|dos?\s+|das?\s+|dels?\s+|der\s+|von\s+)?(?:the\s+|my\s+|mi\s+|el\s+|le\s+|il\s+|o\s+|a\s+)?"
    r"(?:clipboard|portapapeles|presse[ -]papiers?|zwischenablage|appunti|area\s+de\s+transferencia|porta[ -]?retalls|"
    r"copias|copies|copy|copied|what\s+i\s+(?:copied|copy)|lo\s+que\s+(?:copie|copio))\b",
    # A sheet of paper is no Sheets (12 Dec 2026, pilot 5, scan-named/-feeder/-and-print: "Scan this sheet" opened the
    # spreadsheets). In English only: no other language's word for a paper sheet is one of the lists' words. Taken out
    # near the words of the scanner and the printer, and after the words that count paper (the "Sales sheet" of a
    # spreadsheet stays)
    r"\b(?:scan\w*|print\w*|photocop\w+|copies|feeder|scanner|tray|glass|paper)\b(?:\s+[\w']+){0,4}?\s+sheets?\b",
    r"\bsheets?\b[^.!?;]{0,40}?\b(?:scan\w*|print\w*|copies|feeder|scanner|tray|glass|same\s+pdf)\b",
    r"\b(?:next|another|each|every|single|one\s+more|\d+|two|three|four|five|six|seven|eight|nine|ten)\s+sheets?\b",
    r"\bsheets?\s+of\s+(?:paper|music|glass)\b",
)

# German writes an application's word at the end of a compound ("Leuchtturmfoto", "Wirtschaftsnachrichten",
# "Zahnarzttermin"): these words also name their application as the last part of a longer word, after at least
# three letters (10 Dec 2026). Not "karte" (Speisekarte, Fahrkarte) nor "bild" (Vollbild, Bildschirm's kin,
# Vorbild), and not the compounds in APP_PART_TRAPS.
APP_WORD_PARTS = {
    "photos": "foto fotos", "notes": "notiz notizen", "agenda": "kalender termin termine",
    "news": "nachrichten", "music": "musik lied lieder", "sheets": "tabelle tabellen",
    "slides": "folie folien prasentation prasentationen", "documents": "dokument dokumente",
    "contacts": "kontakt kontakte", "mail": "mail mails", "weather": "wetter", "videos": "video videos",
    "diagrams": "diagramm diagramme",
}
APP_PART_TRAPS = {"alufolie", "frischhaltefolie", "schutzfolie", "klarsichtfolie", "sprachnachrichten",
                  "sprachnachricht", "blickkontakt", "augenkontakt", "korperkontakt", "wackelkontakt", "sichtkontakt"}


class _AppWords(dict):
    """application -> its words (APP_WORDS_BY_APP and the one-word names of APP_NAMES), with the phrases that name
    none (traps)."""
    traps = ()
    parts = {}
    part_traps = set()


def _app_words():
    import unicodedata

    def plain(word):
        return "".join(c for c in unicodedata.normalize("NFD", word.lower()) if unicodedata.category(c) != "Mn")

    out = _AppWords()
    out.traps = tuple(re.compile(plain(t)) for t in APP_TRAPS)
    out.parts = {app: set(words.split()) for app, words in APP_WORD_PARTS.items()}
    out.part_traps = set(APP_PART_TRAPS)
    for app, words in APP_WORDS_BY_APP.items():
        first, *phrases = words.split("|")
        out.setdefault(app, set()).update(plain(w) for w in first.split() + phrases)
    for names in APP_NAMES.values():
        for app, name in names.items():
            word = re.sub(r"^(el|la|le|il|o|the|l')\s*", "", plain(name))
            if app != "weather" and re.fullmatch(r"\w+", word):
                out.setdefault(app, set()).update({app, word})
    return out


APP_WORDS = _app_words()

# Under "named" an application the request names gets its tools in the first request and fit() never closes it, so a
# word taken for a name by mistake costs a whole application's tools for the turn and puts a wrong one in front of the
# model (11 Dec 2026, review of pilot 5: "cita de Einstein" named the agenda, "He lied" music, "foto de pantalla" photos,
# "la carte du restaurant" maps, "un calcul" sheets, "el clima en la oficina" weather, "en la web" the browser). There
# only these count: the applications' names and the words that mean nothing else, in the seven languages (phrases
# after "|"); APP_WORDS, broader, stays for "fixed" and LIKELY_APP for the hints. Not "jornal" nor "infos": a
# newspaper or some information is not always the News application.
APP_NAMED_BY_APP = {
    "agenda": "agenda agendas calendar calendars calendario calendarios calendrier calendriers calendari calendaris "
              "kalender terminkalender",
    # (the bookmark words too: they mean nothing else. 11 Dec 2026: "¿Qué tengo en marcadores?" never listed the browser)
    "browser": "browser browsers navegador navegadores navegadors navigateur navigateurs navigatore "
               "bookmark bookmarks bookmarked marcador marcadores marcadors lesezeichen segnalibri segnalibro|"
               "marque pages|marque page|browsing history|browser history|web history|historial de navegacion|"
               "historial del navegador|historial web|historique de navigation|historique du navigateur|"
               "navigationsverlauf|browserverlauf|cronologia di navigazione|cronologia del browser|"
               "historic de navegacio|historial de navegacio|historico de navegacao|historico do navegador",
    "contacts": "contacts contactos contactes kontakte contatti contacto contatto",
    "diagrams": "diagram diagrams diagrama diagramas diagrames diagramme diagrammes diagramm diagramma diagrammi "
                "flowchart flowcharts organigrama organigramme organigrammes flussdiagramm ablaufdiagramm fluxograma",
    "documents": "document documents documento documentos dokument dokumente documenti",
    "mail": "mail mails email emails correo correos correu correus courriel courriels correio",
    "maps": "map maps mapa mapas mapes mappa mappe",
    "music": "music musica musique musik song songs cancion canciones chanson chansons canzone canzoni cancao cancoes",
    "news": "news noticias noticies actualites actus nachrichten notizie headlines titulares|les nouvelles",
    "notes": "note notes nota notas notiz notizen",
    "photos": "photo photos foto fotos fotografia fotografias fotografie fotografies pictures",
    "sheets": "sheets spreadsheet spreadsheets tableur tabellenkalkulation excel|hoja de calculo|hojas de calculo|"
              "full de calcul|fulls de calcul|feuille de calcul|feuilles de calcul|foglio di calcolo|fogli di calcolo|"
              "folha de calculo|folhas de calculo",
    "slides": "slides presentacion presentaciones presentacio presentacions presentation presentations prasentation "
              "prasentationen presentazione presentazioni apresentacao apresentacoes diapositiva diapositivas "
              "diapositives diapos folien foliensatz",
    "videos": "video videos",
    "weather": "weather forecast wetter wettervorhersage meteo meteorologia|que tiempo hace|que tiempo hara|"
               "que tiempo va a hacer|va a llover|va a nevar|quel temps|quin temps|che tempo|que tempo|tempo faz|"
               "will it rain|will it snow|is it going to rain",
}
# (and the phrases in which one of those words still names nothing: a screenshot, a video call)
APP_NAMED_TRAPS = APP_TRAPS + (
    r"\bfotos?\s+(?:de\s+(?:la\s+)?|del(?:la|lo)?\s+|da\s+|do\s+)?(?:pantalla|schermo|tela|ecra)\b",
    r"\bphotos?\s+d['\u2019]\s*ecran\b",
    r"\bvideo\s*(?:calls?|llamadas?|chiamat[ae]|anrufe?|konferenz)\b",
    r"\b(?:appels?|chamadas?|trucades?|llamadas?|chiamat[ae])\s+(?:de\s+|en\s+)?video\b",
)
APP_NAMED_PARTS = {"agenda": "kalender", "news": "nachrichten", "notes": "notiz notizen", "diagrams": "diagramm diagramme",
                   "slides": "prasentation prasentationen", "documents": "dokument dokumente", "contacts": "kontakte"}


def _named_words():
    import unicodedata

    def plain(word):
        return "".join(c for c in unicodedata.normalize("NFD", word.lower()) if unicodedata.category(c) != "Mn")

    out = _AppWords()
    out.traps = tuple(re.compile(plain(t)) for t in APP_NAMED_TRAPS)
    out.parts = {app: set(words.split()) for app, words in APP_NAMED_PARTS.items()}
    out.part_traps = set(APP_PART_TRAPS)
    for app, words in APP_NAMED_BY_APP.items():
        first, *phrases = words.split("|")
        out[app] = {plain(w) for w in first.split() + phrases}
    return out


APP_NAMED = _named_words()


def clip(text, limit):
    """A tool's result cut to `limit` characters, saying how much was left out (the model can ask for a
    part). The fixed line that says the content came from outside (OUTSIDE_NOTE) stays at its end: a cut
    never takes it away. The head stays, and with it the result's ok and code."""
    if limit is None or len(text) <= limit:
        return text
    note = '"note": ' + json.dumps(OUTSIDE_NOTE) + "}"
    tail = " … " + note if text.endswith(note) else ""
    rest = text[:len(text) - len(note)] if tail else text
    keep = max(0, limit - len(tail) - len(f" [cut: {len(rest)} more chars; ask for a part]"))
    return rest[:keep] + f" [cut: {len(rest) - keep} more chars; ask for a part]" + tail


def phone_zone():
    """Android (no time.tzset): the phone's time zone, an IANA name. The app keeps it in the file OSYR_TZ_FILE (written
    at start and when the phone's zone changes) and gives it as TZ at start. Also set as TZ in this process, so the
    C library (bionic reads TZ at every call) and the programs started from here follow a change. None if unknown."""
    zone = None
    path = os.environ.get("OSYR_TZ_FILE")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                zone = f.read(64).strip() or None
        except OSError:
            zone = None
    zone = zone or os.environ.get("TZ") or None
    if zone and not re.fullmatch(r"[A-Za-z0-9_+\-]{1,30}(?:/[A-Za-z0-9_+\-]{1,30}){0,2}", zone):
        return None
    if zone and os.environ.get("TZ") != zone:
        os.environ["TZ"] = zone
    return zone


def zone_stamp(t=None):
    """sent_stamp without the C library's zone: from the IANA data (zoneinfo; the phone carries the tzdata package).
    11 Dec 2026, a real phone in Europe/Madrid: the model was told 21:04 at 23:04. None when it cannot be told."""
    zone = phone_zone()
    if not zone:
        return None
    try:
        import datetime
        from zoneinfo import ZoneInfo
        d = datetime.datetime.fromtimestamp(time.time() if t is None else t, ZoneInfo(zone))
    except Exception:  # noqa: BLE001 (an unknown zone, no data: the C library's answer, as before)
        return None
    abbr = d.strftime("%Z")
    return f"[sent {d.strftime('%a')} {d.day} {d.strftime('%b %Y, %H:%M')}{' ' + abbr if abbr else ''}]"


def sent_stamp(t=None):
    """When the person's message was sent, as the model reads it at the end of that message:
    '[sent Tue 8 Dec 2026, 08:51 CET]'. Nothing else tells the model the date and time (8 Dec 2026:
    asked at 08:51 for a reminder at 08:53, the 35B said "tomorrow at 08:53", then that 08:53 had
    passed). Each message keeps its own, written once when it is asked: the system prompt and every
    earlier message stay the same from request to request, so a server's saved prefix still holds."""
    if hasattr(time, "tzset"):   # (not on Android: python.org's build has none)
        time.tzset()   # (the time zone may have changed since the chat started: osyr sys time zone)
    else:
        stamp = zone_stamp(t)
        if stamp:
            return stamp
    lt = time.localtime(t)
    zone = time.strftime("%Z", lt)
    return f"[sent {time.strftime('%a', lt)} {lt.tm_mday} {time.strftime('%b %Y, %H:%M', lt)}{' ' + zone if zone else ''}]"


def compact_tool(t):
    """A tool's definition in fewer tokens, for a request that would not fit: its description's first
    sentence and its parameters without their descriptions (names, types and choices stay). What keeps
    the person safe is in the code (confirmations, the outside mark), never in these words."""
    f = t["function"]
    first = re.split(r"(?<=[.!?])\s", f.get("description") or "", maxsplit=1)[0][:160]
    params = f.get("parameters") or {}
    props = {k: {x: y for x, y in v.items() if x != "description"} if isinstance(v, dict) else v
             for k, v in (params.get("properties") or {}).items()}
    return {"type": t.get("type", "function"),
            "function": {**f, "description": first, "parameters": {**params, "properties": props}}}


def remember_tool(with_apps):
    """The remember tool: what the person asks to be remembered about them (osyr/memory.py), not what
    they ask to note down, which the applications keep."""
    return {"type": "function", "function": {
        "name": "remember",
        "description": ("Save a fact about the user for future conversations, only when they ask you to "
                        "remember it ('Remember that ...', 'Recuerda que ...'). Never passwords, PINs or keys."
                        + ("" if not with_apps else
                           " Not to note or write something down, or to change a note or a list: those are the "
                           "applications'.")),
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "short and complete, e.g. 'The user's sister is called Ana'"}},
            "required": ["text"]}}}


# --- Context ---------------------------------------------------------------------


VAULT_FILLED_HINT = ("The password vault filled a password in this session: never repeat anything that could be a "
                     "password.")

# The person did not let a browser's answer go to a remote model after a fill (NOT_SENT): what the model is told
# instead (Agent.not_sent). Never anything of the page. After an explicit no, only whether the action happened (its own
# result said OK, or an open moved the tab on show to the site asked for), and for an open the site of the model's own
# address; never where it ended. With nobody answering (the window closed or left), nothing at all about the outcome: a
# window nobody answers must not be an oracle (independent review of 20 Dec 2026). After one no or no answer, the rest
# of the turn is not asked again (a model told to try again could raise a window after another).
# (20 Dec 2026, the owner's laptop: told only "the user did not allow sending", the model said five times it could not
# open a page that was open)
NOT_SENT_WHY = "the password vault filled a password in this session"
NOT_SENT_DONE = ("The browser did it, but the user did not allow sending you the page's content ({why}). Tell them it "
                 "was done and that you were not given its content. Do not try again: the user can ask again.")
NOT_SENT_FAILED = ("It was not done, and the user did not allow sending you what the browser answered ({why}). Tell "
                   "them it was not done. Do not try again: the user can ask again.")
NOT_SENT_NO_ANSWER = ("The user did not answer the question about sending you the browser's content, so nothing about "
                      "the result is given to you. Tell them to look at the browser; do not try again.")
NOT_SENT_AGAIN = ("The user already did not allow sending you the browser's content, so nothing about this result is "
                  "given to you. Do not try again: the user can ask again.")
SEND_REASK = 600   # seconds: one question per site in that time, unless the person wrote a new message since
# The browser's capabilities whose answer is one page of the tab on show: only those may be sent without asking
# again, after a "yes for this site until the vault locks", and only when the answer is of that site
SEND_ONE_PAGE = {"open", "read", "find", "follow", "back", "forward", "reload", "press"}


def same_site(a, b):
    """The same site, with or without www (the browser's own rule, browser_app.same_site), by host name."""
    strip = lambda h: h[4:] if h.startswith("www.") else h  # noqa: E731
    x, y = str(a or "").lower().rstrip("."), str(b or "").lower().rstrip(".")
    return bool(x) and strip(x) == strip(y)


def origin_of(url):
    """(origin, host, label) of an http(s) address: origin is scheme://host[:port] (the port only when it is not the
    scheme's own), label what the window shows (the host, with its port when not the scheme's own); None otherwise,
    and for an address cut short in its host (the browser shortens long addresses with "…")."""
    try:
        u = urllib.parse.urlsplit(str(url or ""))
        scheme, host, port = u.scheme.lower(), (u.hostname or "").lower().rstrip("."), u.port
    except ValueError:
        return None
    if scheme not in ("http", "https") or not re.fullmatch(r"[a-z0-9.\[\]:-]{1,100}", host):
        return None
    own = {"http": 80, "https": 443}[scheme]
    shown = host if ":" not in host else f"[{host}]"
    tail = f":{port}" if port and port != own else ""
    return f"{scheme}://{shown}{tail}", host, (shown + tail if scheme == "https" else f"http://{shown}{tail}")


def vault_id():
    """The unlocked vault's identity (passwords/sendask.vault_id), or None."""
    try:
        from ..passwords import sendask
        return sendask.vault_id()
    except Exception:  # noqa: BLE001  (unknown: no yes for a site is kept or used)
        return None


def browser_reached():
    """The Falken host's count of calls that reached the browser in this session, or None when it cannot be told."""
    try:
        return falkencli.host().browser_reached()
    except Exception:  # noqa: BLE001
        return None


# (an address ends at white space or a quote, and where the next one begins: each is judged alone)
ADDRESS_REST = r"(?:(?!https?://)[^\s\"'])*"
WEB_ADDRESS = re.compile(r"https?://" + ADDRESS_REST, re.I)
# Written without its scheme: a name with a dot and an ending, or an IPv4 number, with or without "//" before it and a
# path after it, then a query or a fragment that holds "=" ("example.com/about?" and "main.py/#12" are not one)
BARE_ADDRESS = re.compile(r"(?<![\w@./:\\-])(?://)?(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_]{2,})"
                          r"(?::\d+)?(?:/[^\s\"'?#]*)?[?#](?:(?!https?://)[^\s\"'=])*=" + ADDRESS_REST)


def argument_texts(value):
    """Every text in a tool call's arguments, the dictionaries' keys too; "\\/" read as "/"."""
    if isinstance(value, dict):
        value = list(value.keys()) + list(value.values())
    if isinstance(value, list):
        return [t for v in value for t in argument_texts(v)]
    return [value.replace("\\/", "/")] if isinstance(value, str) else []


def web_addresses(value):
    """The http(s) addresses anywhere in a tool call's arguments: each ends at white space or a quote."""
    return [a for t in argument_texts(value) for a in WEB_ADDRESS.findall(t)]


def bare_addresses(value):
    """The addresses written without a scheme, as https ones."""
    return ["https://" + a.lstrip("/") for t in argument_texts(value) for a in BARE_ADDRESS.findall(t)]


def firefox_pages(since=None):
    """The Falken host's record of pages read from the person's own browser (host.firefox_pages), or None when it
    cannot be told."""
    try:
        return falkencli.host().firefox_pages(since)
    except Exception:  # noqa: BLE001
        return None


def vault_fills_noted():
    try:
        from ..passwords import onscreen
        return onscreen.fills_noted()
    except Exception:  # noqa: BLE001  (a fault here must not hide the mark: taken as filled)
        return True


class Context:
    """Context budget: without trimming, once the context fills up the server
    rejects the request and the chat would only show ERROR until /clear.
    The size is the provider's (the local one reports it in /props)."""

    def __init__(self, provider, agent):
        self.agent = agent
        self.n_ctx = aiconf.context_of(provider)
        self.chars_per_token = 3.0  # adjusted with what the server measures
        self.tools_chars = len(json.dumps(agent.tools))  # the tools of the last request (opened applications too)
        self.measured = False  # chars_per_token measured by the server (until then, a guess: fit() waits)
        self.sent_chars = self.extra_chars = None  # the last request's messages as sent (sent())
        self.notes_chars = 0  # of which the open applications' notes in its system prompt (Agent.notes_text)

    def reply_tokens(self):
        return min(self.agent.max_reply, self.n_ctx // 4)  # in small contexts, a smaller reserve

    def budget(self, tools=None):
        """Tokens the conversation may take, besides the tools (by default, those of the last request)."""
        chars = self.tools_chars if tools is None else len(json.dumps(tools))
        return (min(int(self.n_ctx * self.agent.history_share), self.n_ctx - self.reply_tokens())
                - int(chars / self.chars_per_token))

    def limit(self):
        """The most one request may take: the whole context but room for a call or a short answer
        (the server rejects a request only when it alone fills the context; the 4B's run na1, 8 Dec)."""
        return self.n_ctx - min(self.reply_tokens(), max(512, self.n_ctx // 16))

    def estimate(self, messages, tools=None, notes=None):
        # (what outgoing() adds or changes: the note about the last conversation, the memory block,
        # a remote provider's KEPT_HERE lines; measured on the last request, the note until then.
        # notes: the characters of the applications' notes this request will carry, which change as
        # applications open and close; by default, the last request's)
        extra = self.extra_chars if self.extra_chars is not None else len(self.agent.digest["text"])
        chars = sum(msg_chars(m) for m in messages) + extra + (self.notes_chars if notes is None else notes)
        if tools is not None:
            chars += len(json.dumps(tools))
        return int(chars / self.chars_per_token) + 8 * len(messages)

    def sent(self, messages, out, notes=0):
        """What the last request really carried: out, the messages as outgoing() made them; notes: the
        characters of the applications' notes in it (counted apart: estimate() takes the current ones)."""
        self.sent_chars = sum(msg_chars(m) for m in out)
        self.notes_chars = notes
        self.extra_chars = self.sent_chars - sum(msg_chars(m) for m in messages) - notes

    def sent_or(self, messages):
        """The characters of the last request's messages as sent (else of these, as estimate counts them)."""
        if self.sent_chars is not None:
            return self.sent_chars
        return sum(msg_chars(m) for m in messages) + len(self.agent.digest["text"])

    def calibrate(self, messages, prompt_tokens):
        chars = self.sent_or(messages) + self.tools_chars
        if prompt_tokens and chars > 200:
            self.chars_per_token = max(1.5, min(6.0, chars / prompt_tokens))
            self.measured = True

    def trim(self, messages, force=False):
        """Drops the oldest whole turns (question, tool calls and answer), never the system message or the
        current turn: once over the budget, down to TRIM_TO of it (one full read now, not one every turn), and
        the long results of the turns before the current one cut to OLD_RESULT (read again now in any case)."""
        dropped = 0
        limit = self.budget()
        while force or self.estimate(messages) > limit:
            users = [i for i, m in enumerate(messages) if m["role"] == "user"]
            if len(users) < 2:
                break
            del messages[users[0]:users[1]]
            dropped += 1
            force = False
            limit = int(self.budget() * TRIM_TO)
        if dropped:
            last = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
            for m in messages[:last]:
                if (m["role"] == "tool" and isinstance(m.get("content"), str) and len(m["content"]) > OLD_RESULT
                        and not m.get("listing")):  # (an application's tools stay whole: fixed)
                    m["content"] = clip(m["content"], OLD_RESULT)
        return dropped


# --- A conversation ---------------------------------------------------------------

# The first words of the shell guard's Firefox hint (shellguard.FIREFOX_HINT), as they are in a tool result
SHELL_FIREFOX_MARK = shellguard.FIREFOX_HINT[:60]
# What a page of OSYR Browser needs (browser_app.NEEDS_GRANT), and the capabilities of the browser that show or move a
# page: for those the question about the tab is the question for a remote provider (ruling 7)
NEEDS_GRANT = "NEEDS_GRANT"
PAGE_CAPABILITIES = ("open", "follow", "read", "find", "back", "forward", "reload", "tabs", "fill", "press")
GRANT_REFUSED = "Not allowed."
PAGE_NOT_READABLE_TEXT = "This page cannot be read."


def grant_question(kind, origin, count, sess):
    """The permission question: OSYR's own words, with the tab's real site and nothing of the model's or the page's."""
    if kind == "list":
        n = count if isinstance(count, int) and not isinstance(count, bool) else 0
        what = f"see the title and the address of your {n} open tab{'' if n == 1 else 's'}"
    else:
        what = ("read the page" if kind == "read" else "act (press, write, move between pages)") + f" on {origin}"
    remote = "" if sess.provider["local"] else \
        f" {sess.provider['name']} is not on this computer: what is read there is sent to it."
    return f"Let the assistant {what} in OSYR Browser, for this request only?{remote}"


OPENED_NOT_FIREFOX = ("This opened in OSYR's own browser, not in Firefox. Say so. Firefox opens with the osyr tool: "
                      "app run Firefox.")


class Session:
    def __init__(self, provider, agent):
        self.agent = agent
        self.provider = provider
        self.ctx = agent.context(provider)
        self.tools = True       # turned off if the provider does not support tools
        self.no_temperature = set()  # the providers that refused the temperature (it is not sent to them again)
        self.speak_always = False
        self.spoken_lang = None  # language of the question when it came by voice (this turn)
        self.read_aloud = False  # an application said the person asked to hear its answer (this turn)
        self.cwd = os.path.expanduser("~")  # current folder of the shell tool
        self.open_apps = set()  # under OSYR_APP_TOOLS=named or choose: the applications whose tools are given
        # under "fixed": the applications whose every tool, and the single tools, written in this conversation
        # (a use_ result, or a hint's); emptied when older turns are forgotten (they may have gone with them)
        self.listed, self.listed_tools = set(), set()
        self.memory_block = None  # the memory block of the local system prompt, as this conversation began (fixed)
        # the last result of each quiet application call in this conversation, and a count of the calls that may have
        # changed something (Agent.same_as_before)
        self.before, self.epoch = {}, 0
        self.tainted = False    # this turn read outside content (1.2): see turn()
        self.read_outside = False   # ...from an application, whatever the turn's start (a heard turn is tainted)
        self.changed = []       # what the applications changed in a tainted turn (F.5)
        self.from_app = None    # the application that answered the call being run, and its capability
        self.front = None       # the window in front frozen for the request running (turn(front=)); never the model's
        self.away = False       # the person was away from the chat when it started (turn(away=)): FALKEN_STAY
        self.front_called = False   # the front tool was called in this turn (once a turn)
        self.applications = set()  # (application, provider) a remote provider may read in this conversation (F.6)
        self.fx_sites = set()      # the sites of the pages read from Firefox tabs in this conversation (note_firefox)
        self.withheld = set()      # and those the person said no to
        self.warm = None        # thread that prepares the fixed prompt in the model
        # the conversation's name, for the applications' log ("undo" takes back only what it did); the
        # laptop's chat names it itself (OSYR_CHAT_SESSION, its saved file)
        self.name = time.strftime("%Y%m%d-%H%M%S") + ".json"
        self.start_warm()

    def start_warm(self):
        """The fixed prompt read ahead while the person types (agent.warm(provider), when there is one). The one
        before is not wanted any more (another provider, or read again): it is told to stop (cancel_warm) and no
        request waits for it."""
        self.agent.cancel_warm()
        self.warm = None
        target = self.agent.warmer(self.provider, self.tools)
        if target is not None:
            self.warm = threading.Thread(target=target, daemon=True)
            self.warm.start()

    def wait_warm(self):
        # The first question waits for the warm-up: it reads the same fixed prompt, and two
        # requests at once on a CPU would only share it, both slower
        if self.warm is not None:
            self.warm.join()
            self.warm = None

    def clear(self):
        """A new conversation: no application open, nothing read from outside, and the remote
        provider asked again (F.6)."""
        self.name = time.strftime("%Y%m%d-%H%M%S") + ".json"
        self.open_apps.clear()
        self.listed, self.listed_tools = set(), set()
        self.memory_block = None
        self.before, self.epoch = {}, 0
        self.tainted = False
        self.applications, self.withheld = set(), set()
        self.ever_used = set()
        self.fx_sites = set()
        self.fx_inherited = set()  # the same, brought by saved text (the note about the last chat, 'memory chat'):
        #                            asked about as what was read, never saved with this conversation
        self.agreed = set()      # (app, capability, exact address) the person said yes to


# --- The agent ---------------------------------------------------------------------

def takes_param(app, capability, name):
    """Does this capability of the application take a parameter of this name (its inputSchema)?"""
    for info in falkencli.described():
        if info["name"] == app:
            for t in info["tools"]:
                if t.get("name") == capability:
                    return name in ((t.get("inputSchema") or {}).get("properties") or {})
    return False


def fixed_words(app, capability, fixed):
    """The command for the arguments a preview fixed: [app, capability, --name=value...] (true as a bare --name;
    false and empty left out)."""
    words = [app, capability]
    for k, v in fixed.items():
        if v is None or v is False or v == "":
            continue
        flag = "--" + str(k).replace("_", "-")
        words.append(flag if v is True else flag + "=" + (json.dumps(v, ensure_ascii=False)
                                                          if isinstance(v, (list, dict)) else str(v)))
    return words


class Agent:
    """One agent: its applications, its tools, its system prompt and the UI it asks through.

    One process serves one conversation at a time: an application's call is given the person's words
    and the conversation's name through this process's environment (FALKEN_REQUEST, FALKEN_TYPED,
    OSYR_CHAT_SESSION, OSYR_CHAT_REMOTE), as osyr-chat has always done. Two conversations at once need
    two processes.

    ui        the UI (ui.py) every line and question goes through
    apps      the applications as tools (apps.Applications)
    system    the system prompt, the same in every chat (the applications' paragraph included)
    tools     the tools the model is given, in order (the applications' among them)
    handlers  the tools this agent runs that are not the applications': name -> function(args, sess),
              which returns a result (a dict: it goes on to the model as every result does) or the
              text the model gets, already made (a str)
    """

    def __init__(self, ui=None, apps=None, system="", tools=None, handlers=None, *, max_reply=MAX_REPLY,
                 history_share=HISTORY_SHARE, max_steps=MAX_STEPS, max_repeats=MAX_REPEATS,
                 tool_output=TOOL_OUTPUT, temperature=None, seed=None, slot=0):
        self.ui = ui or UI()
        self.apps = apps if apps is not None else Applications(described=[])
        self.system = system
        self.tools = tools if tools is not None else list(self.apps.definitions)
        self.handlers = {"remember": self.remember, **(handlers or {})}
        self.uncut = set()  # handlers whose text is not cut to tool_output (they cut it themselves)
        self.max_reply, self.history_share = max_reply, history_share
        self.max_steps, self.max_repeats, self.tool_output = max_steps, max_repeats, tool_output
        # osyr-chat passes temperature 0 (the benchmark too, with a seed); None leaves the server's default
        self.temperature, self.seed, self.slot = temperature, seed, slot
        # A note about the last saved conversation (memory.digest), for a new chat to know what "the
        # program I asked you to install" is. It is not part of the system prompt (system + tools stay
        # the same in every chat: the local model's saved prefix and a provider's cache depend on it)
        # and not part of the conversation either: outgoing() puts it in front of the first question
        # of each request, so it is never saved, never counted as a question, and /clear cannot lose
        # it. Read once when the chat starts and the same for the whole session. Empty in the sandbox,
        # and when the chat continues or resumes a conversation (then the conversation itself is there).
        # A conversation held on this computer goes to a remote provider only if the person says so:
        #   file  the conversation it is about          open  held with a remote provider: no question
        #   said  {provider: yes or no}, as answered or remembered for that file (memory.agreed)
        self.digest = {"text": "", "file": "", "open": False, "said": {}}
        # The turn running came from a microphone that hears the room (turn(heard=True)): no saved
        # "always" counts in it (saved_rules)
        self.heard = False
        self.sizes = {}  # (provider's name, url) -> its context, as the last Context measured it (all_tools)
        self.remote_all_tools = True  # (all_tools; osyr-chat: OSYR_REMOTE_ALL_TOOLS=0 turns it off)
        self.speeds = Speeds()  # how fast each provider reads a prompt, measured (all_tools, wait_notice)
        self.plans = {}   # Speeds.key(provider) -> all_tools decided for this process: on, why (tool_plan)
        self.warmed = {}  # Speeds.key(provider) -> the tokens of the fixed prompt its warm-up left read (warm_up)

    def context(self, provider):
        ctx = Context(provider, self)
        self.sizes[(provider.get("name"), provider.get("url"))] = ctx.n_ctx
        return ctx

    def session(self, provider):
        return Session(provider, self)

    # --- What the model is given ------------------------------------------------------

    def system_prompt(self, local=True, p=None, opened=None, sess=None):
        """The system prompt and, with the local model, what the person asked to remember. It is
        built on every request: what was saved applies from the next message, and it
        is never sent to a remote provider (it is personal data). A remote provider is told which
        model it is (7 Dec: asked "which model are you", the 35B answered "gpt-5.4"); the local
        prompt stays the same, saved and measured as it is. opened: the applications whose tools
        the request carries (open_apps): their notes go with them (Applications.notes_for)."""
        told = (f"\nYou are the model {model_said(p)}, through the provider '{p.get('name')}'. Say so if asked "
                "which model you are.") if p and not p.get("local") and model_said(p) else ""
        notes = self.apps.notes_for(opened) if hasattr(self.apps, "notes_for") else ""
        block = memory.prompt_block() if local else ""
        if local and sess is not None and self.apps.form == "fixed":
            # (the same block for the whole conversation: a fact saved in the middle of it is in the conversation
            # itself, the remember call; a changed system prompt would be everything read again. Built again, and
            # read again, when something in it was forgotten: what the person erased never stays in the prompt,
            # and when older turns are dropped (trim and fit set it to None), since the remember calls may have gone
            # with them)
            kept = getattr(sess, "memory_block", None)
            if kept is None or collections.Counter(kept.split("\n")) - collections.Counter(block.split("\n")):
                sess.memory_block = kept = block
            block = kept
        return self.system + notes + told + block

    def noted(self, messages, local=True, sess=None, p=None):
        """The applications whose notes a request carries: those whose tools it carries, and those whose
        results are in the conversation (fit() may close an application whose results stay). None under
        "fixed": the system prompt never changes there, and use_<app> gives the note with the tools."""
        if self.apps.form == "fixed":
            return set()
        used = set()
        for m in messages or ():
            if m.get("role") == "tool" and m.get("falken") in self.apps.groups:
                used.add(m["falken"])
            for c in m.get("tool_calls") or []:
                f = c.get("function") if isinstance(c, dict) else None
                name = f.get("name") if isinstance(f, dict) else None
                if name in self.apps.tools:
                    used.add(self.apps.tools[name][0])
                elif name == "osyr":  # ('notes show ...' through the osyr tool)
                    try:
                        first = (str(json.loads(f.get("arguments") or "{}").get("command") or "").split() or [""])[0]
                    except (ValueError, AttributeError):
                        first = ""
                    if first in self.apps.groups:
                        used.add(first)
        return self.opened(local, sess, p) | {app for app in used if app in self.apps.groups}

    def notes_text(self, messages, local=True, sess=None, p=None):
        """The notes themselves, as system_prompt() adds them ('' without tools)."""
        if sess is not None and not getattr(sess, "tools", True):
            return ""
        return self.apps.notes_for(self.noted(messages, local, sess, p)) if hasattr(self.apps, "notes_for") else ""

    def opened(self, local=True, sess=None, p=None):
        """The applications whose own tools this request carries (every one for a provider given all_tools)."""
        p = p if p is not None else getattr(sess, "provider", None)
        if not local and self.all_tools(p):
            return set(self.apps.groups)
        return set(getattr(sess, "open_apps", None) or ())

    def all_tools(self, p):
        """Is this provider given every application's tools from the first request, under "named" and
        "choose"? Yes for a remote llama.cpp server with a context of FULL_TOOLS_CTX or more (the 35B).
        Its chat template writes the tools before the system prompt and the conversation, so a tool list
        that changes (an application opened, 8 Dec 2026: use_mail) makes it read the whole conversation
        again: about 10,000 tokens at 35 a second on the VPS's CPU, minutes for a few words. All of them
        are some 12,000 tokens more, read once and kept with the fixed prompt (the Qwen4 chose as well in
        every form, run ab1). Not the local model (its context is small and its prefix is saved with the
        use_ tools) and not an API that bills by the token. Their descriptions are never shortened for it
        (fit()): a list that changed from one turn to the next would be read again the same way."""
        return (self.remote_all_tools and bool(p) and not p.get("local") and p.get("llama_cpp") is True
                and self.apps.form in ("named", "choose") and bool(self.apps.groups)
                and self.sizes.get((p.get("name"), p.get("url")), 0) >= FULL_TOOLS_CTX
                and self.tool_plan(p)["on"])

    def tool_plan(self, p):
        """all_tools for this provider, decided once in this process (a tool list that changed in the middle
        of a chat would be the whole prompt read again): only when its fixed prompt with every application's
        tools, read with nothing kept, takes at most COLD_READ_S at the speed measured on it. With no speed
        measured yet, not (its first answers measure it, for the next chat). Traced once, with why."""
        key = Speeds.key(p)
        plan = self.plans.get(key)
        if plan is None:
            tps = self.speeds.get(p)
            tokens = self.full_prompt_tokens(p)
            cold = tokens / tps if tps else None
            on = cold is not None and cold <= COLD_READ_S
            why = ("no prompt speed measured yet" if cold is None else
                   f"a cold read of the whole prompt is {cold:.0f} s ({'within' if on else 'over'} {COLD_READ_S} s)")
            plan = self.plans[key] = {"on": on, "why": why, "tps": tps, "prompt_tokens": tokens,
                                      "cold_s": None if cold is None else round(cold)}
            self.trace("all_tools", **pinfo(p), **plan)
        return plan

    def full_prompt_tokens(self, p):
        """The fixed prompt with every application's tools, in tokens (3 characters each: rather more than
        a server counts, so a borderline server is left with the smaller prompt)."""
        every = set(self.apps.groups)
        chars = len(self.system_prompt(False, p, every)) + len(json.dumps(self.expanded(every)))
        return int(chars / 3.0)

    def expanded(self, opened, compact=False):
        """self.tools with these applications' own tools in the place of their use_ tool."""
        tools = []
        for t in self.tools:
            app = self.apps.stubs.get(t["function"]["name"])
            if app not in opened:
                tools.append(t)
            elif compact:
                tools.extend(compact_tool(d) for d in self.apps.groups[app])
            else:
                tools.extend(self.apps.groups[app])
        return tools

    def tools_now(self, local=True, sess=None, p=None):
        """The tools the model is given now: under "named" and "choose", an open application's own
        tools in the place of its use_ tool (every application's, for a provider given all_tools).
        p: the provider, when there is no session (the warm-up)."""
        tools = self.tools
        if self.apps.form == "fixed":
            return self.offered(tools, local, sess)  # (the same list in every request: use_ results carry the rest)
        p = p if p is not None else getattr(sess, "provider", None)
        every = not local and self.all_tools(p)
        opened = set(self.apps.groups) if every else getattr(sess, "open_apps", None)
        if opened:
            compact = getattr(sess, "compact", False) and not every  # (set by fit(): the request would not fit)
            tools = self.expanded(opened, compact)
        return self.offered(tools, local, sess)

    # --- The note about the last conversation -------------------------------------------

    def read_digest(self, on=True):
        name, msgs = memory.last_chat() if on else (None, None)
        self.digest.update(text=memory.digest() if name else "", file=name or "",
                           open=bool(name) and memory.held_remote(msgs), said={})
        self.digest_sites = memory.saved_sites(msgs) if name else set()

    def digest_goes(self, p):
        """Is the note sent to this provider? Always to the local model; to a remote one, when the
        conversation was held with a remote provider or the person agreed."""
        d = self.digest
        return bool(d["text"]) and (p["local"] or d["open"] or d["said"].get(p["name"]) is True)

    def digest_question(self, p):
        """Before the first request to a remote provider: may it be told about the last conversation,
        held on this computer? Asked once per conversation and provider (the answer is kept); nobody
        to ask (no keyboard) means not sent and not decided."""
        d = self.digest
        if not d["text"] or p["local"] or d["open"] or p["name"] in d["said"]:
            return
        yes = memory.agreed(d["file"], p["name"])
        if yes is None:
            if not self.ui.interactive():
                return
            yes = self.ui.ask_yes(f'Your last conversation ({memory.stamp(d["file"])}) was held on this computer.\n'
                                  f'Send a short summary of it to {p["name"]}, so the assistant remembers it?')
            memory.agree(d["file"], p["name"], yes)
            self.ui.say("")
        d["said"][p["name"]] = yes

    def with_digest(self, messages, p):
        """The conversation with the note in front of its first question, in the same message:
        one user message, which every chat template and API takes (two in a row, not all)."""
        if not self.digest_goes(p):
            return messages
        note = self.digest["text"]
        i = next((k for k, m in enumerate(messages) if m.get("role") != "system"), len(messages))
        first = messages[i] if i < len(messages) else None
        if first and first.get("role") == "user" and isinstance(first.get("content"), str):
            return messages[:i] + [dict(first, content=note + "\n\n" + first["content"])] + messages[i + 1:]
        return messages[:i] + [{"role": "user", "content": note}] + messages[i:]

    def voice(self, name, *args):
        """One of the UI's voice methods (ui.py), or the default's for a UI that has not got it (one
        written before them, or that does not subclass UI): it neither speaks nor listens."""
        own = getattr(self.ui, name, None)
        return own(*args) if own is not None else getattr(UI, name)(self.ui, *args)

    def saved_rules(self):
        """The saved "always" permissions that count now (osyr/shell.py): none in a heard turn (the
        microphone hears the room, not only the person: whatever it heard asks, as for the first time).
        Every check of a saved rule goes through here, the program's own (shell, files, osyr commands,
        the handover) included."""
        return [] if self.heard else oshell.load()

    # --- What a remote provider reads -----------------------------------------------------

    def application_allowed(self, application, sess):
        """What a Falken application keeps is the user's (their notes): a remote provider reads it
        only if the user says so (F.6 of docs/SECURITY-PLAN.md, with the rule memory.open_to keeps for
        saved conversations). Asked once per conversation and per application, before the application
        is used and before anything it answered earlier in the conversation (with the local model, or
        before a change of provider or a handover) is sent; or never again with "always". A no holds
        for the rest of the conversation: the application is not used for that provider, and what it
        answered stays out of what is sent (kept_here)."""
        who = sess.provider["name"]
        rule = {"falken": application, "provider": who}
        allowed = sess.__dict__.setdefault("applications", set())
        withheld = sess.__dict__.setdefault("withheld", set())
        if (application, who) in allowed or rule in self.saved_rules():
            return True
        if (application, who) in withheld:
            return False
        answer, _ = self.ui.ask(f"Let {who} read and change your {application} in this conversation? It is not on this computer.", rule)
        if answer == "no":
            withheld.add((application, who))
            return False
        allowed.add((application, who))
        return True

    def kept_here(self, messages, sess):
        """The conversation as a remote provider gets it (F.6): what an application answered goes only
        if the person let this provider read that application (application_allowed, asked here once if
        it was not yet). Otherwise the model gets, in that result's place, a short line that says the
        result stays on the computer and why: the call is still there, so the conversation reads in order.
        (What the assistant itself wrote after reading it, and the text of its own calls, are not taken
        out: they are the model's words.) The results are known by the mark the chat put on them when
        the application answered ("falken"), which is never sent. The same for what a tool read for one model
        only ("kept_for": the clipboard): another provider gets the line, not the text."""
        if sess.provider["local"]:
            return messages
        out = messages
        for i, m in enumerate(messages):
            if m.get("role") == "tool" and m.get("kept_for") and m["kept_for"] != sess.provider["name"]:
                # What a tool read for another model (the clipboard's text and the previews of its history, read by
                # the model on this computer) does not go to this provider: 12 Dec 2026, review: after a handover or
                # /ai the previews of up to 30 copies left the computer with the conversation, never asked about.
                if out is messages:
                    out = list(messages)
                out[i] = dict(m, content=json.dumps({
                    "ok": False, "code": "KEPT_HERE", "data": {},
                    "hint": f"What {m.get('kept_what') or 'this tool'} answered here stays on the user's computer: "
                            "it was read for another model. If it is needed, call the tool again (the user is "
                            "asked first)."}))
                continue
            app = m.get("falken") if m.get("role") == "tool" else None
            parts = m.get("falken_parts") if app else None
            if parts:
                # (a result that carries several applications, data.<application> each: what the person did not let
                # this provider read is taken out part by part; the rest goes)
                withheld = [p for p in parts if not self.application_allowed(p, sess)]
                if not withheld:
                    continue
                try:
                    res = json.loads(m["content"])
                    data = res.get("data") if isinstance(res, dict) else None
                except (ValueError, TypeError):
                    data = None
                if isinstance(data, dict) and len(withheld) < len(parts):
                    if out is messages:
                        out = list(messages)
                    data = {k: v for k, v in data.items() if k not in withheld}
                    data["kept_here"] = withheld
                    out[i] = dict(m, content=json.dumps(dict(res, data=data), ensure_ascii=False))
                    continue
                app = withheld[0]
            if app and not self.application_allowed(app, sess):
                if out is messages:
                    out = list(messages)
                who = sess.provider["name"]
                out[i] = dict(m, content=json.dumps({
                    "ok": False, "code": "KEPT_HERE", "data": {},
                    "hint": f"What {app} answered here stays on the user's computer: they did not let {who} read "
                            f"their {app} in this conversation. Do not ask for it again."}))
        return out

    def outgoing(self, messages, sess):
        """The conversation as the provider gets it: today's system prompt, each question with when it
        was sent at its end (sent_stamp), the note about the previous conversation in front of the first
        question and, during a handover, the second model's view."""
        if messages and messages[0]["role"] == "system":
            local = sess.provider["local"]
            noted = self.noted(messages, local, sess) if getattr(sess, "tools", True) else None
            messages = [{"role": "system", "content": self.system_prompt(local, sess.provider, noted, sess)}] + messages[1:]
        messages = [dict(m, content=m["content"] + "\n\n" + m["sent"]) if m.get("role") == "user" and m.get("sent")
                    and isinstance(m.get("content"), str) else m for m in messages]
        if self.ringing():
            # A call rings now: said at the end of the last question, as OSYR's own note, and the model decides what
            # the words mean. Only there and only while it rings (12 Dec 2026, review: kept on the message, every
            # later turn still read "ringing", and an unrelated question could be taken for "answer it")
            last = max((i for i, m in enumerate(messages) if m.get("role") == "user"
                        and isinstance(m.get("content"), str)), default=None)
            if last is not None:
                messages[last] = dict(messages[last], content=messages[last]["content"] + " " + RINGING_NOTE)
        messages = self.with_digest(messages, sess.provider)
        if self.digest_goes(sess.provider) and getattr(self, "digest_sites", None):
            # (the note carries text of a saved conversation into this one: its doubt comes with it)
            sess.fx_inherited = getattr(sess, "fx_inherited", set()) | self.digest_sites
        messages = self.kept_here(messages, sess)
        if getattr(sess, "handover", None) is not None and not sess.provider["local"]:
            messages = handover_view(messages, getattr(sess, "handover_task", ""))
        return messages

    # --- The provider -------------------------------------------------------------------

    def choose_app(self, messages, sess):
        """B: the application the last message needs, asked of the model in a short request of its own
        (its own slot on the local model: the fixed prompt kept in the chat's slot stays)."""
        choices = "\n".join(f"- {app}: {about}" for app, about in self.apps.about.items())
        question = ("Which of these applications does the user's last message need? Answer with its name "
                    "only, or none.\n" + choices + "\n- none: anything else")
        talk = [m for m in messages if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
                and m.get("content")][-3:]
        body = {"messages": [{"role": "system", "content": question}] + [
            {"role": m["role"], "content": m["content"][:1500]} for m in talk],
            "stream": False, "max_tokens": 8, "temperature": 0}
        p = sess.provider
        if p.get("llama_cpp", True):
            body["chat_template_kwargs"] = {"enable_thinking": False}
        if p["local"]:
            body["id_slot"] = 1
        elif p.get("model"):
            body["model"] = p["model"]

        def ask(body):
            req = urllib.request.Request(p["url"].rstrip("/") + "/chat/completions",
                                         data=json.dumps(body).encode(), headers=aiconf.headers(p, "side"))
            return json.load(urllib.request.urlopen(req, timeout=120, context=aiconf.ssl_context(p)))
        try:
            try:
                out = ask(body)
            except urllib.error.HTTPError:
                if "id_slot" not in body:
                    raise
                body.pop("id_slot")  # a server with one slot (the benchmark's): the chat's own, read again after
                out = ask(body)
            said = str(out["choices"][0]["message"].get("content") or "").lower()
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError):
            return None
        found = [app for app in self.apps.about if re.search(r"\b" + re.escape(app) + r"\b", said)]
        return found[0] if len(found) == 1 else None

    def request(self, messages, sess, stream=True):
        p = sess.provider
        if p.get("llama_cpp") is None:
            # Asked once per session and provider (all_tools needs it, and outgoing() asks all_tools which notes go);
            # a probe that failed (None: offline, a timeout) is kept only for this request and asked again on the next
            p["llama_cpp"] = aiconf.llama_cpp_probe(p)
        raw, messages = messages, self.outgoing(messages, sess)
        if hasattr(sess.ctx, "sent"):
            sess.ctx.sent(raw, messages, len(self.notes_text(raw, p["local"], sess)))
        # What Claude answered through the Messages API is kept on its message (claude.py), and
        # who answered on every answer (memory.held_remote reads it in the saved conversation):
        # not for an OpenAI-compatible server, which may reject fields it does not know
        own = ("anthropic_content", "provider", "falken", "falken_parts", "sent", "ran", "listing", "kept_for",
               "kept_what", "fx")
        messages = [{k: v for k, v in m.items() if k not in own} if any(k in m for k in own) else m
                    for m in messages]
        body = {"messages": messages, "stream": stream, "max_tokens": sess.ctx.reply_tokens()}
        if stream:
            body["stream_options"] = {"include_usage": True}
        if sess.tools:
            body["tools"] = self.tools_now(sess.provider["local"], sess)
            if getattr(sess, "no_calls", False):
                body["tool_choice"] = "none"  # (last_word: the same tools, so the saved prompt holds; no call)
        sess.ctx.tools_chars = len(json.dumps(body.get("tools") or []))  # (what calibrate() counts)
        if self.temperature is not None and p.get("name") not in getattr(sess, "no_temperature", ()):
            body["temperature"] = self.temperature   # (not to a provider that refused it: no_temperature)
        if p["llama_cpp"] is True and stream:
            body["return_progress"] = True  # (how much of the prompt it has read, while it reads: the status line)
        if p["llama_cpp"] is True:
            # No reasoning: on a CPU every token counts (the 35B on a server's processor spent most
            # of each answer thinking). Only for a llama.cpp server, the local one or the user's own:
            # a strict API rejects parameters it does not know.
            body["chat_template_kwargs"] = {"enable_thinking": False}
        if p["local"]:
            body["id_slot"] = self.slot
            if self.seed is not None:
                body["seed"] = self.seed
        elif p.get("model"):
            body["model"] = p["model"]
        if p["local"] and self.slot == 0:
            self.before_request(body, sess)
        # (the local model's guard picks the slot from the kind: the chat's own, or the side one for another slot)
        req = urllib.request.Request(p["url"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                     headers=aiconf.headers(p, "chat" if self.slot == 0 else "side"))
        return urllib.request.urlopen(req, timeout=getattr(sess, "silent_s", None) or SILENT_UNKNOWN_S,
                                      context=aiconf.ssl_context(p))

    def complete_claude(self, messages, sess):
        """complete() for Claude, through Anthropic's Messages API (osyr/claude.py): the history is
        turned into Messages blocks with cache breakpoints, the answer's events are read as they
        come, and its blocks are left in sess.claude_blocks for _turn to keep on the message."""
        p = sess.provider
        D, R = self.ui.DIM, self.ui.RESET
        tools = self.tools_now(p["local"], sess) if sess.tools else None
        sess.ctx.tools_chars = len(json.dumps(tools or []))  # (what calibrate() counts)
        out = self.outgoing(messages, sess)
        if hasattr(sess.ctx, "sent"):
            sess.ctx.sent(messages, out, len(self.notes_text(messages, p["local"], sess)))
        b = claude.body(out, p, tools)

        def waiting(err, wait):
            self.trace("retry", **pinfo(p), http=err.status, type=err.type, wait=wait)
            self.ui.say(f"{D}[{p['name']} is busy ({err.type}); trying again in {wait:.0f} s]{R}")

        silent_s = getattr(sess, "silent_s", None) or REMOTE_START_S  # (wait_notice set it for this request)
        shown = []

        def show(piece):
            shown.append(piece)
            self.ui.text(piece)

        # The limits of silence: silent_s until the first piece of the answer (a content delta: text, reasoning, a
        # call's input), then answer_limit between events. Every event, a ping included, starts the count again (the
        # socket's timeout is per read) and proves the connection lives, but only a content delta begins the answer.
        state = {"limit": silent_s, "began": False, "heard": False, "sock": None}

        def event(kind):
            if kind == "content_block_delta" and not state["began"]:
                state["began"] = True
                answer_began(sess)  # (wait_notice's notes stop: the answer is coming)
                state["limit"] = answer_limit(sess)
                if state["sock"] is not None:
                    state["sock"].settimeout(state["limit"])

        t0 = time.monotonic()
        try:
            try:
                with claude.post(p, b, on_wait=waiting, timeout=silent_s) as r:
                    state["heard"] = True
                    sess.headers_in = True  # (its API answers at once: the reading notice is for a server that reads)
                    state["sock"] = getattr(getattr(getattr(r, "fp", None), "raw", None), "_sock", None)
                    after = getattr(sess, "silent_after_headers", None)
                    if after and state["sock"] is not None and after > silent_s:
                        # (the headers are in: the short first-byte limit of a resume no longer applies)
                        state["limit"] = after
                        state["sock"].settimeout(after)
                    rep = claude.read_stream(r, on_text=show, on_event=event)
            except (TimeoutError, urllib.error.URLError) as e:  # (nothing in time: the same as silence)
                if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
                    raise ServerSilent(time.monotonic() - t0, "answer" if state["began"] else "start",
                                       limit=state["limit"], heard=state["heard"]) from None
                raise
        except BargeIn:
            # The person spoke over the answer: what was written stays, nothing else runs
            self.ui.say(f"\n{D}[interrupted: you spoke]{R}")
            sess.last = {"seconds": round(time.monotonic() - t0, 1), "tokens": 0, "chars": len("".join(shown)),
                         "exact": False, "stop": "barge_in"}
            sess.claude_blocks = None
            return "".join(shown), []
        dt = time.monotonic() - t0
        self.voice("text_ends", bool(rep.text))
        c = claude.counts(rep.usage)
        sess.last = {"seconds": round(dt, 1), "tokens": c["tokens"], "prompt_tokens": c["prompt_tokens"],
                     "cache_read_input_tokens": c["cache_read_input_tokens"],
                     "cache_creation_input_tokens": c["cache_creation_input_tokens"],
                     "chars": len(rep.text), "exact": True, "stop": rep.stop_reason}
        if c["prompt_tokens"]:
            sess.ctx.calibrate(messages, c["prompt_tokens"])
        # Kept to be sent back unchanged; an answer with only reasoning (no text, no call) is not
        # kept: the API allows leaving out the last thinking blocks, and the message is then empty
        sess.claude_blocks = rep.content if (rep.text or rep.calls) else None
        if rep.stop_reason == "refusal":
            raise claude.Refusal(rep.stop_details)
        if rep.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            self.ui.say(f"{D}[the answer was cut off: it reached the length limit"
                        + (f"; the call to {', '.join(rep.cut)} was not complete and did not run" if rep.cut else "")
                        + "]" + R)
        elif rep.cut:  # (never a silent nothing: the user must see that something did not run)
            self.ui.say(f"{D}[the call to {', '.join(str(n) for n in rep.cut)} did not arrive whole and did not run]{R}")
        if rep.cut:
            sess.last["cut"] = [str(n) for n in rep.cut]
        if rep.lost_call:
            # The model stopped to use a tool and no call came that can run: never a silent nothing.
            # The block types go to the log (types only, nothing of their content) to find out why.
            sess.last["blocks"] = rep.kinds
            self.trace("lost_call", **pinfo(p), blocks=rep.kinds)
            self.ui.say(f"{D}[{p['name']} meant to use a tool, but no call arrived that could run; "
                        f"nothing was done. Ask again, or say it in another way]{R}")
        calls = [{"id": x["id"], "name": x["name"], "arguments": json.dumps(x.get("input") or {}, ensure_ascii=False)}
                 for x in rep.calls]
        if not calls and c["tokens"] and dt > 0:
            cached = (f"; {c['cache_read_input_tokens']:,} of {c['prompt_tokens']:,} input tokens from the cache"
                      if c["cache_read_input_tokens"] else "")
            self.ui.say(f"{D}[{c['tokens']} tokens, {c['tokens'] / dt:.1f} tok/s{cached}]{R}")
        return rep.text, calls

    def warm_up(self, p, timeout=1800):
        """The fixed prompt (system and tools, the same in every chat, nothing personal: the memory never goes to
        a remote provider) and a "." read ahead by the user's own llama.cpp server, so that it keeps them and the
        first question reads only itself. Streamed: a proxy in front of the server (Cloudflare: 100 s) cuts a
        request that has sent nothing back, and on the VPS's CPU a cold read is minutes (8 Dec 2026: cut at
        100 s every time, so nothing was ever kept). Measures the server's reading speed (Speeds) and is traced,
        failures too. Returns True when the server read it."""
        t0 = time.monotonic()
        every = self.all_tools(p)
        key = Speeds.key(p)
        body = {"messages": [{"role": "system", "content": self.system_prompt(False, p, self.opened(False, p=p))},
                             {"role": "user", "content": "."}],
                "tools": self.tools_now(False, p=p), "max_tokens": 1, "stream": True, "return_progress": True,
                "stream_options": {"include_usage": True}, "chat_template_kwargs": {"enable_thinking": False}}
        if p.get("model"):
            body["model"] = p["model"]
        timings, usage = {}, {}
        try:
            req = urllib.request.Request(p["url"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                         headers=aiconf.headers(p))
            with urllib.request.urlopen(req, timeout=timeout, context=aiconf.ssl_context(p)) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    chunk = json.loads(line[5:].strip())
                    timings = chunk.get("timings") or timings
                    usage = chunk.get("usage") or usage
        except urllib.error.HTTPError as e:
            self.trace("warm", **pinfo(p), ok=False, http=e.code, body=http_error_body(e)[:200],
                       seconds=round(time.monotonic() - t0, 1), all_tools=every)
            return False
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            self.trace("warm", **pinfo(p), ok=False, error=f"{type(e).__name__}: {e}"[:200],
                       seconds=round(time.monotonic() - t0, 1), all_tools=every)
            return False
        read, cached = timings.get("prompt_n"), timings.get("cache_n")
        tps = self.speeds.record(p, read, timings.get("prompt_ms"))
        total = usage.get("prompt_tokens") or ((read or 0) + (cached or 0)) or None
        self.warmed[key] = total or 0
        self.trace("warm", **pinfo(p), ok=True, seconds=round(time.monotonic() - t0, 1), prompt_tokens=total,
                   read=read, cached=cached, tps=None if tps is None else round(tps, 1), all_tools=every)
        return True

    def opened_app(self, tools, sent):
        """The application whose opening changed the tool list since the last request: the one whose own tools
        appear in `tools` (or whose use_ tool is gone from it), against what was sent. None if it cannot be told."""
        try:
            old = {t["function"]["name"] for t in json.loads(sent or "[]")}
            new = {t["function"]["name"] for t in tools}
        except Exception:  # noqa: BLE001 (naming the app is a nicety)
            return None
        for app, defs in self.apps.groups.items():
            names = {d["function"]["name"] for d in defs}
            if (names & new) - old:
                return app
        for stub, app in self.apps.stubs.items():
            if stub in old and stub not in new:
                return app
        return None

    def wait_notice(self, messages, sess, tools):
        """A timer for the wait before the model's first word: after FIRST_NOTICE_S the person is told, once in
        the turn and in their language, that it is reading and about how long it will take (8 Dec 2026: a first
        answer that took 11 minutes, in silence). The estimate: the tokens of this request that the server has
        not read yet (all of them in the first request of a chat, unless its warm-up read the fixed prompt; what
        the last request did not carry, later) at the speed measured on that server. Traced, without words.
        Returns the timer (started; cancel() it when the first word comes)."""
        p = sess.provider
        first = getattr(sess, "last", None) is None
        try:
            total = sess.ctx.estimate(messages, tools)
        except Exception:  # noqa: BLE001 (an estimate never stops a turn)
            total = None
        sent = getattr(sess, "sent_tools", None)
        same_tools = json.dumps(tools) == sent
        case = "first" if first else "other" if same_tools else "tools"
        app = None if case != "tools" else self.opened_app(tools, sent)
        before = ((sess.last or {}).get("prompt_tokens") if not first and same_tools else
                  self.warmed.get(Speeds.key(p)) if first else None)
        unread = None if total is None else max(0, total - (before or 0))
        tps = None if p.get("local") else self.speeds.get(p)
        every = self.all_tools(p) if not p.get("local") else False
        t0 = time.monotonic()
        # (the notes count the person's real wait: from the turn's first attempt when this request is the retry)
        since = getattr(sess, "retry_since", None) or t0
        sess.retry_since = None
        sess.wait_started = since
        lang = getattr(sess, "spoken_lang", None) or self.turn_language(sess)  # (typed: from its words; else the usual one)
        remote = is_remote(sess)
        sess.silent_s = silent_limit(unread, tps, remote)  # (complete(): how long no data at all ends the wait)
        sess.silent_after_headers = sess.silent_s  # (the limit once the headers are in: never the short one below)
        short = warmup.first_byte_limit(warmup.uptime(), getattr(sess, "resume_proved", None), remote, p.get("llama_cpp"),
                                        getattr(sess, "silent_retried", False))
        if short and short < sess.silent_s:
            # (right after a resume: a dead connection is found in 25 s, and the turn's one retry opens a new one. Only
            # for connecting and the headers: once they are in, a model that thinks for a minute first is not cut off)
            self.trace("resume_first_byte", **pinfo(p), limit_s=short, was_s=round(sess.silent_s))
            sess.silent_s = short
        sess.headers_in = False  # (complete_claude: the Messages API answered with its headers)
        lock = sess.wait_lock = threading.Lock()  # (answer_began and still(): the note or the first word, never mixed)
        told = []  # (this request's own reading notice: one of the attempt before does not silence the first note)
        self.voice("reading", {"unread": unread, "tps": tps, "first": first, "lang": lang})

        def fire():
            if getattr(sess, "arrived", True) or getattr(sess, "noticed", False) or getattr(sess, "headers_in", False):
                return
            left = None if unread is None or not tps else max(0.0, unread / tps - (time.monotonic() - t0))
            said = (left is None and first) or (left is not None and left >= NOTICE_MIN_S)
            self.trace("first_word_wait", waited=round(time.monotonic() - t0, 1), unread=unread,
                       tps=tps, left_s=None if left is None else round(left), first=first, said=said, all_tools=every,
                       cause=case, app=app)
            if said:
                sess.noticed = True
                told.append(True)
                self.voice("notice", notice_line(lang, case, left, app, unread), lang)

        def still(after):
            # A remote provider that has said nothing for a while: told in the person's language, with the seconds
            # (the first, unless fire() has just said how long this request's reading takes). Traced: numbers, no
            # words. Under the lock: the answer has not begun when the note is printed, and cannot begin meanwhile.
            with lock:
                if getattr(sess, "arrived", True):
                    return
                if after == REMOTE_NOTE_S[0] and told:
                    return
                n = round(time.monotonic() - since)
                self.trace("still_waiting", **pinfo(p), waited=n, limit_s=round(sess.silent_s))
                self.voice("still_waiting", STILL_WAITING.get(lang[:2], STILL_WAITING["en"]).format(name=p["name"], n=n),
                           lang)
        timers = [threading.Timer(FIRST_NOTICE_S, fire)]
        if remote:
            timers += [threading.Timer(after, still, (after,)) for after in REMOTE_NOTE_S]
        for t in timers:
            t.daemon = True
        sess.arrived = False
        for t in timers:
            t.start()
        return Timers(timers)

    def wait_restart(self, sess, why, steps_done):
        """The local model is restarting (/gpu, /model, an update): its guard answers 502/503, or the stream was cut and
        the reply came back empty. Once a turn: wait until it answers /health and ask again, never an empty reply and
        never a bare error. Only for the local model, and only when no step of this turn has run (a request after a tool's
        result is not repeated blindly). True when the request should be made again."""
        p = getattr(sess, "provider", None) or {}
        if not p.get("local") or getattr(sess, "restart_waited", False) or steps_done:
            return False
        sess.restart_waited = True
        lang = (self.turn_language(sess) or "en")[:2]
        self.trace("local_restart", why=why)
        self.ui.say(f"{self.ui.DIM}[{LOCAL_RESTARTING.get(lang, LOCAL_RESTARTING['en'])}]{self.ui.RESET}")
        ok = local_back(p)
        self.trace("local_restart", why=why, back=ok)
        return ok

    def complete(self, messages, sess):
        """One model reply, written as it arrives. (text, calls)."""
        if aiconf.messages_api(getattr(sess, "provider", None) or {}):
            return self.complete_claude(messages, sess)
        D, R = self.ui.DIM, self.ui.RESET
        reply, calls, gate = [], {}, CallTextGate()
        t0, ntok = time.monotonic(), 0
        usage = timings = None
        barged = False
        headers_limit = getattr(sess, "silent_s", None) or SILENT_UNKNOWN_S   # (connect + headers: may be the short one)
        before_answer = getattr(sess, "silent_after_headers", None) or headers_limit   # (from the headers to the first word)
        t_data = time.monotonic()
        try:
            r = self.request(messages, sess)
        except (TimeoutError, urllib.error.URLError) as e:  # (no headers in time: the same as silence after them)
            if isinstance(e, TimeoutError) or isinstance(e.reason, TimeoutError):
                raise ServerSilent(time.monotonic() - t_data, "start", limit=headers_limit, heard=False) from None
            raise
        with r as resp:  # (what the request gives is entered: a response, or a stand-in's list of lines)
            sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
            lines = iter(resp)
            try:
                while True:
                    limit = answer_limit(sess) if reply or calls else before_answer
                    if sock is not None:  # (how long the next piece may take: the read times out after that)
                        sock.settimeout(limit)
                    try:
                        raw = next(lines)
                    except StopIteration:
                        break
                    except TimeoutError:
                        # (heard: the headers came, and with them maybe a role chunk; asking again could queue
                        # the request twice on a server that is working on it)
                        raise ServerSilent(time.monotonic() - t_data, "answer" if reply or calls else "start",
                                           limit=limit, heard=True) from None
                    t_data = time.monotonic()
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if chunk.get("prompt_progress"):
                        # (llama.cpp's return_progress: how much of the prompt it has read, while it reads. Each of
                        # these chunks also carries {"role": "assistant", "content": null}, from the very first at 0%)
                        self.voice("progress", chunk["prompt_progress"])
                    if not getattr(sess, "arrived", True) and answers(chunk):
                        answer_began(sess)  # (the server answers: wait_notice says nothing now)
                        self.voice("answer_arrives")
                    usage = chunk.get("usage") or usage
                    timings = chunk.get("timings") or timings
                    delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                    piece = delta.get("content") or ""
                    if piece:
                        ntok += 1
                        reply.append(piece)
                        shown = gate.feed(piece)  # (a call written as words is neither shown nor spoken)
                        if shown:
                            self.ui.text(shown)
                    for tc in delta.get("tool_calls") or []:  # they arrive in pieces
                        c = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
                        c["id"] = tc.get("id") or c["id"]
                        fn = tc.get("function") or {}
                        c["name"] += fn.get("name") or ""
                        c["arguments"] += fn.get("arguments") or ""
            except BargeIn:
                # The person spoke over the answer: the connection is closed (the server stops writing),
                # what was written stays and a half-written tool call does not run
                barged, calls = True, {}
                self.ui.say(f"\n{D}[interrupted: you spoke]{R}")
        dt = time.monotonic() - t0
        if not barged:
            rest = gate.end()  # (an ending that looked like the start of a call and was not one)
            if rest:
                try:
                    self.ui.text(rest)
                except BargeIn:
                    pass
            self.voice("text_ends", bool(reply))
        # Output tokens as the server counts them (what a provider bills; 'osyr ai usage' sums them).
        # Counting the streamed pieces gave a remote model's output too low, and 0 for an answer
        # that only calls tools (1 Dec 2026): kept only for a server that says nothing.
        told = (usage or {}).get("completion_tokens")
        if told is None:
            told = (timings or {}).get("predicted_n")
        sess.last = {"seconds": round(dt, 1), "tokens": ntok if told is None else told,
                     "prompt_tokens": (usage or {}).get("prompt_tokens"), "chars": sum(map(len, reply)),
                     "exact": told is not None}
        p = getattr(sess, "provider", None) or {}
        if timings and timings.get("prompt_n") is not None:
            # What the server read and kept, and how fast it read (Speeds: the next chat's all_tools and the
            # wait_notice estimate). Numbers only.
            sess.last.update(read=timings.get("prompt_n"), cached=timings.get("cache_n"),
                             prompt_tps=round(float(timings.get("prompt_per_second") or 0), 1),
                             all_tools=bool(not p.get("local") and self.all_tools(p)))
            if not p.get("local"):
                self.speeds.record(p, timings.get("prompt_n"), timings.get("prompt_ms"))
        if usage:
            sess.ctx.calibrate(messages, usage.get("prompt_tokens"))
        if not calls:
            # Speed measured by the server; if it gives none, by the clock
            if timings and timings.get("predicted_n"):
                self.ui.say(f"{D}[{timings['predicted_n']} tokens, "
                            f"{timings.get('predicted_per_second', 0):.1f} tok/s]{R}")
            elif ntok and dt > 0:
                self.ui.say(f"{D}[{told or ntok} tokens, {(told or ntok) / dt:.1f} tok/s]{R}")
        return "".join(reply), [calls[i] for i in sorted(calls)]

    # --- The applications' calls -----------------------------------------------------------

    def undoable(self, app, capability):
        return undoable(app, capability)

    def application_env(self, sess):
        """What the user asked goes with the command, for the application's log (it says why each
        thing was done). The log is the user's own file."""
        env = dict(os.environ)
        asked = getattr(sess, "question", None)
        if asked:
            env["FALKEN_REQUEST"] = " ".join(str(asked).split())[:300]
        # The person's own words in this conversation (never a result's, never the model's): Mail sends
        # only to an address they typed (or one they have written to), as 'browser open' opens without asking
        # only a site they typed (0.6)
        env.pop("FALKEN_TYPED", None)
        typed = getattr(sess, "typed", "")
        if typed:
            env["FALKEN_TYPED"] = typed[-TYPED_KEPT:]
        # The person is away from the chat (the system says so, never the model): the applications change no desktop
        # and no focus unless the call has screen=true (docs/VOICE-ANYWHERE.md 7.1). Never inherited from the chat's own
        # environment.
        env.pop("FALKEN_STAY", None)
        if getattr(sess, "away", False) is True:
            env["FALKEN_STAY"] = "1"
        # Whose call this is, and which request: the browser's link gives the assistant only what the person allowed
        # that request (docs/FIREFOX-MAIN-PLAN.md, stage 3)
        env["FALKEN_ASSISTANT"] = "1"
        env["FALKEN_GRANT"] = getattr(sess, "grant_id", None) or ""
        return env

    def typed_env(self, sess):
        """What an application's preview is given of the person's words: the same FALKEN_TYPED as its command
        (application_env), so that the preview and the command decide the same risk."""
        return {"FALKEN_TYPED": self.application_env(sess).get("FALKEN_TYPED", "")}

    def risk_now(self, app, capability, args, meta, sess=None, said=None):
        """The risk of this call: the declared one, or for a capability whose risk its preview gives
        (falken/risk_by_preview: the browser's press, a plain button or a form that sends; its fill, words
        the person did not type) the preview's. None when the preview cannot be had (the host will answer
        the same failure). `said`, a list, gets the preview's own words (what it will do) when there are."""
        if not meta.get("falken/risk_by_preview"):
            return meta.get(RISK, "unknown")
        data, failure = self.granted_preview(app, app_words(app, args), sess)
        self.last_preview = data if failure is None and isinstance(data, dict) else None
        if failure is not None or not data:
            return None
        if said is not None and data.get("will"):
            said.append(" ".join(str(data["will"]).split()))
        return data.get("risk") if data.get("risk") in ("read", "create", "modify", "delete", "send", "spend", "grant",
                                                       "stop") else "unknown"

    @staticmethod
    def origin_of(url):
        """scheme://host:port of a plain web address (default ports filled in), or None. sess.sites holds these:
        a site the person agreed to open in this conversation. Not sess.said (the names typed), which the
        lookups of ping, dig and host also read."""
        m = shellguard.SITE.fullmatch(url)
        if not m:
            return None
        scheme = url.split(":", 1)[0].lower()
        port = (m.group(2) or "")[1:] or ("443" if scheme == "https" else "80")
        return f"{scheme}://{m.group(1).strip('[]').lower().rstrip('.')}:{port}"

    @staticmethod
    def plain_page(url):
        """An address with no query and no fragment: those are where a page can carry words out (?d=...)."""
        return "?" not in url and "#" not in url

    def note_firefox(self, sess, before):
        """Keeps in the conversation (sess.fx_sites) the sites of the pages read from Firefox since `before`
        (firefox_pages() taken before the tool call). Not known: taken as read, with no site. It only grows."""
        now = firefox_pages(before[0]) if before else None
        sites = now[1] if now else [""]
        read = {s for s in sites if not s.startswith("~")}
        brought = {s[1:] for s in sites if s.startswith("~")}   # (memory.note_read)
        if read:
            sess.fx_sites = getattr(sess, "fx_sites", set()) | read
        if brought:
            sess.fx_inherited = getattr(sess, "fx_inherited", set()) | brought

    resumed_sites = staticmethod(memory.saved_sites)

    def conversation_loaded(self, sess, messages):
        """Every way a saved conversation's messages are taken up (/resume, --continue) comes through here; the
        note about the last one (outgoing) and 'memory chat' use the same function (memory.saved_sites)."""
        sess.fx_sites = getattr(sess, "fx_sites", set()) | self.resumed_sites(messages)

    @staticmethod
    def firefox_doubt(sess):
        """The sites of the pages read from Firefox whose text may be in this conversation: read here, or brought."""
        return getattr(sess, "fx_sites", set()) | getattr(sess, "fx_inherited", set())

    @staticmethod
    def place(url):
        """(scheme, host without www, port) of a web address, or None."""
        try:
            u = urllib.parse.urlsplit(url)
            scheme, host, port = u.scheme.lower(), (u.hostname or "").rstrip("."), u.port
        except ValueError:
            return None
        if scheme not in ("http", "https") or not host:
            return None
        return scheme, host[4:] if host.startswith("www.") else host, port or (443 if scheme == "https" else 80)

    def leaves_firefox(self, url, sess):
        """Once a page was read from a Firefox tab (the person's own logins): can this address carry it away? It has
        a query or a fragment, or its scheme, host or port is not that of the page read (with pages of several sites
        read, any address is another site than one of them)."""
        sites = self.firefox_doubt(sess)
        if not sites:
            return False
        here = self.place(url)
        return not self.plain_page(url) or here is None or any(self.place(s) != here for s in sites)

    def other_addresses(self, name, args, sess):
        """After a Firefox read, a tool call that holds web addresses which could carry it away is asked about once,
        every such address whole (a feed to add, a command, a note's text). An address the person agreed to in this
        conversation is not asked again. browser open, follow and download have their own question (address_asked).
        None, or the refusal."""
        if not self.firefox_doubt(sess):
            return None
        tool = (getattr(self.apps, "tools", None) or {}).get(name)
        words = []
        if tool:
            words = [tool[0], tool[1]]
        elif name == "browser" and isinstance(args, dict):
            words = [name, args.get("action")]
        elif name == "osyr" and isinstance(args, dict):
            words = [w for w in str(args.get("command") or "").split() if w != "osyr"][:2]
        if words[:1] == ["browser"] and words[1:2] and words[1] in ("open", "follow", "download"):
            return None
        # (a yes is for one tool's use of an address: saving it in a note does not let the browser open it)
        use = (words[0], str(words[1]) if words[1:] else "") if words else (name, "")
        agreed = getattr(sess, "agreed", set())
        doubtful = [url for url in dict.fromkeys(web_addresses(args) + bare_addresses(args))
                    if (*use, url) not in agreed and self.leaves_firefox(url, sess)]
        if not doubtful:
            return None
        one = len(doubtful) == 1
        self.ui.say(f"  The assistant wrote {'this address' if one else 'these addresses'}; a page was read in "
                    "Firefox in this conversation:" + "".join(f"\n  {url}" for url in doubtful))
        answer, said = self.ui.ask("Let it be used?" if one else "Let them be used?")
        if answer == "no":
            return declined("using this address", said)
        sess.agreed = agreed | {(*use, url) for url in doubtful}
        return None

    def ask_address(self, url, why, sess=None, remember=True, also=""):
        """0.6: an address the assistant wrote, whose site the person did not type, is shown whole and
        asked about before anything leaves. None when they say yes, else the refusal. A yes is remembered for
        the rest of the conversation, only when the turn read nothing from outside (not tainted), the address
        has no query or fragment and is not "odd": the origin (scheme, host, port) joins sess.sites, and the
        next address on it without a query is not asked about (address_asked)."""
        keep = remember and sess is not None and why != "odd" and not getattr(sess, "tainted", False) \
            and self.plain_page(url) \
            and self.origin_of(url) is not None
        self.ui.say("  The assistant wrote this address; " + {
            "other": "you did not type its site:",
            "single": "its site is a word you typed, not the full name of a site:",
            "odd": "it is written in a way that does not show plainly which site it opens:",
            "firefox": "a page was read in Firefox in this conversation:"}[why]
            + f"\n  {url}"
            + (f"\n  {also}" if also else "")
            + (f"\n  A yes also opens other pages of {self.origin_of(url).split('://', 1)[1].rsplit(':', 1)[0]}"
               " in this conversation." if keep else ""))
        answer, said = self.ui.ask("Open it?")
        if answer == "no":
            return declined("opening this address", said)
        if keep:
            sess.sites = getattr(sess, "sites", set()) | {self.origin_of(url)}
        if sess is not None and also:
            sess.answered = also  # (run_app: the host's own question, word for word this, is answered)
        return None

    @staticmethod
    def agreed_use(use, url, sess, refusal):
        """A yes (no refusal) is kept for this tool's use of this exact address."""
        if refusal is None and sess is not None:
            sess.agreed = getattr(sess, "agreed", set()) | {(*use, url)}
        return refusal

    def address_asked(self, app, capability, args, sess):
        """A Falken capability that opens a web address (falken/address: the browser's open and follow)
        gets the rule of an address the person did not type (0.6): the address comes from its preview, computed by the same function
        that opens it; a search is not asked about, nor a link that stays on the page's own site; any other
        address whose site the person did not type in this conversation is shown and asked about. A preview
        that fails (an address the application refuses) is the answer, and nothing runs."""
        self.previewed_args = None
        self.asked_site = None
        if not (capability_meta(app, capability) or {}).get("falken/address"):
            return None
        data, failure = self.granted_preview(app, app_words(app, args), sess)
        if app == "browser" and capability == "open" and isinstance(data, dict) and isinstance(data.get("site"), str):
            # (the site of the address the model asked to open, from its own words: what a NOT_SENT may name)
            self.asked_site = data["site"].lower() or None
        if isinstance(data, dict) and isinstance(data.get("args"), dict):
            # (what runs is what this preview showed: run_app puts these words in place of the model's)
            self.previewed_args = data["args"]
        if failure is not None:
            self.ui.say(f"{self.ui.DIM}[not opened: {failure.code}]{self.ui.RESET}")
            return {"ok": False, "code": failure.code, "data": failure.data or {}, "hint": failure.hint}
        use = (app, capability)
        if (*use, str((data or {}).get("url") or "")) in getattr(sess, "agreed", ()):
            return None  # (the person agreed to this use of this exact address in this conversation)
        # (a follow the host asks about anyway: one question, with its words and the address's reason)
        also = str(data.get("will") or "") if data and app == "browser" and capability == "follow" \
            and data.get("risk") not in (None, "read") else ""
        if data and app == "browser" and capability in ("open", "follow", "download") \
                and not (capability == "open" and data.get("start")) \
                and self.leaves_firefox(str(data.get("url") or ""), sess):
            # (before every exception below: a search, the page's own site, a site typed or agreed to earlier)
            url = str(data.get("url") or "")
            why = shellguard.site_doubt(url, getattr(sess, "said", None)) or "firefox"
            return self.agreed_use(use, url, sess, self.ask_address(url, why, sess, remember=False,
                                                                    **({"also": also} if also else {})))
        if not data or data.get("search") or data.get("same_site"):
            return None
        url = str(data.get("url") or "")
        why = shellguard.site_doubt(url, getattr(sess, "said", None))
        if why and why != "odd" and not getattr(sess, "tainted", False) and self.plain_page(url) \
                and self.origin_of(url) in getattr(sess, "sites", ()):
            return None  # (a page of a site the person agreed to open in this conversation)
        if not why:
            return None
        return self.agreed_use(use, url, sess, self.ask_address(url, why, sess, **({"also": also} if also else {})))

    def after_outside(self, app, capability, shown, text, args=(), sess=None):
        """A Falken action in a tainted turn (F.5): (a refusal or None, whether the person is told about
        it at the end of the turn).
        - read, and hide: nothing changes, nothing is asked.
        - delete, send, spend, grant, stop, a risk not declared, and a capability that always asks (falken/confirm):
          the host asks every time, with its own preview, and the chat never offers "always" for it.
        - create and modify that can be undone (declared by the application, or learnt from the log): they run, and the person is told at the end of the turn.
        - create and modify that cannot, and undo (an undo is not undone in turn): asked here, with the
          command and its whole text, and never "always".
        - create and modify that schedule something for later (an appointment's reminder, LATER), undoable
          or not: asked here as 'remind add' is (1.3), with the command and its text, never "always"."""
        D, R = self.ui.DIM, self.ui.RESET
        self.asked_preview = self.last_preview = None
        if capability == "hide":
            return None, False
        will = []  # what the call's own preview says it will do (a press: the button and the page)
        if capability != "undo":
            meta = capability_meta(app, capability)
            if meta == {}:
                return None, False  # not a capability: the application answers how to write it
            declared = (meta or {}).get(RISK, "unknown")
            if meta and meta.get("falken/risk_by_preview"):
                now = self.risk_now(app, capability, args or [], meta, sess, will)
                if now not in ("read", "create", "modify"):
                    return None, False  # (this call deletes, sends, spends, grants or stops: the host asks, with its preview)
                if declared == "read":
                    declared = now  # (the preview may raise it: the browser's tabs switch and close on Firefox)
            if meta is not None and (declared not in ("create", "modify") or meta.get(ASKS) is True):
                return None, False
            later = kept_for_later_by(app, capability, args) if meta is not None else {}
            if later:
                self.ui.say(f"{D}  {TAINTED_SAID}{R}")
                self.ui.say(f"{D}  It wants to set a reminder ({', '.join(f'{k} {v}' for k, v in later.items())}):{R}"
                            f"\n  osyr {shown}" + (f"\n  {text}" if text else ""))
                if not self.ui.ask_yes("Set it?"):
                    return declined("keeping this for later", ""), False
                return None, False
            if meta is not None and self.undoable(app, capability):
                return None, True
        self.ui.say(f"{D}  {TAINTED_SAID} This change cannot be taken back with undo.{R}")
        if text:
            self.ui.say(f"{D}  Its text:{R} {text}")
        if will:
            self.ui.say(f"{D}  What it does:{R} {will[0]}")
        if not self.ui.ask_yes(f"Run 'osyr {shown}'?" + (f" ({will[0]})" if will else "")):
            return declined("this change", ""), False
        # (the yes was for what this preview showed: run_app runs exactly that, or the application refuses)
        self.asked_preview = self.last_preview if will else None
        return None, False

    def kept_for_later(self, space, kept, when, sess):
        """'memory add' and 'remind add' in a tainted turn (1.3), and 'memory add' in a conversation with any Firefox
        doubt (memory_doubt): what is kept comes back later (a note in
        the prompt of every conversation), so an instruction read in a note must not be saved unseen.
        Asked, with the exact text, never "always". (With a remote provider 'memory add' already asks by
        itself, with the text: not asked twice.) space: "memory" or "remind"; kept: what is kept;
        when: the reminder's time."""
        D, R = self.ui.DIM, self.ui.RESET
        if space == "memory" and not sess.provider["local"]:
            return None
        said = TAINTED_SAID if getattr(sess, "tainted", False) else "A page was read in Firefox in this conversation."
        self.ui.say(f"{D}  {said}{R}")
        if space == "memory":
            self.ui.say(f"{D}  It wants to remember this in every later conversation:{R}\n  {kept}")
            question = "Remember it?"
        else:
            self.ui.say(f"{D}  It wants to set a reminder for {when}:{R}\n  {kept}")
            question = "Set it?"
        if not self.ui.ask_yes(question):
            return declined("keeping this for later", "")
        return None

    def keep_asked(self, space, sess):
        """Is 'memory add' or 'remind add' asked? In a tainted turn; what is kept for every later prompt, also
        once a page was read in Firefox, or saved text of such a conversation came in."""
        return sess is not None and bool(getattr(sess, "tainted", False)
                                         or (space == "memory" and self.firefox_doubt(sess)))

    def report_changes(self, sess):
        """At the end of a tainted turn: what the applications changed with no question, and how to
        take it back (F.5: nothing is left silent)."""
        D, R = self.ui.DIM, self.ui.RESET
        changed = getattr(sess, "changed", None)
        if not changed:
            return
        self.ui.say(f"{D}After reading content from outside, the assistant changed:{R}")
        for app, what in changed:
            self.ui.say(f"{D}  {app}: {' '.join(str(what).split())[:200]}{R}")
        apps = list(dict.fromkeys(app for app, _ in changed))
        self.ui.say(f"{D}  To take a change back, say \"undo\" or type " + " or ".join(f"osyr {a} undo" for a in apps)
                    + f" (once for each change).{R}")
        self.ui.event("changed", changes=list(changed))
        sess.changed = []

    def run_app_action(self, app, values, sess):
        """A call to an application's one tool (OSYR_APP_TOOLS=one): its action is the capability,
        run as that capability's own tool is."""
        values = dict(values) if isinstance(values, dict) else {}
        action = str(values.pop("action", None) or "").strip()
        if action not in self.apps.one[app]:
            return {"ok": False, "code": "USAGE",
                    "data": {"error": f"{app}: " + (f"there is no action {action}" if action else "it needs an action")},
                    "hint": f"The actions of {app}: " + ", ".join(self.apps.one[app]) + "."}
        known = self.apps.tools[f"{app}_{action}"][4]
        # (the tool takes every action's values: another action's are not this one's, and are left out)
        return self.run_application(f"{app}_{action}", {k: v for k, v in values.items() if k in known}, sess)

    def run_application(self, name, values, sess):
        """A call to an application's own tool, run as the osyr command it stands for: the same
        permissions, questions and checks."""
        app, capability, text, required, known = self.apps.tools[name]
        shown = self.apps.spelled(app, capability)
        given = {k: v for k, v in (values.items() if isinstance(values, dict) else ())
                 if v is not None and v is not False and (v != "" or k == text)}
        missing = [p for p in required if p not in given]
        wrong = [k for k in given if k not in known]
        if missing or wrong:  # said in the tool's own words, not in the command's
            error = " and ".join(filter(None, ["it needs " + ", ".join(missing) if missing else "",
                                               "it has no " + ", ".join(wrong) if wrong else ""]))
            return {"ok": False, "code": "USAGE", "data": {"error": f"{shown}: {error}"},
                    "hint": (f"{shown} takes " + ", ".join(p + ("" if p in required else " (optional)") for p in known)
                             if known else f"{shown} takes nothing") + "."}
        args, body = [app, capability], None
        for k, v in given.items():
            if k == text and v != "":
                body = str(v)
            elif k == text:  # said, and empty: the application answers what to do in its place
                args.append("--text=")
            elif isinstance(v, (list, tuple, dict)):
                # (a list is an array end to end: str(v) wrote "['invoice.pdf']" and the application refused it.
                # 12 Dec 2026, pilot 5, mail-attach: no mail ever went with a file)
                args.append("--" + k.replace("_", "-") + "=" + json.dumps(v, ensure_ascii=False))
            else:
                args.append("--" + k.replace("_", "-") + ("" if v is True else "=" + str(v)))
        return self.run_command(args, sess, body)

    def run_command(self, args, sess=None, text=None):
        """An application's command ([app, capability, --name=value...]) and its free text, as the
        osyr command line takes it: the line that says what runs, the checks, the call, and its
        place in apps.log. The laptop's chat replaces it with its own osyr command, which does the
        same for an application and runs the rest of osyr's commands besides."""
        start = time.monotonic()
        args = [a for a in args if a not in ("osyr", "--json")]
        shown = " ".join(shlex.quote(a) for a in args)
        self.ui.say(f"{self.ui.DIM}[osyr {shown}]{self.ui.RESET}")
        if gives_consent(args):
            self.ui.say(f"{self.ui.DIM}[not run: a confirmation is the person's to give]{self.ui.RESET}")
            res = {"ok": False, "code": "USAGE", "data": {"error": "--confirm and --elevated are not options for the assistant"},
                   "hint": "Run the command without that option. If it needs a confirmation, the user is asked."}
        elif not args or args[0] not in {v[0] for v in self.apps.tools.values()}:
            res = {"ok": False, "code": "USAGE", "data": {"error": f"no application {args[0] if args else ''}"}}
        else:
            self.app_stderr, self.app_ran = "", 0.0
            res = self.run_app(args[0], args, sess, text, shown)
            self.log_app_call(args[0], args, res, time.monotonic() - start, getattr(self, "app_stderr", ""))
        if isinstance(res, dict) and res.get("hint"):
            res["hint"] = self.apps.tool_names(res["hint"])
        return res

    def run_app(self, application, args, sess=None, text=None, shown=None):
        """An application's command, once it is known to be one ([app, capability, ...]): what a
        remote provider may use (F.6), the address it would open (0.6), the rules of a tainted turn
        (F.5), the call itself (exec_app), and the person's yes when the host asks for it (F.3)."""
        if shown is None:
            shown = " ".join(shlex.quote(a) for a in args)
        # The text travels apart from the command: quotes and newlines stay as they are
        if text:
            args = args + ["--text=" + str(text)]
        if sess is not None and application in self.apps.groups and hasattr(sess, "open_apps"):
            # (run through the osyr tool, 'notes show ...': open from now on, so its note comes with its results)
            sess.open_apps.add(application)
            sess.used_apps = getattr(sess, "used_apps", set()) | {application}  # (hop_refusal: in use)
            sess.ever_used = getattr(sess, "ever_used", set()) | {application}  # (and used in this conversation)
            sess.opened_now = getattr(sess, "opened_now", set()) | {application}
        # (a page of the browser for a provider elsewhere: the question about the tab names the provider and takes the
        # general question's place, ruling 7; any result sent without that question is still asked about, kept_here)
        page_call = application == "browser" and (words_of(args)[1:2] or ["help"])[0] in PAGE_CAPABILITIES
        if sess and not sess.provider["local"] and not page_call and not self.application_allowed(application, sess):
            return {"ok": False, "code": "USER_DECLINED", "data": {},
                    "hint": f"The user did not allow {sess.provider['name']} to use their {application} in this "
                            "conversation. Do not try again; tell them it was not done."}
        capability = (words_of(args)[1:2] or ["help"])[0]
        self.asked_site = None
        if sess is not None:
            sess.answered = None
            refusal = self.address_asked(application, capability, args, sess)
            fixed, self.previewed_args = getattr(self, "previewed_args", None), None
            if refusal:
                return refusal
            if fixed:
                # The address was decided (and asked about) by this preview: the call runs with the words the preview
                # fixed (a download's address, a follow's link with the address it must still have), never with the
                # model's again, which the host would preview afresh. A page that swaps a link's address while the
                # person reads the question cannot send the call elsewhere (review of 13 Dec 2026)
                args = fixed_words(application, capability, fixed)
                shown = " ".join(shlex.quote(a) for a in args)
        report = False  # told to the person at the end of the turn (F.5)
        if sess and getattr(sess, "tainted", False):
            refusal, report = self.after_outside(application, capability, shown, text, args, sess)
            asked, self.asked_preview = getattr(self, "asked_preview", None), None
            if refusal:
                return refusal
            if asked and isinstance(asked.get("args"), dict) and asked.get("will") \
                    and takes_param(application, capability, "expect"):
                # The person said yes to what the chat's own preview showed (a press: the button, the page, what it
                # sends). The host previews again before it runs; with `expect` it refuses (PAGE_CHANGED) unless
                # that preview shows the same, so a page that changes the button while the question is read cannot
                # get another press than the one agreed to (review of 13 Dec 2026)
                args = fixed_words(application, capability, {**asked["args"], "expect": str(asked["will"])})
        if sess:  # who will read the result: 'memory chats' and 'memory chat' follow memory.open_to
            os.environ[memory.REMOTE_ENV] = "" if sess.provider["local"] else sess.provider["name"]
        # (an open after a fill, for a remote model: the tab on show before it, to tell whether it moved, NOT_SENT)
        tab_before = self.tab_state(sess) if (sess and not sess.provider["local"] and application == "browser"
                                              and capability == "open" and vault_fills_noted()) else None
        for _ in range(2):
            t0 = time.monotonic()
            reached_before = browser_reached()
            res, ran, allowed_no = self.exec_granted(args, sess, shown)
            reached_after = browser_reached()
            self.app_ran = getattr(self, "app_ran", 0.0) + (time.monotonic() - t0)  # (log_app_call: the program's own time)
            if not ran:
                return res
            if sess:
                sess.from_app = (application, capability)  # what it answers is the application's (to_model)
                if allowed_no and application == "browser":
                    sess.from_app = None  # (nothing of a page is in it: the chat's own answer)
            # The contract asks for a token for sensitive actions: the user already said yes
            # (or is asked now, with what the command explains)
            if res.get("code") == "CONFIRM_REQUIRED" and res.get("confirm"):
                question = res.get("hint") or ""
                answered = getattr(sess, "answered", None)
                if answered and question.rstrip(".") == answered.rstrip("."):
                    sess.answered = None  # (the person was just asked exactly this, with the address's reason)
                elif not self.ui.ask_yes(f"{question}\nConfirm?"):
                    if sess:
                        sess.from_app = None  # (this no is the chat's own answer, not the application's)
                    return {"ok": False, "code": "USER_DECLINED", "data": {}}
                args = args + ["--confirm", res["confirm"]]
                continue
            # After any fill of the password vault in this login session, every result of the browser is marked,
            # whatever the tab, the site or the capability: the page's text may carry the password in a form the
            # browser cannot hide (encoded by a hostile page, or passed by it to another site). One place, so that
            # no capability can miss it; a remote model gets such a result only if the person says yes, each time
            # (docs/PASSWORDS-PLAN.md)
            # (the browser reached through another application too: news.open puts the page in its result. Not
            # known: taken as reached)
            reached = (application == "browser" or reached_before is None or reached_after is None
                       or reached_after != reached_before)
            if reached and vault_fills_noted():
                if not isinstance(res.get("data"), dict):
                    res["data"] = {}
                res["data"]["vault_filled"] = True
                res["hint"] = " ".join(filter(None, [res.get("hint"), VAULT_FILLED_HINT]))
                if sess and not sess.provider["local"]:
                    tab = self.tab_state(sess) if application == "browser" else None
                    answer = self.ask_send(application, capability, res, sess, tab)
                    if answer != "yes":
                        sess.from_app = None
                        return self.not_sent(application, capability, res, answer, tab_before, tab)
            if sess is not None and res.get("ok") and isinstance(res.get("data"), dict) \
                    and res["data"].get("read_aloud") is True:
                sess.read_aloud = True  # (News' brief with aloud: the answer of this turn is read aloud)
            if report and res.get("ok"):
                sess.changed = getattr(sess, "changed", None) or []
                sess.changed.append((application, res.get("say") or f"osyr {shown}"))
            return res
        # (asked for a confirmation again after the person gave one: what it carries is for this
        # program, never for the model)
        return confirm_failed()

    # --- The person's yes for a page of the browser (docs/FIREFOX-MAIN-PLAN.md, stage 3) -------------------------------

    def begin_grants(self, sess):
        """A request starts: its id, under which the browser's link keeps what the person allows it. Also set in this
        process's environment (previews and `osyr translate page` run from it). Returns what was there."""
        sess.grant_id = secrets.token_hex(16)
        sess.grant_no = set()   # (what the person said no to in this request: not asked again)
        saved = {k: os.environ.get(k) for k in ("FALKEN_ASSISTANT", "FALKEN_GRANT")}
        os.environ["FALKEN_ASSISTANT"], os.environ["FALKEN_GRANT"] = "1", sess.grant_id
        return saved

    def end_grants(self, sess, saved):
        """The request ended: everything it was allowed ends with it."""
        rid, sess.grant_id = getattr(sess, "grant_id", None), None
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if rid and getattr(sess, "granted", False):
            sess.granted = False
            self.link_request({"op": "revoke", "request": rid})

    def link_request(self, req):
        """One request of the chat's own to the browser's link; {} when it cannot be made."""
        try:
            return falkencli.browser_module("browser_app").control(req, timeout=15, cut=False)
        except Exception as e:  # noqa: BLE001 (no link: nothing is granted)
            self.trace("grant_link", error=type(e).__name__)
            return {}

    def ask_grant(self, sess, tab, kind):
        """The question, and the person's yes recorded in the link: True, or the result that says why not. Keyboard
        only (ui.ask_yes), never "always", never when nobody can answer. The site is the one the link sees the tab
        on now, never a title or anything the application or the model said."""
        refused = {"ok": False, "code": "USER_DECLINED", "data": {}, "hint": GRANT_REFUSED}
        unreadable = {"ok": False, "code": "PAGE_NOT_READABLE", "data": {}, "hint": PAGE_NOT_READABLE_TEXT}
        if sess is None or not getattr(sess, "grant_id", None) or kind not in ("read", "act", "list") \
                or not self.ui.interactive():
            self.trace("grant", kind=str(kind)[:8], answer="nobody")
            return refused
        for _ in range(2):   # (asked again, once, when the tab moved while the person answered)
            info = self.link_request({"op": "tabinfo", **({"tab": tab} if tab else {})})
            if not info.get("ok"):
                return {"ok": False, "code": "BROWSER_NOT_OPEN", "data": {},
                        "hint": "The browser is not open: browser.open opens it."}
            origin = str(info.get("origin") or "")
            if kind != "list" and not origin:
                return unreadable
            key = (kind, origin if kind != "list" else "")
            if key in sess.grant_no:
                return refused
            self.ui.say("")
            if not self.ui.ask_yes(grant_question(kind, origin, info.get("count"), sess)):
                sess.grant_no.add(key)
                self.trace("grant", kind=kind, answer="no")
                return refused
            said = self.link_request({"op": "grant", "request": sess.grant_id, "kind": kind,
                                      **({"tab": info["tab"], "origin": origin} if kind != "list" else {})})
            if said.get("ok"):
                sess.granted = True
                if not sess.provider["local"]:
                    sess.__dict__.setdefault("applications", set()).add(("browser", sess.provider["name"]))
                self.trace("grant", kind=kind, answer="yes")
                return True
            if said.get("error") != "ORIGIN_CHANGED":
                break
        self.trace("grant", kind=kind, answer="failed")
        return unreadable if said.get("error") == "PAGE_NOT_READABLE" else refused

    def granted_preview(self, app, words, sess):
        """falkencli.preview, with the person asked when the preview needs a page it was not allowed."""
        for _ in range(3):
            data, failure = falkencli.preview(app, words, self.typed_env(sess))
            if failure is None or failure.code != NEEDS_GRANT:
                return data, failure
            said = self.ask_grant(sess, (failure.data or {}).get("tab"), (failure.data or {}).get("kind"))
            if said is not True:
                return None, falkencli.fail(said["code"], said["hint"])
        return data, failure

    def exec_granted(self, args, sess, shown):
        """exec_app, with the person's question when the command needs a page of the browser: (result, ran, True when
        a no, or nobody to ask, kept a page out of it). NEEDS_GRANT: nothing was done; after a yes the same command
        runs. "grant" in the data: it was done and only the page was not read; after a yes it is read (`browser read`,
        never the command again, but for the list of tabs, which changes nothing)."""
        for _ in range(3):
            res, ran = self.exec_app(args, sess, shown)
            if not ran or res.get("code") != NEEDS_GRANT:
                break
            data = res.get("data") if isinstance(res.get("data"), dict) else {}
            said = self.ask_grant(sess, data.get("tab"), data.get("kind"))
            if said is not True:
                return said, True, True
        if not ran or res.get("ok") is not True or not isinstance(res.get("data"), dict):
            if ran and res.get("code") == NEEDS_GRANT:
                return {"ok": False, "code": "USER_DECLINED", "data": {}, "hint": GRANT_REFUSED}, True, True
            return res, ran, False
        # (News and Maps put the browser's answer in data.page)
        where = res["data"]
        if "grant" not in where and isinstance(where.get("page"), dict):
            where = where["page"]
        want = where.pop("grant", None)
        if not isinstance(want, dict):
            return res, ran, False
        said = self.ask_grant(sess, want.get("tab"), want.get("kind"))
        if said is True:
            again = args if want.get("kind") == "list" else ["browser", "read"]
            read, ok_run = self.exec_app(again, sess, " ".join(again))
            if ok_run and read.get("ok") is True and isinstance(read.get("data"), dict):
                read["data"].pop("grant", None)
                if want.get("kind") == "list":
                    return read, ran, False
                where.update(read["data"])
                res["hint"] = read.get("hint")
            else:
                res["hint"] = read.get("hint")
            return res, ran, False
        res["hint"] = " ".join(filter(None, [res.get("hint"), said.get("hint")]))
        return res, ran, True

    def tab_state(self, sess):
        """The browser's tab on show as the browser application keeps it (`browser tabs`): {"tab", "url", "origin",
        "host"}, or None when it cannot be told. The address is the one its engine reports for the page on show (a page
        cannot change its own origin); only the chat uses it, nothing of it goes to the model."""
        try:
            out, ran = self.exec_app(["browser", "tabs"], sess, "browser tabs")
        except Exception:  # noqa: BLE001
            return None
        tabs = (out.get("data") or {}).get("tabs") if ran and isinstance(out, dict) and out.get("ok") is True \
            and isinstance(out.get("data"), dict) else None
        now = [t for t in tabs if isinstance(t, dict) and t.get("current") is True] if isinstance(tabs, list) else []
        if len(now) != 1:
            return None
        url = str(now[0].get("url") or "")
        origin = origin_of(url)
        if not origin:
            return None
        return {"tab": now[0].get("tab"), "url": url, "origin": origin[0], "host": origin[1], "label": origin[2]}

    def ask_send(self, application, capability, res, sess, tab):
        """After a fill of the vault: whether this answer of the browser goes to the remote model: "yes", or "no" (the
        person said no), "none" (nobody answered), "again" (not asked: a no or no answer earlier, see below). The person
        is asked (the UI's ask_send: on the laptop a window of its own on the screen on show, passwords/sendask.py),
        unless they said yes for this origin until the vault locks, to this provider, and this answer is one page of
        that origin, the tab on show (tab: tab_state). Not asked again in this turn after a no or no answer, nor for
        the same origin within SEND_REASK seconds unless the person typed a new message since."""
        D, R = self.ui.DIM, self.ui.RESET
        name = sess.provider["name"]
        data = res.get("data") if isinstance(res.get("data"), dict) else {}
        origin = label = None
        if application == "browser" and capability in SEND_ONE_PAGE and tab:
            said = origin_of(str(data.get("url") or ""))
            if said and said[0] == tab["origin"]:
                origin, label = tab["origin"], tab["label"]
        vid = vault_id() if origin else None
        kept = getattr(self, "send_sites", None)
        if kept is None:
            kept = self.send_sites = {}
        if origin and vid and kept.get((name, origin)) == vid:
            self.ui.say(f"{D}[sent to {name}: you said yes for {label} until the password vault locks]{R}")
            return "yes"
        kept.pop((name, origin), None)   # (another vault since: that yes has ended)
        if getattr(sess, "send_refused", None):
            self.ui.say(f"{D}[kept on this computer: not sent to {name} (not asked again in this request)]{R}")
            return "again"
        asked = getattr(self, "send_asked", None)
        if asked is None:
            asked = self.send_asked = {}
        last = asked.get((name, origin))
        if last and time.monotonic() - last[0] < SEND_REASK and last[1] == getattr(self, "person_messages", 0):
            self.ui.say(f"{D}[kept on this computer: not sent to {name} (asked a moment ago)]{R}")
            return "again"
        text = ("The password vault filled a password in this session: what the browser answers could show "
                f"it{'' if application == 'browser' else f' (through {application})'}. Send it to {name}?")
        question = {"provider": name, "site": label, "via": None if application == "browser" else application,
                    "offer_site": bool(origin and vid), "text": text}
        ask = getattr(self.ui, "ask_send", None)
        answer = ask(question) if ask else ("yes" if self.ui.ask_yes(text) else "no")
        if answer == "site" and origin and vid:
            kept[(name, origin)] = vid
            self.ui.say(f"{D}[sent to {name}; pages of {label} go to it without asking until the password vault "
                        f"locks]{R}")
            return "yes"
        if answer in ("yes", "site"):
            return "yes"
        answer = "none" if answer == "none" else "no"
        sess.send_refused = answer
        asked[(name, origin)] = (time.monotonic(), getattr(self, "person_messages", 0))
        self.ui.say(f"{D}[kept on this computer: not sent to {name}]{R}")
        return answer

    def not_sent(self, application, capability, res, answer, before=None, after=None):
        """What the model gets when a browser's answer did not go to it (NOT_SENT), nothing of the page. answer: "no"
        (the person said no): whether it was done, which is its own result's ok, or, for an open, the tab on show
        having moved (before/after: tab_state around the call) to a page of the site the model asked for; for an open
        then the site of the model's own address (asked_site, through the browser's preview), never where it ended.
        "none" (nobody answered) and "again" (not asked): one fixed result, whatever happened."""
        if answer == "none":
            return {"ok": False, "code": "NOT_SENT", "data": {}, "hint": NOT_SENT_NO_ANSWER}
        if answer != "no":
            return {"ok": False, "code": "NOT_SENT", "data": {}, "hint": NOT_SENT_AGAIN}
        done = res.get("ok") is True
        asked = getattr(self, "asked_site", None) if application == "browser" and capability == "open" else None
        if asked and not done and after and (not before or (before.get("tab"), before.get("url")) !=
                                             (after.get("tab"), after.get("url"))):
            done = same_site(after["host"], asked)
        if done:
            return {"ok": True, "code": "NOT_SENT", "data": dict({"done": True}, **({"site": asked} if asked else {})),
                    "hint": NOT_SENT_DONE.format(why=NOT_SENT_WHY)}
        return {"ok": False, "code": "NOT_SENT", "data": {"done": False},
                "hint": NOT_SENT_FAILED.format(why=NOT_SENT_WHY)}

    def exec_app(self, args, sess, shown):
        """Runs an application's command: (its result, True), or (a failure, False) when it did not run
        (the application did not answer). Here the Falken host is called in this same process, with
        what application_env gives it; the laptop runs the osyr command instead (osyr-chat)."""
        env = self.application_env(sess) if sess is not None else dict(os.environ)
        # (the conversation: "undo" takes back only what it did, as on the laptop, whose chat names it)
        if getattr(sess, "name", None):
            env[memory.SESSION_ENV] = os.path.basename(sess.name)
        keys = ("FALKEN_REQUEST", "FALKEN_TYPED", "FALKEN_ASSISTANT", "FALKEN_GRANT", memory.SESSION_ENV)
        saved = {k: os.environ.get(k) for k in keys}
        try:
            for k in keys:
                if env.get(k) is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = env[k]
            try:
                out = falkencli.run(args[0], [a for a in args[1:] if a != "--json"], True).as_dict()
            except Exception as e:  # the contract holds even if something fails, as osyr's command line keeps it
                out = {"ok": False, "code": "INTERNAL_ERROR", "data": {"error": f"{type(e).__name__}: {e}"},
                       "hint": "A fault in OSYR itself, not something to try again.", "confirm": None}
            return json.loads(json.dumps(out, ensure_ascii=False)), True
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def log_app_call(self, app, args, res, seconds, stderr=""):
        """A call to a Falken application, in apps.log (osyr-diag sends it): the application, the
        capability, the result code and the seconds the program took; the rest of the call's time (the
        person's answer to a question, or anything else outside the program) apart, as "waited";
        never the arguments or any text (appsdiag.record). (8 Dec 2026: one sheets.new counted 4199 s
        with no way to tell where they went.)"""
        from .. import appsdiag
        ran = getattr(self, "app_ran", None)
        self.app_ran = None
        waited = 0.0
        if ran is not None and 0 <= ran <= seconds:
            seconds, waited = ran, seconds - ran
        words = words_of([a for a in args if a not in ("osyr", "--json")])
        capability = words[1] if len(words) > 1 else "help"
        known = {"undo", "hide", "help"} | {t["name"] for i in falkencli.described() if i["name"] == app
                                            for t in i["tools"]}
        code = res.get("code") if isinstance(res, dict) else None
        appsdiag.record(app, capability, code, seconds, stderr, known, waited=waited)

    def remember(self, args, sess):
        """The remember tool where there is no osyr command (the laptop runs 'osyr memory add'): the
        same checks, in this process. In a tainted turn it is asked first (1.3), and with a remote
        provider the note itself asks (memory.add). Otherwise nothing is asked, as on the laptop, where
        'memory add' is among the commands that run without a question (osyr-chat, READ_ONLY)."""
        import argparse
        text = str((args or {}).get("text") or "").strip()
        if not text:
            return {"ok": False, "code": "USAGE", "data": {"error": "remember needs the text"}}
        self.ui.say(f"{self.ui.DIM}[osyr memory add {shlex.quote(text)}]{self.ui.RESET}")
        if self.keep_asked("memory", sess):
            refusal = self.kept_for_later("memory", text, None, sess)
            if refusal:
                return refusal
        os.environ[memory.REMOTE_ENV] = "" if sess is None or sess.provider["local"] else sess.provider["name"]
        confirm = None
        for _ in range(2):
            res = memory.add(argparse.Namespace(text=[text], confirm=confirm)).as_dict()
            if res.get("code") == "CONFIRM_REQUIRED" and res.get("confirm"):
                if not self.ui.ask_yes(f"{res.get('hint') or ''}\nConfirm?"):
                    return {"ok": False, "code": "USER_DECLINED", "data": {}}
                confirm = res["confirm"]
                continue
            return res
        return confirm_failed()

    # --- A tool call --------------------------------------------------------------------

    def to_model(self, res, sess, limit=...):
        """A tool's result as the model gets it: sealed, cut to the model's share of the context and,
        when an application answered with outside content (1.2, F.5), ending with the fixed line that
        says so, which a cut never takes away; the turn is then tainted. limit: None for no cut; by
        default, tool_output."""
        if limit is ...:
            limit = self.tool_output
        res = sealed(res)
        if sess is not None and isinstance(res, dict):
            try:
                sess.result = res  # (the whole result, for give_up_after: the text below may be cut)
            except AttributeError:
                pass
        came = getattr(sess, "from_app", None)
        if not (came and isinstance(res, dict) and falken_outside(*came)):
            return clip(json.dumps(res, ensure_ascii=False), limit)
        sess.tainted = True
        sess.read_outside = True   # (text from outside read in this turn: also in a heard turn, tainted from its start)
        return clip(json.dumps({**res, "note": OUTSIDE_NOTE}, ensure_ascii=False), limit)

    def handed(self, name, text, sess):
        """A handler's own text for the model, through the same door as every result: sealed (a
        confirmation's token never goes), marked and tainting when an application answered, and cut to
        tool_output (unless the handler is in self.uncut: it cut its result itself, as the clipboard)."""
        try:
            res = json.loads(text)
        except ValueError:
            res = None
        came = getattr(sess, "from_app", None)
        if isinstance(res, dict) and (sealed(res) is not res or (came and falken_outside(*came) and "note" not in res)):
            return self.to_model(res, sess, None if name in self.uncut else ...)
        # (cut JSON: a quote inside one of its texts is escaped, so these are its own keys, never a text's)
        if res is None and ('"code": "CONFIRM_REQUIRED"' in text or '"confirm": "' in text):
            return self.to_model({"code": "CONFIRM_REQUIRED"}, sess)
        return text if name in self.uncut else clip(text, self.tool_output)

    def run_tool(self, call, sess):
        """One tool call (checked_tool), and what it read from the person's own browser kept for the
        conversation (note_firefox), however the call ends."""
        before = firefox_pages()
        try:
            return self.checked_tool(call, sess)
        finally:
            self.note_firefox(sess, before)

    def checked_tool(self, call, sess):
        """One tool call. A "no" is final for the rest of the turn: the same call is not
        asked again (an untrained model tends to insist), it goes back refused at once."""
        D, R = self.ui.DIM, self.ui.RESET
        try:
            args = json.loads(call["arguments"] or "{}")
        except ValueError:
            args = {}
        sess.from_app = None  # set when a Falken application answers this call (run_app)
        sess.kept_for = None  # set by a tool whose result is only for the model that asked (the clipboard): kept_here
        sess.from_parts = None  # several applications in one result, by part (osyr brief): kept_here checks each
        refusal = None
        sess.ran, sess.listing = ..., False  # (app_call: the tool it ran; a listing of tools: kept whole)
        if call["name"] == APP_CALL and self.apps.form == "fixed":
            # app_call (tool, args) is the application's own tool from here on: the same name for the no already
            # given, the hooks, giving up, the repeats and the log as if the model had called that tool itself.
            # One that names no tool, or whose args are not an object, runs nothing: it is app_call's own USAGE,
            # through the same repeats and giving up (sess.ran: what it ran, kept on the result for the checker)
            inner = self.app_call_target(args)
            if isinstance(inner, dict):
                refusal = inner
            else:
                call, args = inner
            sess.ran = None if refusal else call["name"]
        key = (call["name"], json.dumps(args, sort_keys=True) if isinstance(args, dict) else "")
        refused = getattr(sess, "refused", None)
        if refused is not None and key in refused:
            self.ui.say(f"{D}[{call['name']}: you already said no]{R}")
            return json.dumps({"ok": False, "code": "USER_DECLINED", "data": {},
                               "hint": "The user already said no to this. Do not ask again: tell them it was "
                                       "not done, and stop."})
        early = self.before_tool(call, sess) if refusal is None else None
        if early is not None:
            return early
        early = self.give_up_before(call["name"], args, sess)
        if early is not None:
            return early
        if refusal is None:
            refusal = self.other_addresses(call["name"], args, sess)
        sess.result = None  # (the result as a whole, kept by to_model)
        app = (self.apps.tools.get(call["name"]) or (None,))[0] if getattr(self.apps, "tools", None) else None
        self.voice("tool_starts", app or call["name"])  # (a status line: "Using Notes...")
        try:
            with self.voice("working"):  # (a UI that speaks says "one moment" when it is slow)
                if refusal is None:
                    out = self._run_tool(call, args, sess)
                else:
                    self.trace("tool", tool=call["name"], ok=False, code=refusal["code"])
                    out = self.to_model(refusal, sess)
        finally:
            self.tool_finished()
        if refusal is None and self.changes_state(call["name"], args):
            sess.epoch = getattr(sess, "epoch", 0) + 1  # (a call that may have changed something: earlier reads are old)
        if refused is not None and '"code": "USER_DECLINED"' in out[:80]:
            refused.add(key)
        # The same call with the same result teaches nothing new: the model is going round in
        # circles. It is told so instead of getting the result again (a change that is asked for
        # twice, like raising the brightness two steps, gives a different result and goes through).
        seen = getattr(sess, "seen", None)
        if seen is not None:
            same = re.sub(r'"seconds": [0-9.]+', "", out)
            if seen.get(key) == same:
                sess.repeats += 1
                self.ui.say(f"{D}[{call['name']}: same result as before]{R}")
                self.trace("tool", tool=call["name"], code="REPEATED")
                stub = self.apps.stubs.get(call["name"])
                if stub and self.apps.form == "fixed" and stub not in getattr(sess, "listed", set()):
                    return out  # (the listing was forgotten from the chat: the model gets it again, not a pointer to it)
                return json.dumps({"ok": False, "code": "REPEATED", "data": {},
                                   "hint": self.repeated_hint(getattr(sess, "result", None),
                                                              stub, self.apps.form)})
            seen[key] = same
            earlier = self.same_as_before(call["name"], args, key, same, sess)
            if earlier is not None:
                return earlier
        out = self.hop_notice(call["name"], args, self.give_up_after(call["name"], args, out, sess), sess)
        out = self.firefox_notice(call["name"], args, out, sess)
        if seen is not None and self.quiet_call(call["name"], args):
            before = getattr(sess, "before", None)
            if before is None:
                before = sess.before = {}
            before[key] = (same, getattr(sess, "epoch", 0), (getattr(sess, "provider", None) or {}).get("name"), out)
        return out

    def changes_state(self, name, args):
        """May this call have changed something a later read would see? Only an application's quiet tool (it reads
        what the person keeps: Applications.quiet), a use_<app> and an app_call that ran nothing are known not to;
        everything else is taken as a change (osyr-chat knows some of its own commands that only read)."""
        return not (self.quiet_call(name, args) or name in getattr(self.apps, "stubs", {}) or name == APP_CALL)

    def quiet_call(self, name, args):
        """Applications.is_quiet, for an Applications that may be a stand-in without it."""
        is_quiet = getattr(self.apps, "is_quiet", None)
        return bool(is_quiet and is_quiet(name, args))

    def same_as_before(self, name, args, key, same, sess):
        """Repeats across the turns of a conversation (22 Dec 2026, the owner's 2019 PC: told "I do not see it", the
        model called browser_tabs five times, every time with the same arguments and the same result). An application's
        quiet call (Applications.is_quiet: read-only and idempotent, not the open world nor the screen; browser_tabs only
        in its listing form) made again with the same arguments, when its result now is the same as the last time,
        nothing that may change anything ran in between (changes_state), the same provider read it, and that earlier
        result is still whole in the conversation: the model gets a short "same as before" instead of the result
        again. It is not counted toward max_repeats (two different unchanged reads in a later turn are a fair answer to
        "again, please"); the same call twice in one turn still is (the `seen` check). The call still runs (a change made
        by hand, outside the chat, shows in a different result, which goes through); a read of a page, a list after a
        change, the screen or the time are never caught. None when it is not one."""
        if not self.quiet_call(name, args):
            return None
        before = (getattr(sess, "before", None) or {}).get(key)
        provider = (getattr(sess, "provider", None) or {}).get("name")
        if not before or before[0] != same or before[1] != getattr(sess, "epoch", 0) or before[2] != provider:
            return None
        if not any(m.get("role") == "tool" and m.get("content") == before[3]
                   for m in getattr(sess, "conversation", None) or ()):
            return None   # (forgotten or cut since: the model gets the result again)
        D, R = self.ui.DIM, self.ui.RESET
        self.ui.say(f"{D}[{name}: same result as earlier in this conversation]{R}")
        self.trace("tool", tool=name, code="REPEATED", earlier=True)
        res = getattr(sess, "result", None)
        code = str(res.get("code") or "OK") if isinstance(res, dict) else "OK"
        return json.dumps({"ok": res.get("ok") if isinstance(res, dict) else True, "code": "REPEATED", "data": {},
                           "hint": f"Same as before ({code}): you made this call earlier in this conversation and its "
                                   "result is the same now (it is above). This tool cannot tell you more: say what "
                                   "you know, or use another tool that can."})

    def firefox_notice(self, name, args, out, sess):
        """A page opened in OSYR's own browser after the person (or the shell guard, or the browser tool) said Firefox:
        the result of browser_open then carries one more sentence, so that the answer says it was not Firefox
        (owner's first day on v0.70.0: the model was refused `firefox ...`, called browser_open three times and said
        nothing of it). Only while the setting browser.engine.firefox is off; one flag per turn, no other change."""
        if getattr(sess, "fx_redirected", None) is None:
            return out
        res = getattr(sess, "result", None)
        if '"code": "OTHER_BROWSER"' in out[:120]:
            sess.fx_redirected = True
            if isinstance(res, dict) and not falkencli.engine_firefox_on() and not getattr(sess, "engine_declined", False):
                # (how the person lets the assistant work in Firefox: OSYR's own question, then it can)
                return self.to_model(dict(res, hint=(str(res.get("hint") or "") + " " + falkencli.ENGINE_ASK_HINT).strip()),
                                     sess)
            return out
        if SHELL_FIREFOX_MARK in out:
            sess.fx_redirected = True
            return out
        if (self.call_kind(name, args) != ("browser", "open") or not isinstance(res, dict) or res.get("ok") is not True
                or not (sess.fx_redirected or sess.fx_named) or falkencli.engine_firefox_on()):
            return out
        self.trace("firefox_notice", redirected=bool(sess.fx_redirected))
        return self.to_model(dict(res, hint=(str(res.get("hint") or "") + " " + OPENED_NOT_FIREFOX).strip()), sess)

    def hop_notice(self, name, args, out, sess):
        """A search with nothing in it, the second from a different application in this turn: the result says
        which application the request most likely belongs to (LIKELY_APP), once per application."""
        res = getattr(sess, "result", None)
        app, capability = self.call_kind(name, args)
        if capability not in EMPTY_FIND_CAPS or app not in getattr(self.apps, "groups", {}) or not empty_find(res):
            return out
        empties = getattr(sess, "empty_apps", None)
        if empties is None:
            empties = sess.empty_apps = []
        if app not in empties:
            empties.append(app)
        if len(empties) < 2:
            return out
        guess = likely_app(getattr(sess, "question", ""), set(empties) | getattr(sess, "hopped", set()))
        if not guess:
            return out
        sess.hopped = getattr(sess, "hopped", set()) | {guess}
        self.trace("hop", apps=list(empties), likely=guess)
        note = (f" Two applications ({', '.join(empties)}) had nothing for this request. Its words may point to "
                f"{guess}: if the request is about that, open it with use_{guess} and look there.")
        return self.to_model(dict(res, hint=str(res.get("hint") or "") + note), sess)

    def named_now(self, sess):
        """The applications the person's message names, with the word lists of this form (fixed: APP_WORDS; else the
        strict APP_NAMED), as the turn's start opened them."""
        words = APP_WORDS if self.apps.form == "fixed" else APP_NAMED
        return self.apps.apps_named(getattr(sess, "question", "") or "", words)

    def hop_refusal(self, app, sess):
        """use_<app> for an application not open yet: None to open it, or the result that answers it without opening
        (MAX_APP_OPENS, above, says why). The rule, for one message of the person:
          - it opens when the message names it (or choose_app picked it), when the request's words point to it
            (likely_app, or the guess of hop_notice), or when the model asks for this same one a second time after it
            was refused (the repeat the refusal added is then taken back);
          - under "named" and "choose" it is refused while an application opened for this message (named, or opened
            with use_) has had none of its tools called: the result names that application (the one the person's words
            point to first) and its read-only tools first, and says to call one, ask for this one again, or answer.
            Under "fixed" an opening reads nothing again (its tools come at the end), so only the cap applies;
          - and it is refused when the model already opened MAX_APP_OPENS applications for this message.
        A refusal counts as a repeat (two end the turn, why "hops", with HOPS_SAID if the model has no last word)."""
        turn_opened = list(getattr(sess, "turn_opened", []))
        used = getattr(sess, "used_apps", set())
        refused = getattr(sess, "hop_refused", set())
        question = getattr(sess, "question", "") or ""
        named = self.named_now(sess) | ({sess.chosen} if getattr(sess, "chosen", None) else set())
        likely = likely_apps(question)
        pending = [a for a in turn_opened if a not in used and a != app and a in self.apps.groups]
        wanted = (app in named or app in likely or app in getattr(sess, "hopped", set())
                  or app in getattr(sess, "ever_used", set()))   # (one already used earlier in this conversation: it is no hop)
        opens = getattr(sess, "model_opens", 0)
        why = None
        if wanted:
            pass
        elif opens >= MAX_APP_OPENS:
            why = "cap"
        elif pending and app not in refused and self.apps.form != "fixed":
            why = "unused"
        if why is None:
            sess.model_opens = opens + 1
            if app in refused:
                # (it insisted: the refusal's repeat is taken back, so that it can still do the work)
                sess.repeats = max(0, getattr(sess, "repeats", 0) - 1)
                sess.hop_repeats = max(0, getattr(sess, "hop_repeats", 0) - 1)
                self.trace("hop", apps=pending, wanted=app, outcome="insisted")
            return None
        sess.hop_refused = set(refused) | {app}
        sess.repeats = getattr(sess, "repeats", 0) + 1
        sess.hop_repeats = getattr(sess, "hop_repeats", 0) + 1
        self.trace("hop", apps=pending, wanted=app, outcome=why)
        D, R = self.ui.DIM, self.ui.RESET
        if why == "cap":
            self.ui.say(f"{D}[use_{app}: not opened, enough applications opened for this message]{R}")
            return {"ok": False, "code": "APP_NOT_OPENED", "data": {"opened": opens},
                    "hint": f"Not opened: {opens} applications were already opened for this message. Use a tool you "
                            "have, or answer the user (ask them which application, if it is not clear)."}
        # (the one the person's words point to first: never the last one the model happened to open)
        other = next((a for a in pending if a in named), next((a for a in pending if a in likely), pending[0]))
        self.ui.say(f"{D}[use_{app}: not opened, {other} is open and unused]{R}")
        tools = [t["function"]["name"] for t in self.apps.groups.get(other, ())]
        reads = [n for n in tools if self.quiet_call(n, {})]
        names = (reads + [n for n in tools if n not in reads])[:6]
        return {"ok": False, "code": "APP_NOT_OPENED", "data": {"open": other, "tools": names},
                "hint": f"Not opened: {other} is open for this request. If {other} is what it needs, call one of its "
                        f"tools ({', '.join(names)}{', ...' if len(tools) > len(names) else ''}); if you need {app} "
                        f"instead, call use_{app} again; or answer the user."}

    @staticmethod
    def repeated_hint(res, app=None, form=None):
        """What the model is told when it makes the same call again with the same result. A call written wrong
        (BAD_ARGS, USAGE) says what was wrong with it (pilot 3, 11 Dec 2026: diagrams_new without its description,
        sent again the same, and then given up): the hint of that first result, cut short, and what to do. Any
        failed result with a hint gets it again (use trial, 19 Dec 2026). A use_<app> stub called again says how
        to go on (app: its application, form: the form of the app tools)."""
        if app:
            if form == "fixed":
                return (f"Nothing was done: the tools of {app} are listed above. Do not call use_{app} again. Run the "
                        f"one the user's request needs with {APP_CALL} (tool: its name, args: its arguments).")
            return (f"Nothing was done: the tools of {app} are already in your tool list. Do not call use_{app} "
                    f"again. Call the one the user's request needs.")
        if isinstance(res, dict) and res.get("code") in ("BAD_ARGS", "USAGE") and res.get("hint"):
            return ("You made this same call again and it failed the same way: " + clip(str(res["hint"]), 300)
                    + " Change the call as that says (add or correct that argument) and call again; "
                      "repeating it unchanged cannot work.")
        if isinstance(res, dict) and res.get("ok") is False and res.get("hint"):
            return ("You made this same call again and it failed the same way: " + clip(str(res["hint"]), 300)
                    + " Repeating it unchanged cannot work: do what that says.")
        return ("You already made this call in this turn and the result is the same (it is above). Do not make it "
                "again: answer the user with what you have, or try something different.")

    def app_call_target(self, args):
        """The call an app_call stands for: (call, args) of the application's own tool, or the result that
        says why there is none (osyr/appcall.py: the rule the checker and the summary read it by too)."""
        found = appcall.resolve(args, self.apps.runnable())
        if found:
            name, given = found
            return {"id": "", "name": name, "arguments": json.dumps(given, ensure_ascii=False)}, given
        args = args if isinstance(args, dict) else {}
        tool, app = args.get("tool") or args.get("name"), args.get("app")
        parsed = appcall.parse(args)
        known = sorted(a for a in self.apps.groups if isinstance(tool, str) and tool.startswith(a) or a == app)
        why = ("it needs tool" if not tool else "args is not an object" if parsed is None else f"there is no tool {tool}")
        if isinstance(tool, str) and re.fullmatch(r"(osyr[ _.])?call([ _.]\w+)*", tool.strip(), re.I):
            # "call" is a command of the osyr tool, not an application's tool (13 Dec 2026, the owner's laptop: asked to
            # call a person, the 35B sent app_call with tool "call", twice, in the same conversation)
            who = str((parsed[1] if parsed else {}).get("name") or "").strip() if parsed else ""
            who = who if re.fullmatch(r"[\w .'@-]{1,60}", who) else "NAME"
            return {"ok": False, "code": "USAGE", "data": {"error": f"{APP_CALL}: there is no tool {tool}"},
                    "hint": f'Calling a person is not an application tool: use the osyr tool with command "call {who}" '
                            "(the contact's name). If that is an email address that is not a contact, save it first "
                            "with contacts_add (name and email)."}
        return {"ok": False, "code": "USAGE", "data": {"error": f"{APP_CALL}: {why}"},
                "hint": ("The tools of " + known[0] + ": " + ", ".join(t["name"] for t in self.apps.listing(known[0]))
                         + "." if known and why.startswith("there is no tool") else
                         f"Call {APP_CALL} with tool (a tool's name, as use_<application> listed it) and args "
                         "(an object with its arguments); call use_<application> first to see its tools.")}

    # --- Giving up: the same failure with other arguments ------------------------------------

    def call_kind(self, name, args):
        """(application or tool, capability) of a call, known before it runs: 'news_add' is ('news', 'add'),
        the osyr tool's 'net status' is ('net', 'status'), the shell's 'curl -s x' is ('shell', 'curl')."""
        args = args if isinstance(args, dict) else {}
        tools = getattr(self.apps, "tools", None) or {}
        if name in tools:
            return tools[name][0], tools[name][1]
        if name in (getattr(self.apps, "one", None) or {}):
            return name, str(args.get("action") or "").strip()
        if name in ("osyr", "shell"):
            words = [w for w in str(args.get("command") or "").split() if not w.startswith("-") and w != "osyr"]
            if name == "shell":
                return "shell", (words[:1] or [""])[0]
            return (words[:1] or ["osyr"])[0], (words[1:2] or [""])[0]
        return name, ""

    @staticmethod
    def site_of(target):
        """The site of an address the browser is asked to open, by its registrable name (www.news.example.co.uk is
        example.co.uk; an IP address stays whole), or None for words to search."""
        text = str(target or "").strip()
        if not text or " " in text:
            return None
        if "://" not in text:
            if not re.match(r"[\w-]+(\.[\w-]+)+(:\d+)?(/|$)", text):
                return None
            text = "http://" + text
        try:
            host = (urllib.parse.urlsplit(text).hostname or "").lower().rstrip(".")
        except ValueError:
            return None
        if not host:
            return None
        labels = host.split(".")
        if re.fullmatch(r"[\d.]+", host) or ":" in host or len(labels) <= 2:
            return host
        keep = 3 if ".".join(labels[-2:]) in TWO_PART_TLDS else 2
        return ".".join(labels[-keep:])

    @staticmethod
    def plain(text):
        """Folded for comparing what the person typed with a call's arguments: no scheme, no www., no case."""
        t = re.sub(r"https?://", "", str(text or "").lower())
        return re.sub(r"\bwww\.", "", t).strip().strip("/")

    def typed_by_person(self, name, args, sess):
        """Did the person type this call's arguments (the source they named, the address they gave)? Such a call is
        never counted nor refused: "add A, B, C, D and E" where A to C fail goes on to D and E. Only values the model
        made up (a guessed feed address) count. A call with no text of its own counts."""
        said = self.plain(getattr(sess, "typed", "") or getattr(sess, "question", "") or "")
        if not said or not isinstance(args, dict):
            return False
        values = [str(v) for k, v in args.items() if isinstance(v, str) and k not in ("action",) and v.strip()]
        if name == "osyr":
            words = str(args.get("command") or "").split()
            values = [w for w in words if not w.startswith("-") and w != "osyr"][2:] + \
                     ([str(args["text"])] if isinstance(args.get("text"), str) and args["text"].strip() else [])
        values = [self.plain(v) for v in values if self.plain(v)]
        return bool(values) and all(v in said for v in values)

    def give_up_before(self, name, args, sess):
        """A call of a kind the model was already told to stop trying (give_up_after), refused before it runs:
        the same application's capability, or the browser opening that same site again. A refusal counts as a
        repeat (the second ends the turn, max_repeats), except in the very step that brought the words to stop: a
        model that asked for six guesses at once has not yet read them."""
        stop = getattr(sess, "give_up", None)
        if not stop or self.typed_by_person(name, args, sess):
            return None
        app, capability = self.call_kind(name, args)
        what = None
        if (app, capability) in stop:
            what = stop[(app, capability)]
        elif app == "browser" and capability == "open":
            site = self.site_of((args or {}).get("target") if isinstance(args, dict) else None)
            if site and ("site", site) in stop:
                what = stop[("site", site)]
        if what is None:
            return None
        if getattr(sess, "told_step", None) != getattr(sess, "step", 0):
            sess.repeats += 1
        D, R = self.ui.DIM, self.ui.RESET
        self.ui.say(f"{D}[{name}: not tried again, it kept failing]{R}")
        self.trace("give_up", tool=name, app=app, step="refused")
        return json.dumps({"ok": False, "code": "GIVE_UP", "data": {}, "hint": GIVE_UP_REFUSED.format(what=what)})

    def give_up_after(self, name, args, out, sess):
        """Counts this call's failure, when the model made its arguments up (typed_by_person): by capability (all its
        codes) and by code across the application. At GIVE_UP_FAILS with one code or GIVE_UP_TRIES of one capability,
        the result carries the words that tell the model to stop and ask the person, first in it so that no cut takes
        them away, and that capability is refused from then on (give_up_before). For the browser's open and follow,
        the pages of each site in a row that brought nothing new (an HTTP status of 400 or more, a title that says not
        found, or a title already seen on the site in this turn): GIVE_UP_SITE of them stop that site. A success of a
        capability clears its own count; a new real page of a site, the site's."""
        res = getattr(sess, "result", None)
        fails = getattr(sess, "fails", None)
        if not isinstance(res, dict) or fails is None:
            return out
        app, capability = self.call_kind(name, args)
        code = str(res.get("code") or "")
        mine = self.typed_by_person(name, args, sess)
        told = None
        if res.get("ok") is True:
            fails.pop((app, capability), None)
        elif code and code not in GIVE_UP_IGNORED and not mine:
            fails.setdefault((app, capability), []).append(code)
            same = sum(c.count(code) for (a, _), c in fails.items() if a == app)
            tries = len(fails[(app, capability)])
            if (app, capability) not in sess.give_up and (same >= GIVE_UP_FAILS or tries >= GIVE_UP_TRIES):
                what = f"{app}{' ' + capability if capability and app != name else ''}" + \
                       (f" ({code})" if same >= GIVE_UP_FAILS else "")
                told = (what, same if same >= GIVE_UP_FAILS else tries, "error" if same >= GIVE_UP_FAILS else "tries",
                        code)
                sess.give_up[(app, capability)] = what
        if app == "browser" and capability in ("open", "follow") and code not in GIVE_UP_IGNORED - {"OK"}:
            data = res.get("data") if isinstance(res.get("data"), dict) else {}
            site = self.site_of(data.get("url")) or (self.site_of((args or {}).get("target")) if
                                                     isinstance(args, dict) else None)
            if site:
                title = " ".join(str(data.get("title") or "").split()).lower()
                status = data.get("status") if isinstance(data.get("status"), int) else 0
                titles = sess.pages.setdefault(site, set())
                blank = (res.get("ok") is not True or status >= 400 or bool(NOT_FOUND_TITLE.search(title))
                         or (title and title in titles))
                if title:
                    titles.add(title)
                if not blank:
                    sess.blank[site] = 0  # (a new real page: the guessing, if any, starts again from nothing)
                elif not mine:
                    sess.blank[site] = sess.blank.get(site, 0) + 1
                    if sess.blank[site] >= GIVE_UP_SITE and told is None and ("site", site) not in sess.give_up:
                        what = f"opening pages of {site} in the browser"
                        told = (what, sess.blank[site], "site", code or "OK")
                        sess.give_up[("site", site)] = what
        if told is None:
            return out
        what, n, kind, code = told
        sess.told_step = getattr(sess, "step", 0)
        D, R = self.ui.DIM, self.ui.RESET
        self.ui.say(f"{D}[{name}: {n} tries that found nothing; the assistant is told to stop and ask you]{R}")
        self.trace("give_up", tool=name, app=app, kind=kind, code=code, n=n, step="told")
        hint = GIVE_UP_HINT.format(what=what, n=n)
        rest = {k: v for k, v in res.items() if k not in ("ok", "code", "hint")}
        changed = {"ok": res.get("ok"), "code": res.get("code"),
                   "hint": hint + (" " + str(res["hint"]) if res.get("hint") else ""), **rest}
        return self.to_model(changed, sess, None if name in self.uncut else ...)

    def last_word(self, messages, sess, spoken_lang, lines=None):
        """A turn stopped (the same step again and again, or kinds refused after the words to stop): one more
        request, its tool calls not run (tool_choice none: the tools stay in the request, so the saved prompt
        holds), for the model to tell the person what failed. If it cannot (an error, only calls, nothing), a
        fixed line in the person's language. Without this the person read nothing at all. A call the model writes
        out as words in that reply is taken out of it (CALL_TEXT), and the fixed line follows what is left."""
        sess.no_calls = True
        content = ""
        waiting = None
        try:
            # (the limit of silence is this request's own, never the one left by the request before: wait_notice sets it)
            tools = self.tools_now(sess.provider["local"], sess) if sess.tools else None
            waiting = self.wait_notice(messages, sess, tools)
            content, _ = self.complete(messages, sess)
        except (KeyboardInterrupt, Exception) as e:  # noqa: BLE001 (any failure: the fixed line instead)
            self.trace("error", **pinfo(sess.provider), error=f"last word: {type(e).__name__}"[:300])
            content = ""
        finally:
            sess.no_calls = False
            if waiting is not None:
                waiting.cancel()
                sess.arrived = True
        said = without_call_text(content)
        wrote_call = said != (content or "").strip()  # (its call written as words: not run, shown or kept)
        content = said
        self.trace("last_word", model=bool(content), call_as_text=wrote_call)
        if not content or wrote_call:
            # (with a call written out, what it said before promises a step that is not made: the fixed line follows)
            lang = (spoken_lang or self.turn_language(sess) or "en")[:2]
            lines = lines or STOPPED_SAID
            fixed = lines.get(lang, lines["en"])
            self.own_line(fixed)
            content = f"{content}\n\n{fixed}" if content else fixed
        messages.append({"role": "assistant", "content": content, "provider": sess.provider["name"]})
        return content

    def own_line(self, line):
        """A line of the chat's own that stands for the model's answer (the turn was stopped): written as an answer
        is, so that conversation mode says it as well (ui.say is only read)."""
        try:
            self.ui.text(line)
        except BargeIn:
            pass
        self.voice("text_ends", True)

    def turn_language(self, sess):
        """The language of this turn's question, from its words (for a fixed line only: the seven of OSYR, the
        five that are not Spanish or English since 10 Dec 2026); else the usual language."""
        return detect_language(getattr(sess, "question", "")) or self.usual_language()

    def _run_tool(self, call, args, sess):
        name = call["name"]
        handler = self.handlers.get(name)
        if handler is not None:
            res = handler(args, sess)
            if isinstance(res, str):  # (the handler made the model's text itself: it goes through the same door)
                return self.handed(name, res, sess)
        elif name in self.apps.stubs:
            app = self.apps.stubs[name]
            # (an application whose tools are already listed in this request, named by the person or opened before:
            # the answer is OPEN with its tool names and says so, never UNKNOWN_TOOL; pilot 4, 11 Dec 2026: the model
            # asked for use_X again after the chat had listed X's tools and did not know what to do next)
            already = app in (getattr(sess, "listed", set()) if self.apps.form == "fixed" else sess.open_apps)
            refusal = None if already else self.hop_refusal(app, sess)
            if refusal is None:
                sess.open_apps.add(app)
                sess.opened_now = getattr(sess, "opened_now", set()) | {app}
                if app not in getattr(sess, "turn_opened", []):
                    sess.turn_opened = list(getattr(sess, "turn_opened", [])) + [app]
            if refusal is not None:
                res = refusal  # (not opened: the tool list stays the same, nothing is read again)
            elif self.apps.form == "fixed":
                res = self.open_listing(app, sess)
                if already:
                    res["hint"] = (f"The tools of {app} were already listed to you; nothing was done yet. Run the "
                                   f"one the user's request needs with {APP_CALL} (tool: its name, args: its "
                                   f"arguments); the listing is repeated here.")
            else:
                names = [t["function"]["name"] for t in self.apps.groups[app]]
                # ("Nothing was done yet": the 4B read "The tools of browser are given to you now" as the browser
                # being open and answered that it was; pilot 4, 11 Dec 2026)
                res = {"ok": True, "code": "OPEN", "data": {"tools": names},
                       "hint": (f"The tools of {app} were already listed to you; nothing was done yet. Call the one "
                                f"the user's request needs to do it." if already else
                                f"Nothing was done yet: the tools of {app} are listed for you now. Call the one the "
                                f"user's request needs to do it.")}
        elif name in self.apps.one:
            res = self.run_app_action(name, args, sess)
        elif name in self.apps.tools:
            res = self.run_application(name, args, sess)
            # (called without its use_ tool: it is open from now on, so its note comes with what it answered)
            app = self.apps.tools[name][0]
            sess.used_apps = getattr(sess, "used_apps", set()) | {app}  # (hop_refusal: this one is in use)
            sess.ever_used = getattr(sess, "ever_used", set()) | {app}  # (and used in this conversation)
            if app in self.apps.groups and app not in getattr(sess, "open_apps", {app}):
                sess.open_apps.add(app)
                sess.opened_now = getattr(sess, "opened_now", set()) | {app}
        else:
            res = {"ok": False, "code": "UNKNOWN_TOOL", "data": {"name": name}}
        # Under "named" and "choose": an answer whose hint sends the model to another application's capability
        # ("look in the notes: notes_find") opens that application, so its tools are there in the next request
        # (run ab1: the 4B, told "it is not in the agenda", never opened the notes where the fact was)
        opened = self.apps.opened_by(res.get("hint"))
        listed_now = False
        if opened and self.apps.form == "fixed":
            # (fixed: the tools the hint names, written in this result, when this conversation has not got them)
            listed = getattr(sess, "listed", set())
            names = [n for n in self.apps.named_tools(res.get("hint")) if self.apps.tools[n][0] not in listed
                     and n not in getattr(sess, "listed_tools", set())]
            if names:
                res = dict(res, tools=[t for a in dict.fromkeys(self.apps.tools[n][0] for n in names)
                                       for t in self.apps.listing(a, names)])
                res["hint"] = str(res.get("hint")) + f" (Those tools are listed in 'tools': run them with {APP_CALL}.)"
                listed_now = names
        elif opened:
            if opened - sess.open_apps:
                self.trace("app_open", apps=sorted(opened - sess.open_apps), by="hint")
            sess.open_apps |= opened
            sess.opened_now = getattr(sess, "opened_now", set()) | opened
        words = [w for w in str(args.get("command", "")).split() if not w.startswith("-") and w != "osyr"][:2]
        entry = {"tool": name, "ok": res.get("ok"), "code": res.get("code")}
        if words:
            entry["command"] = " ".join(words)
        if not res.get("ok") and isinstance(res.get("data"), dict) and res["data"].get("error"):
            entry["error"] = str(res["data"]["error"])[:300]
        self.trace("tool", **entry)
        if self.apps.form == "fixed" and name in self.apps.stubs and res.get("code") == "OPEN":
            # (an application's tools, as use_ or a hint gives them, are never cut: a tool half described is
            # worse than none; what the application itself answered is cut as always)
            sess.listing = True
            return self.to_model(res, sess, None)
        if self.apps.form == "fixed" and listed_now:
            return self.with_tools(res, listed_now, sess)
        return self.to_model(res, sess)

    def with_tools(self, res, names, sess):
        """A result whose hint names tools this conversation has not got (fixed), with them in 'tools': whole, and
        right after ok and code, so that a cut (of this result now, of an old one later) never reaches them;
        what the application answered is cut on its own to tool_output. Its tools count as listed only if they
        are there, whole, in what the model reads."""
        tools = res["tools"]
        rest = {k: v for k, v in res.items() if k != "tools"}
        over = len(json.dumps(rest, ensure_ascii=False)) - self.tool_output
        if over > 0 and "data" in rest:
            data = json.dumps(rest["data"], ensure_ascii=False)
            rest["data"] = clip(data, max(0, len(data) - over))
        head = {k: rest.pop(k) for k in ("ok", "code") if k in rest}
        out = self.to_model({**head, "tools": tools, **rest}, sess, None)
        whole = json.dumps(tools, ensure_ascii=False)
        if whole in out:
            sess.listed_tools = getattr(sess, "listed_tools", set()) | set(names)
            sess.listing = True
        return out

    def open_listing(self, app, sess):
        """use_<app> under "fixed": the application's tools, written in the result (the list of tools stays).
        In a small context (under COMPACT_CTX: the fixed prompt and one application's tools would not leave room
        for the conversation) each description is cut to its first sentence and the parameters keep their names,
        types and choices (compact_tool), as fit() did with the tools under "named". The application's note
        (Applications.app_notes) comes with them: under "named" it joins the system prompt when the tools come,
        which under "fixed" would change the start of the prompt (everything read again)."""
        sess.listed = getattr(sess, "listed", set()) | {app}
        tools = self.apps.listing(app)
        ctx = getattr(getattr(sess, "ctx", None), "n_ctx", None)
        if isinstance(ctx, int) and ctx < COMPACT_CTX:
            tools = [{k: v for k, v in compact_tool({"function": t})["function"].items()} for t in tools]
        data = {"tools": tools}
        note = getattr(self.apps, "app_notes", {}).get(app)
        if note:
            data["note"] = note
        return {"ok": True, "code": "OPEN", "data": data,
                "hint": f"Nothing was done yet. These are the tools of {app}: run the one the user's request needs "
                        f"with {APP_CALL} (tool: its name, args: its arguments)."}

    def open_named(self, messages, sess):
        """Under "fixed", an application the person named (in any of APP_NAMES' languages: APP_WORDS) and this
        conversation has not listed: its use_ call
        and its answer written after their message, as if the model had made it (its tools are there from the
        first request, as they were under "named", and nothing before the end changes)."""
        named_now = self.apps.apps_named(messages[-1].get("content"), APP_WORDS)
        sess.turn_opened = list(dict.fromkeys(list(getattr(sess, "turn_opened", [])) + sorted(named_now)))
        for app in sorted(named_now - getattr(sess, "listed", set())):
            cid = f"open_{app}"
            messages.append({"role": "assistant", "content": "", "provider": sess.provider["name"],
                             "fx": sorted(getattr(sess, "fx_sites", ())), "tool_calls": [
                {"id": cid, "type": "function", "function": {"name": f"use_{app}", "arguments": "{}"}}]})
            messages.append({"role": "tool", "tool_call_id": cid, "listing": True,
                             "fx": sorted(getattr(sess, "fx_sites", ())),
                             "content": self.to_model(self.open_listing(app, sess), None, None)})
            sess.open_apps = getattr(sess, "open_apps", set()) | {app}
            self.trace("tool", tool=f"use_{app}", ok=True, code="OPEN", named=True)

    # --- One turn ------------------------------------------------------------------------

    def turn(self, messages, sess, text, spoken_lang=None, heard=False, front=None, away=False):
        """User question -> answer, with whatever tools are needed.

        front: the window in front, frozen by the system when the request started (the laptop's osyr/front.py
        Snapshot; None on the phone or with no other window): the front tool reads only that one, once a turn.
        away=True: the person was not in the chat when the request started (push to talk, conversation mode or the
        floating prompt over another window): the applications get FALKEN_STAY=1 and change no desktop or focus
        unless the call says the person asked to see it (screen=true); docs/VOICE-ANYWHERE.md 3.3, 7.

        heard=True: the words came from a microphone left open (the laptop's conversation mode), which
        hears whatever sounds in the room (a video, a podcast, another person, OSYR's own voice reading a
        mail). They are answered, but they are not the person's typed words: the turn is tainted from its
        start (as if it had read outside content), no saved "always" counts in it (saved_rules), and they
        are not added to what the person said (sess.said: the names and sites looked up or opened without
        asking) nor typed (FALKEN_TYPED: the addresses Mail sends to)."""
        messages.append({"role": "user", "content": text, "sent": sent_stamp()})
        sess.front, sess.away, sess.front_called = front, bool(away), False
        self.turn_begins(sess, text)
        if not heard:
            # (the names the person typed: a lookup of one of them, or opening its site, is not asked about)
            sess.said = getattr(sess, "said", set()) | shellguard.words(text)
            sess.typed = (getattr(sess, "typed", "") + "\n" + str(text))[-TYPED_KEPT:]  # (their words, for Mail)
        sess.spoken_lang = spoken_lang
        sess.read_aloud = False
        sess.question = text  # what was asked, for the log of the Falken applications
        sess.refused = set()  # what the person said no to in this turn
        sess.send_refused = None  # a no (or no answer) to sending the browser's answer: not asked again this turn
        if not heard:
            self.person_messages = getattr(self, "person_messages", 0) + 1  # (re-arms ask_send's question per site)
        sess.seen, sess.repeats = {}, 0  # result of each call of this turn, and how many came back the same
        # (give_up_after: failures by kind, the kinds refused from now on, and the pages of each site read in this
        # turn and how many brought nothing new)
        sess.fails, sess.give_up, sess.pages, sess.blank = {}, {}, {}, {}
        sess.empty_apps, sess.hopped = [], set()  # (hop_notice: applications whose search found nothing)
        sess.step, sess.told_step = 0, None
        sess.handover = None  # the second model, once the local one hands the task to it (ask_server)
        sess.noticed = False  # the person was told the first word is slow to come (wait_notice: once a turn)
        sess.retry_traced = False
        sess.silent_retried = False  # a remote provider's silence was tried again (once a turn)
        sess.restart_waited = False  # the local model's restart was waited for (once a turn)
        sess.retry_since = None  # (wait_notice: when the retried request's wait began, for the notes' seconds)
        sess.compact = False  # the open applications' tools in fewer words (fit(): only while one turn needs it)
        # (hop_refusal: the applications opened for this message, by the person's words or by use_, in order; those whose
        # tools were called; the use_ refused once; how many the model opened)
        sess.turn_opened, sess.used_apps, sess.hop_refused, sess.model_opens = [], set(), set(), 0
        sess.hop_repeats, sess.chosen = 0, None  # (hop_refusal: the repeats its refusals added; choose_app's pick)
        sess.conversation = messages  # (run_tool: an earlier result still in the conversation, as the model read it)
        # (firefox_notice: a result of this turn sent the model to the Other browser; the person's own words name Firefox)
        sess.fx_redirected, sess.fx_named = False, bool(re.search(r"firefox|mozilla", str(text), re.I))
        sess.opened_now = set()  # applications opened in this turn (a use_ tool, a hint, choose): fit() keeps them
        # (outside content read in this turn (1.2): until the person's next typed message. A heard turn
        # starts tainted, as if it had read outside content: what would then ask asks)
        sess.tainted = bool(heard)
        sess.read_outside = False   # (front and engine_request: refused once this turn read outside text)
        sess.changed = []     # what the applications changed in a tainted turn, told at its end (F.5)
        saved_grant = self.begin_grants(sess)
        home = (sess.provider, sess.ctx, sess.tools)
        self.heard = bool(heard)
        self.voice("turn_starts", bool(heard))
        try:
            self._turn(messages, sess, spoken_lang)
        finally:
            self.end_grants(sess, saved_grant)
            self.heard = False
            self.voice("turn_ends")
            self.report_changes(sess)
            self.turn_ends(sess)
            sess.front, sess.away = None, False   # (the next request freezes its own)
            if sess.handover is not None:
                sess.provider, sess.ctx, sess.tools = home  # the next turn is the local model's again
                sess.handover = None

    def _turn(self, messages, sess, spoken_lang):
        D, R = self.ui.DIM, self.ui.RESET
        apps = self.apps
        start = len(messages) - 1

        def trim(force=False):
            # Trimming drops whole turns before this one: `start` (this turn's question) moves back with them.
            nonlocal start
            before = len(messages)
            dropped = sess.ctx.trim(messages, force=force)
            start -= before - len(messages)
            if dropped:
                sess.listed, sess.listed_tools = set(), set()  # (the use_ results may have gone with them)
                sess.memory_block = None  # (and the remember calls: the memory block is built again)
            return dropped

        refits = 0

        def room(told=None, refused=False):
            # The next request made to fit (fit()); after the server refused one as too long, measured
            # again with what it counted (or, when it said no number, as if tokens were 15% smaller)
            nonlocal start, refits
            if refused:
                if refits >= 2 or not hasattr(sess.ctx, "limit"):
                    return False
                refits += 1
                if not told:
                    sess.ctx.chars_per_token *= 0.85
            start, done = self.fit(messages, start, sess, told, refused)
            if done:
                steps = list(dict.fromkeys(done))
                self.ui.say(f"{D}[to make room: {', '.join(steps)}]{R}")
                self.trace("fit", steps=steps)
            return bool(done)

        def interrupted():
            # Ctrl+C. Before any step, the question is taken back. After steps (a presentation shown, a file
            # exported), they stay in the conversation, as when the person speaks over a turn: forgotten, the
            # next question was read without them (run of 8 Dec 2026: the slides were found and shown, Ctrl+C,
            # and "now make it a PDF" went to the photo before)
            kept = len(messages) > start + 1
            self.trace("interrupted", by="key", kept=kept)
            if not kept:
                self.ui.say("\n[interrupted]")
                del messages[start:]
                return
            self.ui.say("\n[interrupted; the steps done stay in the conversation]")
            messages.append({"role": "assistant", "content": "(The user interrupted me; the steps above were "
                             "done.)", "provider": sess.provider["name"]})
            self.save(messages)

        try:
            if trim():
                self.ui.say(f"{D}[older messages forgotten to make room]{R}")
                claude.strip_thinking(messages)  # Claude's reasoning was tied to the turns now forgotten
        except KeyboardInterrupt:
            interrupted()
            return
        answer = ""
        stripped = False
        if apps.stubs and sess.tools and apps.form == "fixed":
            self.open_named(messages, sess)
        elif apps.stubs and sess.tools:
            # (with the strict word lists, APP_NAMED: without any an application is named by its id and its id without
            # the s, so "Make a new presentation" named news; pilot 4, 11 Dec 2026)
            before = set(sess.open_apps)
            named_now = apps.apps_named(messages[start].get("content"), APP_NAMED)
            sess.open_apps |= named_now
            sess.turn_opened = list(dict.fromkeys(list(getattr(sess, "turn_opened", [])) + sorted(named_now)))
            # (and those already used in this conversation: a resumed one too)
            sess.open_apps |= {apps.tools[c["function"]["name"]][0] for m in messages for c in m.get("tool_calls") or []
                               if isinstance(c, dict) and (c.get("function") or {}).get("name") in apps.tools
                               and apps.tools[c["function"]["name"]][0] in apps.groups}
            if sess.open_apps - before:
                # (an application opened by the person's words: its tools change the start of the prompt, which a
                # local model reads again from there; said in the log, the words never)
                self.trace("app_open", apps=sorted(sess.open_apps - before), by="named")
            if apps.form == "choose" and not sess.open_apps and not self.all_tools(sess.provider):
                if (getattr(sess, "provider", None) or {}).get("local"):
                    self.warm_waiting(sess, None)
                sess.wait_warm()
                chosen = self.choose_app(messages, sess)
                self.trace("choose", app=chosen)
                if chosen:
                    sess.open_apps.add(chosen)
                    sess.opened_now = getattr(sess, "opened_now", set()) | {chosen}
                    sess.turn_opened = list(getattr(sess, "turn_opened", [])) + [chosen]
                    sess.chosen = chosen  # (hop_refusal: counts as named by the person)
        for _ in range(self.max_steps):
            sess.claude_blocks = None
            if self.voice("interrupted") and len(messages) > start + 1:
                # The person spoke while the tools ran: what was done stays and the turn ends here;
                # their new words are answered next, with the conversation as it is
                messages.append({"role": "assistant", "content": "(The user spoke and interrupted me; the steps "
                                 "above were done.)", "provider": sess.provider["name"]})
                self.ui.say(f"{D}[interrupted: you spoke]{R}")
                break
            try:
                room()  # (inside: Ctrl+C while the conversation is made to fit is the same Ctrl+C)
                self.voice("request_starts")  # (a request tried again starts with no half sentence of the one before)
                tools = self.tools_now(sess.provider["local"], sess) if sess.tools else None
                waiting = self.wait_notice(messages, sess, tools)  # (the warm-up's wait counts: the person waits)
                try:
                    if (getattr(sess, "provider", None) or {}).get("local"):
                        # (the local read-ahead finishes only what this request needs: its tools and system message)
                        first = messages[0] if messages and messages[0].get("role") == "system" else {}
                        self.warm_waiting(sess, tools, first.get("content"))
                    sess.wait_warm()  # so they do not compete for the server's single slot
                    content, calls = self.complete(messages, sess)
                finally:
                    waiting.cancel()
                    if not getattr(sess, "arrived", True):
                        self.voice("answer_arrives")  # (no answer at all, or an error: not reading any more)
                    sess.arrived = True
                sess.sent_tools = json.dumps(tools)
            except KeyboardInterrupt:
                interrupted()  # (while the model writes)
                return
            except claude.Refusal as e:
                self.trace("reply", **pinfo(sess.provider), **getattr(sess, "last", {}), **self.heat(), tools=[], empty=False)
                self.trace("refusal", **pinfo(sess.provider), category=e.category)
                self.ui.say(f"\n{e}")
                del messages[start:]  # nothing of the declined turn is sent again
                return
            except claude.APIError as e:
                self.trace("error", **pinfo(sess.provider), http=e.status, type=e.type, body=e.message[:300])
                if e.thinking_mismatch and not stripped and claude.strip_thinking(messages):
                    # Something before Claude's kept reasoning changed (a handover's note, forgotten
                    # turns): the API rejects those blocks. Without them, the same request goes through.
                    stripped = True
                    self.ui.say(f"{D}[earlier reasoning left out: the conversation changed]{R}")
                    continue
                if e.too_long and room(refused=True):
                    continue
                if e.too_long and trim(force=True):
                    claude.strip_thinking(messages)
                    self.ui.say(f"{D}[older messages forgotten to make room]{R}")
                    continue
                if self.kept_after_tools(messages, start, e):
                    return
                self.ui.say(f"\nERROR: {e}")
                del messages[start:]
                return
            except urllib.error.HTTPError as e:
                body = http_error_body(e)
                self.trace("error", **pinfo(sess.provider), http=e.code, body=body[:300])
                if e.code in (502, 503) and "too many" not in body:   # (the guard's 503 for too many requests is not a restart)
                    try:
                        again = self.wait_restart(sess, "http", ran_steps(messages, start))
                    except KeyboardInterrupt:
                        interrupted()  # (Ctrl+C while waiting for the model to come back)
                        return
                    if again:
                        continue
                if e.code == 400 and sess.tools and "tool" in body:
                    sess.tools = False  # provider without tools: carry on without them
                    self.ui.say(f"{D}[this provider does not support tools]{R}")
                    continue
                if (e.code == 400 and self.temperature is not None and "temperature" in body
                        and "context" not in body and "exceed" not in body
                        and sess.provider.get("name") not in getattr(sess, "no_temperature", ())):
                    # A provider that refuses the parameter (some models take only their own): once, without it,
                    # and not sent to it again in this conversation. Another cause of the 400 is not masked.
                    sess.no_temperature = set(getattr(sess, "no_temperature", ())) | {sess.provider.get("name")}
                    self.trace("temperature_refused", **pinfo(sess.provider))
                    self.ui.say(f"{D}[this provider does not take a temperature: its own is used]{R}")
                    continue
                too_long = e.code == 400 and ("context" in body or "exceed" in body)
                counted = re.search(r"request \((\d+) tokens\)", body) if too_long else None
                if too_long and room(int(counted.group(1)) if counted else None, refused=True):
                    continue
                if too_long and trim(force=True):
                    self.ui.say(f"{D}[older messages forgotten to make room]{R}")
                    continue
                if self.kept_after_tools(messages, start, e):
                    return
                self.ui.say(f"\nERROR: {e}")
                del messages[start:]
                return
            except ServerSilent as e:
                # Nothing arrived for longer than the limit (silent_limit): never a silent wait. Said in the person's
                # language, logged with numbers only; the conversation is as before this request, to be repeated.
                remote = is_remote(sess)
                limit = e.limit if e.limit is not None else (getattr(sess, "silent_s", None) or SILENT_UNKNOWN_S
                                                             if e.phase == "start" else answer_limit(sess))
                self.trace("silent", **pinfo(sess.provider), seconds=round(e.seconds), phase=e.phase, remote=remote,
                           limit_s=round(limit), heard=e.heard)
                lang = (spoken_lang or self.turn_language(sess) or "en")[:2]
                steps_done = ran_steps(messages, start)
                tried = getattr(sess, "silent_retried", False)
                if remote and e.phase == "start" and not e.heard and not steps_done and not tried:
                    # One more try, once a turn: nothing at all came back (no headers, not a byte), nothing of the
                    # answer was shown and no tool call has run in this turn, so asking again repeats nothing (a
                    # request after a tool's result is never repeated). A server that answered with its headers or
                    # a first chunk has the request: asked again, it would be queued twice or paid twice.
                    sess.silent_retried = True
                    sess.retry_since = getattr(sess, "wait_started", None)  # (the notes go on counting from here)
                    self.trace("silent_retry", **pinfo(sess.provider), outcome="again", after_s=round(e.seconds))
                    self.ui.say(f"{D}[{RETRYING.get(lang, RETRYING['en']).format(name=sess.provider['name'])}]{R}")
                    continue
                if remote:
                    # (after the one retry of this turn: gave up, unless steps had run since, which alone say why)
                    why = ("steps done" if steps_done else "answer begun" if e.phase != "start"
                           else "data arrived" if e.heard else "")
                    self.trace("silent_retry", **pinfo(sess.provider), why=why,
                               outcome="gave up" if tried and not steps_done else "not retried")
                    said = REMOTE_SILENT_SAID.get(lang, REMOTE_SILENT_SAID["en"]).format(name=sess.provider["name"])
                else:
                    said = SILENT_SAID.get(lang, SILENT_SAID["en"])
                self.own_line("\n" + said)
                if len(messages) > start + 1:  # (steps already done stay, as after a refused request)
                    messages.append({"role": "assistant", "content": "(The server did not answer in time. The steps "
                                     "above were done.)"})
                    self.save(messages)
                else:
                    del messages[start:]
                return
            except (urllib.error.URLError, OSError, ValueError) as e:
                self.trace("error", **pinfo(sess.provider), error=f"{type(e).__name__}: {e}"[:300])
                self.ui.say(f"\nERROR: {e}")
                del messages[start:]
                return
            if not content and not calls:
                try:
                    again = self.wait_restart(sess, "empty", ran_steps(messages, start))
                except KeyboardInterrupt:
                    interrupted()  # (Ctrl+C while waiting for the model to come back)
                    return
                if again:
                    continue
            if getattr(sess, "silent_retried", False) and not getattr(sess, "retry_traced", False):
                sess.retry_traced = True
                self.trace("silent_retry", **pinfo(sess.provider), outcome="answered")
            self.trace("reply", **pinfo(sess.provider), **getattr(sess, "last", {}), **self.heat(),
                     tools=[c["name"] for c in calls], empty=not content and not calls)
            self.replied(sess)
            if not calls and content and any(mark in content for mark in CALL_MARKS):
                # An ordinary reply that is a tool call written as words (12 Dec 2026, review): the gate kept it off
                # the screen, but it stayed as the turn's answer, was saved and, in a turn asked by voice, read aloud
                # with its marks. It is not run, kept nor spoken: what the reply said before it, then the fixed line.
                said = without_call_text(content)
                self.trace("call_as_text", model=bool(said))
                lang = (spoken_lang or self.turn_language(sess) or "en")[:2]
                fixed = CALL_SAID.get(lang, CALL_SAID["en"])
                self.own_line(fixed)
                content = f"{said}\n\n{fixed}" if said else fixed
            msg = {"role": "assistant", "content": content, "provider": sess.provider["name"]}
            if calls or getattr(sess, "fx_sites", None):
                # (kept with the conversation, on every message once something was read: resumed_sites)
                msg["fx"] = sorted(getattr(sess, "fx_sites", ()))
            if calls:
                msg["tool_calls"] = [{"id": c["id"] or f"call{i}", "type": "function",
                                      "function": {"name": c["name"], "arguments": c["arguments"]}}
                                     for i, c in enumerate(calls)]
            if getattr(sess, "claude_blocks", None) is not None:
                msg["anthropic_content"] = sess.claude_blocks  # sent back as it came (claude.py)
            messages.append(msg)
            answer = content
            if not calls:
                break
            sess.step = getattr(sess, "step", 0) + 1  # (give_up_before: the step that brought the words to stop)
            pending = list(zip(calls, msg["tool_calls"]))
            try:
                while pending:
                    c, tc = pending[0]
                    m = {"role": "tool", "tool_call_id": tc["id"], "content": self.run_tool(c, sess)}
                    m["fx"] = sorted(getattr(sess, "fx_sites", ()))
                    if getattr(sess, "ran", ...) is not ...:
                        m["ran"] = sess.ran  # (app_call: the tool it ran, None if refused; the checker reads it)
                    if getattr(sess, "listing", False):
                        m["listing"] = True  # (an application's tools: never cut, by trim nor by fit)
                    if getattr(sess, "kept_for", None):
                        # (what it read, and for whom: a provider the conversation moves to later does not get it)
                        m["kept_for"], m["kept_what"] = sess.provider["name"], sess.kept_for
                    came = getattr(sess, "from_app", None)
                    if came and falken_outside(*came):
                        m["falken"] = came[0]  # an application's data: for a remote provider only after a yes (F.6)
                        if getattr(sess, "from_parts", None):
                            m["falken_parts"] = list(sess.from_parts)  # (one per application: data.<part>)
                    messages.append(m)
                    pending.pop(0)
            except KeyboardInterrupt:
                # Ctrl+C while a tool runs: that call and the ones after it get a result that says so (every
                # call has its result), and what was done before stays
                for _, tc in pending:
                    messages.append({"role": "tool", "tool_call_id": tc["id"],
                                     "fx": sorted(getattr(sess, "fx_sites", ())), "content": json.dumps(
                        {"ok": False, "code": "INTERRUPTED", "data": {},
                         "hint": "The user pressed Ctrl+C: this step was stopped or not run."})})
                interrupted()
                return
            if sess.handover is not None and sess.provider["local"]:
                p = sess.handover
                sess.provider, sess.ctx, sess.tools = p, self.context(p), True
                # (the second model starts the request afresh: what the first one opened does not bind it)
                sess.turn_opened, sess.hop_refused, sess.model_opens = [], set(), 0
                # (and the repeats its hop refusals added: they are not the second model's, and the label of a stop is
                # chosen from the repeats of the one that stops)
                sess.repeats = max(0, sess.repeats - sess.hop_repeats)
                sess.hop_repeats = 0
                self.trace("handover", **pinfo(p))
                self.ui.say(f'{D}[{p["name"]} goes on with it]{R}')
            if sess.repeats >= self.max_repeats:
                hops = getattr(sess, "hop_repeats", 0) * 2 >= sess.repeats  # (mostly applications not opened)
                self.ui.say(f"{D}[stopped: the assistant kept asking for other applications]{R}" if hops else
                            f"{D}[stopped: the assistant kept repeating the same step]{R}")
                self.trace("stopped", why="hops" if hops else "repeats")
                answer = self.last_word(messages, sess, spoken_lang, HOPS_SAID if hops else STOPPED_SAID)
                break
        else:
            self.ui.say(f"{D}[stopped after {self.max_steps} steps; say \"go on\" to continue]{R}")
            self.trace("stopped", why="steps")
            lang = (spoken_lang or self.turn_language(sess) or "en")[:2]
            answer = STEPS_SAID.get(lang, STEPS_SAID["en"])
            self.own_line(answer)
            messages.append({"role": "assistant", "content": answer, "provider": sess.provider["name"]})
        self.answered(answer, spoken_lang, sess)
        self.save(messages)

    def fit(self, messages, start, sess, told=None, refused=False):
        """Makes the turn's next request fit in the context (run na1, 8 Dec: the 4B with 8,192 tokens
        ended 125 turns in ERROR, a single turn over the context once two or three applications were
        open). Least harm first, and only while the request does not fit: older turns forgotten;
        applications opened but not used in this turn closed (their use_ tool comes back); the open
        applications' tools described in fewer words; this turn's earlier results cut to SHRUNK; and,
        last, its latest results cut to what fits (never under KEPT_MIN). Every cut says so ("[cut: N
        more chars; ask for a part]"), keeps the result's head (its ok and code) and the fixed line of
        outside content; confirmations never reach the messages (sealed) and the taint is the
        session's, so nothing a rule needs is lost. told: the tokens the server counted for the
        request it refused, to measure again; refused: the server refused the last one as too long.
        A result is cut only when the cuts can make the request fit. Before any result is cut, the applications
        the model opened in this turn and did not use are closed too, all but the last. Returns (start, what was
        done)."""
        ctx = sess.ctx
        if not hasattr(ctx, "limit"):  # (a stand-in context: nothing to measure)
            return start, []
        local, done = sess.provider["local"], []
        if told:
            chars = ctx.sent_or(messages) + ctx.tools_chars  # (the refused request as it was sent)
            ctx.chars_per_token = max(1.0, min(6.0, chars / max(1, told - 8 * len(messages))))
            ctx.measured = True
        if not (ctx.measured or refused):  # (a guess of the tokens would cut what fits)
            return start, done

        def excess():
            return ctx.estimate(messages, self.tools_now(local, sess) if sess.tools else [],
                                len(self.notes_text(messages, local, sess))) - ctx.limit()

        if excess() <= 0:
            return start, done
        while excess() > 0:  # (the oldest whole turn first, as Context.trim)
            users = [i for i, m in enumerate(messages[:start]) if m["role"] == "user"]
            if not users:
                break
            end = users[1] if len(users) > 1 else start
            del messages[users[0]:end]
            start -= end - users[0]
            sess.listed, sess.listed_tools = set(), set()  # (fixed: the use_ results may have gone with them)
            sess.memory_block = None  # (and the remember calls: the memory block is built again)
            if not done:
                done.append("older messages forgotten")
        if done:
            claude.strip_thinking(messages)
        this_turn = messages[start:]
        changing = self.apps.form in ("named", "choose") and not self.all_tools(sess.provider)
        if excess() > 0 and getattr(sess, "open_apps", None) and changing:
            calls = [c["function"]["name"] for m in this_turn for c in m.get("tool_calls") or []
                     if isinstance(c, dict) and isinstance(c.get("function"), dict)]
            used = {self.apps.tools[n][0] for n in calls if n in self.apps.tools}
            used |= {self.apps.stubs[n] for n in calls if n in self.apps.stubs}  # (opened by the model in this turn)
            used |= getattr(sess, "opened_now", set())  # (by a hint or by choose_app, before the model saw them)
            for app in sorted(sess.open_apps - used - self.apps.apps_named(messages[start].get("content"), APP_NAMED)):
                sess.open_apps.discard(app)
                done.append("closed " + app)
                if excess() <= 0:
                    break
        # (shorter descriptions only where app tools are sent and may change: never under all_tools, whose list
        # would then change from turn to turn, each change the whole prompt read again)
        if (excess() > 0 and getattr(sess, "open_apps", None) and changing
                and not getattr(sess, "compact", False)):
            sess.compact = True
            done.append("shorter tool descriptions")
        if excess() > 0 and getattr(sess, "open_apps", None) and changing:
            # Applications the model itself opened in this turn (use_) and has not used, the oldest first; the one
            # opened last stays (it may be about to use it), and so do the ones the request names and the ones a
            # hint or choose opened. 12 Dec 2026, pilot 5 and its exam: the 4B opened application after
            # application (ten in a turn), their tools no longer fitted with nothing left to cut, and 1 to 1.6 %
            # of its conversations ended in "the server refused the next request". Its use_ tool comes back, and a
            # tool of a closed application called anyway opens it again.
            calls = [c["function"]["name"] for m in this_turn for c in m.get("tool_calls") or []
                     if isinstance(c, dict) and isinstance(c.get("function"), dict)]
            opened = [self.apps.stubs[n] for n in calls if n in self.apps.stubs]
            keep = {self.apps.tools[n][0] for n in calls if n in self.apps.tools} | set(opened[-1:])
            keep |= getattr(sess, "opened_now", set()) - set(opened)
            keep |= self.apps.apps_named(messages[start].get("content"), APP_NAMED)
            for app in dict.fromkeys(opened):
                if excess() <= 0:
                    break
                if app in sess.open_apps and app not in keep:
                    sess.open_apps.discard(app)
                    done.append("closed " + app)
        answers = [i for i in range(start, len(messages)) if messages[i]["role"] == "assistant"]
        latest = answers[-1] if answers else len(messages)
        saved = sum(max(0, len(messages[i].get("content") or "") - (SHRUNK if i < latest else KEPT_MIN))
                    for i in range(start, len(messages)) if messages[i]["role"] == "tool"
                    and not messages[i].get("listing"))
        if excess() > saved / ctx.chars_per_token:  # (cutting would lose the results and still not fit)
            return start, done
        for i in range(start, latest):
            m = messages[i]
            if excess() <= 0:
                break
            if (m["role"] == "tool" and len(m.get("content") or "") > SHRUNK
                    and not m.get("listing")):  # (fixed: an application's tools stay whole)
                m["content"] = clip(m["content"], SHRUNK)
                done.append("earlier result cut")
        for i in sorted(range(latest, len(messages)), key=lambda k: -len(messages[k].get("content") or "")):
            m, over = messages[i], excess()
            if over <= 0:
                break
            text = m.get("content") or ""
            keep = max(KEPT_MIN, len(text) - int(over * ctx.chars_per_token) - 100)
            if m["role"] == "tool" and keep < len(text) and not m.get("listing"):
                m["content"] = clip(text, keep)
                done.append("last result cut")
        return start, done

    def kept_after_tools(self, messages, start, error):
        """A request refused after tool results (llama.cpp's or another server's HTTP error, Claude's
        API error): what was done stays in the conversation, since the changes are made, the person is
        told, and the conversation is saved as it is. False on the turn's first request (nothing was
        done: the turn is taken back)."""
        if len(messages) <= start + 1:
            return False
        self.ui.say(f"\nERROR: {error}\n[the conversation is kept; the last step could not be sent. Ask again or /clear]")
        messages.append({"role": "assistant", "content": f"(I could not go on: the server refused the next "
                         f"request, {error}. The steps above were done.)"})
        self.save(messages)
        return True

    # --- Hooks: what a program that uses the agent may replace ----------------------------------

    def offered(self, tools, local, sess):
        """The tools of this request, once the open applications are in (the laptop leaves out look when
        the local model cannot see, and adds ask_server)."""
        return tools

    def before_request(self, body, sess):
        """Just before a request to the local model's chat slot (body: what is sent). osyr-chat restores a saved
        state of the prompt's start there when that start changed (warmup.restore_choice); nothing here."""

    def warmer(self, provider, tools):
        """A function that reads the fixed prompt ahead in this provider, run in a thread when a session
        starts, or None."""
        return None

    def warm_waiting(self, sess, tools, system=None):
        """A request to the local model is about to wait for the read-ahead (sess.wait_warm); tools: the ones it will
        send (None: not a chat request), system: its system message. osyr-chat's read-ahead then finishes only the
        stage this request reads anyway."""

    def cancel_warm(self):
        """The running read-ahead is not wanted any more (Session.start_warm): osyr-chat's stops before its next
        piece; nothing here."""

    def turn_begins(self, sess, text):
        """A turn starts (the person's message is already in the conversation), before any tool runs."""

    def turn_ends(self, sess):
        """A turn has ended, whatever way (after report_changes)."""

    def before_tool(self, call, sess):
        """Before a tool call runs: the model's text in its place (the call does not run), or None."""
        return None

    def tool_finished(self):
        """A tool call is done, whatever way."""

    def replied(self, sess):
        """The model has answered one request of the turn (sess.last says what it took)."""

    def answered(self, answer, spoken_lang, sess):
        """The turn's last answer (spoken_lang: the language it was asked in, by voice)."""
        self.ui.event("answer", text=answer)

    def save(self, messages):
        """The conversation, to be kept."""

    def heat(self):
        """What the log is told about the machine at each answer ({} here)."""
        return {}

    def usual_language(self):
        """The person's language when the turn was typed (two letters): for wait_notice's words."""
        return "en"

    def ringing(self):
        """Is a call coming in now? (the laptop's chat knows; here, no.) 12 Dec 2026, pilot 5, call-answer: only
        heard words were checked against a ringing call, so a typed "answer" or "contesta" never reached it."""
        return False

    def trace(self, event, **kw):
        """The technical log: never the conversation's text."""
