"""talk — hands-free conversation with OSYR (like a phone call with the assistant).

Turned on and off by the person only: Super+Alt+Space (osyr-voice talk) or /talk in the chat.
While it is on, the chat process

  - listens to the microphone (pw-record, 16 kHz mono, raw samples through a pipe: no file),
  - cuts what it hears into utterances with a small voice activity detector (Vad: energy over
    an adaptive noise floor and zero crossings, 20 ms frames; the end of an utterance is
    END_MS of silence), and lets go in silence what has no voice in it (voice_seconds: a pitch that lasts a
    vowel; typing, knocks and burps have none),
  - transcribes each utterance with Cohere Transcribe 2.0 Nano kept loaded (Stt: llama.cpp's server, asr-server,
    on a Unix socket that only this user can open; no web page, no slots, a clean environment),
  - and speaks the answer sentence by sentence as the model writes it (Speaker: Piper through
    sherpa-onnx, espeak for languages without a Piper voice).

If the person speaks while it talks, the voice stops at once (barge-in). With PipeWire's echo
canceller (module-echo-cancel with webrtc, EchoCancel) the microphone does not hear the
assistant's own voice; without it, the detector asks for a much louder and longer sound
while the assistant is speaking.

Speech never leaves the computer: recognition and synthesis are always local, also when the
model is an external provider (only the text goes to it, as when typing). Audio is not saved.
It turns itself off after IDLE_S without speech and when the chat closes (the microphone
process is the chat's child, reads into a pipe, and dies with it).
"""
import array
import ctypes
import difflib
import hashlib
import http.client
import io
import itertools
import json
import math
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
import unicodedata
import uuid
import wave

from . import micpick, miclevel, voice

RATE = 16000
FRAME_MS = 20
FRAME = RATE * FRAME_MS // 1000        # samples per frame
FRAME_BYTES = FRAME * 2                # 16-bit mono
END_MS = 700        # silence that ends an utterance
PRE_MS = 300        # audio kept from before the start (the first syllable starts quietly)
MAX_S = 20          # an utterance longer than this is cut (at a pause) and transcribed: 30 s took 42 s to
                    # understand on an AMD A8 laptop (diag report of 8 Dec 2026)
IDLE_S = 300        # conversation mode goes off after five minutes without speech
CUE_AFTER = 2.5     # seconds a tool runs before "one moment" is said
ECHO_S = 6.0        # an utterance that repeats what the assistant said this recently is its own echo
ECHO_LIKE = 0.75    # (the share of the heard words found, in order, in what it said)
STALL_S = 5.0       # the microphone gives nothing for this long while it is read: it stopped
LOOK_S = 3.0        # how often the mode looks whether its microphone is still there (micpick.node_names), whether a
                    # headset came, and whether the person chose another microphone
LOST_LOOKS = 2      # looks in a row without the microphone that end the listening (one can fall in a profile switch)
PROFILE_WAIT_S = 6.0  # a headset's switch to its hands-free profile is waited for this long (for the log and a warning)
BARGE_MS = 400      # voiced speech over the answer that stops it (a start alone is not enough: a noise)
ECHO_TAIL_S = 0.5   # after the voice stops, the room still has it (the player's buffer, the echo)
UNCLEAR_EVERY_S = 20.0  # "I didn't catch that" is said at most this often
# What counts as "I could not make out a person": sounds that had voice in them and were not understood. Never a key
# click or a knock ("no voice"), words made up for a hum ("too many words"), a stuck recogniser ("loop"), other letters
# ("foreign letters"), or a backchannel: those say nothing about the microphone.
REJECT_REASONS = ("no words", "unclear", "sparse voice")
DEAF_RUN = 3            # utterances in a row let go as noise: "I cannot hear you well" (once per conversation)...
DEAF_PAIR_S = 20.0      # ...or two of them over this many seconds without anything understood in between
ASK_WINDOW_S = 120.0    # a reply that ended in a question is waiting for its answer this long (a lone "mhm" is not one)
TIMEOUTS_OFF = 3    # transcriptions past their budget in a row that switch the model or turn the mode off...
UNEXPLAINED_OFF = 2  # ...or this many with nothing in the sound to explain them (_timeout_reason)
CLIPPED_SLOW_PCT = 2.0  # an utterance this clipped (%, miclevel.CLIP_HIGH) can take the recogniser far longer: not the computer
LONG_SLOW_S = 15.0  # nor one this long
TICK_S = 1.0        # how often the watchdog looks (the idle time, a stalled microphone, the echo canceller)
ASR_SERVER = voice.ASR_SERVER
AEC_LIB = "/usr/lib/spa-0.2/aec/libspa-aec-webrtc.so"
AEC_CONF = "/usr/share/osyr/pipewire/talk-echo-cancel.conf"
AEC_SOURCE, AEC_SINK = "osyr-talk-source", "osyr-talk-sink"

# Told once when "auto" picks the fast voice (Piper measured too slow here)
FAST_VOICE = {"es": "Uso la voz rápida porque este ordenador va justo. Para la natural, di: usa la voz natural "
                    "(`osyr audio voice engine natural`).",
              "en": "I use the fast voice because this computer is slow for the natural one. To get the natural one, "
                    "say: use the natural voice (`osyr audio voice engine natural`).",
              "fr": "J'utilise la voix rapide parce que cet ordinateur est lent pour la naturelle. Pour la naturelle, "
                    "dis : utilise la voix naturelle (`osyr audio voice engine natural`).",
              "ca": "Faig servir la veu ràpida perquè aquest ordinador va just. Per a la natural, digues: fes servir la "
                    "veu natural (`osyr audio voice engine natural`).",
              "de": "Ich nehme die schnelle Stimme, weil dieser Computer für die natürliche zu langsam ist. Für die "
                    "natürliche sag: benutze die natürliche Stimme (`osyr audio voice engine natural`).",
              "it": "Uso la voce veloce perché questo computer è lento per quella naturale. Per quella naturale, di': "
                    "usa la voce naturale (`osyr audio voice engine natural`).",
              "pt": "Uso a voz rápida porque este computador é lento para a natural. Para a natural, diz: usa a voz "
                    "natural (`osyr audio voice engine natural`)."}

ECHO_WINDOW_S = 0.5  # the start of each sentence played: where its echo is judged (_echo_loud)
ECHO_MIN_FRAMES = 5  # frames heard over the room in that window, to judge a sentence
ECHO_SENTENCES = 2   # loud sentences before interrupting goes off
ECHO_LOUD_DB = 10.0  # its echo within this of what is played: interrupting is turned off for the conversation
NO_INTERRUPT = {"es": "Mi voz se oye tan fuerte en el micrófono que me cortaba a mí misma: mientras hablo ya no te "
                      "escucho; espera a que termine (con auriculares sí puedes interrumpirme).",
                "en": "My voice is so loud in the microphone that it cut me off: I no longer listen while I speak; "
                      "wait until I finish (with headphones you can interrupt me).",
                "fr": "Ma voix s'entend si fort dans le micro qu'elle me coupait moi-même : je ne t'écoute plus pendant "
                      "que je parle ; attends que j'aie fini (avec un casque, tu peux m'interrompre).",
                "ca": "La meva veu se sent tan forta al micròfon que em tallava a mi mateixa: mentre parlo ja no "
                      "t'escolto; espera que acabi (amb auriculars sí que em pots interrompre).",
                "de": "Meine Stimme ist im Mikrofon so laut, dass sie mich selbst unterbrochen hat: Während ich spreche, "
                      "höre ich nicht mehr zu; warte, bis ich fertig bin (mit Kopfhörern kannst du mich unterbrechen).",
                "it": "La mia voce si sente così forte nel microfono che mi interrompevo da sola: mentre parlo non ti "
                      "ascolto più; aspetta che finisca (con le cuffie puoi interrompermi).",
                "pt": "A minha voz ouve-se tão alto no microfone que me interrompia a mim mesma: enquanto falo já não te "
                      "ouço; espera que eu acabe (com auscultadores podes interromper-me)."}

# Told once when the mode chooses by itself, on a computer measured slow, to work without the echo canceller and
# not to listen while it speaks (Talk.choose_echo)
LIGHT = {"es": "Este ordenador va justo: hablo sin cancelación de eco y no te escucho mientras hablo, así la voz no se "
               "entrecorta y te entiendo mejor; espera a que termine. "
               "`osyr audio voice echo on` vuelve a usarla.",
         "en": "This computer is slow: I talk without echo cancellation and do not listen while I speak, so the voice "
               "does not stutter and I understand you better; wait until I finish. "
               "`osyr audio voice echo on` uses it again.",
         "fr": "Cet ordinateur est juste : je parle sans annulation d'écho et je ne t'écoute pas pendant que je parle, "
               "comme ça la voix ne hache pas et je te comprends mieux ; attends que j'aie fini. "
               "`osyr audio voice echo on` la remet.",
         "ca": "Aquest ordinador va just: parlo sense cancel·lació d'eco i no t'escolto mentre parlo, així la veu no "
               "s'entretalla i t'entenc millor; espera que acabi. `osyr audio voice echo on` la torna a fer servir.",
         "de": "Dieser Computer ist knapp: Ich spreche ohne Echounterdrückung und höre nicht zu, während ich spreche, "
               "so stockt die Stimme nicht und ich verstehe dich besser; warte, bis ich fertig bin. "
               "`osyr audio voice echo on` schaltet sie wieder ein.",
         "it": "Questo computer è al limite: parlo senza cancellazione dell'eco e non ti ascolto mentre parlo, così la "
               "voce non si interrompe e ti capisco meglio; aspetta che finisca. "
               "`osyr audio voice echo on` la riattiva.",
         "pt": "Este computador está no limite: falo sem cancelamento de eco e não te ouço enquanto falo, assim a voz "
               "não falha e percebo-te melhor; espera que eu acabe. `osyr audio voice echo on` volta a usá-lo."}

# What is said aloud in the conversation's language (OSYR's seven; English for any other)
WORDS = {
    "es": {"cue": "Un momento.", "confirm": "Para confirmar, escribe s y pulsa Intro.",
           "on": "Te escucho.", "off": "Conversación terminada.", "idle": "Cinco minutos sin hablar: dejo de escuchar.",
           "lost": "He perdido el micrófono con el que te escuchaba: dejo de escuchar. Enciéndelo y vuelve a activarme.",
           "missing": "El micrófono que elegiste no está conectado: dejo de escuchar.",
           "unclear": "No te he entendido.",
           "deaf": "No te oigo bien: te escucho con {mic}.",
           "deaf_headset": "Si prefieres los auriculares, di: usa el micrófono de los auriculares.",
           "deaf_computer": "Si prefieres el del ordenador, di: usa el micrófono del ordenador.",
           "deaf_other": "Hay otro micrófono: pídeme que lo use.",
           "window": "Hay una pregunta esperando en una ventana de la pantalla."},
    "en": {"cue": "One moment.", "confirm": "To confirm, type y and press Enter.",
           "on": "I'm listening.", "off": "Conversation ended.", "idle": "Five minutes without speech: I stop listening.",
           "lost": "I lost the microphone I was listening with: I stop listening. Turn it on and start me again.",
           "missing": "The microphone you chose is not connected: I stop listening.",
           "unclear": "I didn't catch that.",
           "deaf": "I cannot hear you well: I am listening with {mic}.",
           "deaf_headset": "To use the headset instead, say: use the headset's microphone.",
           "deaf_computer": "To use the computer's own, say: use the computer's microphone.",
           "deaf_other": "There is another microphone: ask me to use it.",
           "window": "A question is waiting in a window on the screen."},
    "fr": {"cue": "Un instant.", "confirm": "Pour confirmer, tape o et appuie sur Entrée.",
           "on": "Je t'écoute.", "off": "Conversation terminée.",
           "idle": "Cinq minutes sans parler : j'arrête d'écouter.",
           "lost": "J'ai perdu le micro avec lequel je t'écoutais : j'arrête d'écouter. Rallume-le et relance-moi.",
           "missing": "Le micro que tu as choisi n'est pas connecté : j'arrête d'écouter.", "unclear": "Je n'ai pas compris.",
           "deaf": "Je ne t'entends pas bien : je t'écoute avec {mic}.",
           "deaf_headset": "Pour le casque, dis : utilise le micro du casque.",
           "deaf_computer": "Pour celui de l'ordinateur, dis : utilise le micro de l'ordinateur.",
           "deaf_other": "Il y a un autre micro : demande-moi de l'utiliser.",
           "window": "Une question attend dans une fenêtre à l'écran."},
    "ca": {"cue": "Un moment.", "confirm": "Per confirmar, escriu s i prem Retorn.",
           "on": "T'escolto.", "off": "Conversa acabada.", "idle": "Cinc minuts sense parlar: deixo d'escoltar.",
           "lost": "He perdut el micròfon amb què t'escoltava: deixo d'escoltar. Engega'l i torna'm a activar.",
           "missing": "El micròfon que vas triar no està connectat: deixo d'escoltar.",
           "unclear": "No t'he entès.",
           "deaf": "No et sento bé: t'escolto amb {mic}.",
           "deaf_headset": "Si prefereixes els auriculars, digues: fes servir el micròfon dels auriculars.",
           "deaf_computer": "Si prefereixes el de l'ordinador, digues: fes servir el micròfon de l'ordinador.",
           "deaf_other": "Hi ha un altre micròfon: demana'm que el faci servir.",
           "window": "Hi ha una pregunta esperant en una finestra de la pantalla."},
    "de": {"cue": "Einen Moment.", "confirm": "Zum Bestätigen tippe j und drücke Enter.",
           "on": "Ich höre zu.", "off": "Gespräch beendet.", "idle": "Fünf Minuten ohne Sprechen: Ich höre auf zuzuhören.",
           "lost": "Ich habe das Mikrofon verloren, mit dem ich dir zugehört habe: Ich höre auf zuzuhören. Schalte es ein und starte mich neu.",
           "missing": "Das Mikrofon, das du gewählt hast, ist nicht verbunden: Ich höre auf zuzuhören.",
           "unclear": "Das habe ich nicht verstanden.",
           "deaf": "Ich höre dich schlecht: Ich höre mit {mic} zu.",
           "deaf_headset": "Für das Headset sag: benutze das Mikrofon des Headsets.",
           "deaf_computer": "Für das des Computers sag: benutze das Mikrofon des Computers.",
           "deaf_other": "Es gibt ein anderes Mikrofon: bitte mich, es zu benutzen.",
           "window": "Eine Frage wartet in einem Fenster auf dem Bildschirm."},
    "it": {"cue": "Un momento.", "confirm": "Per confermare, scrivi s e premi Invio.",
           "on": "Ti ascolto.", "off": "Conversazione terminata.",
           "idle": "Cinque minuti senza parlare: smetto di ascoltare.",
           "lost": "Ho perso il microfono con cui ti ascoltavo: smetto di ascoltare. Riaccendilo e riattivami.",
           "missing": "Il microfono che hai scelto non è collegato: smetto di ascoltare.", "unclear": "Non ho capito.",
           "deaf": "Non ti sento bene: ti ascolto con {mic}.",
           "deaf_headset": "Per le cuffie, di': usa il microfono delle cuffie.",
           "deaf_computer": "Per quello del computer, di': usa il microfono del computer.",
           "deaf_other": "C'è un altro microfono: chiedimi di usarlo.",
           "window": "C'è una domanda che aspetta in una finestra sullo schermo."},
    "pt": {"cue": "Um momento.", "confirm": "Para confirmar, escreve s e carrega em Enter.",
           "on": "Estou a ouvir.", "off": "Conversa terminada.", "idle": "Cinco minutos sem falar: deixo de ouvir.",
           "lost": "Perdi o microfone com que te ouvia: deixo de ouvir. Liga-o e volta a ativar-me.",
           "missing": "O microfone que escolheste não está ligado: deixo de ouvir.",
           "unclear": "Não percebi.",
           "deaf": "Não te ouço bem: estou a ouvir-te com {mic}.",
           "deaf_headset": "Para os auriculares, diz: usa o microfone dos auriculares.",
           "deaf_computer": "Para o do computador, diz: usa o microfone do computador.",
           "deaf_other": "Há outro microfone: pede-me que o use.",
           "window": "Há uma pergunta à espera numa janela do ecrã."},
}


# Words a sentence cannot end on (articles, prepositions, conjunctions), per language: a transcription that ends on
# one was cut by a pause to think ("La base de datos Oracle, quiero que sea un..."). It waits HOLD_S for the rest
# instead of going to the model half said (the owner's laptop, 12 Dec 2026: the model answered the first half and
# the rest, "cluster de Oracle", arrived as a second request). Only these endings wait: any other reply is as fast.
DANGLING = {   # (only words that never end a sentence: "para", "that", "das" or "da" do, as an order or a pronoun)
    "es": "un una unos unas el la los las de del al a en con por que y o u sin sobre entre hacia desde mi tu su "
          "mis tus sus".split(),
    "en": "a an the of in on at for with and or but my your his her our their by from into than".split(),
    "fr": "le la les un une des de du d à au aux avec pour et ou mais sur dans par mon ma mes ton ta ses".split(),
    "ca": "el la els les un una uns unes de del a al amb per i o però sobre entre".split(),
    "de": "ein eine einen einem des dem von mit und oder aber für nach über mein dein sein".split(),
    "it": "il lo la gli le un una uno di del al con per e o sul tra fra mio tuo suo".split(),
    "pt": "o a os as um uma uns umas de do da dos das em com para e ou mas por sobre entre meu teu seu".split(),
}
HOLD_S = 2.5     # how long after understanding it, such a sentence waits for its rest (a pause to think is 1-3 s;
                 # the voice detector already closed it after END_MS of silence)
HOLD_JOINS = 2   # at most this many pieces are joined into one request


def dangling(text, lang):
    """Does the text end on a word a sentence cannot end on (see DANGLING)?"""
    w = _norm_words(text)
    return bool(w) and w[-1] in DANGLING.get((lang or "")[:2], DANGLING["en"])


def _norm_words(text):
    return re.findall(r"\w+", (text or "").lower())


def echo_of(heard, said):
    """Is what the microphone heard the assistant's own voice? (most of its words, in order, are
    in what the assistant said lately). An utterance of one or two words only when it is a whole
    sentence it said."""
    h = _norm_words(heard)
    if not h or not said:
        return False
    s = [_norm_words(x) for x in said]
    if len(h) < 3:
        return any(h == x for x in s)
    flat = [w for x in s for w in x]
    m = difflib.SequenceMatcher(None, h, flat, autojunk=False)
    return sum(b.size for b in m.get_matching_blocks()) / len(h) >= ECHO_LIKE


SHORT_WORDS = {"sí", "si", "no", "ok", "ya", "yes", "hi", "yo", "él", "va", "vale", "ja", "sì", "já", "né", "oc"}
# What whisper writes for a sound that is not words: hesitations and grunts in the seven languages, and "you"
# (its usual guess for a short noise in English). Never sent to the model, as one or two letters are not.
FILLERS = {"eh", "ehm", "em", "ehh", "eeh", "mm", "mmm", "hm", "hmm", "hmmm", "ah", "aah", "uh", "uhm", "um",
           "umm", "oh", "ay", "uf", "buf", "puf", "euh", "bah", "äh", "ähm", "öh", "hä", "ehi", "you"}
# (but these are answers: a yes, or "what?")
YES_SOUNDS = {"mhm", "mm hmm", "mmhmm", "mm hm", "uh huh", "hein"}


# Background words (22 Dec 2026: someone near the microphone, or the person's own "mhm" while thinking, was answered
# "¿Qué necesitas?" twice): the sounds a listener makes, in the seven languages, that are no request when they are
# the WHOLE utterance. Only sounds and "go on" words: "sí", "yes", "vale", "ok", "oui", "ja", "sì", "sim" are never
# here, they answer a question. They are answers too (and go through) while the assistant waits for one: its last reply
# ended in a question (Talk.asked()).
BACKCHANNEL = {
    "common": {"mhm", "mmhm", "mm hm", "mm hmm", "mmhmm", "hm hm", "hmhm", "uh huh", "uhuh", "uhum", "uhu", "aha", "ahá",
               "ajá", "aja", "ahã", "aham", "ahn", "ujum"},
    "es": {"ya ya", "ajá ajá", "ajá ya", "ya ajá", "claro claro", "ah ya"},
    "en": {"right right", "yeah yeah", "i see", "got it"},
    "fr": {"ouais ouais", "hum hum", "ah ouais"},
    "ca": set(),
    "de": {"aha aha", "mhm mhm", "ach so"},
    "it": {"mm mm"},
    "pt": {"hum hum"},
}


def backchannel(text, lang=None):
    """Is the whole utterance a listener's sound or a "go on" word (BACKCHANNEL), in this language or any sound of the
    common set? Repeated ("mhm mhm") counts. Never a word that answers (sí, yes, vale, ok)."""
    said = _norm_words(text)
    if not said:
        return False
    own = BACKCHANNEL["common"] | BACKCHANNEL.get((lang or "")[:2], set())
    # (the whole text as it is, or every piece of it a backchannel by itself)
    if " ".join(said) in own:
        return True
    pieces, i = [], 0
    while i < len(said):
        for n in (3, 2, 1):
            if " ".join(said[i:i + n]) in own:
                pieces.append(n)
                i += n
                break
        else:
            return False
    return bool(pieces)


def meaningful(text):
    """Is a transcription something a person said to the assistant? Not one or two letters (whisper on
    30 s of noise gave "a" and "I", and the model was asked them: diag report of 8 Dec 2026), unless
    it is a whole short word that answers something (sí, no, ok). Nor only hesitations or grunts (FILLERS:
    "Eh.", "Mmm", "Äh": whisper's reading of a burp or a cough); "mhm", "mm-hmm", "uh-huh" and "hein" are answers."""
    letters = re.sub(r"[\W_]", "", text or "")
    said = _norm_words(text)
    if " ".join(said) in YES_SOUNDS:
        return True
    if said and all(w in FILLERS for w in said):
        return False
    if len(letters) >= 3 or re.search(r"\d", letters):   # (a number is an answer: "2", "5")
        return True
    return bool(letters) and " ".join(_norm_words(text)) in SHORT_WORDS


def words(lang, key):
    return WORDS.get((lang or "")[:2], WORDS["en"])[key]


class BargeIn(Exception):
    """The person spoke while the answer was being written or said: stop it."""


def state_file():
    return os.path.join(voice.runtime_dir(), "osyr", "talk")


# osyr call sends this to the chat in conversation mode just before a call takes the microphone (dial,
# answer): the mode lets it go at once (Talk.halt("call") from the chat's handler)
CALL_SIGNAL = signal.SIGRTMIN + 5


def _call_busy():
    """Is a call using the microphone? (osyr call's state; never a failure of the mode)"""
    try:
        from .call import store as calls
        return calls.mic_busy()
    except Exception:  # noqa: BLE001
        return False


def active():
    """Is a chat in conversation mode? (for the bar: its pid is in the state file and alive)"""
    return bool(voice.alive(state_file(), "osyr-chat"))


def phase_file():
    return state_file() + ".phase"


def phase():
    """What the mode is doing, for the bar: "hearing", "understanding" or "" (listening)."""
    try:
        with open(phase_file()) as f:
            what = f.read().strip()
    except OSError:
        return ""
    return what if what in ("hearing", "understanding") else ""


def _err_file(name):
    """A file in the runtime folder where a helper program's stderr goes (kept only to say why it failed:
    a program that writes nowhere can only fail silently). Private to the user; replaced each time."""
    d = os.path.join(voice.runtime_dir(), "osyr")
    try:
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, name)
        return path, open(path, "wb")
    except OSError:
        return None, subprocess.DEVNULL


def err_tail(path, lines=3, chars=300):
    """The last lines a helper wrote to its stderr file (to say why it failed; empty if none)."""
    try:
        with open(path, errors="replace") as f:
            tail = " | ".join(x.strip() for x in f.read().splitlines()[-lines:] if x.strip())
    except (OSError, TypeError):
        return ""
    return tail[-chars:]


def parse_inspect(text):
    """The properties `wpctl inspect` prints (key = "value") as a dict."""
    out = {}
    for m in re.finditer(r'^[\s*]*([\w.\-]+) = "(.*)"\s*$', text or "", re.M):
        out[m.group(1)] = m.group(2)
    return out


def pick_source(inspect_text, dump_text, chosen=None):
    """(node name to record from or None, what to call it, problem or None), by micpick's one rule (a chosen
    microphone, else a connected headset's, else the default one: micpick.py). The default source as `wpctl inspect`
    shows it counts too when pw-dump does not list it; a default that is not a microphone (a loudspeaker's monitor:
    the chat would record silence) is never taken. Kept for the tests and old callers: find_source() is the mode's."""
    d = pick_decision(inspect_text, dump_text, chosen)
    return d["node"], d["desc"], d["problem"]


def pick_decision(inspect_text, dump_text, chosen=None):
    info = parse_inspect(inspect_text)
    srcs = micpick.sources(dump_text)
    name = info.get("node.name")
    if info.get("media.class") == "Audio/Source" and name and not name.startswith("osyr-talk") \
            and all(s["name"] != name for s in srcs):
        srcs.insert(0, {"name": name, "desc": info.get("node.description") or info.get("node.nick") or name,
                        "bluetooth": micpick.is_bluetooth(name)})
    try:
        looked = bool(info) or bool(json.loads(dump_text or "[]"))
    except ValueError:
        looked = bool(info)
    default = name if info.get("media.class") == "Audio/Source" else micpick.default_of(dump_text)
    return micpick.decide(srcs, default, chosen, looked=looked)


def find_source():
    """The listening device for conversation mode: micpick's decision (a dict: node, desc, why, bluetooth, problem,
    code)."""
    return micpick.listening()


def _die_with_parent(sig=signal.SIGTERM):
    """preexec_fn: the child gets SIGTERM if the chat (the thread that started it) goes away."""
    try:
        ctypes.CDLL(None, use_errno=True).prctl(1, sig)  # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


def _kill_with_parent():
    """preexec_fn for pw-record (and the like): SIGKILL, not SIGTERM, when the chat goes away. On SIGTERM it
    shuts down "gracefully", which waits for the transcription running: on a slow computer it went
    on for minutes at full CPU after the chat had gone (and starved the voice)."""
    _die_with_parent(signal.SIGKILL)


# --- Voice activity detection ------------------------------------------------------------

def frame_level(frame):
    """(dBFS, zero-crossing rate) of a frame of 16-bit samples (bytes or array)."""
    a = frame if isinstance(frame, array.array) else array.array("h", bytes(frame))
    n = len(a)
    if not n:
        return -100.0, 0.0
    energy = sum(x * x for x in a) / n
    crossings = sum(1 for i in range(1, n) if (a[i - 1] < 0) != (a[i] < 0))
    db = 10 * math.log10(energy / (32768.0 * 32768.0)) if energy > 0 else -100.0
    return db, crossings / n


class Vad:
    """Cuts a stream of 20 ms frames into utterances.

    A frame is voiced when it is MARGIN dB over the noise floor (followed slowly while nobody
    speaks, at once when the room gets quieter), above ABS_MIN (START_MIN to start), and its zero-crossing rate is
    not that of hiss (unless it is loud). Speech starts when START of the last WINDOW frames are
    voiced; it ends after END_MS without voice. While the assistant is speaking (speaking=True),
    a start needs more voiced frames (10 of 15, 300 ms) over a higher margin: with echo
    cancellation 4 dB more; without it 18 dB more and at least -28 dBFS, so the loudspeaker's
    echo is not taken for the person (who then has to speak up to interrupt). It also needs
    ECHO_MARGIN dB over the level the microphone has while the assistant speaks (`echo`: what the
    canceller lets through, or the loudspeaker itself).

    The floor (diag report of 8 Dec 2026, AMD A8 laptop: every utterance ran to the 30 s limit):
      - it is never taken from digital silence (the echo canceller gives zeros for its first frames:
        the floor stayed at -90 dB and every sound after it was "speech" that never ended), and
        nothing starts before CALIB_FRAMES frames of real sound were heard;
      - during speech it is estimated again from the quietest frames of the last FLOOR_WINDOW
        (the pauses between words: a room that got louder, a fan spinning up, raises it), and
        the end is relative to that: a frame is silent under floor + END_MARGIN (hysteresis: a
        start needs MARGIN, staying in speech END_MARGIN);
      - an utterance whose frames are not MARGIN over the floor it ended with was the room, not a
        person: dropped ("noise"), and the floor stays there.
    The length limit cuts at the quietest moment of the last seconds, not in the middle of a word;
    the rest goes on as the next utterance.

    feed(frame, speaking) -> None, ("start", None) or ("end", pcm_bytes). An utterance with less
    than MIN_VOICED voiced frames is dropped (a click, a cough) and gives ("drop", None);
    `dropped` says why ("short", "noise") and `cut` how the last one ended ("silence", "max").
    """
    MARGIN, ABS_MIN, ZCR_MAX, LOUD = 10.0, -62.0, 0.45, 12.0
    # a start needs at least this, whatever the floor: on a quiet card (gain far down) the floor went to
    # -75 dB and the room's -60 dB "started" and cut the voice many times (bench laptop, 8 Dec 2026).
    # Staying in speech still needs only ABS_MIN (a word's quiet end is not cut)
    START_MIN = -50.0
    END_MARGIN = 6.0
    ECHO_MARGIN = 6.0
    ECHO_UP_PASSED = 0.1     # how fast the echo level rises on a frame over the gate (it may be the person)
    REF_AUDIBLE = -55.0      # a reference level the loudspeaker really plays (the coupling is learnt on it)
    WINDOW, START, BARGE_WINDOW = 10, 6, 15
    MIN_VOICED = 12
    CALIB_FRAMES = 15        # 300 ms of real sound before anything can start
    FLOOR_WINDOW = 100       # 2 s: the quietest tenth of it is the floor during speech
    MAX_LOOKBACK = 250       # 5 s: where the length limit looks for a pause
    CUT_SPAN = 15            # 300 ms: the pause it looks for

    def __init__(self, aec=True, end_ms=END_MS, pre_ms=PRE_MS, max_s=MAX_S):
        self.aec = aec
        self.end_frames = end_ms // FRAME_MS
        self.pre_frames = pre_ms // FRAME_MS
        self.max_frames = max_s * 1000 // FRAME_MS
        self.floor = None
        self.heard = 0       # frames of real sound (not digital silence) seen
        self.echo = None     # the microphone's level while the assistant speaks
        self.recent = []     # voiced flags of the last frames
        self.pre = []        # the frames before a start
        self.speech = None   # frames of the utterance being heard (None: not in speech)
        self.levels = []     # their levels (dBFS)
        self.voiced = 0
        self.silent = 0
        self.last_db = -100.0   # the level of the last frame (for the watchdog's "no sound" check)
        self.dropped = None
        self.cut = None
        self.last_barge = 0  # (the same, for the utterance that just ended)
        self.barge = 0       # frames of this utterance that passed the start's thresholds and the echo gate
        self.couple = 0.0    # dB from what is played to the microphone (learnt; 0 at first: as loud)

    def calibrated(self):
        return self.floor is not None and self.heard >= self.CALIB_FRAMES

    def keep_floor(self, other):
        """A new detector (listening resumed) keeps what this one learnt of the room."""
        if other is not None:
            self.floor, self.heard = other.floor, other.heard
        return self

    def thresholds(self, speaking):
        """(margin dB, absolute minimum dBFS, voiced frames needed, window) for a start."""
        if not speaking:
            return self.MARGIN, self.START_MIN, self.START, self.WINDOW
        if self.aec:
            return self.MARGIN + 4, self.START_MIN + 5, 10, self.BARGE_WINDOW
        return self.MARGIN + 18, -28.0, 10, self.BARGE_WINDOW

    def is_voiced(self, db, zcr, margin, abs_min, floor=None):
        floor = floor if floor is not None else (self.floor if self.floor is not None else db)
        over = db - floor
        if db < abs_min or over < margin:
            return False
        return zcr <= self.ZCR_MAX or over >= margin + self.LOUD

    def follow_floor(self, db):
        if self.floor is None:
            self.floor = db
        elif db < self.floor:
            self.floor += 0.5 * (db - self.floor)
        else:
            self.floor += 0.02 * (db - self.floor)
        self.floor = min(-25.0, max(-90.0, self.floor))

    def follow_echo(self, db, passed):
        """The voice's level in the microphone, from every real frame while it plays and nobody is heard
        (a sudden echo far over the room is learnt too: learnt only from frames that were not "voiced",
        an echo 18 dB over the room never was, and it barged in). A frame over the gate moves it slowly
        (it may be the person), the others at once."""
        if self.echo is None:
            self.echo = db if not passed else self.floor if self.floor is not None else db
        elif db > self.echo:
            self.echo += (self.ECHO_UP_PASSED if passed else 0.3) * (db - self.echo)
        else:
            self.echo += 0.05 * (db - self.echo)

    def follow_couple(self, db, ref):
        """With the reference (the level of what the loudspeaker plays now): how much quieter it arrives in
        the microphone. Followed down at once and up slowly: the echo is the quietest the microphone is for
        a given playback level; a person speaking over it only adds."""
        d = db - ref
        self.couple += (0.3 if d < self.couple else 0.02) * (d - self.couple)

    def echo_level(self, speaking, ref):
        """The assistant's voice in the microphone now (dBFS), or None: from the reference when there is
        one (what is played, times the coupling learnt), else the level learnt while it played."""
        if not speaking:
            return None
        if ref is not None:
            return ref + self.couple
        return self.echo

    def passes(self, db, zcr, speaking, ref, floor=None):
        """A frame that counts for a start, and towards a barge-in: over the start's thresholds and, while
        the voice plays, ECHO_MARGIN over its level in the microphone."""
        margin, abs_min, _, _ = self.thresholds(speaking)
        if not (self.calibrated() and self.is_voiced(db, zcr, margin, abs_min, floor)):
            return False
        echo = self.echo_level(speaking, ref)
        return echo is None or db >= echo + self.ECHO_MARGIN

    def speech_floor(self):
        """The floor while someone speaks: the one before, or the quietest tenth of the last 2 s if the
        room got louder (never lower: the pauses of a quiet room are already the floor)."""
        last = self.levels[-self.FLOOR_WINDOW:]
        if len(last) < self.FLOOR_WINDOW // 2:
            return self.floor
        quiet = sorted(last)[len(last) // 10]
        return min(-25.0, max(self.floor, quiet))

    def feed(self, frame, speaking=False, ref=None):
        """ref: the level (dBFS) of what the loudspeaker plays now, when known (Speaker.reference)."""
        db, zcr = frame_level(frame)
        self.last_db = db
        frame = bytes(frame)
        real = any(frame)   # (digital silence: all zeros, a canceller starting, a muted input)
        if real:
            self.heard += 1
            if self.floor is None:
                self.floor = min(-25.0, max(-90.0, db))
        if self.speech is None:
            _, _, need, window = self.thresholds(speaking)
            v = self.passes(db, zcr, speaking, ref)
            self.recent = (self.recent + [v])[-window:]
            self.pre = (self.pre + [frame])[-self.pre_frames:]
            if sum(self.recent) >= need:
                self.speech, self.voiced, self.silent = list(self.pre), sum(self.recent), 0
                self.barge = sum(self.recent)
                self.levels = [frame_level(f)[0] for f in self.pre]
                self.pre, self.recent = [], []
                return ("start", None)
            if speaking:
                if real and ref is not None and ref > self.REF_AUDIBLE:
                    self.follow_couple(db, ref)
                elif real and ref is None:
                    self.follow_echo(db, v)
            else:
                self.echo = None
                if not v and real:
                    self.follow_floor(db)  # (the room, not the assistant's own voice)
            return None
        self.speech.append(frame)
        self.levels.append(db)
        floor = self.speech_floor()
        v = self.is_voiced(db, zcr, self.END_MARGIN, self.ABS_MIN, floor)
        # (frames that would also have started it: over the voice's echo while it plays; a barge-in counts these.
        # Without a reference the echo level goes on following: a sudden echo stops counting within ~10 frames,
        # under MIN_VOICED; a person who keeps speaking is heard when the utterance ends)
        passed = self.passes(db, zcr, speaking, ref)
        self.barge += passed
        if speaking and ref is None and any(frame):
            self.follow_echo(db, passed)
        self.voiced += v
        self.silent = 0 if v else self.silent + 1
        if self.silent >= self.end_frames:
            # (the trailing silence is mostly left out: whisper invents words in silence)
            return self._end(len(self.speech) - max(0, self.silent - 10), floor, "silence")
        if len(self.speech) >= self.max_frames:
            return self._end(self._quietest(), floor, "max")
        return None

    def _quietest(self):
        """Where to cut an utterance at the length limit: the middle of its quietest 300 ms in the last
        5 s (a pause between words), not the last frame (the middle of one)."""
        n = len(self.levels)
        lo = max(self.CUT_SPAN, n - self.MAX_LOOKBACK)
        best, at = None, n
        for i in range(lo, n - self.CUT_SPAN + 1):
            mean = sum(self.levels[i:i + self.CUT_SPAN]) / self.CUT_SPAN
            if best is None or mean < best:
                best, at = mean, i + self.CUT_SPAN // 2
        return at

    def _end(self, keep, floor, how):
        self.last_barge = self.barge
        frames, levels = self.speech[:keep], self.levels[:keep]
        rest, rest_levels = self.speech[keep:], self.levels[keep:]
        if how == "silence" and floor is not None and floor > (self.floor if self.floor is not None else -100.0):
            # (the room got louder while it was heard. Not at the length limit: in the middle of speech the
            # quietest tenth can be soft words, and the ones after the cut were lost)
            self.floor = floor
        ref_floor = max(x for x in (self.floor, floor, -100.0) if x is not None)
        loud = sum(1 for x in levels if x >= ref_floor + self.MARGIN)
        self.cut = how
        if how == "max" and rest:
            # the words after the cut are the start of the next utterance
            self.speech, self.levels = rest, rest_levels
            self.voiced = sum(1 for x in rest_levels if x >= self.floor + self.END_MARGIN)
            self.barge = self.voiced
            self.silent = 0
        else:
            self.speech, self.levels, self.voiced, self.silent = None, [], 0, 0
            self.barge = 0
        if loud < self.MIN_VOICED:
            self.dropped = "noise" if len(frames) > 2 * self.end_frames else "short"
            return ("drop", None)
        self.dropped = None
        return ("end", b"".join(frames))

    def in_speech(self):
        return self.speech is not None


# --- Is it a voice? ----------------------------------------------------------------------
# The detector above follows loudness: typing on a keyboard, a knock on the table or a burp are as loud as
# a word, and whisper read them as one letter: "I didn't catch that" every time, for nothing (the owner's
# laptop, 10 Dec 2026: ten "unclear" in ten minutes, all one character, for 0.7-10 s of sound 20 dB over the
# room). A voice is periodic: the vocal folds give a pitch (60-500 Hz) that lasts the length of a vowel. Keys
# and knocks are impulses (broadband, or one ringing tone that dies at once), a burp is rough and low.

VOICE_MIN_S = 0.06     # less voiced sound than this (one 60 ms run) is not a person: not even sent to the recogniser
UNCLEAR_VOICE_S = 0.35  # "I didn't catch that" only after this much voice (shorter: a noise, silently): a short
                        # question misread must still get it
WORDS_PER_VOICED_S = 12  # a text with more words than WORDS_FREE + this many per second of voice was made up (invented):
WORDS_FREE = 3           # on the 210 test sentences of 17 Dec 2026 people said at most 7.1 words per voiced second
PITCH_R = 0.45         # how alike a 30 ms window is to itself one pitch period later (a vowel: 0.7-0.95)
PITCH_DIP = 0.25       # (the likeness must fall in between and come back: low noise is alike at every short lag)
BARGE_CHECK_FRAMES = 10  # over the answer, the voice check is made every 200 ms (on the last second heard)
PITCH_GLIDE = 0.10     # how much the pitch period may change from one 20 ms frame to the next within a vowel
RUN_FRAMES = 2         # 40 ms: a shorter periodic run is a click, not a vowel (VOICE_MIN_S is the total)
RING_DB = 10.0         # a run loudest at its start that fades this much in 60 ms is a ring (a knock), not a vowel
ONSET_DB = 9.0         # a jump this big starts a new run (a second knock right after the first one's ring)


def _low4(a):
    """Samples at 16 kHz band-passed and taken one in four (4 kHz): two 8-sample box filters keep what is under
    ~1 kHz (the pitch and its first harmonics), and the mean of the last 12.5 ms taken away what is under ~80 Hz
    (a rumble, the microphone's offset: alike to itself at every lag, it hid the pitch of an "e")."""
    for _ in range(2):
        c = list(itertools.accumulate(a, initial=0))
        a = [(c[i + 8] - c[i]) * 0.125 for i in range(len(c) - 8)]
    a = a[::4]
    c = list(itertools.accumulate(a, initial=0))
    return [a[i] - (c[i + 1] - c[max(0, i - 49)]) / (i + 1 - max(0, i - 49)) for i in range(len(a))]


def _periodic(x, start, win=120, lags=(8, 66)):
    """The pitch period (in 4 kHz samples) of the signal from `start` (a 30 ms window), between 60 and 500 Hz;
    0 when it is not periodic."""
    if start + win + lags[1] + 1 > len(x):
        return False
    w = x[start:start + win]
    e0 = sum(map(float.__mul__, w, w))
    if e0 <= 0:
        return False
    r = [1.0]
    for lag in range(1, lags[1] + 2):
        v = x[start + lag:start + lag + win]
        el = sum(map(float.__mul__, v, v))
        r.append(sum(map(float.__mul__, w, v)) / math.sqrt(e0 * el) if el > 0 else 0.0)
    best, at = 0.0, 0
    for lag in range(lags[0], lags[1] + 1):
        if r[lag] >= r[lag - 1] and r[lag] >= r[lag + 1] and r[lag] > best \
                and min(r[1:lag]) <= r[lag] - PITCH_DIP:
            best, at = r[lag], lag
    return at if best >= PITCH_R else 0


def steady(lag, before):
    """Does a pitch period (lag) go on from the frame before's? A voice glides (within PITCH_GLIDE, or an octave
    off: the autocorrelation sometimes picks twice the period); a burp's pulses come at random."""
    if not before:
        return True
    return any(abs(lag - before * k) <= PITCH_GLIDE * before * k for k in (0.5, 1, 2))


def ring(levels):
    """Is a run of frame levels (dB) a ring, not a vowel? Loudest at once (in its first two frames) and down by
    RING_DB within 60 ms, only fading: what a knock leaves (a tone that dies at once). A vowel holds its level
    for a while before it fades ("sí": 37, 37, 33, 31 dB...; a knock: 40, 34, 29, 26)."""
    top = levels.index(max(levels))
    tail = levels[top:top + 4]
    return top <= 1 and len(tail) > 1 and tail[0] - tail[-1] >= RING_DB and \
        all(b <= a + 1.0 for a, b in zip(tail, tail[1:]))


def voice_seconds(pcm, floor_db=None, enough=None):
    """How many seconds of an utterance sound like a voice: 20 ms frames over the room (floor_db + 6 dB,
    else over the quietest tenth of the utterance) that are periodic at a steady pitch, in runs of RUN_FRAMES or
    more that are not a ring (a knock's tone dying). enough: stop counting past it (the answer is "a voice")."""
    a = array.array("h", bytes(pcm[:len(pcm) // 2 * 2]))
    n = len(a) // FRAME
    if n == 0:
        return 0.0
    levels = []
    for i in range(n):
        f = a[i * FRAME:(i + 1) * FRAME]
        e = sum(map(int.__mul__, f, f)) / FRAME
        levels.append(10 * math.log10(e / (32768.0 * 32768.0)) if e > 0 else -100.0)
    floor = floor_db if floor_db is not None else sorted(levels)[n // 10]
    x = _low4([float(v) for v in a])
    step = FRAME // 4
    total, run, lag = 0, [], 0
    for i in range(n + 1):
        before, lag = lag, (_periodic(x, i * step) if i < n and levels[i] >= floor + Vad.END_MARGIN else 0)
        on = bool(lag)
        if on and not (run and (levels[i] - run[-1] >= ONSET_DB or not steady(lag, before))):
            run.append(levels[i])
            continue
        if len(run) >= RUN_FRAMES and not ring(run):
            total += len(run)
        run = [levels[i]] if on else []
        if enough is not None and total * FRAME_MS / 1000 >= enough:
            break
    return total * FRAME_MS / 1000


# Is there anything to read at all? Cohere Transcribe invents a sentence for silence (a muted or dead microphone gives
# digital zeros: 3 s of them came back "So, this is the first time that we have to do this.", 1.2 s in Spanish "¿Cómo
# se llama?", 17 Dec 2026), so audio with no voice is never sent to it. A voice is found by its pitch (voice_seconds);
# whispering has none, so sound well over the room and over digital silence for WHISPER_S also counts.
SILENT_DB = -60.0   # dBFS: quieter than this is no sound at all (a muted microphone; a quiet room is about -70 to -50)
WHISPER_S = 0.3     # seconds of sound over the room (and over SILENT_DB) that count without a pitch: a whisper


# A long clip with little voice in it: the owner's 2014 laptop (19 Dec 2026, v0.66.0) sent 23 clips of 1.7-4.9 s with
# 0.2-0.4 s of pitch to the recogniser (each 1.5-3.6 s there): nothing came back, or a word nobody said ("¡Porra!").
# The conservative rule: a clip of SPARSE_CLIP_S or more with under SPARSE_VOICE_S of voice is let go. A real short
# answer (tests/data/voice, Piper, 0 and -10 dB, a quiet room) is a clip of 0.5-1.2 s with 0.12-0.72 s of voice; with
# a breath or keys right after the word (within END_MS, the detector keeps listening) it is 1.5-2.3 s, so the limit
# stays above that. Not caught: shorter clips (the laptop's 1.7 s ones) and clips with 0.5 s or more of voice.
# Accepted risk: a word followed by 2 s or more of keys or noise is a long clip with little voice (traced, with its
# voice_s and peak_over_floor_db on every utterance, to tune this from real use).
SPARSE_CLIP_S = 2.5
SPARSE_VOICE_S = 0.5   # (the voice is counted up to this once, by the listener: the same count UNCLEAR_VOICE_S uses)


def sparse(seconds, voiced):
    """Is it a long clip with little voice (SPARSE_CLIP_S or more, under SPARSE_VOICE_S of voice)?"""
    return seconds >= SPARSE_CLIP_S and voiced < SPARSE_VOICE_S


def has_speech(pcm):
    """Might this audio hold words? A voice (VOICE_MIN_S of pitch), or WHISPER_S of sound over the room and over
    SILENT_DB. Never for digital silence, a steady hiss or a hum."""
    if voice_seconds(pcm, enough=VOICE_MIN_S) >= VOICE_MIN_S:
        return True
    a = array.array("h", bytes(pcm[:len(pcm) // 2 * 2]))
    n = len(a) // FRAME
    if n == 0:
        return False
    levels = []
    for i in range(n):
        f = a[i * FRAME:(i + 1) * FRAME]
        e = sum(map(int.__mul__, f, f)) / FRAME
        levels.append(10 * math.log10(e / (32768.0 * 32768.0)) if e > 0 else -100.0)
    over = max(SILENT_DB, sorted(levels)[n // 10] + Vad.END_MARGIN)
    return sum(1 for v in levels if v >= over) * FRAME_MS / 1000 >= WHISPER_S


# --- Sentences as the model writes them ------------------------------------------------

ABBREV = {"sr", "sra", "srta", "dr", "dra", "d", "dña", "ud", "uds", "vd", "vds", "etc", "ej", "pág", "pag",
          "núm", "num", "no", "nº", "av", "avda", "aprox", "tel", "tlf", "art", "cap", "ed", "vol", "min", "máx",
          "mín", "max", "mr", "mrs", "ms", "prof", "st", "vs", "eg", "ie", "approx", "dept", "est", "fig", "inc",
          "ltd", "co", "jr", "sra", "a.m", "p.m", "e.g", "i.e", "p.ej", "ee.uu", "uu"}
CLAUSE_AFTER = 120   # characters: a sentence this long is said up to its last comma
FIRST_CLAUSE = 40    # (but never a piece shorter than this)


def speakable(text):
    """The text without what is not said: markdown marks, links' addresses, bare URLs."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)          # [text](url) -> text
    text = re.sub(r"https?://\S+|www\.\S+", "", text)
    text = re.sub(r"[*_`#>|~]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r" +([.,;:!?…])", r"\1", text)


class Sentences:
    """Turns the pieces of a streamed answer into sentences to say, as soon as each is whole.

    A sentence ends at . ! ? … followed by a space and a next character (the next piece may
    still change things: "3." + "5" is a number), or at a line break. Not at a known
    abbreviation (Sr., e.g., etc. followed by lowercase), an initial (J. R.), a list number at
    the start of a line ("1. Abre..."), nor a dot followed by a lowercase letter. Code blocks
    (``` ... ```) are not said. A long sentence is said up to its last comma, so the first
    words are heard sooner; one longer than voice.SENTENCE_MAX is always cut.
    """

    def __init__(self):
        self.buf = ""
        self.code = False
        self.line_start = True

    def feed(self, piece):
        self.buf += piece
        return self._take(final=False)

    def flush(self):
        out = self._take(final=True)
        rest, self.buf = self.buf, ""
        if not self.code:
            out += self._finish(rest)
        self.code = False
        return out

    def _finish(self, text):
        text = speakable(text).strip().lstrip("-–—•* ").strip()
        if not re.search(r"\w", text):
            return []
        return voice.sentences(text) if len(text) > voice.SENTENCE_MAX else [text]

    def _take(self, final):
        out = []
        while True:
            # code fences: everything inside is skipped
            fence = self.buf.find("```")
            if self.code:
                if fence < 0:
                    # (keep a possible half fence)
                    self.buf = self.buf[-2:] if not final else ""
                    return out
                self.buf, self.code = self.buf[fence + 3:], False
                self.buf = self.buf.split("\n", 1)[1] if "\n" in self.buf else ""
                continue
            cut = self._boundary(self.buf if fence < 0 else self.buf[:fence], final)
            if cut is None and fence >= 0:
                out += self._finish(self.buf[:fence])
                self.buf, self.code = self.buf[fence + 3:], True
                continue
            if cut is None:
                cut = self._clause(self.buf)
            if cut is None:
                return out
            out += self._finish(self.buf[:cut])
            self.buf = self.buf[cut:]

    def _boundary(self, text, final):
        nl = text.find("\n")
        for m in re.finditer(r"[.!?…]+[\"')»”]*(?=(\s))", text):
            end = m.end()
            if nl >= 0 and nl < m.start():
                break
            rest = text[end:].lstrip(" \t")
            if not rest and not final:
                return None  # the next character decides
            if not rest:
                continue
            if m.group().startswith(".") and len(m.group()) == 1 and self._not_end(text, m.start(), rest):
                continue
            return end
        if nl >= 0:
            return nl + 1
        return None

    @staticmethod
    def _not_end(text, dot, rest):
        before = re.search(r"([\w.ºª]+)$", text[:dot])
        word = (before.group(1) if before else "").lower()
        if rest[:1].islower():
            return True
        if word in ABBREV or word.rstrip(".") in ABBREV:
            return True
        if len(word) == 1 and word.isalpha():
            return True                       # an initial
        line = text[:dot].rsplit("\n", 1)[-1].strip()
        return line.isdigit()                 # "1. Open..." at the start of a line

    @staticmethod
    def _clause(text):
        if len(text) < CLAUSE_AFTER:
            return None
        cut = max(text.rfind(", ", 0, voice.SENTENCE_MAX), text.rfind("; ", 0, voice.SENTENCE_MAX),
                  text.rfind(": ", 0, voice.SENTENCE_MAX))
        if cut >= FIRST_CLAUSE:
            return cut + 2
        if len(text) > voice.SENTENCE_MAX:
            sp = text.rfind(" ", 0, voice.SENTENCE_MAX)
            return sp + 1 if sp > 0 else voice.SENTENCE_MAX
        return None


# --- Speaking -------------------------------------------------------------------------

def no_option(text):
    """A piece to say can never look like an option to the program that says it (a sentence cut at a
    comma can start with "-w/home/u/.profile", which espeak would take as the file to write)."""
    return re.sub(r"^[\s\-\u2010-\u2015\u2212]+", "", text or "")


def synth_command(text, lang, out):
    """(argv, text for its stdin): the program that writes the sentence as a WAV. espeak reads the
    text from stdin; Piper (sherpa-onnx) only takes it as an argument, which is never an option:
    it is the last one and cannot start with a dash (no_option)."""
    text = no_option(text)
    piper = voice.piper_voice(lang) if voice.tts_engine(lang)[0] == "piper" else None
    if piper:
        return piper_command(text, lang, out, piper), None
    return ["espeak", "-v", voice.lang_code(lang), "-s", "165", "-w", out, "--stdin"], text


def piper_command(text, lang, out, piper):
    """Piper (sherpa-onnx's command line) writing one sentence. It is a new process for each sentence:
    the program has no way to take several (it reads one text, as an argument, and ends). On the A8
    laptop of 8 Dec 2026 loading the 74 MB voice is most of each call: 3.6 s for "Hola, esta es mi voz.",
    of which 0.7 s is the synthesis itself. The Speaker hides it after the first sentence by writing
    the next one while the current one plays."""
    return [voice.PIPER_TTS, f"--vits-model={piper}/model.onnx", f"--vits-tokens={piper}/tokens.txt",
            f"--vits-data-dir={voice.PIPER_DIR}/espeak-ng-data", "--num-threads=2",
            f"--sid={voice.speaker(lang)}", f"--output-filename={out}", no_option(text)]


def wav_envelope(path):
    """The level (dBFS) of each 20 ms of a WAV the voice plays: the reference the echo is gated with
    (the microphone hears it a moment later, quieter). [] if it cannot be read."""
    try:
        with wave.open(path) as w:
            rate, width, ch = w.getframerate(), w.getsampwidth(), w.getnchannels()
            raw = w.readframes(w.getnframes())
    except (OSError, EOFError, wave.Error):
        return []
    if width != 2 or not rate:
        return []
    a = array.array("h", raw[:len(raw) // 2 * 2])
    step = max(1, rate * ch * FRAME_MS // 1000)
    out = []
    for i in range(0, len(a), step):
        chunk = a[i:i + step:4] or a[i:i + step]   # (every 4th sample: enough for a level, 4x faster)
        energy = sum(x * x for x in chunk) / len(chunk)
        out.append(10 * math.log10(energy / (32768.0 * 32768.0)) if energy > 0 else -100.0)
    return out


def wav_seconds(path):
    try:
        with wave.open(path) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (OSError, EOFError, wave.Error):
        return 30.0


class Proc:
    """A process the speaker started: in its own group, registered as a voice so that the rest
    of the system (a recording, /speak off) can silence it too."""

    def __init__(self, argv, text=None):
        self.p = subprocess.Popen(argv, stdin=subprocess.DEVNULL if text is None else subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                  preexec_fn=_die_with_parent)
        try:
            voice._save(voice._voices() + [self.p.pid])
        except OSError:
            pass
        if text is not None:
            try:
                self.p.stdin.write(text.encode("utf-8", "replace"))
            except OSError:
                pass
            finally:
                try:
                    self.p.stdin.close()
                except OSError:
                    pass

    def wait(self, timeout=None):
        return self.p.wait(timeout)

    def kill(self):
        try:
            os.killpg(self.p.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            self.p.wait(2)
        except subprocess.TimeoutExpired:
            pass


READING_WAIT_S = 600  # the longest a sentence waits for a screen reading to end (osyr a11y: about 7 min at most)


def screen_reading():
    """Is a screen reading (osyr a11y read) being said? It plays on the default sink, outside the echo
    canceller: while it lasts the microphone's words are not the person's, and the mode's voice waits."""
    try:
        return voice.reading()
    except Exception:  # noqa: BLE001
        return False


class Speaker:
    """Says sentences in order as they arrive: while one plays, the next is synthesised.
    cut() silences it at once and forgets what was waiting (barge-in).

    synth(text, lang, path) and play(path) return objects with wait(timeout) and kill();
    the defaults run Piper/espeak and pw-play (to the echo canceller's sink when it is on)."""

    def __init__(self, synth=None, play=None, folder=None, target=None):
        self.synth = synth or (lambda text, lang, out: Proc(*synth_command(text, lang, out)))
        self.target = target
        self.play = play or self._play
        self.folder = folder or os.path.join(voice.runtime_dir(), "osyr")
        self.texts = queue.Queue()
        self.wavs = queue.Queue(maxsize=2)
        self.gen = 0             # bumped by cut(): what belongs to an older generation is dropped
        self.lock = threading.Lock()
        self.current = []        # processes running now
        self.pending = 0         # sentences given and not yet finished playing
        self.closed = False
        self.on_cut_outside = None
        self.tracer = None       # tracer(step=..., ...): the chat log's talk events (Talk sets it)
        self.notify = None       # notify(kind, line): tells the person, once per kind of failure
        self.spoken = []         # [text, when it stopped playing (None: playing now)], for the echo check
        self.playing = None      # [when it started, its envelope, when it ended or None]: the echo's reference
        threading.Thread(target=self._synth_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    def _trace(self, **kw):
        if self.tracer:
            try:
                self.tracer(**kw)
            except Exception:  # noqa: BLE001 (a log must never stop the voice)
                pass

    def _fail(self, kind, line, **kw):
        self._trace(step="tts" if kind == "tts" else "play", ok=False, **kw)
        if self.notify:
            try:
                self.notify(kind, line)
            except Exception:  # noqa: BLE001
                pass

    def _play(self, path):
        argv = ["timeout", "-k", "2", str(int(wav_seconds(path)) + 10), "pw-play"]
        if self.target:
            argv += ["--target", self.target]
        return Proc(argv + [path])

    def say(self, text, lang):
        text = no_option(text)
        if not text or self.closed:
            return
        with self.lock:
            self.pending += 1
            gen = self.gen
        self.texts.put((gen, text, lang))

    def busy(self):
        return self.pending > 0

    def wait(self, timeout=30):
        end = time.monotonic() + timeout
        while self.busy() and time.monotonic() < end:
            time.sleep(0.02)
        return not self.busy()

    def cut(self):
        with self.lock:
            self.gen += 1
            procs, self.current = self.current, []
            self.pending = 0
            self._stopped_playing()
            if self.playing and self.playing[2] is None:
                self.playing[2] = time.monotonic()
        for q in (self.texts, self.wavs):
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if q is self.wavs and item and item[1]:
                    _unlink(item[1])
        for p in procs:
            p.kill()

    def _stopped_playing(self, now=None):
        now = time.monotonic() if now is None else now
        for s in self.spoken:
            if s[1] is None:
                s[1] = now
        self.spoken = [s for s in self.spoken if now - s[1] < 60]

    REF_BEFORE, REF_AFTER = 0.3, 0.05   # the microphone hears it 0-300 ms late (buffers, the room)

    def reference(self, now=None):
        """The loudest level of what the loudspeaker played in the last REF_BEFORE s (dBFS); -100.0 when it
        plays nothing (a sentence still being synthesised: nothing to gate); None when what plays has no
        envelope (its level is then learnt from the microphone). Cut off (barge-in) it is over at once."""
        now = time.monotonic() if now is None else now
        with self.lock:
            cur = self.playing
        if not cur:
            return -100.0
        start, env, end = cur
        if end is not None and now - end > ECHO_TAIL_S:
            return -100.0
        if not env:
            return None
        lo = int((now - start - self.REF_BEFORE) * 1000 / FRAME_MS)
        hi = int((now - start + self.REF_AFTER) * 1000 / FRAME_MS)
        if end is not None:
            hi = min(hi, int((end - start) * 1000 / FRAME_MS))
        seg = env[max(0, lo):max(0, hi) + 1]
        if not seg and end is None and lo >= len(env) - 1:
            # (past the envelope's end but the player still runs: its sound started later than the player,
            # a slow computer's pw-play taking a moment to start. The end of what it plays is still in the room)
            seg = env[-int(self.REF_BEFORE * 1000 / FRAME_MS) - 1:]
        return max(seg) if seg else -100.0

    def played_within(self, seconds=ECHO_TAIL_S, now=None):
        """Did its voice stop playing less than `seconds` ago? (the room still has it)"""
        now = time.monotonic() if now is None else now
        with self.lock:
            return any(end is not None and now - end < seconds for _, end in self.spoken)

    def said_lately(self, within=ECHO_S, now=None):
        """What it said (or is saying) in the last seconds: the microphone may hear it back."""
        now = time.monotonic() if now is None else now
        with self.lock:
            return [t for t, end in self.spoken if end is None or now - end <= within]

    def close(self):
        self.closed = True
        self.cut()
        self.texts.put(None)

    def _track(self, proc, add=True):
        with self.lock:
            if add:
                self.current.append(proc)
            elif proc in self.current:
                self.current.remove(proc)

    def _done(self, gen):
        with self.lock:
            if gen == self.gen and self.pending > 0:
                self.pending -= 1

    def _synth_loop(self):
        n = 0
        while True:
            item = self.texts.get()
            if item is None:
                self.wavs.put(None)
                return
            gen, text, lang = item
            if gen != self.gen:
                continue
            os.makedirs(self.folder, exist_ok=True)
            n += 1
            out = os.path.join(self.folder, f"talk-{os.getpid()}-{n}.wav")
            ok, rc, why = False, None, ""
            engine, why_engine = voice.tts_engine(lang)
            t0 = time.monotonic()
            try:
                p = self.synth(text, lang, out)
                self._track(p)
                rc = p.wait(60)
                ok = rc == 0
                self._track(p, add=False)
            except (OSError, subprocess.TimeoutExpired) as e:
                why = f"{type(e).__name__}: {e}"[:200]
            if gen == self.gen and ok:
                self._trace(step="tts", ok=True, engine=engine, why=why_engine, lang=lang, chars=len(text),
                            ms=int((time.monotonic() - t0) * 1000))
            elif gen == self.gen:
                self._fail("tts", f"Talk: the voice ({engine}) could not speak", engine=engine, why=why_engine,
                           lang=lang, rc=rc, error=why)
            if gen != self.gen or not ok:
                _unlink(out)
                self._done(gen)
                continue
            self.wavs.put((gen, out, text, wav_envelope(out)))

    def _play_loop(self):
        while True:
            item = self.wavs.get()
            if item is None:
                return
            gen, path, text = item[:3]
            env = item[3] if len(item) > 3 else []
            if gen != self.gen:
                _unlink(path)
                continue
            # (a screen reading is being said: the answer waits for it, it is not said over it)
            end = time.monotonic() + READING_WAIT_S
            while gen == self.gen and not self.closed and screen_reading() and time.monotonic() < end:
                time.sleep(0.2)
            if gen != self.gen:
                _unlink(path)
                continue
            rc = None
            with self.lock:
                said = [text, None]
                self.spoken.append(said)
                playing = [time.monotonic(), env, None]
                self.playing = playing
            try:
                p = self.play(path)
                self._track(p)
                rc = p.wait(None)
                self._track(p, add=False)
            except (OSError, subprocess.TimeoutExpired) as e:
                self._fail("play", "Talk: the sound could not be played", error=f"{type(e).__name__}: {e}"[:200])
            with self.lock:
                if said[1] is None:
                    said[1] = time.monotonic()
                if playing[2] is None:
                    playing[2] = time.monotonic()
            _unlink(path)
            if gen == self.gen and isinstance(rc, int) and rc > 0:
                self._fail("play", "Talk: the sound could not be played (pw-play failed)", rc=rc)
            if gen == self.gen and isinstance(rc, int) and rc < 0:
                # killed by someone else (a recording started, /speak off): the rest is not said
                self.cut()
                if self.on_cut_outside:
                    self.on_cut_outside()
                continue
            self._done(gen)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# --- Listening: the speech model kept loaded ------------------------------------------

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout=120):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def wav_bytes(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


HALLUCINATIONS = re.compile(r"amara\.org|subt[ií]tulos|thanks? (you )?for watching|gracias por ver|"
                            r"suscr[ií]bete|subscribe", re.I)


def invented(text, voiced):
    """Has the recogniser made up this text? More words than WORDS_FREE + WORDS_PER_VOICED_S per second of voice
    (voice_seconds): Cohere writes "Muy bien.", "Und..." for a hum and whole sentences for little sound."""
    return len(_norm_words(text)) > WORDS_FREE + WORDS_PER_VOICED_S * voiced


# Writing of no language OSYR listens to: the model's answer to a hum, "うん。" (17 Dec 2026)
OTHER_SCRIPT = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u0900-\u0dff\u0e00-\u0eff\u1100-\u11ff\u3040-\u30ff"
                          r"\u3400-\u9fff\uac00-\ud7af]")


# Conversation mode accepts a text only in the letters of the seven project languages (es, en, fr, de, it, pt, ca): an
# allow-list, not a list of what is refused. "Mày ơi" came back for a noise (19 Dec 2026). Only letters decide (category
# L*): digits, spaces, punctuation and symbols (¿ ¡ « » €) never refuse a text. The unit is the WORD: a text is dropped when at least half
# of its words (runs of letters, apostrophes and hyphens inside) have a letter outside those alphabets ("Mày ơi": 1 of 2,
# dropped; "llama a Bjørn": 1 of 3 and "pon música de Dvořák": 1 of 4, kept whole). A foreign name said alone
# ("Dvořák", "Đoković") is dropped too: accepted. Push to talk and meetings keep clean_text
# alone (the refused scripts above).
PROJECT_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzáàâãäçéèêëíìîïñóòôõöúùûüßœæÿŀªº")
WORD = re.compile(r"[^\W\d_]+(?:['’ʼ\-·][^\W\d_]+)*")   # (a run of letters; apostrophes, hyphens and l·l inside it)


def word_counts(text):
    """(words with a letter no project language uses, all words, the first such letter) in `text`. Judged after NFKC
    (a ligature "ﬁ" is "fi", "ª" is "a"); the micro sign µ and the modifier letters (category Lm: the apostrophe ʼ of
    "lʼhome") are not letters here."""
    foreign = total = 0
    first = ""
    for word in WORD.findall(unicodedata.normalize("NFKC", (text or "").replace("µ", ""))):
        odd = next((ch for ch in word if unicodedata.category(ch) in ("Lu", "Ll", "Lt", "Lo")
                    and ch.lower() not in PROJECT_LETTERS), "")
        total += 1
        if odd:
            foreign += 1
            first = first or odd
    return foreign, total, first


def foreign_letters(text):
    """The first letter of `text` that no project language uses, or ''."""
    return word_counts(text)[2]


def clean_text(text):
    text = re.sub(r"\[[A-Z_ ]+\]|\((?:[^)]*music|[^)]*silence|[^)]*música|[^)]*silencio)[^)]*\)", "", text or "",
                  flags=re.I)
    text = " ".join(text.split())
    if HALLUCINATIONS.search(text) or OTHER_SCRIPT.search(text) or not re.search(r"\w", text):
        return ""
    return text


CTX_PAD_S = 1.0     # (the time to understand an utterance grows with it plus about this much: expected_s)
PIECE_S = 30.0      # audio longer than this is sent in pieces cut at its quietest moments: the model reads up to
                    # 35 s at once (llama.cpp cuts longer audio itself, but then one reading holds all of it)
PIECE_SEARCH_S = 5.0  # (where the cut is looked for: the last seconds before PIECE_S)


def pieces(pcm, piece_s=PIECE_S, search_s=PIECE_SEARCH_S):
    """The audio in pieces of at most piece_s, each cut at the quietest 0.1 s of its last search_s."""
    n, size, search, win = len(pcm) // 2, int(piece_s * RATE), int(search_s * RATE), RATE // 10
    if n <= size:
        return [pcm]
    a = array.array("h", bytes(pcm[:n * 2]))
    out, at = [], 0
    while n - at > size:
        best, cut = None, at + size
        for i in range(at + size - search, at + size - win, win):
            e = sum(x * x for x in a[i:i + win:4])
            if best is None or e < best:
                best, cut = e, i + win // 2
        out.append(pcm[at * 2:cut * 2])
        at = cut
    out.append(pcm[at * 2:])
    return out


def stuck_limit(seconds):
    """How many times in a row one word can be said in this time: people do say "no, no, no, no" or "ja ja ja ja"
    (4 in 2 s); 13 "nueves" in 1.8 s is whisper stuck. Six, or three a second, whichever is more."""
    return max(6, int(3 * (seconds or 0)))


def stuck_word(words, seconds=None):
    """Is one word repeated more times in a row than the audio could hold? (words: a list, or a text)"""
    w = _norm_words(words) if isinstance(words, str) else words
    run, limit = 1, stuck_limit(seconds)
    for i in range(1, len(w)):
        run = run + 1 if w[i] == w[i - 1] else 1
        if run >= limit:
            return True
    return False


PHRASE_REPS = 4   # a phrase of 2-8 words said this many times in a row is whisper stuck ("y no al, y no al, ...")
PHRASE_MAX = 8


def phrase_run(keys):
    """(start, n, reps) of the first run of PHRASE_REPS or more repeats of a phrase of 2 to PHRASE_MAX words in a list
    of normalised words, or None. (One word repeated is stuck_word's: its limit depends on the time.)"""
    for n in range(2, PHRASE_MAX + 1):
        for i in range(len(keys) - n * PHRASE_REPS + 1):
            reps = 1
            while keys[i + reps * n:i + (reps + 1) * n] == keys[i:i + n] and i + (reps + 1) * n <= len(keys):
                reps += 1
            if reps >= PHRASE_REPS and len(set(keys[i:i + n])) > 1:
                return i, n, reps
    return None


def unstuck(text, seconds):
    """The text with each impossible run of one word said once; "" when that leaves one word alone (the whole
    utterance was that word over and over: not understood). A run that fits the audio is left as said."""
    limit, toks, res, i = stuck_limit(seconds), str(text or "").split(), [], 0
    while i < len(toks):
        key = " ".join(_norm_words(toks[i]))
        j = i + 1
        while key and j < len(toks) and " ".join(_norm_words(toks[j])) == key:
            j += 1
        res.extend(toks[i:i + 1] if j - i >= limit else toks[i:j])
        i = j
    if len(res) == 1 and len(toks) > 1:
        return ""
    # a phrase over and over ("y ferrene y ferrene ..."): said once; nothing else said: not understood
    while True:
        keys = [" ".join(_norm_words(t)) for t in res]
        run = phrase_run(keys) if all(keys) else None
        if run is None:
            return " ".join(res)
        i, n, reps = run
        res = res[:i + n] + res[i + reps * n:]
        if len(res) == n:
            return ""


def looping(text, seconds):
    """Is whisper stuck repeating itself? With a cut audio context (and flash attention) the small model
    said "Pon el volumen al 50%." again and again for 2.4 s of speech (12 s on the bench laptop; with its
    temperature fallback 36-56 s), and the base one "silencio, silencio, ..." for a short "sí". Far more
    text than anyone says in that time, three or more words said twice back to back, or one word said
    four or more times in a row (1.8 s of speech became 13 times "nueves" on the bench laptop)."""
    if len(text or "") > 30 * seconds + 40:
        return True
    w = _norm_words(text)[:120]
    if stuck_word(w, seconds) or phrase_run(w):
        return True
    for n in range(3, len(w) // 2 + 1):
        for i in range(len(w) - 2 * n + 1):
            if w[i:i + n] == w[i + n:i + 2 * n]:
                return True
    return False


def unloop(text, seconds):
    """The text without its repeated sentences (said once), cut to what fits the time spoken."""
    out, last = [], None
    for s in re.split(r"(?<=[.!?…])\s+", (text or "").strip()):
        key = " ".join(_norm_words(s))
        if key and key != last:
            out.append(s)
        last = key or last
    text = " ".join(out)
    limit = int(30 * seconds + 40)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0]


class SttTimeout(RuntimeError):
    """Understanding an utterance took longer than its budget (Talk.budget_s): the server was stopped (it would
    have gone on reading it, and every next utterance would have waited). Talk starts it again, or turns the mode
    off."""


# The recogniser's niceness: the sound (PipeWire at -11) goes first, but never under the local model (osyr-llama at
# 5): at 10 it starved while the model wrote, and what was said then timed out and was lost
STT_NICE = 4


def stt_threads(cpus=None):
    """One core fewer than the computer has (at most 4): with -t 4 on the 4-core A8 the load reached 6-8
    while it read and the voice and the echo canceller stuttered (8 Dec 2026)."""
    cpus = cpus or os.cpu_count() or 1
    return max(1, min(4, cpus - 1))


# The echo canceller's niceness: the same as PipeWire's own (-11; @audio may lower it that far, limits.d/osyr-audio.conf
# and the user services' LimitNICE). At 0 it took 50% of a CPU on the laptop and its buffers ran dry: the voice
# went "tick, tick, tack" (8 Dec 2026). Never realtime.
AEC_NICE = -11


def _aec_child():
    """preexec_fn for the echo canceller: dies with the chat (SIGTERM) and runs at PipeWire's priority. If the
    niceness cannot be set it runs as it is (the parent sees it and traces aec_nice_failed)."""
    _die_with_parent()
    try:
        os.setpriority(os.PRIO_PROCESS, 0, AEC_NICE)
    except OSError:
        pass


def _stt_child():
    """preexec_fn for the recogniser: dies with the chat (SIGKILL) and runs at a lower priority."""
    _kill_with_parent()
    try:
        os.nice(STT_NICE)
    except OSError:
        pass


STT_OOM_ADJ = 500   # the recogniser goes before the session when memory runs out (as the language model: its unit's
                    # OOMScoreAdjust=500); 490 MB loaded, up to 680 while it reads


def _private(preexec):
    """preexec, a umask that leaves the server's socket 0600 (llama.cpp creates it with the process's umask; its
    folder, osyr/ in the runtime folder, is 0700 as well), and STT_OOM_ADJ (a person may raise it, not lower it)."""
    def child():
        os.umask(0o177)
        try:
            with open("/proc/self/oom_score_adj", "w") as f:
                f.write(str(STT_OOM_ADJ))
        except OSError:
            pass
        preexec()
    return child


def asr_argv(server, model, encoder, threads, sock):
    """llama.cpp's server for speech: the model and its audio encoder, on a Unix socket (a --host ending in .sock),
    one request at a time, without its web page, its slots endpoint or any download. (Never --no-warmup: with
    Cohere's encoder-decoder it aborts, "llama_encode must be called first".)"""
    return [server, "-m", model, "--mmproj", encoder, "-t", str(threads), "--host", sock, "-np", "1",
            "--no-webui", "--no-slots", "--offline"]


def asr_env():
    """A clean environment for the recogniser: llama.cpp reads options from LLAMA_ARG_* variables (one could
    turn on its web proxy or tools), so nothing of the session's goes to it but the basics."""
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    for k in ("HOME", "XDG_RUNTIME_DIR"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


_SOCKS = itertools.count(1)  # (each server its own socket: the speed measure may keep one running)


class Stt:
    """The speech model (Cohere Transcribe 2.0 Nano) loaded once for the whole conversation in llama.cpp's server,
    on a Unix socket in the user's runtime folder (osyr/, 0700: no other user, and no web page, can reach it)."""

    takes_budget = True   # transcribe(..., budget=seconds): Talk bounds each utterance

    def __init__(self, server=ASR_SERVER, model=None, threads=None, encoder=None):
        self.server = server
        self.model = model or voice.model()
        self.encoder = encoder or voice.encoder()
        self.threads = threads or stt_threads()
        self.sock = os.path.join(voice.runtime_dir(), "osyr", f"asr-{os.getpid()}-{next(_SOCKS)}.sock")
        self.proc = None
        self.why = ""      # why start() failed, for the person and the log
        self.last_sure = None  # how sure the guess of the language was (the last "auto" request)
        self.looped = False
        self.silent = 0    # pieces of the last transcribe() with no voice, not sent to the model

    def available(self):
        return (bool(self.model) and os.path.exists(self.model) and bool(self.encoder)
                and os.path.exists(self.encoder) and os.access(self.server, os.X_OK))

    def adopt(self, other):
        """Takes over another Stt's running server (the one the speed measure started)."""
        self.stop()
        self.model, self.encoder, self.proc, self.sock = other.model, other.encoder, other.proc, other.sock
        other.proc = None

    def argv(self):
        return asr_argv(self.server, self.model, self.encoder, self.threads, self.sock)

    def start(self, wait=60):
        os.makedirs(os.path.dirname(self.sock), mode=0o700, exist_ok=True)
        _unlink(self.sock)
        self.why = ""
        errpath, err = _err_file("asr.err")
        try:
            # (a session of its own, like the voice's: Ctrl+C in the chat, to cancel /report, went to the
            # whole terminal group and killed the server in the middle of a transcription:
            # "RemoteDisconnected", diag report of 8 Dec 2026; it still dies with the chat)
            self.proc = subprocess.Popen(self.argv(), env=asr_env(),
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=err, preexec_fn=_private(getattr(self, "preexec", None) or _stt_child),
                                         cwd=os.path.dirname(self.sock), start_new_session=True)
        except OSError as e:
            self.why = f"{type(e).__name__}: {e}"[:200]
            return False
        finally:
            if err is not subprocess.DEVNULL:
                err.close()
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                self.why = f"exited with {self.proc.returncode}: {err_tail(errpath)}"
                return False
            if os.path.exists(self.sock):
                try:
                    c = UnixHTTP(self.sock, 5)
                    c.request("GET", "/health")
                    r = c.getresponse()
                    ok = r.status == 200
                    r.read()
                    c.close()
                    if ok:
                        return True
                except OSError:
                    pass
            time.sleep(0.1)
        self.why = f"no answer in {wait} s (the model may be too big for this computer): {err_tail(errpath)}"
        return False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        _unlink(self.sock)

    def transcribe(self, pcm, language, timeout=300, budget=None):
        """(text, language). language: a code, or 'auto' (the model finds it; the language of the words is guessed,
        voice.guess_language, and how sure in last_sure). Audio over PIECE_S goes in pieces. A text that repeats
        itself more than anyone says in that time is said once (looping, unloop, unstuck; looped tells Talk).
        A piece with no voice in it (has_speech) is not sent: "" for it (how many in silent).
        budget: seconds for the whole utterance; past it the server is stopped and SttTimeout raised."""
        voice.check_heard(language)
        seconds = len(pcm) / (2 * RATE)
        self.looped = False
        end = time.monotonic() + budget if budget else None

        def left():
            return timeout if end is None else max(1.0, min(timeout, end - time.monotonic()))
        # (a piece with no voice is not read: the model would invent words for it, has_speech)
        self.silent = 0
        texts = []
        for p in pieces(pcm):
            if has_speech(p):
                texts.append(self._request(p, language, left(), budget))
            else:
                self.silent += 1
        text = " ".join(t for t in texts if t)
        if language == "auto":
            lang, self.last_sure = voice.guess_language(text)
        else:
            lang, self.last_sure = language, None
        if text and looping(text, seconds):
            tracer = getattr(self, "tracer", None)
            if tracer:
                try:
                    tracer(step="stt-loop", fixed=False, audio_s=round(seconds, 1))
                except Exception:  # noqa: BLE001
                    pass
            self.looped = True
            text = unstuck(unloop(text, seconds), seconds)
        return text, lang

    def restart(self):
        self.stop()
        return self.start()

    def _request(self, pcm, language, timeout, budget=None):
        boundary = uuid.uuid4().hex
        # (no language: the model's own detection, its prompt <|unklang|>; temperature 0: the same words every time;
        # json is the only format the server gives)
        fields = {"language": "" if language == "auto" else language, "temperature": "0", "response_format": "json"}
        body = b""
        for k, v in fields.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"u.wav\"\r\n"
                 "Content-Type: audio/wav\r\n\r\n").encode() + wav_bytes(pcm) + f"\r\n--{boundary}--\r\n".encode()
        c = UnixHTTP(self.sock, timeout)
        try:
            c.request("POST", "/v1/audio/transcriptions", body,
                      {"Content-Type": f"multipart/form-data; boundary={boundary}"})
            r = c.getresponse()
            data = r.read()
        except (socket.timeout, TimeoutError):
            if not budget:
                raise
            # (the server goes on with this utterance whatever the client does: the next ones would wait)
            self.stop()
            raise SttTimeout(f"over {budget:.0f} s")
        finally:
            c.close()
        try:
            res = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            res = {}
        if r.status != 200 or not isinstance(res, dict) or "error" in res:
            err = res.get("error") if isinstance(res, dict) else None
            msg = err.get("message") if isinstance(err, dict) else err
            raise RuntimeError(f"asr-server: HTTP {r.status}" + (f": {str(msg)[:200]}" if msg else ""))
        return clean_text(res.get("text", ""))


SURE = voice.GUESS_SURE   # how sure the guess of another language than the expected one must be to switch to it
STT_FACTOR = 2.5    # an utterance may take this many times what the speed measure expects...
STT_MIN_S = 10.0    # ...but never less than this
BUSY_SLACK = 2.0    # the budget while the model writes
STT_MAX_S = 60.0    # ...nor more (20 s of speech, MAX_S, needs ~21 s on the A8 laptop)


def set_language():
    """The language the person set (osyr audio voice language): never detected over it. None if not set."""
    code = voice.prefs().get("language")
    return code if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code) else None


def hint_language():
    """The language expected when none is set: the one last heard clearly, else the system's (LANG
    and the like), else the usual one."""
    code = voice.prefs().get("heard")
    if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code):
        return code
    return system_language() or voice.usual_language()


def system_language():
    """The system's language (LC_ALL, LC_MESSAGES, LANG), or None on a "C" or "POSIX" system."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        m = re.match(r"([a-z]{2,3})(?:[_.@]|$)", (os.environ.get(var) or "").lower())
        if m:
            return m.group(1)
    return None


LANG_NAMES = {"spanish": "es", "english": "en", "catalan": "ca", "french": "fr", "german": "de",
              "italian": "it", "portuguese": "pt"}


def _code(name):
    name = (name or "").lower()
    return LANG_NAMES.get(name, name if re.fullmatch(r"[a-z]{2,3}", name) else None)


# --- Is this computer fast enough for a conversation? -------------------------------------
#
# Measured, not guessed from the CPU's flags: the first /talk transcribes a short sentence said by
# espeak with the speech model and keeps the result in ~/.local/state/osyr/talk-speed.json. It is measured
# again when the server, the model or the processor change.

SPEED_VERSION = 3   # (a new way of measuring: everything is measured again; 2: Piper's speed too; 3: Cohere's model)
FAST_ENOUGH = 3.5   # seconds for the test sentence: under this the computer is not "slow here"
TOO_SLOW = 6.0      # seconds: slower than this, the mode is not offered
SLOW_NOTE = 10.0    # an utterance that takes (or will take) longer than this is told, once
RECHECK_REFUSAL = 86400        # a refusal older than a day is measured again at the next /talk
REFUSAL_KEEP = 7 * 86400       # ...and after a week the chat no longer tells the model the mode is not here
# The sentence the speech speed is measured with, in the person's language (the seven of OSYR since 10 Dec 2026;
# before, French or German speakers were measured with the English one)
PROBE = {"es": "Hola, ¿qué tiempo hace hoy en Madrid?", "en": "Hello, what is the weather like in Madrid today?",
         "fr": "Bonjour, quel temps fait-il aujourd'hui à Madrid ?", "ca": "Hola, quin temps fa avui a Madrid?",
         "de": "Hallo, wie ist das Wetter heute in Madrid?", "it": "Ciao, che tempo fa oggi a Madrid?",
         "pt": "Olá, como está o tempo hoje em Madrid?"}


def speed_file():
    return voice.speed_file()


def candidates():
    """The models to measure: the image's speech model (one since v0.63.0), when it is there."""
    m = voice.model()
    return [m] if m else []


def _cpu_name():
    try:
        with open("/proc/cpuinfo") as f:
            m = re.search(r"^model name\s*:\s*(.+)$", f.read(), re.M)
        return m.group(1).strip() if m else "?"
    except OSError:
        return "?"


def speed_key(models, server=ASR_SERVER):
    """What the measure depends on: change any of it and it is measured again."""
    parts = [str(SPEED_VERSION), _cpu_name(), str(os.cpu_count())]
    for path in [server, voice.encoder() or "-"] + list(models):
        try:
            st = os.stat(path)
            parts.append(f"{path}:{st.st_size}:{int(st.st_mtime)}")
        except OSError:
            parts.append(f"{path}:-")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:20]


def load_speed(key, models=(), now=None):
    """(the decision measured before for this key, how many seconds ago), or (None, None). The file keeps
    only the models' file names (a path in the home folder carries the user's name): `models` gives them
    back their folder."""
    try:
        with open(speed_file()) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None, None
    if not isinstance(data, dict) or data.get("key") != key or not isinstance(data.get("result"), dict):
        return None, None
    result = dict(data["result"])
    name = result.get("model")
    result["model"] = next((m for m in models if os.path.basename(m) == name), None) if name else None
    when = data.get("when")
    age = ((time.time() if now is None else now) - when) if isinstance(when, (int, float)) else float("inf")
    return result, max(0.0, age)


def save_speed(key, result, now=None):
    path = speed_file()
    result = dict(result, model=os.path.basename(result["model"]) if result.get("model") else None)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump({"key": key, "when": int(time.time() if now is None else now), "result": result}, f, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def forget_speed():
    _unlink(speed_file())


def capable(now=None):
    """For the chat's words to the model: False only when it was measured (for this computer as it is
    now, in the last REFUSAL_KEEP seconds) that conversation mode is too slow here; True otherwise
    (also when not measured yet)."""
    try:
        models = candidates()
        r, age = load_speed(speed_key(models), models, now)
    except Exception:  # noqa: BLE001 (never stops the chat)
        return True
    return not (r and r.get("ok") is False and age < REFUSAL_KEEP)


def probe_pcm(lang):
    """(16 kHz samples of the test sentence said by espeak, its seconds), or (None, 0) if espeak cannot."""
    lang = lang if lang in PROBE else "en"
    d = os.path.join(voice.runtime_dir(), "osyr")
    out = os.path.join(d, f"talk-probe-{os.getpid()}.wav")
    try:
        os.makedirs(d, exist_ok=True)
        p = subprocess.run(["espeak", "-v", lang, "-w", out, "--stdin"], input=PROBE[lang].encode(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        if p.returncode != 0:
            return None, 0
        with wave.open(out) as w:
            rate, raw = w.getframerate(), w.readframes(w.getnframes())
    except (OSError, subprocess.TimeoutExpired, EOFError, wave.Error):
        return None, 0
    finally:
        _unlink(out)
    a = array.array("h", raw)
    step = rate / RATE
    pcm = array.array("h", (a[int(i * step)] for i in range(int(len(a) / step)))).tobytes()
    return pcm, len(pcm) / (2 * RATE)


TTS_PROBE = {"es": "Hola, esta es mi voz.", "en": "Hello, this is my voice.", "fr": "Bonjour, voici ma voix.",
             "ca": "Hola, aquesta és la meva veu.", "de": "Hallo, das ist meine Stimme.", "it": "Ciao, questa è la mia voce.",
             "pt": "Olá, esta é a minha voz."}
TTS_SLOW_S = 2.0      # Piper slower than this for the short sentence: the fast voice (espeak) in "auto"
TTS_SLOW_RTF = 0.7    # ...or slower than 0.7 of the sentence's own length. (Until 22 Dec 2026 1.5 s and 0.5: the first /talk of
                      # a laptop measured 0.77 s for 1.4 s of audio, 0.55, while the local model held the CPU, kept "slow"
                      # and the robotic voice stayed even on a remote provider, where Piper is fine. A measure under the
                      # limit now means "not slow": near the limit it is not the voice that is slow.)
BUSY_PRESSURE = 25.0  # a measure taken with the kernel's CPU pressure (the last 10 s) over this says nothing about the
                      # voice: it is "uncertain" and measured again at the next /talk, at most UNCERTAIN_MAX times in a row:
                      # then the best one counts (the load average is not used: it is high right after any model answer)
UNCERTAIN_MAX = 3


def tts_slow(seconds, audio_s):
    return seconds > TTS_SLOW_S or (audio_s > 0 and seconds / audio_s > TTS_SLOW_RTF)


def provider_kind():
    return voice.provider_kind()


def cpu_busy():
    """Is the CPU busy right now (the local model reading a request, the speech model loading)? The kernel's CPU
    pressure over the last 10 s over BUSY_PRESSURE. False when it cannot be read."""
    try:
        with open("/proc/pressure/cpu") as f:
            m = re.search(r"some avg10=([\d.]+)", f.read())
        return bool(m) and float(m.group(1)) > BUSY_PRESSURE
    except (OSError, ValueError):
        return False


def settle_tts(tts, prev):
    """A measure taken while the CPU was busy (uncertain) is measured again next time, but not for ever: after
    UNCERTAIN_MAX of them in a row the reading counts as it is (slow or not)."""
    if not isinstance(tts, dict) or not tts.get("uncertain"):
        return tts
    n = (prev.get("uncertain_n", 1) if isinstance(prev, dict) and prev.get("uncertain") else 0) + 1
    if n >= UNCERTAIN_MAX:
        out = {k: v for k, v in tts.items() if k not in ("uncertain", "seconds_busy")}
        out["slow"] = tts_slow(tts.get("seconds", 0), tts.get("audio_s", 0))
        return out
    return dict(tts, uncertain_n=n)


def measure_tts(lang, run=None, kind=None, busy=None):
    """Piper saying a short sentence, timed as conversation mode runs it (a new process, the voice loaded
    each time). {"seconds", "audio_s", "rtf", "slow"}, or None (no Piper voice, or it failed). Measured
    twice when the first is slow (the first may have read the model from the disk); the faster counts.
    The conditions are kept with the measure: "provider" (local/remote) and "uncertain" (the CPU was busy before or
    after it: a slow reading then is not the voice's, so it never counts as slow: measured again next time).
    run(argv) -> exit code: replaced in the tests."""
    lang = lang if lang in TTS_PROBE else "en"
    piper = voice.piper_voice(lang)
    if not piper:
        return None
    kind = kind or provider_kind()
    busy = busy or cpu_busy
    was_busy = bool(busy())
    d = os.path.join(voice.runtime_dir(), "osyr")
    out = os.path.join(d, f"talk-tts-probe-{os.getpid()}.wav")
    run = run or (lambda argv: subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL, timeout=30).returncode)
    best = None
    try:
        os.makedirs(d, exist_ok=True)
        for _ in range(2):
            t0 = time.monotonic()
            if run(piper_command(TTS_PROBE[lang], lang, out, piper)) != 0:
                return None
            secs = time.monotonic() - t0
            audio = wav_seconds(out)
            if best is None or secs < best[0]:
                best = (secs, audio if audio < 30.0 else 0.0)
            if not tts_slow(*best):
                break
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        _unlink(out)
    secs, audio = best
    slow = tts_slow(secs, audio)
    uncertain = bool(slow and (was_busy or busy()))
    return {"seconds": round(secs, 2), "audio_s": round(audio, 2),
            "rtf": round(secs / audio, 2) if audio else None, "slow": slow and not uncertain,
            "provider": kind, **({"uncertain": True, "seconds_busy": round(secs, 2)} if uncertain else {})}


def measure(model, lang, limit=TOO_SLOW * 3, servers=None):
    """Seconds to transcribe the test sentence with this model (after loading it), None if it could
    not be measured (no espeak, the server did not start), float('inf') past `limit`. With a list
    in `servers`, the server is left running and added to it (the conversation can keep it: the model
    is not loaded twice); the caller stops it."""
    if lang not in voice.HEARD:
        lang = "en"   # (Catalan cannot be read: the speed is measured on the English sentence)
    pcm, _ = probe_pcm(lang)
    if pcm is None:
        return None
    stt = Stt(model=model)
    if servers is not None:
        servers.append(stt)
    try:
        if not stt.start():
            return None
        t0 = time.monotonic()
        try:
            stt.transcribe(pcm, lang if lang in PROBE else "en", timeout=limit)
        except (OSError, socket.timeout):
            return float("inf")
        except (RuntimeError, ValueError):
            return None
        return time.monotonic() - t0
    finally:
        if servers is None:
            stt.stop()


def speed_check(lang, show=None, measure_fn=None, models=None, force=False, now=None, tts_fn=None):
    """Which model talk mode uses here, and whether it is offered at all.
    {"ok": True/False/None (None: could not be measured, the mode tries anyway), "model": path,
     "seconds": the test sentence with it, "probe_s": the sentence's length, "tried": {model: seconds},
     "measured": measured now (not from the file),
     "server": (measured now, default measure only) the model's server, still running}
    A kept "yes" is used until something changes (speed_key). A kept refusal is measured again when it
    is older than RECHECK_REFUSAL (a busy computer the first time must not lock the mode out), and
    with force (/talk check). A refusal needs two measures of every model over TOO_SLOW."""
    models = candidates() if models is None else models
    key = speed_key(models)
    known, age = load_speed(key, models, now)
    if known is not None and not force and (known.get("ok") is not False or age < RECHECK_REFUSAL):
        fn = tts_fn or (measure_tts if measure_fn is None else None)
        if fn is not None and known.get("ok") is not False and voice.tts_stale(known.get("tts"), provider_kind()):
            # (the natural voice was measured under other conditions: the other provider, or a busy CPU: only it is
            # measured again, not the speech model)
            try:
                tts = fn(lang)
            except Exception:  # noqa: BLE001 (the voice's measure never stops the mode)
                tts = None
            if tts:
                known = dict(known, tts=settle_tts(tts, known.get("tts")))
                save_speed(key, dict(known, model=known.get("model")), now)
        return dict(known, measured=False)
    if show:
        show("[Talk: measuring how fast this computer understands speech (a few seconds; Ctrl+C cancels)...]")
    servers = None
    if measure_fn is None:
        tts_fn = tts_fn or measure_tts
        servers = []
        measure_fn = lambda m, lg: measure(m, lg, servers=servers)  # noqa: E731
    tried, best, best_s, keep = {}, None, None, None
    try:
        for m in models:
            n_before = len(servers) if servers is not None else 0
            secs = measure_fn(m, lang)
            if secs is not None and secs > TOO_SLOW:
                # (never refused on one measure: the first may have met a busy computer)
                if servers is not None:
                    for s in servers[n_before:]:
                        s.stop()
                again = measure_fn(m, lang)
                secs = min(secs, again) if again is not None else secs
            tried[os.path.basename(m)] = None if secs is None else (-1 if secs == float("inf") else round(secs, 2))
            mine = servers[-1] if servers and len(servers) > n_before else None
            if secs is not None and (best_s is None or secs < best_s):
                best, best_s, keep = m, secs, mine
            if secs is not None and secs <= FAST_ENOUGH:
                break
    finally:
        # (also on Ctrl+C: no server measured is left running)
        for s in servers or []:
            if s is not keep or best_s is None or best_s > TOO_SLOW:
                s.stop()
    if best_s is None:
        return {"ok": None, "model": models[0] if models else None, "seconds": None, "tried": tried,
                "probe_s": 0, "measured": True}
    probe_s = round(len(probe_pcm(lang)[0] or b"") / (2 * RATE), 2)
    result = {"ok": best_s <= TOO_SLOW, "model": best, "seconds": round(best_s, 2) if best_s != float("inf") else -1,
              "tried": tried, "probe_s": probe_s}
    if tts_fn is not None:
        try:
            tts = tts_fn(lang)
        except Exception:  # noqa: BLE001 (the voice's measure never stops the mode)
            tts = None
        if tts:
            result["tts"] = settle_tts(tts, None)
    save_speed(key, result, now)
    out = dict(result, measured=True)
    if keep is not None and result["ok"] and keep.proc and keep.proc.poll() is None:
        out["server"] = keep
    return out


def too_slow_line(result):
    secs = result.get("seconds")
    took = f"{secs:.0f} s" if isinstance(secs, (int, float)) and secs > 0 else "too long"
    line = (f"This computer is too slow for conversation mode (a short sentence took {took} to understand; "
            f"it needs under {TOO_SLOW:.0f}). Hold Super+Space while you speak instead (push to talk).")
    line += " (/talk check measures again.)"
    return line


def aec_latency(conf=None):
    """The cycle the echo canceller's configuration asks for (node.latency, as "1920/48000"), or None: for the log."""
    try:
        with open(conf or AEC_CONF) as f:
            m = re.search(r"^\s*node\.latency\s*=\s*\"?(\d+/\d+)", f.read(), re.M)
    except OSError:
        return None
    return m.group(1) if m else None


class EchoCancel:
    """PipeWire's echo canceller (module-echo-cancel with webrtc) as a client of its own while
    conversation mode is on: the microphone is read from AEC_SOURCE and the voice is played to
    AEC_SINK, so the canceller knows what to take out of what the microphone hears."""

    def __init__(self, conf=AEC_CONF, lib=AEC_LIB, nodes=(AEC_SOURCE, AEC_SINK), capture="osyr-talk-capture"):
        # (calls run one of their own, with other names: osyr/call/daemon.py)
        self.conf, self.lib, self.proc = conf, lib, None
        self.nodes, self.capture = nodes, capture
        self.why = ""

    def missing(self):
        """What the canceller lacks (empty when nothing)."""
        return [what for what, ok in (("the webrtc plugin", os.path.exists(self.lib)),
                                      ("its configuration", os.path.exists(self.conf)),
                                      ("the pipewire program", bool(shutil.which("pipewire")))) if not ok]

    def available(self):
        return not self.missing()

    def conf_for(self, source):
        """The path of the configuration to run: the installed one, or (with a source) a copy whose capture
        stream follows that microphone (target.object) instead of WirePlumber's default source, which may
        not be a microphone. The copy lives in the runtime folder; None if it cannot be written."""
        if not source:
            return self.conf
        if not re.fullmatch(r"[\w.:\-]+", source):
            return self.conf
        try:
            with open(self.conf) as f:
                text = f.read()
            marker = f'node.name        = "{self.capture}"'
            if marker not in text:
                return self.conf
            # (pinned: a capture stream whose microphone goes away is not moved to the default one: micpick.py)
            text = text.replace(marker, marker + f'\n                target.object    = "{source}"'
                                f'\n                node.dont-reconnect = true', 1)
            d = os.path.join(voice.runtime_dir(), "osyr")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, os.path.basename(self.conf))
            with open(path, "w") as f:
                f.write(text)
            return path
        except OSError:
            return self.conf

    def start(self, wait=4, source=None):
        self.why = ""
        self.source = source
        errpath, err = _err_file("echo-cancel.err")
        self.err_path = errpath
        try:
            # (its own session: Ctrl+C in the chat killed it, and the mode went off "echo canceller")
            self.proc = subprocess.Popen(["pipewire", "-c", self.conf_for(source)], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=err, preexec_fn=_aec_child,
                                         start_new_session=True)
        except OSError as e:
            self.why = f"{type(e).__name__}: {e}"[:200]
            return False
        finally:
            if err is not subprocess.DEVNULL:
                err.close()
        self.nice = self.nice_of(self.proc.pid)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                self.why = f"pipewire exited with {self.proc.returncode}: {err_tail(errpath)}"
                return False
            try:
                out = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True, timeout=3).stdout
            except (OSError, subprocess.TimeoutExpired):
                out = ""
            if all(n in out for n in self.nodes):
                return True
            time.sleep(0.2)
        self.why = f"its source and sink did not appear in {wait} s: {err_tail(errpath)}"
        self.stop()
        return False

    @staticmethod
    def nice_of(pid):
        """A process's niceness, or None if it cannot be read (it is gone)."""
        try:
            return os.getpriority(os.PRIO_PROCESS, pid)
        except OSError:
            return None

    def nice_failed(self):
        """The canceller runs but not at AEC_NICE (its preexec_fn could not set it)."""
        return getattr(self, "nice", AEC_NICE) not in (AEC_NICE, None)

    def alive(self):
        return bool(self.proc) and self.proc.poll() is None

    def died(self):
        """How it ended, for the log: {"rc": exit code or signal (negative), "error": its last lines}."""
        rc = self.proc.poll() if self.proc else None
        return {"rc": rc, "error": err_tail(getattr(self, "err_path", None))}

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


def microphone(target=None, strict=None):
    """Raw 16 kHz mono 16-bit samples from the microphone, through a pipe (never a file). With a
    target (the microphone picked, or the echo canceller's source) the stream never moves to another microphone
    if the target goes away: it ends, and the mode goes off saying why (never silently with the laptop's
    microphone, nor without echo cancellation: micpick.py)."""
    argv = ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "--raw"]
    if target:
        argv += ["--target", target]
        if strict if strict is not None else True:
            argv += ["-P", "{ node.dont-reconnect = true }"]
    errpath, err = _err_file("mic.err")
    try:
        # (its own session: Ctrl+C in the chat must not end the listening; it still dies with the chat)
        p = subprocess.Popen(argv + ["-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=err, preexec_fn=_kill_with_parent, start_new_session=True)
    finally:
        if err is not subprocess.DEVNULL:
            err.close()
    p.err_path = errpath
    return p


def other_recorders(own=None):
    """pids of the user's other pw-record processes (not `own`): one left hanging (an older OSYR left
    pw-record blocked on a full pipe after the mode went off) kept the laptop's capture from ever starting
    again: every new recording got nothing (bench laptop, 7 Dec 2026)."""
    out = []
    uid = os.getuid()
    try:
        pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        if pid == own:
            continue
        try:
            if os.stat(f"/proc/{pid}").st_uid != uid:
                continue
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:
            continue
        if argv and os.path.basename(argv[0]) == b"pw-record":
            out.append(pid)
    return out


def drain(stream, frame=FRAME_BYTES):
    """Drops, without waiting, what the microphone's pipe already holds (and what its reader has buffered), keeping
    the frames whole: the bytes dropped. 0 for a stream without a file descriptor (a fake one in the tests)."""
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
        return 0
    dropped = 0
    try:
        os.set_blocking(fd, False)
        try:
            while True:
                try:
                    chunk = stream.read1(1 << 16) if hasattr(stream, "read1") else os.read(fd, 1 << 16)
                except BlockingIOError:
                    break
                if not chunk:
                    break   # (nothing more now, or the end: the listener's next read tells)
                dropped += len(chunk)
        finally:
            os.set_blocking(fd, True)
        rest = dropped % frame
        if rest:
            dropped += len(stream.read(frame - rest) or b"")   # (the rest of the last frame: a few ms)
    except (OSError, ValueError):
        pass
    return dropped


def end_mic(mic, wait=1.0):
    """Ends the microphone process and waits for it: SIGTERM, then SIGKILL if it is still there after
    `wait` seconds. pw-record that is stopped while its pipe is full (nobody reads it any more: the
    listener is gone) can hang in its write and never quit on SIGTERM; it was found still running after
    the mode was off (bench laptop, 7 Dec 2026)."""
    if mic is None:
        return
    try:
        mic.terminate()
    except OSError:
        pass
    waiter = getattr(mic, "wait", None)
    if waiter is None:
        return
    try:
        waiter(wait)
        return
    except subprocess.TimeoutExpired:
        pass
    except (OSError, TypeError):
        return
    try:
        mic.kill()
        waiter(wait)
    except (OSError, AttributeError, subprocess.TimeoutExpired):
        pass


# --- Conversation mode -----------------------------------------------------------------

class Talk:
    """Conversation mode of one chat. deliver(text, lang) hands a heard utterance to the chat;
    say(text) prints a line for the person. The parts can be replaced (tests): mic() -> an object
    with .stdout (raw frames), .poll(), .terminate(); stt, speaker, aec, clock."""

    def __init__(self, deliver, show=print, mic=None, stt=None, speaker=None, aec=None,
                 clock=time.monotonic, idle_s=IDLE_S, tick=TICK_S, stall_s=STALL_S, log=None, pick=None,
                 speed=None, slow_after=1.5, mic_watch=None, call_busy=None, on_speech=None,
                 names=None, choice=None, profile=None, look_s=LOOK_S, others=None):
        self.deliver, self.show = deliver, show
        # The listening device (micpick.py: one rule for every listening). names() -> the audio sources there now
        # (or None: unknown), choice() -> the person's saved choice, profile(node) -> a headset's card profile.
        # A fake microphone in the tests has no PipeWire behind it: nothing is looked at unless they are given
        fake = mic is not None
        self.names = names if names is not None else (None if fake else micpick.node_names)
        self.choice_fn = choice if choice is not None else ((lambda: None) if fake else micpick.choice)
        self.profile_fn = profile if profile is not None else (
            None if fake else (lambda node: micpick.bt_profile(node, micpick._run(["pw-dump"]))))
        self.look_s = look_s
        # others() -> the other microphones there are now (micpick.sources' dicts), for "I cannot hear you well"
        self.others_fn = others if others is not None else (
            (lambda: []) if fake else (lambda: micpick.sources(micpick._run(["pw-dump"]))))
        self.mic_pick = None        # the decision the mode started with (micpick.decide's dict)
        self.mic_choice = None      # the person's choice when it started (a change is the person's: it moves then)
        self.source = None          # the microphone's node, pinned while the mode is on
        self.looked_at = 0.0
        self.missing = 0            # looks in a row that did not find it
        self.headset_told = False   # "a headset microphone is available" said (once while the mode is on)
        self.mic_line = ""          # "listening with X (why)": said when the mode starts
        self.lost_done = False      # mic_lost ran (once: the listener and the looker may both find it)
        self.keep_pick = None       # (decision, choice) kept over a call: it comes back on that microphone only
        self.look_gen = 0           # which looker thread is the current one
        self.clear_heard = None     # clear_heard(): the chat drops what was heard and not answered (mode off by itself)
        # on_speech(): called at the start of each utterance (the chat freezes the window in front then:
        # docs/VOICE-ANYWHERE.md 3.2); never stops the listening
        self.on_speech = on_speech
        # Is a call using the microphone? (osyr call: the mode pauses meanwhile and comes back after it)
        self.call_busy = call_busy if call_busy is not None else _call_busy
        self.call_waiter = None
        self.call_lock = threading.Lock()
        self.call_pauses = 0        # pauses for a call asked so far (the waiter loops while new ones come)
        self.call_seen = False      # the last of them had already seen the call using the microphone
        self.call_soon_at = None    # when osyr call last signalled (halt("call")): one during start() is kept
        self.starting = False       # start() is running (the chat passes the call's signal on then too)
        # speed(lang, show) -> speed_check()'s decision; the default measures only with the real recogniser
        self.speed = speed if speed is not None else (speed_check if stt is None else None)
        self.decision = None      # the last decision (speed_check)
        self.too_slow = False     # the last start was refused: this computer is too slow
        self.slow_told = False    # "that will take N s" said (once while the mode is on)
        self.slow_after = slow_after  # seconds of understanding after which the chat says it is working on it
        self.logfn = log          # log(**fields): one "talk" event in the chat log (never words or audio)
        self.pick = pick or find_source
        self.pick_given = pick is not None
        self.noted = set()        # kinds of failure already told to the person (once each)
        self.empties = 0          # transcriptions in a row without words
        self.mic_name = None
        self.mic_factory = mic
        self.own_stt = stt is None    # (the real recogniser: its model is chosen again at each start)
        self.stt = stt if stt is not None else Stt()
        self.aec = aec if aec is not None else EchoCancel()
        self.speaker = speaker
        self.clock, self.idle_s = clock, idle_s
        self.on = False
        self.lang = None          # the conversation's language, once known
        self.with_aec = False
        self.mic = None
        self.thread = None
        self.lock = threading.Lock()
        self.paused = threading.Event()
        self.barged = threading.Event()   # the person spoke over the answer (this turn)
        self.last = clock()
        self.sentences = Sentences()
        self.busy_turn = False
        # the model's server is still reading the request (no answer yet): words heard then wait for the answer
        # (8 Dec 2026: words heard during an 11-minute cold read were about to cut it and start it again)
        self.reading = False
        self.answer_playing = False  # an earlier answer of the turn was still being said when the request went
        self.cued = False
        self.stopped_why = None
        self.tick, self.stall_s = tick, stall_s
        self.reading_since = None  # when the listener started waiting for the frame it waits for
        self.halting = None        # off asked from a signal handler (halt): done by the threads
        self.echoes = 0            # utterances dropped as the assistant's own voice
        self.vad_in_speech = False
        self.barge_pending = False  # a start over the answer, not yet long enough to stop it
        self.unclear_at = None      # when "I didn't catch that" was said last
        self.asked_at = None        # when the assistant's last reply asked a question (a yes/no may follow)
        self.reply_asked = False    # the reply being said has asked one already
        self.reject_run = 0         # utterances in a row let go as noise (nothing kept in between)
        self.reject_since = None    # when that run began
        self.deaf_told = False      # "I cannot hear you well" said in this conversation
        self._cur_pcm, self._cur_floor = None, None   # the utterance being judged (noise() reports it to the watch)
        self.held = None            # a sentence cut on a dangling word, waiting for its rest: (text, lang, until, joins)
        # (how many utterances were let go as noise, kept as words, or answered "unclear" in this conversation: in
        # each noise trace and in "off", to tune the voice check on real voices and rooms; never the words)
        self.heard_counts = {"noise": 0, "kept": 0, "unclear": 0}
        self.frames = 0             # frames read since the mode went on (0: the microphone never gave any)
        # mic_watch(source, tracer, tell) -> a miclevel.Watch: lowers the card's gain while it clips. The
        # default only with the real microphone (a fake one in the tests has no card behind it)
        self.mic_watch = mic_watch if mic_watch is not None else (
            (lambda source, tracer, tell: miclevel.Watch(source=source, tracer=tracer, tell=tell))
            if mic is None else None)
        self.watch = None
        self.timeouts = 0           # utterances in a row that ran past their budget
        self.unexplained = 0        # ...and of them, those with nothing in the sound to explain it
        self.interrupt = True       # speaking over the voice stops it (osyr audio voice interrupt off: not heard)
        self.light = False          # no canceller and not listening while it speaks: chosen on a slow computer
        self.echo_db = None         # the last loud sentence's echo (dB under what is played)
        self.echo_cur = None        # [the sentence's start, the microphone's level minus what is played]
        self.echo_loud_n = 0        # sentences whose echo was loud
        self.echo_signs = 0         # the echo showed: an echo dropped, a cut over the voice that heard no words
        self.voice_cut = False      # the assistant's voice was stopped by this person's speech (also while the server reads)
        self.cut_by_voice = False   # the last barge-in was over the voice (its utterance tells if it was the echo)

    # the trace: what the chat log (and so the problem report) knows about the mode
    def trace(self, **kw):
        if self.logfn:
            try:
                self.logfn(**kw)
            except Exception:  # noqa: BLE001 (a log must never stop the conversation)
                pass

    def warn(self, line, **kw):
        """Tells the person (a short line) and the log."""
        self.trace(ok=False, line=line, **kw)
        self.show(f"[{line}]")

    def note(self, kind, line):
        """A failure of a helper (the voice, the player): told once per kind while the mode is on."""
        if kind not in self.noted:
            self.noted.add(kind)
            self.show(f"[{line}]")

    def fail_start(self, step, line, log=None, **kw):
        """log: what the log keeps instead of the line (no device names: the chat log goes in problem reports)."""
        self.trace(step=step, ok=False, line=log or line, **kw)
        return False, line

    # on and off
    def start(self, by="?", check=False):
        """Turns it on. (ok, message). by: what asked (key, /talk); check: measure this computer's speed
        again (/talk check). Ctrl+C while it starts (the first measure takes a few seconds) leaves
        nothing running and is raised again for the chat to say so."""
        self.starting = True
        try:
            return self._start(by, check)
        except KeyboardInterrupt:
            self.trace(step="on", cancelled=True)
            with self.lock:
                self.on = False
            end_mic(self.mic)
            for part in (self.stt, self.aec):
                try:
                    part.stop()
                except Exception:  # noqa: BLE001
                    pass
            self._mark(False)
            raise
        finally:
            self.starting = False

    def _start(self, by, check):
        if self.on:
            return True, "already on"
        began = time.monotonic()
        if self.call_busy():
            return self.fail_start("call", "Talk: a call is using the microphone; it starts after the call")
        keep, self.keep_pick = (self.keep_pick if by == "call-ended" else None), None
        if keep and not (keep[0] or {}).get("node"):
            keep = None
        if keep and keep[1] == self._choice() and self._present_now(keep[0]["node"]) is False:
            # the microphone it listened with before the call went away meanwhile: never another one instead
            self.mic_pick, self.stopped_why = keep[0], "microphone lost"
            self.trace(step="mic", ok=False, line="lost", how="during a call", code="MIC_LOST",
                       device=self._log_desc(keep[0]), why=keep[0].get("why"))
            micpick.told("MIC_LOST")
            return False, self.lost_line(keep[0]["desc"], " during the call")
        self.noted = set()
        self.empties = 0
        self.timeouts = self.unexplained = 0
        self._clear_phase()
        self.heard_counts = {"noise": 0, "kept": 0, "unclear": 0}   # (each conversation counts its own)
        self.reject_run, self.reject_since, self.deaf_told, self.asked_at = 0, None, False, None
        self.trace(step="on", by=by, language=self.lang or voice.usual_language(), **({"check": True} if check else {}))
        for part in (self.stt, self.aec):
            try:
                part.tracer = self.trace
            except AttributeError:
                pass
        if self.own_stt:
            self.stt.model, self.stt.encoder = voice.model(), voice.encoder()
        if not self.stt.available():
            model, enc = getattr(self.stt, "model", None), getattr(self.stt, "encoder", None)
            have = {"model": bool(model and os.path.exists(model)), "encoder": bool(enc and os.path.exists(enc)),
                    "server": os.access(getattr(self.stt, "server", ASR_SERVER), os.X_OK)}
            return self.fail_start("stt-server", "Talk: speech recognition is not installed (no model or no server)",
                                   **have)
        unheard = self.unheard_language()
        if unheard:
            # (listening in Catalan: not available yet; said plainly, never read as Spanish)
            return self.fail_start("language", "Talk: " + voice.not_heard_line(), language=unheard,
                                   code="LANGUAGE_NOT_HEARD")
        self.too_slow = False
        if self.own_stt:
            try:  # (push to talk's model, kept loaded after a press: not two models in a small laptop's memory)
                from . import ptt
                if ptt.stop_server():
                    self.trace(step="ptt-server", what="stopped")
            except Exception:  # noqa: BLE001 (never stops the mode)
                pass
        server = None
        if self.speed is not None:
            lang = (self.lang or voice.usual_language())[:2]
            try:
                d = self.speed(lang, self.show, **({"force": True} if check else {}))
            except Exception as e:  # noqa: BLE001 (a failed measure never stops the mode: it tries)
                d = {"ok": None, "error": f"{type(e).__name__}: {e}"[:200]}
            server = d.pop("server", None)
            self.decision = d
            self.trace(step="speed", ok=d.get("ok"), measured=d.get("measured"), seconds=d.get("seconds"),
                       probe_s=d.get("probe_s"), tried=d.get("tried"), error=d.get("error"),
                       model=os.path.basename(d.get("model") or ""), tts=d.get("tts"))
            if d.get("ok") is False:
                self.too_slow = True
                return self.fail_start("speed", too_slow_line(d), seconds=d.get("seconds"))
            if d.get("model") and hasattr(self.stt, "model") and d["model"] != self.stt.model:
                self.stt.model = d["model"]  # (the fast one: the image's is too slow here)
        self.slow_told = False
        self._tell_engine()
        t0 = time.monotonic()
        if server is not None and self.own_stt and server.model == self.stt.model:
            self.stt.adopt(server)  # (the server just measured: the model is not loaded twice)
            started = True
        else:
            if server is not None:
                server.stop()
            started = self.stt.start()
        if not started:
            why = getattr(self.stt, "why", "")
            self.stt.stop()
            return self.fail_start("stt-server", "Talk: speech recognition did not start", error=why)
        self.trace(step="stt-server", ok=True, ms=int((time.monotonic() - t0) * 1000),
                   model=os.path.basename(getattr(self.stt, "model", "") or ""))
        # the real microphone first: the echo canceller's capture stream follows it too (not WirePlumber's
        # default source, which may be a loudspeaker's monitor: it would record silence)
        source, self.mic_name, self.mic_pick = None, "", None
        self.mic_choice = self._choice()
        if self.mic_factory is None or self.pick_given:
            # back after a call: the same microphone as before it (checked present above), unless the person chose
            # another meanwhile
            d = keep[0] if keep and keep[1] == self.mic_choice else self._pick()
            source, self.mic_name, self.mic_pick = d["node"], d["desc"], d
            micpick.told(d["code"])
            self.trace(step="mic-choice", code=d["code"], why=d["why"], kind="headset" if d["bluetooth"] else "computer",
                       choice=(self.mic_choice or {}).get("use", "auto"))
            if d["problem"]:
                self.stt.stop()
                # (the log has the code only: the problem names the chosen microphone, maybe the person's headset)
                return self.fail_start("mic", f"Talk: {d['problem']}", log=f"Talk: {d['code']}", code=d["code"],
                                       device=self._log_desc(d))
        self.source, self.missing, self.headset_told, self.lost_done = source, 0, False, False
        self.watch = None
        if self.mic_watch is not None:
            if self.mic_factory is None:
                try:  # (the level kept for this card: WirePlumber or the firmware may have reset it)
                    miclevel.restore(source, tracer=self.trace)
                except Exception as e:  # noqa: BLE001 (the level never stops the mode)
                    self.trace(step="mic-level", what="restore", ok=False, error=type(e).__name__)
            self.watch = self.mic_watch(source, self.trace, self._mic_lowered)
        self.with_aec, aec_failed = False, False
        prefs = voice.prefs()
        self.echo_cur, self.echo_loud_n, self.echo_signs, self.cut_by_voice = None, 0, 0, False
        prefs = self.migrate_echo(prefs)
        use_aec, self.interrupt, self.light = self.choose_echo(prefs)
        if not use_aec:
            self.trace(step="echo-cancel", ok=False, error="off (slow computer: auto)" if self.light else
                       "off (osyr audio voice echo off)")
        elif self.aec.available():
            self.with_aec = self.aec.start(source=source)
            aec_failed = not self.with_aec
            self.trace(step="echo-cancel", ok=self.with_aec, error=getattr(self.aec, "why", ""),
                       source=micpick.public(source) or "default",
                       latency=aec_latency(getattr(self.aec, "conf", None)))
            if self.with_aec and getattr(self.aec, "nice_failed", lambda: False)():
                self.trace(step="aec_nice_failed", ok=False, nice=self.aec.nice, wanted=AEC_NICE)
        else:
            missing = getattr(self.aec, "missing", lambda: [])()
            self.trace(step="echo-cancel", ok=False, error="not available: " + (", ".join(missing) or "?"))
        if self.speaker is None:
            self.speaker = Speaker()
        # (every time: a mode turned on again with or without the canceller speaks to the right place)
        self.speaker.target = AEC_SINK if self.with_aec else None
        self.speaker.on_cut_outside = self.barged.set
        self.speaker.tracer = self.trace
        self.speaker.notify = self.note
        # the microphone read: the echo canceller's source, else the real microphone picked
        target = AEC_SOURCE if self.with_aec else source
        heard_with = self.mic_name or "the default microphone"
        if self.with_aec:
            self.mic_name = (self.mic_name or "default microphone") + " (echo cancelled)"
        try:
            self.mic = (self.mic_factory or microphone)(target)
        except OSError as e:
            self.stt.stop()
            self.aec.stop()
            return self.fail_start("mic", f"Talk: the microphone could not be opened ({e})",
                                   log=f"Talk: the microphone could not be opened ({type(e).__name__})",
                                   device=self._log_desc(self.mic_pick), target=micpick.public(target) or "default")
        self.trace(step="mic", ok=True, device=self._log_desc(self.mic_pick) if self.mic_pick else
                   (self.mic_name or "default"), target=micpick.public(target) or "default",
                   source=micpick.public(source) or "default", aec=self.with_aec, rate=RATE,
                   why=(self.mic_pick or {}).get("why"), pinned=bool(target))
        # (osyr call signalled while this started: kept, and acted on once the listener runs, below)
        call_soon = self.halting == "call" and self.call_soon_at is not None and self.call_soon_at >= began
        self.on, self.last, self.stopped_why = True, self.clock(), None
        self.halting = "call" if call_soon else None
        self.reading_since, self.vad_in_speech, self.frames = None, False, 0
        self.lang = self.lang or (None if voice.detect_on() else
                                  voice.prefs().get("language") if isinstance(voice.prefs().get("language"), str) else None)
        self.paused.clear()
        self._mark(True)
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()
        threading.Thread(target=self._watch, daemon=True).start()
        self.look_gen += 1
        self.looked_at = time.monotonic()
        if self.names is not None and self.look_s:
            threading.Thread(target=self._looker, args=(self.look_gen,), daemon=True).start()
        if call_soon:
            self.trace(step="pause", why="call", during="start")
            self.halt("call")   # (the new microphone ends: the listener pauses for the call)
        self._tell_light()
        if (self.mic_pick or {}).get("bluetooth") and source and self.profile_fn is not None:
            threading.Thread(target=self._check_profile, args=(source,), daemon=True).start()
        self.mic_line = self.mic_words(heard_with)   # (the chat says it with the mode's start: which, and why)
        return True, self._echo_words(prefs, aec_failed)

    def mic_words(self, desc):
        """Which microphone it listens with and why: said when the mode starts (and kept in the log as codes)."""
        d = self.mic_pick or {}
        why = micpick.WHY_WORDS.get(d.get("why"), "")
        line = f"listening with {desc}" + (f" ({why})" if why and d else "")
        if d.get("bluetooth"):
            line += ("; while I listen the headset is in call mode, so its sound is of lower quality (its mute button "
                     "mutes me)")
        return line

    def _echo_words(self, prefs, aec_failed):
        if self.with_aec:
            return "with echo cancellation"
        if self.light:
            return ("WITHOUT echo cancellation (this computer is slow): it does not listen while it speaks; "
                    "osyr audio voice echo on to change it")
        if prefs.get("echo") == "off":
            return ("WITHOUT echo cancellation (you turned it off): use headphones, or speak up to interrupt"
                    if self.interrupt else "WITHOUT echo cancellation (you turned it off); it does not listen "
                    "while it speaks")
        if aec_failed:
            return "WITHOUT echo cancellation: the echo canceller did not start; speak up to interrupt"
        return "WITHOUT echo cancellation: speak up to interrupt"

    # the listening device (micpick.py): chosen once at the start, kept; lost is said; a change is the person's
    def _choice(self):
        try:
            return self.choice_fn()
        except Exception:  # noqa: BLE001 (a damaged voice.json is no choice)
            return None

    def _pick(self):
        r = self.pick()
        if isinstance(r, dict):
            return r
        node, desc, problem = r   # (an old-style picker: node, name, problem)
        return {"node": node, "desc": desc, "problem": problem, "why": "default",
                "bluetooth": micpick.is_bluetooth(node), "code": "NO_MIC" if problem else "MIC_DEFAULT"}

    @staticmethod
    def _log_desc(d):
        """What the log says of a device: a computer's card by its description, a headset only as "headset" (its
        name may be the person's)."""
        d = d or {}
        return "headset" if d.get("bluetooth") else (d.get("desc") or "default")

    def _check_profile(self, node):
        """A headset: WirePlumber puts it in its hands-free profile once the microphone is read (micpick.py).
        Waited for PROFILE_WAIT_S, for the log; if it never does, the person is told (it may hear nothing)."""
        end, name = time.monotonic() + PROFILE_WAIT_S, None
        while self.on and time.monotonic() < end:
            try:
                name = self.profile_fn(node)
            except Exception:  # noqa: BLE001
                name = None
            if micpick.is_headset_profile(name):
                break
            time.sleep(0.5)
        if not self.on:
            return
        ok = micpick.is_headset_profile(name)
        self.trace(step="bt-profile", ok=ok, profile=name or "unknown")
        if not ok:
            self.warn("Talk: the headset did not switch to its call mode, so its microphone may give no sound. If I "
                      "do not hear you: osyr audio mic use computer, then turn conversation mode off and on",
                      step="bt-profile")

    def _looker(self, gen):
        """Its own thread (a slow `pw-cli` or a move never delays the watcher's idle, call and stall checks): every
        look_s, _look(). Ends with the mode, or when a newer start made a looker of its own."""
        while True:
            time.sleep(min(self.tick, self.look_s))
            if not self.on or self.look_gen != gen:
                return
            if self.halting:
                continue   # (going off, pausing for a call or moving: not now)
            now = time.monotonic()
            if now - self.looked_at < self.look_s:
                continue
            self.looked_at = now
            if self._look():
                return

    def _look(self):
        """Every look_s: is the microphone still there, did a headset come, did the person choose another?
        True when the mode went off (the looker stops)."""
        if self.names is None:
            return False
        try:
            names = self.names()
        except Exception:  # noqa: BLE001
            names = None
        if names is not None and self.source:
            if micpick.present(self.source, names) is False:
                self.missing += 1
                if self.missing >= LOST_LOOKS:
                    self.mic_lost()
                    return True
            else:
                self.missing = 0
        if names is not None and not self.headset_told and self.mic_choice is None \
                and not (self.mic_pick or {}).get("bluetooth"):
            if micpick.new_headset(names, self.source):
                self.headset_told = True
                self.trace(step="mic-available", kind="headset", kept=self._log_desc(self.mic_pick))
                self.show(f"[a headset microphone is connected now; I keep listening with {self.mic_desc()}. To "
                          "listen with the headset: turn conversation mode off and on (Super+Alt+Space twice), or "
                          "osyr audio mic use headset (or say \"use the headset's microphone\")]")
        now = self._choice()
        if now != self.mic_choice:
            return self._chosen_again(now) and not self.on
        return False

    def mic_desc(self):
        return (self.mic_pick or {}).get("desc") or "the default microphone"

    def _chosen_again(self, now):
        """The person chose another microphone while the mode is on (osyr audio mic use, also through the
        assistant): it moves to it once nobody speaks and no answer is under way, without restarting the speech
        recogniser. A choice that is not connected stops the mode and says so, as at the start (MIC_MISSING): it never
        goes on listening with another microphone than the one chosen."""
        speaking = bool(self.speaker and self.speaker.busy())
        if self.busy_turn or speaking or self.vad_in_speech:
            return False   # (looked at again at the next look)
        d = self._pick()
        if d.get("code") == "MIC_UNREADABLE":
            return False   # (PipeWire did not answer this time: looked at again at the next look)
        self.mic_choice = now
        self.trace(step="mic-change", code=d["code"], choice=(now or {}).get("use", "auto"),
                   kind="headset" if d["bluetooth"] else "computer", same=d["node"] == self.source)
        if d["problem"]:
            with self.lock:
                if self.lost_done or not self.on:
                    return True
                self.lost_done = True
            self.show(f"[conversation mode off: {d['problem']}. I do not go on listening with another microphone]")
            lang = self.speech_lang()
            self.stop("chosen microphone missing")
            self._after_lost("missing", lang)
            return True
        if d["node"] == self.source:
            return False
        self.show(f"[conversation mode: changing to the microphone you chose ({d['desc']})...]")
        ok = self._move_to(d)
        self.show(f"[conversation mode on again ({self.mic_line})]" if ok else
                  "[conversation mode off: the microphone you chose could not be opened]")
        return True

    def _move_to(self, d):
        """Listening moves to another microphone (the person's choice): the microphone process and the echo canceller
        are made again for it; the speech recogniser, the voice and the conversation stay as they are."""
        self.halting = "switch"
        old = self.thread
        end_mic(self.mic)
        if old and old is not threading.current_thread() and old.ident is not None:
            old.join(3)
        source = d["node"]
        self.mic_pick, self.mic_name, self.source = d, d["desc"], source
        self.missing, self.headset_told = 0, False
        micpick.told(d["code"])
        if self.mic_watch is not None:
            self.watch = self.mic_watch(source, self.trace, self._mic_lowered)
        if self.with_aec:
            self.aec.stop()
            self.with_aec = self.aec.start(source=source)
            self.trace(step="echo-cancel", ok=self.with_aec, error=getattr(self.aec, "why", ""),
                       source=micpick.public(source) or "default", moved=True)
            if not self.with_aec and self.speaker:
                self.speaker.target = None
        target = AEC_SOURCE if self.with_aec else source
        try:
            self.mic = (self.mic_factory or microphone)(target)
        except OSError as e:
            self.halting = None
            self.trace(step="mic", ok=False, line="could not be opened", error=type(e).__name__, moved=True,
                       device=self._log_desc(d), target=micpick.public(target) or "default")
            self.stop("microphone")
            return False
        self.trace(step="mic", ok=True, moved=True, device=self._log_desc(d), target=micpick.public(target) or "default",
                   source=micpick.public(source) or "default", aec=self.with_aec, why=d.get("why"), pinned=bool(target))
        self.mic_line = self.mic_words(d["desc"])
        self.reading_since, self.vad_in_speech = None, False
        self.halting = None
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()
        if d.get("bluetooth") and source and self.profile_fn is not None:
            threading.Thread(target=self._check_profile, args=(source,), daemon=True).start()
        return True

    def mic_lost(self, how="gone"):
        """The microphone it listened with went away (a headset turned off or out of reach, a USB microphone
        unplugged): the mode stops and says so, on screen and aloud. Never another microphone instead: the person
        may be muting this one with its own button, believing it is the only one that hears. Once: the listener and
        the looker may both find it."""
        with self.lock:
            if self.lost_done or not self.on:
                return
            self.lost_done = True
        desc = self.mic_desc()
        self.trace(step="mic", ok=False, line="lost", how=how, code="MIC_LOST", device=self._log_desc(self.mic_pick),
                   why=(self.mic_pick or {}).get("why"))
        micpick.told("MIC_LOST")
        self.show(self.lost_line(desc))
        lang = self.speech_lang()
        self.stop("microphone lost")
        self._after_lost("lost", lang)

    @staticmethod
    def lost_line(desc, when=""):
        return (f"[conversation mode off: I lost the microphone I was listening with ({desc}){when}: turned off or out "
                "of reach. I do not switch to another one by myself. Turn it on and press Super+Alt+Space (or /talk) "
                "again, or choose another: osyr audio mic use computer]")

    def _after_lost(self, key, lang):
        """After the mode went off by itself for its microphone: what was heard and not answered is dropped (as
        /talk off does), and it is said aloud."""
        if self.clear_heard:
            try:
                self.clear_heard()
            except Exception:  # noqa: BLE001
                pass
        if self.speaker:
            try:
                self.speaker.target = None   # (the echo canceller's sink is gone with the mode)
                self.speaker.say(words(lang, key), lang)
            except Exception:  # noqa: BLE001
                pass

    def _present_now(self, node):
        """Is that microphone there now? None: not known (no look possible)."""
        if self.names is None or not node:
            return None
        try:
            return micpick.present(node, self.names())
        except Exception:  # noqa: BLE001
            return None

    def halt(self, why="off"):
        """Off, from a signal handler: no lock, no print, no waiting. Only a flag and a signal to the
        microphone process; the listener (its stream ends) and the chat's main loop do the rest."""
        if why == "call":
            self.call_soon_at = time.monotonic()
        self.halting = why
        mic = self.mic
        pid = getattr(mic, "pid", None)
        try:
            if isinstance(pid, int) and pid > 0:
                os.kill(pid, signal.SIGTERM)
            elif mic is not None:
                mic.terminate()
        except OSError:
            pass

    def stop(self, why="off"):
        with self.lock:
            if not self.on:
                return
            self.on, self.stopped_why = False, why
        self.held = None
        self.trace(step="off", why=why, echoes=self.echoes, heard=dict(self.heard_counts))
        self._phase(None)
        end_mic(self.mic)
        if self.speaker:
            self.speaker.cut()
        self.stt.stop()
        self.aec.stop()
        self._mark(False)
        if self.thread and self.thread is not threading.current_thread() and self.thread.ident is not None:
            self.thread.join(3)  # (not one still being started by another thread: after a call, _after_call)

    def _mark(self, on):
        f = state_file()
        try:
            if on:
                os.makedirs(os.path.dirname(f), exist_ok=True)
                with open(f, "w") as out:
                    out.write(str(os.getpid()))
            else:
                os.unlink(f)
        except OSError:
            pass
        if not on:
            self._clear_phase()
        voice.refresh_bar()

    @staticmethod
    def _clear_phase():
        _unlink(phase_file())

    def _phase(self, what):
        """What the bar shows next to ● TALK: "hearing" (someone is speaking), "understanding" (the recogniser is
        working on it) or nothing (listening). Under the mode's lock: stop() (which takes it to turn the
        mode off) cannot come between the check and the write and leave a "hearing" behind."""
        with self.lock:
            try:
                if what and self.on:
                    with open(phase_file(), "w") as out:
                        out.write(what)
                else:
                    self._clear_phase()
            except OSError:
                pass
        voice.refresh_bar()

    def slow_here(self):
        """Is understanding already slow on this computer (the measured test sentence over FAST_ENOUGH)?"""
        secs = (self.decision or {}).get("seconds")
        return isinstance(secs, (int, float)) and (secs < 0 or secs > FAST_ENOUGH)

    def expected_s(self, seconds):
        """About how long an utterance this long will take to understand here (from the measure), or None."""
        d = self.decision or {}
        secs, probe = d.get("seconds"), d.get("probe_s")
        if not isinstance(secs, (int, float)) or secs <= 0 or not isinstance(probe, (int, float)) or probe <= 0:
            return None
        return secs * (seconds + CTX_PAD_S) / (probe + CTX_PAD_S)

    def unheard_language(self):
        """The language the conversation would listen in when the recogniser does not know it (Catalan: set, or
        expected with none set), or None. In detect mode each utterance's own language decides (transcribe_detect)."""
        if voice.detect_on():
            return None
        lang = (self.lang or set_language() or hint_language() or "")[:2]
        return lang if lang in voice.NOT_HEARD else None

    def budget_s(self, seconds, detect=False):
        """Seconds understanding an utterance this long may take before it is given up: STT_FACTOR times
        what the measure expects (detect: kept for callers, no longer costs more), within STT_MIN_S and
        STT_MAX_S. On the A8 laptop (1 s of speech in about 1 s): 6.4 s of speech, 18 s."""
        expect = self.expected_s(seconds)
        if expect is None:
            expect = 1.5 * seconds + 2.0
        # (while the model writes it shares the processor: understanding takes longer then)
        busy = BUSY_SLACK if self.busy_turn else 1.0
        return min(STT_MAX_S * busy, max(STT_MIN_S, STT_FACTOR * expect * busy))

    def _stt(self, pcm, language, budget):
        if getattr(self.stt, "takes_budget", False):
            return self.stt.transcribe(pcm, language, budget=budget)
        return self.stt.transcribe(pcm, language)

    def _slow(self, secs, before=False):
        """Said once while the mode is on: understanding takes (or will take) longer than SLOW_NOTE."""
        if self.slow_told:
            return
        self.slow_told = True
        model = os.path.basename(getattr(self.stt, "model", "") or "")
        what = (f"Talk: that was long; understanding it will take about {secs:.0f} s." if before else
                f"Talk: that took {secs:.0f} s to understand. Short sentences are understood sooner.")
        self.trace(step="slow", seconds=round(secs, 1), before=before, model=model)
        self.show(f"[{what}]")

    # listening
    AEC_GONE = ("[conversation mode off: the echo canceller stopped, so the microphone is closed rather "
                "than used without it; /talk turns it on again]")

    def _aec_died(self):
        alive = getattr(self.aec, "alive", None)
        return self.with_aec and alive is not None and not alive()

    def _aec_gone(self):
        """The echo canceller died: how (its exit code or signal, its last lines) goes to the log first."""
        died = getattr(self.aec, "died", None)
        try:
            info = died() if died else {}
        except Exception as e:  # noqa: BLE001
            info = {"error": f"{type(e).__name__}: {e}"[:200]}
        self.trace(step="echo-cancel", ok=False, line="stopped", **info)
        self.show(self.AEC_GONE)
        self.stop("echo canceller")

    def _reference(self):
        """What the loudspeaker plays now (Speaker.reference), or None: then the echo level is learnt."""
        ref = getattr(self.speaker, "reference", None)
        try:
            return ref() if ref else None
        except Exception:  # noqa: BLE001
            return None

    def _voice_since(self, since):
        """Did the voice play at any moment since `since` (monotonic), its room tail included? (playing now too)"""
        sp = self.speaker
        if not sp:
            return False
        if sp.busy():
            return True
        within = getattr(sp, "played_within", None)
        try:
            return bool(within and within(time.monotonic() - since + ECHO_TAIL_S))
        except Exception:  # noqa: BLE001
            return False

    def _speaking(self):
        """Is the assistant's voice in the room? (playing, or stopped less than ECHO_TAIL_S ago)"""
        sp = self.speaker
        if not sp:
            return False
        if sp.busy():
            return True
        within = getattr(sp, "played_within", None)
        try:
            return bool(within and within(ECHO_TAIL_S))
        except Exception:  # noqa: BLE001
            return False

    def _watch(self):
        """On a clock, not on frames: off after idle_s without speech, when the microphone gives
        nothing while it is read (pw-record stalled), and when the echo canceller dies (the
        microphone would no longer be the cancelled one). Always saying why."""
        while self.on:
            time.sleep(self.tick)
            if self.halting == "switch":
                continue   # (another microphone is being opened: _move_to)
            if not self.on or self.halting:
                return
            now = self.clock()
            speaking = bool(self.speaker and self.speaker.busy())
            if not self.vad_in_speech and not speaking and not self.busy_turn and not self.paused.is_set() \
                    and now - self.last > self.idle_s:
                self.show("[conversation mode off: five minutes without speech]")
                self.stop("idle")
                return
            if self._aec_died():
                if self._gone_now():   # (the canceller ends when its microphone goes: that is what is said)
                    self.mic_lost("echo canceller ended with it")
                else:
                    self._aec_gone()
                return
            if self.call_busy():
                self.pause_for_call(seen=True)
                return
            since = self.reading_since
            if since is not None and now - since > self.stall_s:
                if self._gone_now():
                    self.mic_lost("stalled")
                    return
                others = other_recorders(getattr(self.mic, "pid", None))
                self.trace(step="mic", ok=False, line="stalled", frames=self.frames, waited_s=round(now - since, 1),
                           other_recorders=len(others))
                if not self.frames:
                    why = "the microphone gave no sound at all since it was opened"
                else:
                    why = "the microphone stopped giving sound"
                if others:
                    why += (f"; {len(others)} other recording program(s) of yours (pw-record) are running and may "
                            "be blocking the sound system: logging out and in again ends them")
                self.show(f"[conversation mode off: {why}]")
                self.stop("microphone")
                return

    def pause_for_call(self, seen=False):
        """A call uses the microphone (osyr call): the mode lets go of it (its microphone, its echo canceller
        and its voice: the call runs one canceller of its own) and comes back by itself when the call ends,
        unless the person turned it on or off meanwhile. seen: the call was already seen using the microphone,
        so there is no wait for it to appear (a call that ended while the mode let go came back only after
        that wait, 15 s)."""
        self.trace(step="pause", why="call")
        self.show("[conversation mode paused: a call]")
        self.keep_pick = (self.mic_pick, self.mic_choice)   # (back on the same microphone after it, or not at all)
        self.stop("call")
        with self.call_lock:
            # (one waiter at a time; a pause while it is busy, even while it turns the mode on again, is counted
            # and the waiter waits for that call too: it was lost, 9 Dec 2026 review)
            self.call_pauses += 1
            self.call_seen = bool(seen)
            if self.call_waiter is None or not self.call_waiter.is_alive():
                self.call_waiter = threading.Thread(target=self._after_call, daemon=True)
                self.call_waiter.start()

    def _after_call(self, poll=1.0, limit=6 * 3600, appear_s=15.0):
        """The waiter: waits for each call it was asked to (pause_for_call), then turns the mode on again."""
        while True:
            with self.call_lock:
                n, seen = self.call_pauses, self.call_seen
            self._wait_call(poll, limit, 0.0 if seen else appear_s)
            with self.call_lock:
                if self.call_pauses == n:
                    self.call_waiter = None
                    return

    def _wait_call(self, poll, limit, appear_s):
        # Asked before the call is set up (CALL_SIGNAL): it may take a moment to use the microphone; one that
        # never does (it failed, it was not confirmed) lets the mode come back
        seen = time.monotonic() + appear_s
        while time.monotonic() < seen and not self.call_busy():
            time.sleep(min(poll, 0.2))
            if self.on or self.stopped_why != "call":
                return
        end = time.monotonic() + limit
        while time.monotonic() < end:
            time.sleep(poll)
            if self.on or self.stopped_why != "call":
                return  # (turned on again, or off for another reason, by the person)
            if not self.call_busy():
                break
        else:
            return
        ok, why = self.start(by="call-ended")
        if ok:
            self.show(f"[conversation mode on again ({self.mic_line})]")
        elif self.stopped_why == "microphone lost":
            self.show(why)   # (the lost line itself: which microphone, and how to go on)
            self._after_lost("lost", self.speech_lang())
        else:
            self.show(f"[conversation mode stays off: {why}]")

    def _listen(self):
        vad = Vad(aec=self.with_aec)
        stream = self.mic.stdout
        n = 0
        peak, starts = -100.0, 0
        raw_max = 0  # the largest sample in the first 8 s: 0 or 1 is digital silence (a muted or dead input)
        clipped = 0  # frames in the first 8 s with a sample at full scale (a microphone set too loud)
        start_at, start_second = 150, False   # (frame of the next start_check; whether its first step was taken)
        own_clipped = 0  # ...and those that were the assistant's own voice (not counted)
        barge_frames = max(1, BARGE_MS // FRAME_MS)
        voice_checked = 0   # (how many frames the utterance had when its voice was last looked at, for a barge-in)
        while self.on:
            self.reading_since = self.clock()
            frame = stream.read(FRAME_BYTES)
            self.reading_since = None
            if not frame or len(frame) < FRAME_BYTES:
                if self.halting == "switch":
                    return   # (_move_to opens the next microphone and its listener)
                if self.halting == "call":
                    self.pause_for_call()  # (osyr call is about to take the microphone)
                elif self.halting:
                    self.stop(self.halting)  # (Super+Alt+Space: the chat says it)
                elif self.on:
                    if self._gone_now():
                        self.mic_lost("stream ended")
                    elif self._aec_died():
                        self._aec_gone()
                    else:
                        rc = self.mic.poll() if hasattr(self.mic, "poll") else None
                        err = err_tail(getattr(self.mic, "err_path", None))
                        self.trace(step="mic", ok=False, line="the microphone stopped", rc=rc, error=err,
                                   frames=n)
                        self.show("[conversation mode off: the microphone stopped" + (f" ({err})" if err else "") + "]")
                        self.stop("microphone")
                return
            n += 1
            self.frames = n
            if n <= 400:  # the first 8 s: is there any sound at all?
                db = frame_level(frame)[0]
                peak = max(peak, db)
                top = max(map(abs, memoryview(frame[:len(frame) // 2 * 2]).cast("h")))
                raw_max = max(raw_max, top)
                # (the assistant's own voice, played by a loudspeaker beside the microphone, clips it too: not counted,
                # it is not the microphone's level. 22 Dec 2026: 32 frames of the greeting made "21 %" and "8 %" and
                # a warning that the microphone was too loud, with nobody speaking)
                own_voice = self._speaking()
                if top >= 32000:
                    own_clipped += own_voice
                    clipped += not own_voice
                if n == 150:
                    self.trace(step="level", seconds=3, peak_db=round(peak, 1), floor_db=round(vad.floor or -100, 1),
                               clipped_pct=round(100.0 * clipped / n, 1),
                               **({"own_voice_clipped_pct": round(100.0 * own_clipped / n, 1)} if own_clipped else {}))
                # the sane start (miclevel.Watch.start_check): the card's capture at its maximum and a hot floor, one
                # step at 3 s and, if the floor is still hot 1.5 s later, a second; only while the assistant is silent
                # (its voice is not the room's floor), up to the 6th second
                if n >= start_at and not own_voice and vad.floor is not None and self.watch is not None \
                        and hasattr(self.watch, "start_check"):
                    try:
                        took = self.watch.start_check(vad.floor, round(100.0 * clipped / n, 1), peak)
                    except Exception as e:  # noqa: BLE001 (the level never stops the listening)
                        took = 0
                        self.trace(step="mic-level", what="cannot", ok=False, why=type(e).__name__)
                    start_at = n + 75 if took and not start_second else 10 ** 9
                    start_second = start_second or bool(took)
                elif n >= start_at and n > 325:
                    start_at = 10 ** 9
                if n == 400:
                    self.trace(step="level", seconds=8, peak_db=round(peak, 1), floor_db=round(vad.floor or -100, 1),
                               utterances=starts, clipped_pct=round(100.0 * clipped / n, 1))
                    if clipped >= 20 and not (self.watch and self.watch.lowered):
                        # (the card's gain could not be lowered by itself: no mixer control, a level the person
                        # chose, the floor)
                        self.warn("Talk: the microphone is too loud (its sound is clipped): lower it with "
                                  "'osyr audio mic level low' if I do not understand you", step="level",
                                  clipped_pct=round(100.0 * clipped / n, 1))
                    # (not the level: the canceller's noise suppression can leave a quiet room under -70 dB)
                    if raw_max <= 1 and not starts:
                        self.warn("Talk: the microphone gave no sound (muted, or the wrong input?)", step="level",
                                  peak_db=round(peak, 1), device=self._log_desc(self.mic_pick))
            speaking = None
            if not self.paused.is_set() and not self.interrupt:
                speaking = self._speaking()
            if self.paused.is_set() or (speaking and not self.interrupt):
                # a question waits for a key, or the voice speaks with interrupting off (osyr audio voice
                # interrupt off: without echo cancellation and without headphones): nothing heard counts
                vad = Vad(aec=self.with_aec).keep_floor(vad)
                self.barge_pending = False
                self.last = self.clock()
                continue
            if speaking is None:
                speaking = self._speaking()
            if self.watch is not None:
                try:
                    self.watch.feed(frame, speaking)
                except Exception as e:  # noqa: BLE001 (the level never stops the listening)
                    self.trace(step="mic-level", what="cannot", ok=False, why=type(e).__name__)
                    self.watch = None
            ref = self._reference() if speaking else None
            ev = vad.feed(frame, speaking, ref)
            if speaking and self._echo_loud(vad.last_db, ref, vad.floor):
                self.barge_pending = False
                vad = Vad(aec=self.with_aec).keep_floor(vad)  # (what started over the voice was its echo)
                continue  # (interrupting is off from now on: nothing heard over the voice counts)
            self.vad_in_speech = vad.in_speech()
            if self.barge_pending and vad.in_speech() and vad.barge >= barge_frames and \
                    len(vad.speech) >= voice_checked + BARGE_CHECK_FRAMES:
                # (loud enough for long enough, and a voice in its last second: typing or knocks over the answer,
                # as loud as a word, cut it too. Looked at every BARGE_CHECK_FRAMES, not at every frame: a slow CPU)
                voice_checked = len(vad.speech)
                if voice_seconds(b"".join(vad.speech[-50:]), vad.floor, enough=VOICE_MIN_S) >= VOICE_MIN_S:
                    self.barge_pending = False
                    self.barge_in()
            if ev is None:
                if self.held and not vad.in_speech() and self.clock() > self.held[2]:
                    self.flush_held()
                if not vad.in_speech() and not speaking and not self.busy_turn and \
                        self.clock() - self.last > self.idle_s:
                    self.show("[conversation mode off: five minutes without speech]")
                    self.stop("idle")
                    return
                continue
            kind, pcm = ev
            self.last = self.clock()
            if kind == "start":
                starts += 1
                if self.on_speech is not None:
                    try:
                        self.on_speech()
                    except Exception:  # noqa: BLE001 (the window in front never costs the person what they say)
                        pass
                self.trace(step="vad", what="start", db=round(vad.last_db, 1), floor_db=round(vad.floor or -100, 1),
                           speaking=speaking)
                self._phase("hearing")
                # (over the answer: it stops only once it is sustained speech, BARGE_MS; a start alone was
                # the room or the voice's own echo, and cut every answer: diag report of 8 Dec 2026)
                # (only over the voice: while the model writes in silence a start cut the answer for a cough or
                # the TV, and nothing was delivered after it. There the utterance cuts the answer only once it
                # is heard as words: _heard)
                self.barge_pending = speaking
                voice_checked = 0
            elif kind == "drop":
                self.trace(step="vad", what="drop", reason=vad.dropped or "short", floor_db=round(vad.floor or -100, 1))
                self.barge_pending = False
                self._phase(None)
            elif kind == "end":
                pending, self.barge_pending = self.barge_pending, False
                if pending and vad.last_barge < Vad.MIN_VOICED:
                    # (over the answer, and not even MIN_VOICED frames over its echo: the voice's own echo or a
                    # knock, never a question)
                    self.trace(step="vad", what="drop", reason="short over the voice", barge_frames=vad.last_barge)
                    self.echo_signs += 1
                    self._echo_decide()
                    self._phase(None)
                    continue
                voiced = voice_seconds(pcm, vad.floor, enough=SPARSE_VOICE_S)
                if pending and voiced < VOICE_MIN_S:
                    # (over the answer, and no voice in it: a knock or keys never cut it. _heard drops it, silently)
                    pending = False
                if pending:
                    # a short word over the answer ("para", "no", "sí"): it stops it, and is heard
                    self.barge_in("short")
                heard_at = time.monotonic()
                self._heard(pcm, cut=vad.cut, floor_db=round(vad.floor or -100, 1), voiced=voiced)
                if not self.interrupt and self.on and self._voice_since(heard_at):
                    # Not listening while it speaks: what the microphone recorded while that was understood waited in
                    # the pipe, and is read only now, after the voice. If the voice played meanwhile, it is in there
                    # (judged by when it is read, it would pass for the person): dropped, without waiting
                    gone = drain(stream)
                    vad = Vad(aec=self.with_aec).keep_floor(vad)
                    self.barge_pending = False
                    self.trace(step="backlog", dropped_s=round(gone / (2 * RATE), 2),
                               waited_s=round(time.monotonic() - heard_at, 1))

    def _gone_now(self):
        """The stream ended: because its microphone is not there any more? (a few looks, the node goes a moment
        after the stream ends)"""
        if self.names is None or not self.source:
            return False
        for _ in range(4):
            try:
                there = micpick.present(self.source, self.names())
            except Exception:  # noqa: BLE001
                there = None
            if there is False:
                return True
            if there is None:
                return False
            time.sleep(0.25)
        return False

    def _mic_lowered(self, kind):
        """The card's gain went down (once while the mode is on): told in the person's language."""
        line = miclevel.told(self.speech_lang())
        self.show(f"[{line}]")
        if self.speaker:
            self.speaker.say(line, self.speech_lang())

    def _echo_loud(self, db, ref, floor=None):
        """While the voice plays: is its echo in the microphone (after the canceller) so loud that it can only
        cut itself off? Then interrupting is off for this conversation, said once and traced. On the A8 laptop
        the built-in speaker sits by the microphone: eSpeak's "No te he entendido" started an utterance at
        -15.5 dB and cut itself (8 Dec 2026).

        Judged only where it can be the echo and not the person: the first ECHO_WINDOW_S of each sentence the
        loudspeaker plays (a person interrupting does it later, once they heard something), on the frames heard
        over the room while what is played is audible. A sentence is "loud" when their median is within
        ECHO_LOUD_DB of what is played; interrupting goes off after ECHO_SENTENCES loud sentences, and with the
        echo canceller on only once the echo already showed (an echo dropped, a cut that heard no words:
        echo_signs), since the canceller usually takes it out."""
        if not self.interrupt:
            return False
        pl = getattr(self.speaker, "playing", None) if self.speaker else None
        start = pl[0] if isinstance(pl, (list, tuple)) and pl else None
        now = self.clock()
        cur = self.echo_cur
        if cur is not None and (start != cur[0] or now - cur[0] > ECHO_WINDOW_S):
            self.echo_cur = None
            if self._echo_sentence(cur[1]):
                return True
        if start is None or now - start > ECHO_WINDOW_S:
            return False
        if self.echo_cur is None:
            self.echo_cur = [start, []]
        if isinstance(ref, (int, float)) and ref >= Vad.REF_AUDIBLE and db > -99 and \
                (floor is None or db - floor >= Vad.MARGIN):
            self.echo_cur[1].append(db - ref)
        return False

    def _echo_sentence(self, ds):
        """One sentence's start judged (see _echo_loud). True when interrupting went off now."""
        if len(ds) < ECHO_MIN_FRAMES:
            return False
        d = sorted(ds)[len(ds) // 2]
        loud = d >= -ECHO_LOUD_DB
        self.echo_loud_n += loud
        self.trace(step="echo-level", echo_db=round(d, 1), loud=loud, sentences=self.echo_loud_n,
                   aec=self.with_aec, signs=self.echo_signs)
        if loud:
            self.echo_db = round(d, 1)
        return self._echo_decide()

    def _echo_decide(self):
        """Interrupting off when ECHO_SENTENCES were loud and, with the canceller, the echo showed. True if now."""
        if not self.interrupt or self.echo_loud_n < ECHO_SENTENCES or (self.with_aec and not self.echo_signs):
            return False
        self.interrupt = False
        self.trace(step="barge-in-off", echo_db=self.echo_db, sentences=self.echo_loud_n, aec=self.with_aec,
                   signs=self.echo_signs)
        line = NO_INTERRUPT.get(self.speech_lang(), NO_INTERRUPT["en"])
        self.show(f"[{line}]")
        return True

    def slow_computer(self):
        """(slow, what was measured) for choose_echo: understanding the test sentence took over FAST_ENOUGH, or the
        natural voice was measured too slow (the same measures that pick the model and the voice)."""
        d = self.decision or {}
        try:
            tts = voice.tts_measure() or {}
        except Exception:  # noqa: BLE001
            tts = {}
        seen = {"stt_s": d.get("seconds"), "probe_s": d.get("probe_s"), "tts_rtf": tts.get("rtf")}
        # (the voice's measure counts only under the conditions it was taken in: voice.tts_stale)
        return bool(self.slow_here() or (tts.get("slow") and not voice.tts_stale(tts))), seen

    def migrate_echo(self, prefs):
        """Settings from before 9 Dec 2026: on a slow computer the first /talk offered `echo off` (echo_offered). An
        `echo: off` saved with that offer is taken as automatic (now light mode on that computer, which also stops
        listening while it speaks) and removed, once, traced; the offer's mark goes. Another `echo` is kept."""
        if not isinstance(prefs, dict) or "echo_offered" not in prefs:
            return prefs
        p = dict(prefs)
        p.pop("echo_offered", None)
        was = p.get("echo")
        if was == "off":
            p.pop("echo", None)
        try:
            voice.save_prefs(p)
        except Exception:  # noqa: BLE001 (taken as automatic for this conversation anyway)
            pass
        self.trace(step="audio-mode", migrated=True, echo_was=was, now=p.get("echo", "auto"))
        return p

    def choose_echo(self, prefs):
        """(use the echo canceller, interrupting by voice, light) for this conversation, traced with why.
        `osyr audio voice echo on|off` is the person's choice. Unset (auto), a computer measured slow talks without the
        canceller and does not listen while it speaks (light): on the AMD A8 laptop, with it on, the voice was choppy
        and nearly everything heard came out as one letter, while push to talk, which records the microphone as it
        is, was understood (9 Dec 2026). The canceller takes a fifth to a half of one of its cores, and talking over
        the voice was where it garbled the most in a test on a busy processor. Elsewhere: the canceller, and
        interrupting as the person set it."""
        echo, interrupt = prefs.get("echo"), prefs.get("interrupt") != "off"
        slow, seen = self.slow_computer()
        if echo == "off":
            use, why = False, "chosen-off"
        elif echo == "on":
            use, why = True, "chosen-on"
        elif slow:
            use, interrupt, why = False, False, "slow"
        else:
            use, why = True, "auto"
        light = why == "slow"
        self.trace(step="audio-mode", echo=use, interrupt=interrupt, light=light, why=why, **seen)
        return use, interrupt, light

    def _tell_light(self):
        """Once ever: the mode chose by itself to talk without the echo canceller (choose_echo)."""
        if not getattr(self, "light", False):
            return
        try:
            p = voice.prefs()
            if p.get("light_told"):
                return
            p["light_told"] = True
            voice.save_prefs(p)
        except Exception:  # noqa: BLE001
            return
        self.show(f"[{LIGHT.get(self.speech_lang(), LIGHT['en'])}]")

    def _tell_engine(self):
        """Once ("auto" uses the fast voice because Piper was measured too slow here), and again after the natural voice
        was back and fell back once more."""
        lang = self.speech_lang()
        try:
            engine, why = voice.tts_engine(lang)
            p = voice.prefs()
            if why != "auto-slow":
                if p.get("engine_told"):   # (the natural voice is back: the next fall back is told again)
                    p.pop("engine_told")
                    voice.save_prefs(p)
                return
            if p.get("engine_told"):
                return
            p["engine_told"] = True
            voice.save_prefs(p)
        except Exception:  # noqa: BLE001
            return
        self.trace(step="tts-engine", engine=engine, why=why, tts=voice.tts_measure())
        self.show(f"[{FAST_VOICE.get(lang, FAST_VOICE['en'])}]")

    def barge_in(self, why="voice"):
        """The person speaks over the assistant: its voice stops now; the answer being written
        stops at its next piece (feed() raises BargeIn; the agent's core asks the UI's interrupted() between steps).
        why: "voice" (sustained speech over the voice), "short" (a short word over it), "words" (words heard
        while the model was writing in silence)."""
        # (the server is still reading: only the voice stops, a notice; the request goes on, never cancelled.
        # Spoken over an earlier step's answer still playing, it is the barge-in it always was)
        reading = self.still_reading()
        if self.speaker:
            self.speaker.cut()
        self.voice_cut = why in ("voice", "short")   # (the voice stopped, also when only the voice does: _heard)
        if reading:
            self.trace(step="barge_in", why=why, reading=True)
            return
        self.barged.set()
        self.cut_by_voice = why in ("voice", "short")
        self.trace(step="barge_in", why=why)

    def noise(self, reason, seconds, voiced, **kw):
        """A sound that was not a person speaking to it (keys, a knock, a burp, the room): nothing is said or
        shown, only traced (step=noise) so the report shows what was heard and why it was let go."""
        self.heard_counts["noise"] += 1
        self.trace(step="noise", reason=reason, audio_s=round(seconds, 1), voice_s=round(voiced, 2),
                   heard=dict(self.heard_counts), **kw)
        if reason in REJECT_REASONS:
            self._rejected(reason)

    def _rejected(self, reason):
        """An utterance was let go (noise or not understood): the level watch hears of it (a hot floor lowers the gain
        from the first ones, miclevel.Watch.rejected), and DEAF_RUN of them in a row say it aloud once."""
        w = self.watch
        if w is not None and hasattr(w, "rejected") and self._cur_pcm is not None:
            try:
                m = miclevel.analyze(self._cur_pcm)
                w.rejected(floor_db=self._cur_floor, clipped_pct=m["clipped_pct"], peak_db=m["peak_db"])
            except Exception as e:  # noqa: BLE001 (the level never stops the conversation)
                self.trace(step="mic-level", what="cannot", ok=False, why=type(e).__name__)
        now = self.clock()
        if self.reject_run == 0:
            self.reject_since = now
        self.reject_run += 1
        if self.deaf_told or not self.on:
            return
        if self.reject_run >= DEAF_RUN or (self.reject_run >= 2 and now - (self.reject_since or now) >= DEAF_PAIR_S):
            self.deaf_told = True
            self._tell_deaf(reason)

    def _tell_deaf(self, reason):
        """Once per conversation: the person is told the microphone does not hear them well, with its name and how to
        change it (micpick's names and the commands of `osyr audio mic`). Shown and said."""
        lang = self.speech_lang()
        d = self.mic_pick or {}
        mic = (d.get("desc") or self.mic_name or "the default microphone")[:40]
        try:
            used = d.get("node") or self.source
            others = [o for o in (self.others_fn() or [])
                      if o.get("name") != used and not (not used and o.get("desc") == d.get("desc"))
                      and not (used and micpick.address_of(used) and micpick.address_of(o.get("name")) == micpick.address_of(used))]
        except Exception:  # noqa: BLE001
            others = []
        spoken = [words(lang, "deaf").format(mic=mic)]
        cmd = ""
        in_use_bt = bool(d.get("bluetooth")) or micpick.is_bluetooth(d.get("node") or self.source)
        if any(o.get("headset") or o.get("bluetooth") for o in others) and not in_use_bt:
            spoken.append(words(lang, "deaf_headset"))
            cmd = "osyr audio mic use headset"
        elif others and in_use_bt:
            spoken.append(words(lang, "deaf_computer"))
            cmd = "osyr audio mic use computer"
        elif others:
            spoken.append(words(lang, "deaf_other"))
            cmd = "osyr audio mic list"
        self.trace(step="deaf", reason=reason, run=self.reject_run, others=len(others), device=self._log_desc(d) if d else "")
        self.show("[Talk: " + " ".join(spoken) + (f" ({cmd})" if cmd else "") + "]")
        if self.speaker:
            self.speaker.say(" ".join(spoken), lang)

    def asked(self):
        """Is the assistant waiting for a yes or a no: its last reply ended in a question, a while ago at most?"""
        return self.asked_at is not None and self.clock() - self.asked_at < ASK_WINDOW_S

    def _note_reply(self, sentence):
        """Remembers whether what the assistant said last is a question (feed, flush, say: each sentence)."""
        t = (sentence or "").strip()
        if not t:
            return
        if t.rstrip("\"')»”) ").endswith("?"):
            self.asked_at, self.reply_asked = self.clock(), True
        elif not self.reply_asked:
            self.asked_at = None   # (a question earlier in the same reply still waits: "¿Lo borro? Dime.")

    def _heard(self, pcm, cut=None, floor_db=None, voiced=None):
        if screen_reading():
            # a screen reading (osyr a11y) plays outside the echo canceller: what the microphone hears now is
            # it, not the person; dropped before it is even understood
            self.trace(step="utterance", dropped="a11y-reading", seconds=round(len(pcm) / (2 * RATE), 1))
            return
        said = self.speaker.said_lately() if self.speaker and hasattr(self.speaker, "said_lately") else []
        self._cur_pcm, self._cur_floor = pcm, floor_db
        seconds = len(pcm) / (2 * RATE)
        begin = self.clock() - seconds   # (when it started: the time understanding it takes is not the person's pause)
        level = round(frame_level(array.array("h", bytes(pcm[:len(pcm) // 2 * 2]))[::7])[0], 1)
        extra = {k: v for k, v in (("cut", cut), ("floor_db", floor_db)) if v is not None}
        if voiced is None:
            voiced = voice_seconds(pcm, floor_db, enough=SPARSE_VOICE_S)
        try:  # (how loud its loudest frame was over the room: on every utterance, to tune the limits from real use)
            top = max(frame_level(pcm[i:i + FRAME_BYTES])[0] for i in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES))
            if floor_db is not None:
                extra["peak_over_floor_db"] = round(top - floor_db, 1)
        except ValueError:  # (less than one frame)
            pass
        self.trace(step="utterance", seconds=round(seconds, 1), db=level, voice_s=round(voiced, 2), **extra)
        if voiced < VOICE_MIN_S:
            # no voice in it (no pitch that lasts a vowel): typing, a knock, a burp. Not even sent to the recogniser:
            # whisper (before v0.63.0) read such sounds as one letter, "y", and "I didn't catch that" followed (10 Dec)
            self.noise("no voice", seconds, voiced)
            if self.cut_by_voice:  # (it cut its voice for nothing: as for an utterance with no words)
                self.cut_by_voice = False
                self.echo_signs += 1
                self._echo_decide()
            return
        stopped, self.voice_cut = self.voice_cut, False
        if sparse(seconds, voiced) and not (self.cut_by_voice or stopped):
            # a long clip with a blip of pitch in it (SPARSE_*): not sent to the recogniser, which took 1.5-3.6 s on a
            # slow laptop to read nothing, or to invent a word. (One that cut the assistant's speech is read as before)
            self.noise("sparse voice", seconds, voiced)
            return
        try:  # (its loudest moment and clipped %: for the level, and to explain a transcription that runs long)
            measure = miclevel.analyze(pcm)
        except Exception as e:  # noqa: BLE001 (the level never stops the conversation)
            measure = None
            self.trace(step="mic-level", what="cannot", ok=False, why=type(e).__name__)
        if self.watch is not None and hasattr(self.watch, "heard") and measure is not None:
            try:  # (too quiet several times in a row: the microphone's level goes up a step)
                self.watch.heard(measure["peak_db"])
            except Exception as e:  # noqa: BLE001
                self.trace(step="mic-level", what="cannot", ok=False, why=type(e).__name__)
        # the person knows they were heard: the bar at once, the chat if it takes a while
        self._phase("understanding")
        expect = self.expected_s(seconds)
        if expect is not None and expect > SLOW_NOTE:
            self._slow(expect, before=True)
        timer = None
        if self.slow_after is not None:
            timer = threading.Timer(self.slow_after, lambda: self.on and self.show("[understanding what you said...]"))
            timer.daemon = True
            timer.start()
        t0 = time.monotonic()
        try:
            text, lang = self.transcribe(pcm)
        except voice.LanguageNotHeard as e:
            # (Catalan, guessed in detect mode or expected: told plainly, never read as Spanish; traced)
            self.trace(step="stt", ok=False, error="LANGUAGE_NOT_HEARD", lang=e.lang,
                       ms=int((time.monotonic() - t0) * 1000))
            line = voice.not_heard_line()
            now = self.clock()
            if self.unclear_at is None or now - self.unclear_at >= UNCLEAR_EVERY_S:
                self.unclear_at = now
                self.show(f"[Talk: {line}]")
                if self.speaker:
                    self.speaker.say(line, self.speech_lang())
            return
        except SttTimeout as e:
            self.timeouts += 1
            why = self._timeout_reason(measure, seconds)
            self.unexplained += why is None
            self.trace(step="stt", ok=False, error=f"SttTimeout: {e}", ms=int((time.monotonic() - t0) * 1000),
                       audio_s=round(seconds, 1), in_a_row=self.timeouts, unexplained=self.unexplained,
                       busy=self.busy_turn, **({"explained": why} if why else {}),
                       **({"clipped_pct": measure["clipped_pct"]} if measure else {}))
            self._after_timeout(why)
            return
        except Exception as e:  # noqa: BLE001 (any failure of the recogniser is told, never swallowed)
            self.trace(step="stt", ok=False, error=f"{type(e).__name__}: {e}"[:200],
                       ms=int((time.monotonic() - t0) * 1000))
            self.show(f"[Talk: could not understand ({e})]")
            return
        finally:
            if timer:
                timer.cancel()
            self._phase(None)
        took = time.monotonic() - t0
        self.timeouts = self.unexplained = 0
        self.trace(step="stt", ok=True, chars=len(text or ""), lang=lang, ms=int(took * 1000),
                   empty=not text, audio_s=round(seconds, 1), **({"silent": True} if getattr(self.stt, "silent", 0)
                                                                 else {}))
        foreign, total, odd = word_counts(text)
        if total and foreign * 2 >= total:
            # half or more of its words have letters of no project language (see PROJECT_LETTERS): not a person's words here
            self.noise("foreign letters", seconds, voiced, chars=len(text), foreign_words=foreign, words=total)
            text = ""
        if took > SLOW_NOTE:
            self._slow(took)
        cut, self.cut_by_voice = self.cut_by_voice, False
        if cut and (not text or not meaningful(text) or echo_of(text, said)):
            self.echo_signs += 1  # (it cut its voice for its own echo, or for nothing)
            self._echo_decide()
        if getattr(self.stt, "looped", False) or (text and looping(text, seconds)):
            # the recogniser stuck on noise or near-silence ("y no al, y no al, ..."): background sound, not a request.
            # Dropped silently (the owner, 12 Dec 2026), only traced; a real sentence with a loop at its end keeps
            # what was said once
            fixed = unstuck(unloop(text, seconds), seconds) if text else ""
            self.trace(step="stt-loop", where="heard", dropped=not fixed, chars=len(text or ""),
                       audio_s=round(seconds, 1))
            if not fixed:
                self.noise("loop", seconds, voiced, chars=len(text or ""))
                return
            text = fixed
        if not text:
            self.empties += 1
            if self.empties in (2, 10):
                self.show("[Talk: I heard sound but no words; speak closer to the microphone, or check its volume]")
            return
        self.empties = 0
        if not self.on or self.halting:
            return  # (heard while the mode was being turned off: dropped)
        if backchannel(text, lang) and not self.asked():
            # "mhm", "ajá": a listener's sound, not a request (and not an answer: nothing was asked). Silent, traced
            self.noise("backchannel", seconds, voiced, chars=len(text))
            return
        if not meaningful(text):
            if voiced >= UNCLEAR_VOICE_S:
                self.unclear(len(text), seconds, voiced)
            else:  # (a short sound read as a letter or a grunt: a noise, or a cough; nothing to say)
                self.noise("no words", seconds, voiced, chars=len(text))
            return
        if invented(text, voiced):
            # more words than that little voice can hold: the recogniser making up a sentence for a hum or a noise
            self.noise("too many words", seconds, voiced, chars=len(text))
            return
        if echo_of(text, said):
            self.echoes += 1  # its own voice, heard back (no echo canceller, or one that let it through)
            if not cut:
                self.echo_signs += 1
                self._echo_decide()
            self.trace(step="echo", dropped=True)
            return
        if screen_reading():  # (it started while this was being understood)
            self.trace(step="utterance", dropped="a11y-reading")
            return
        held, self.held = self.held, None
        joins = 0
        if held:
            if begin <= held[2]:
                # the rest of a sentence cut on a pause: one request
                text, joins = (held[0].rstrip(" .…") + " " + text).strip(), held[3] + 1
                self.trace(step="join", joins=joins, chars=len(text))
            else:
                self._deliver(held[0], held[1])
        if joins < HOLD_JOINS and dangling(text, lang):
            self.held = (text, lang, self.clock() + HOLD_S, joins)
            self.trace(step="hold", why="dangling", chars=len(text), hold_s=HOLD_S)
            return
        self._deliver(text, lang)

    def flush_held(self):
        """The wait for the rest of a cut sentence is over (and nobody is speaking): it goes as it was."""
        held, self.held = self.held, None
        if held and self.on and not self.halting:
            self.trace(step="hold", released=True, chars=len(held[0]))
            self._deliver(held[0], held[1])

    def _deliver(self, text, lang):
        if self.busy_turn and self.still_reading() and not self.barged.is_set():
            # words while the server is still reading the request: it is never cancelled (a cold read is minutes
            # on a CPU, and it would start again); they wait in the chat's queue and are answered right after
            self.trace(step="queued", why="reading")
        elif self.busy_turn and not self.barged.is_set():
            # words while the model was still writing: they go with what was asked (the person had not finished,
            # or changed their mind), so the answer being written stops
            self.barge_in("words")
        self.heard_counts["kept"] += 1
        self.reject_run, self.reject_since = 0, None
        self.deliver(text, lang)

    @staticmethod
    def _timeout_reason(measure, seconds):
        """What in the sound explains a transcription past its budget, or None (then it is the computer): "clipped"
        (a microphone too loud: whisper struggles with the distorted sound; osyr-bench on 10 Dec 2026, 10-27 %
        clipped, 1.5-2.2 s took 14 s and the mode went off as too slow) or "long"."""
        if measure and measure.get("clipped_pct", 0) > CLIPPED_SLOW_PCT:
            return "clipped"
        if seconds >= LONG_SLOW_S:
            return "long"
        return None

    def _after_timeout(self, why=None):
        """The server was stopped past an utterance's budget: start it again. The computer is judged too slow after
        UNEXPLAINED_OFF in a row with nothing in the sound to explain them, or TIMEOUTS_OFF in a row whatever the
        sound (a microphone that clips and cannot be lowered must not keep it on for ever): then the mode goes off,
        saying why, instead of starting it again and again. A server that does not start turns the mode off, as at
        the start. why: _timeout_reason's for this one (clipped: the person is told the microphone is too loud)."""
        model = os.path.basename(getattr(self.stt, "model", "") or "")
        if self.unexplained >= UNEXPLAINED_OFF or self.timeouts >= TIMEOUTS_OFF:
            self.trace(step="stt", ok=False, line="too slow", model=model, in_a_row=self.timeouts,
                       unexplained=self.unexplained,
                       why="unexplained" if self.unexplained >= UNEXPLAINED_OFF else "in a row")
            self.show("[conversation mode off: understanding what you say takes too long on this computer right now "
                      "(the model may be busy); hold Super+Space while you speak, or /talk again later]")
            self.stop("slow")
            return
        if why == "clipped":
            self.show("[Talk: understanding that took too long: the microphone is too loud (its sound is clipped); "
                      "say it again]")
        else:
            self.show("[Talk: understanding that took too long; say it again, in a shorter sentence]")
        restart = getattr(self.stt, "restart", None)
        if restart is None:
            return
        try:
            ok = restart()
        except Exception as e:  # noqa: BLE001
            ok = False
            self.stt.why = f"{type(e).__name__}"
        if not ok:
            why = getattr(self.stt, "why", "") or "?"
            self.trace(step="stt-server", ok=False, line="did not start again", error=why)
            self.show(f"[conversation mode off: speech recognition did not start again ({why})]")
            self.stop("stt-server")

    def unclear(self, chars, seconds, voiced=None):
        """A person spoke (UNCLEAR_VOICE_S or more of voice) and the recogniser made one or two letters or a grunt of it:
        never sent to the model. A short "I didn't catch that" instead, at most every UNCLEAR_EVERY_S (a noisy
        room must not make it talk on and on). Less voice than that is a noise, let go in silence (noise())."""
        now = self.clock()
        told = self.unclear_at is None or now - self.unclear_at >= UNCLEAR_EVERY_S
        self.heard_counts["unclear"] += 1
        self._rejected("unclear")
        extra = {} if voiced is None else {"voice_s": round(voiced, 2)}
        self.trace(step="unclear", chars=chars, audio_s=round(seconds, 1), said=told, **extra)
        if not told:
            return
        self.unclear_at = now
        self.show("[Talk: I did not understand that; say it again]")
        if self.speaker:
            self.speaker.say(words(self.speech_lang(), "unclear"), self.speech_lang())

    def transcribe(self, pcm):
        """(text, language). Once the conversation's language is known it is given to the model (a short "sí" is
        not taken for English). Before that, the language the person set; with none, the utterance is read without
        a language (the model finds it by itself, at no extra cost) and the language of its words is guessed: it
        pins the conversation only when clear (SURE), else the expected one (hint_language) is used. Catalan is
        never read (voice.LanguageNotHeard)."""
        seconds = len(pcm) / (2 * RATE)
        budget = self.budget_s(seconds)
        if voice.detect_on():
            return self.transcribe_detect(pcm, seconds)
        lang = self.lang or set_language()
        if lang:
            return self._stt(pcm, lang, budget)
        hint = hint_language()
        voice.check_heard(hint)
        if seconds < voice.SHORT_HINT_S:
            return self._stt(pcm, hint, budget)   # (short: read better in the expected language; nothing pinned)
        t0 = time.monotonic()
        text, lang = self._stt(pcm, "auto", budget)
        sure = getattr(self.stt, "last_sure", None)
        sure = sure if isinstance(sure, (int, float)) and not isinstance(sure, bool) else None
        ok = meaningful(text)
        switch = bool(ok and lang and lang in voice.LANGS and sure is not None and sure >= SURE)
        if switch and lang in voice.NOT_HEARD and not voice.guessed_catalan(text, lang):
            switch = False   # (not clearly Catalan, "Va a ser difícil": the expected language)
        self.trace(step="language", detected=lang, sure=sure, hint=hint, used=lang if switch else hint,
                   ms=int((time.monotonic() - t0) * 1000))
        if switch:
            voice.check_heard(lang)
            self.lang = lang
            return text, lang
        return text, hint

    def transcribe_detect(self, pcm, seconds):
        """(text, language) in detect mode (osyr audio voice detect on): every utterance is read without a language,
        none pins the conversation's, so each answer follows what was spoken. When the language of its words is not
        clear (voice.DETECT_SURE) the one the person set (else the expected one) is used. Catalan, guessed or
        fallen back to, is not read (voice.LanguageNotHeard)."""
        fallback = set_language() or hint_language()
        t0 = time.monotonic()
        text, lang = self._stt(pcm, "auto", self.budget_s(seconds))
        sure = getattr(self.stt, "last_sure", None)
        sure = sure if isinstance(sure, (int, float)) and not isinstance(sure, bool) else None
        use = voice.detected(lang, sure, meaningful(text))
        if use in voice.NOT_HEARD and not voice.guessed_catalan(text, use):
            use = None   # (not clearly Catalan: the fallback)
        self.trace(step="language", mode="detect", detected=lang, sure=sure, fallback=fallback,
                   used=use or fallback, ms=int((time.monotonic() - t0) * 1000))
        voice.check_heard(use or fallback)
        return text, use or fallback

    # speaking
    def speech_lang(self, lang=None):
        return (lang or self.lang or voice.usual_language())[:2]

    def begin_turn(self):
        self.barged.clear()
        self.reply_asked = False
        self.busy_turn, self.cued = True, False
        self.sentences = Sentences()

    def end_turn(self):
        self.busy_turn = False
        self.reading = False
        self.last = self.clock()

    def reading_starts(self):
        """A request has gone to the model: until answer_arrives() its server is reading it."""
        self.answer_playing = bool(self.speaker and hasattr(self.speaker, "busy") and self.speaker.busy())
        self.reading = True

    def answer_arrives(self):
        self.reading = False

    def still_reading(self):
        """The server is reading the request and no earlier answer of the turn is still being said."""
        return self.reading and not (self.answer_playing and self.speaker is not None
                                     and hasattr(self.speaker, "busy") and self.speaker.busy())

    def interrupted(self):
        return self.barged.is_set()

    def feed(self, piece, lang=None):
        """A piece of the answer as it streams: whole sentences go to the speaker."""
        if self.barged.is_set():
            raise BargeIn
        for s in self.sentences.feed(piece):
            self._note_reply(s)
            self.speaker.say(s, self.speech_lang(lang))

    def flush(self, lang=None):
        for s in self.sentences.flush():
            if not self.barged.is_set():
                self._note_reply(s)
                self.speaker.say(s, self.speech_lang(lang))

    def discard(self):
        """What was half written is not said (an answer cut off, a tool call that follows)."""
        self.sentences = Sentences()

    def say(self, text, lang=None):
        """A whole text (an answer that did not stream, a notice), sentence by sentence."""
        cut = Sentences()
        for s in cut.feed(text) + cut.flush():
            self._note_reply(s)
            self.speaker.say(s, self.speech_lang(lang))

    def cue(self, lang=None):
        """'One moment', once per turn, when a tool takes long."""
        if self.cued or self.barged.is_set() or not self.on:
            return
        self.cued = True
        self.speaker.say(words(self.speech_lang(lang), "cue"), self.speech_lang(lang))

    def notice(self, line, lang=None):
        """A notice while the server reads (the first word is slow to come): said once, as it is shown."""
        if self.on and not self.barged.is_set():
            self.speaker.say(line, self.speech_lang(lang))

    def ask_aloud(self, question, lang=None):
        """A question that needs a yes is read aloud and answered by key only (a yes by voice
        is not taken): listening pauses until it is answered."""
        self.paused.set()
        cut = Sentences()
        for s in cut.feed(question) + cut.flush():
            self.speaker.say(s, self.speech_lang(lang))
        self.speaker.say(words(self.speech_lang(lang), "confirm"), self.speech_lang(lang))

    def window_aloud(self, lang=None):
        """A question waits in a window of its own (the chat's send question after a fill): said aloud, in fixed words,
        and listening pauses until it is answered there (resume)."""
        self.paused.set()
        self.speaker.say(words(self.speech_lang(lang), "window"), self.speech_lang(lang))

    def resume(self):
        self.paused.clear()
        self.last = self.clock()
