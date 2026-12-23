"""The local model's fixed prompt read ahead (osyr-chat's warm_prefix), and the wait for a remote provider at start.

Seen on the owner's laptop on 10 Dec 2026 (AMD A8, 1.4 tokens/s reading after a resume): the chat opened at boot
before the wifi was up, found its remote provider (the VPS's 35B) unreachable, fell back to the local model and
started reading its 4,758-token fixed prompt with the limit then (300 s). That needs ~24 min there: the chat gave up at
300 s, but llama-server only stops between batches and burnt all four cores for ~10 more minutes. Nothing was
saved, and the saved state lives in the root slot, so every image update started again from nothing.

What is decided here (osyr-chat does the requests and traces each decision in chat.log):

- wait_remote: at start, a remote provider that cannot be reached over the network (no route, no name, no
  answer) while the computer has just started, resumed or been logged into (starting) is asked again every few
  seconds for up to REMOTE_WAIT seconds; every check has its own limit, name lookup included (bounded), so the
  whole wait never passes it. A server that answers with a refusal (HTTP 401, 403, 404, 5xx, a bad certificate)
  is not waited for: the chat falls back at once and says why.
- A fallback to the local model only restores a saved state of the fixed prompt (milliseconds); it never reads it
  (osyr-chat: warmer). The first message to the local model reads it, as any message would.
- plan: the read-ahead is skipped when the reading speed says it cannot finish within its limit; a request that
  will be cancelled is never started. usable_speed takes the measurement of osyr ai advise (ai-speed.json) only for
  the same model, graphics card setting and threads, not older than SPEED_DAYS and not taken right after a resume
  (the A8 read at half speed then), and the slower of it and the speed the replies really read at (read_record).
- Seen on an i5-1035G1 laptop (4 cores, thermally limited) on 22 Dec 2026, v0.71.0: the read-ahead failed at every
  start, six times in a day. It planned 216-233 s from 27.8 tokens/s, measured once by osyr ai advise on the cool
  machine right after the installation; the replies of the same day read at 8.5-18.8 tokens/s (median ~15), so the
  6,156 tokens needed ~430 s, hit the 300 s limit, nothing was saved, every start asked llama-server to restore a
  file that was never written (HTTP 400) and the first answers read the whole prompt cold (354 s). Since v0.73.0:
  the replies' own reading speed (record_read, a low quartile of the last READ_SAMPLES reads of READ_MIN tokens or
  more, trusted from READ_TRUST of them) is the speed planned with when it is slower; the read goes in stages, the
  head first, saved, then the whole prefix, saved (an interrupted start keeps the head and the next one reads on
  from it); each stage is read in pieces of CHUNK tokens, so the read-ahead gives up between two pieces (a piece
  that is given up still runs on the server to the end of its 512-token batch, about a minute at 8.5 tokens/s);
  the limit is WARM_LIMIT (900 s) for the whole start (SHORT_LIMIT, 300 s, where nothing can be saved: save_refused), and a stage
  the speed says cannot finish in what is left is not begun; only files this account saw saved are asked for
  (load_saved), and a restored state counts only with the token count it was saved with.
- slot_name: the saved state's file name is a hash of the model file (name and size), the llama.cpp build and the
  prompt itself, so a state from another model, another llama.cpp or another prompt is never restored.
- The saved state is carried to the new system on an image update (osyr/image.py, carry_llama_slot: SLOTS_DIR).
"""
import hashlib
import json
import os
import threading
import time


def _int_env(name, default, lo, hi):
    """An integer setting from the environment; anything else (empty, a word, out of range) is the default.
    (A bad value must never break the import: osyr update image imports this module too.)"""
    try:
        v = int(str(os.environ.get(name, "")).strip())
    except ValueError:
        return default
    return v if lo <= v <= hi else default


# How long the chat waits at start for a remote provider that cannot be reached yet, how often it asks, and the
# limit of one check (the name lookup included)
REMOTE_WAIT = _int_env("OSYR_REMOTE_WAIT", 120, 0, 900)
REMOTE_EVERY = 5
CHECK_TIMEOUT = 5
# The wait is only while the network may still be coming up: seconds since boot, since the last resume or since
# the person logged in
START_WINDOW = 600
# Written by /usr/lib/systemd/system-sleep/osyr-resumed after every resume: /proc/uptime's first field then
RESUMED = os.environ.get("OSYR_RESUMED", "/run/osyr/resumed")
SESSIONS = os.environ.get("OSYR_LOGIND_SESSIONS", "/run/systemd/sessions")
# The read-ahead's limit for one start, and the margin over the time the speed predicts. 300 s until v0.72.0: the
# i5-1035G1 laptop needs ~430-700 s for its 6,156 tokens, so its prefix could never be saved and every first answer
# read it cold; the A8 (1.4 tokens/s, ~70 min) still never begins (plan). The limit counts only while nothing is
# waiting: a question that needs the same prompt is read along with it (request_needs).
WARM_LIMIT = 900
MARGIN = 1.25
# Where the states cannot be saved (more than one person: the guard refuses; a full disk), the read-ahead helps only
# this session: the old limit, not WARM_LIMIT (save_refused)
SHORT_LIMIT = 300
# The read goes in pieces of CHUNK tokens (a multiple of osyr-llama's batch of 512: the server stops a request only
# between batches), FIRST_CHUNK while the speed is not known yet; a piece may take CHUNK_SLACK times what the speed
# says (at least CHUNK_MIN_S) before it is given up
CHUNK = 1024
FIRST_CHUNK = 512
CHUNK_SLACK = 3
CHUNK_MIN_S = 60
# The reading speed of the replies: reads of at least READ_MIN tokens (a short one is mostly overhead), the last
# READ_SAMPLES of them, and the low quartile of those planned with (a hot laptop reads slower than a cool one)
READ_MIN = 300
READ_SAMPLES = 8
READ_TRUST = 3      # samples before the replies' speed is believed
READ_SETUPS = 4     # setups kept apart (on mains, on battery, a cap...): a switch does not wipe the other's reads
# A reading speed is believed this many days, and not when measured this soon after a resume
SPEED_DAYS = 14
SPEED_AFTER_RESUME = 600
# The saved states of the local model's fixed prompt, relative to a system's root (osyr-llama's CacheDirectory
# with DynamicUser=yes lives in /var/cache/private; /var/cache/osyr-llama is a link to it)
SLOTS_DIR = "var/cache/private/osyr-llama/slots"
LLAMA_CONF = os.environ.get("OSYR_LLAMA_CONF", "/etc/osyr/llama.conf")
LLAMA_THREADS_CONF = os.environ.get("OSYR_LLAMA_THREADS_CONF", "/etc/osyr/llama-threads.conf")
LLAMA_POWER_CONF = os.environ.get("OSYR_LLAMA_POWER_CONF", "/run/osyr/llama-power.conf")

WAITING = {
    "en": "The network is still starting: waiting for {name} (up to {secs} s; Ctrl+C uses the local model now)...",
    "es": "La red aún está arrancando: esperando a {name} (hasta {secs} s; Ctrl+C usa ya el modelo local)...",
    "fr": "Le réseau démarre encore : j'attends {name} (jusqu'à {secs} s ; Ctrl+C utilise le modèle local)...",
    "ca": "La xarxa encara s'està engegant: espero {name} (fins a {secs} s; Ctrl+C fa servir ja el model local)...",
    "de": "Das Netzwerk startet noch: warte auf {name} (bis zu {secs} s; Strg+C nimmt sofort das lokale Modell)...",
    "it": "La rete si sta ancora avviando: aspetto {name} (fino a {secs} s; Ctrl+C usa subito il modello locale)...",
    "pt": "A rede ainda está a arrancar: à espera de {name} (até {secs} s; Ctrl+C usa já o modelo local)...",
}
REACHED = {
    "en": "{name} answers now.", "es": "{name} ya responde.", "fr": "{name} répond maintenant.",
    "ca": "{name} ja respon.", "de": "{name} antwortet jetzt.", "it": "{name} ora risponde.",
    "pt": "{name} já responde.",
}


def said(table, lang, **kw):
    return table.get((lang or "")[:2], table["en"]).format(**kw)


# --- is the network still coming up? -------------------------------------------------------------------------

def uptime(proc="/proc"):
    """Seconds since boot (suspend included: CLOCK_BOOTTIME), or None if it cannot be read."""
    try:
        with open(os.path.join(proc, "uptime")) as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def resumed_at(up, path=None):
    """When the last resume happened, as /proc/uptime's first field (the image's sleep hook writes it), or None."""
    try:
        with open(path or RESUMED) as f:
            at = float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return at if up is not None and 0 <= at <= up else None


def since_resume(up, path=None):
    """Seconds since the last resume (the image's sleep hook writes the uptime then), or None if there was none."""
    at = resumed_at(up, path)
    return None if at is None else up - at


# 22 Dec 2026, the owner's laptop: wifi was back 2 s after a resume, yet the first request to the remote AI provider
# waited 120 s (still_waiting 10/45/120) until Esc; the retry answered in 5 s. A connection started while the network
# was settling (a lost SYN, a stale name lookup, a handshake that never completes) gets nothing and nothing says so.
# Every request opens a connection of its own (urllib keeps none), so the fix is a short wait for the FIRST byte after a
# resume, and the chat's one retry per turn (nothing came back at all: it cannot have been acted on twice).
RESUME_FIRST_BYTE_S = 25      # no data at all for this long, right after a resume, is taken as a dead connection
RESUME_WINDOW_S = 900         # "right after": this many seconds since the resume, and no answer has come since it


def first_byte_limit(up, proved, remote, llama_cpp, retried, resumed=None):
    """RESUME_FIRST_BYTE_S for a request that may have met a connection of the time before a resume, else None.
    up: seconds since boot; proved: the resume stamp (resumed_at) at which an answer last arrived in this session, or
    None; remote: a remote provider; llama_cpp: True for a llama.cpp server (it reads the whole prompt before its first
    byte, and that takes minutes: never cut short); retried: this turn's retry has been used already."""
    if not remote or llama_cpp is True or retried:
        return None
    at = resumed_at(up) if resumed is None else resumed
    if at is None or up is None or up - at > RESUME_WINDOW_S or proved == at:
        return None
    return RESUME_FIRST_BYTE_S


def since_login(session=None, folder=None, now=None):
    """Seconds since this login session started (logind's record: MONOTONIC=, microseconds), or None."""
    session = session if session is not None else os.environ.get("XDG_SESSION_ID", "")
    if not session or "/" in session or session.startswith("."):
        return None
    try:
        with open(os.path.join(folder or SESSIONS, session)) as f:
            mono = next(int(line.split("=", 1)[1]) for line in f if line.startswith("MONOTONIC="))
    except (OSError, ValueError, StopIteration):
        return None
    now = time.monotonic() if now is None else now
    return max(0.0, now - mono / 1e6)


def starting(up=None, resumed=None, login=None):
    """Whether the network may still be coming up: (True/False, why). up, resumed and login are seconds since
    boot, the last resume and the login (None: not known)."""
    for why, s in (("boot", up), ("resume", resumed), ("login", login)):
        if s is not None and s < START_WINDOW:
            return True, why
    return False, "running for a while"


def network_starting(up=None):
    """True while the computer has just started, resumed or been logged into."""
    up = uptime() if up is None else up
    return starting(up, since_resume(up), since_login())[0]


# --- the wait ----------------------------------------------------------------------------------------------------

def bounded(check, timeout):
    """check() -> (ok, error, kind) run with a limit (a name lookup cannot be given one otherwise): past it,
    (False, 'no answer in N s', 'network'); the thread is left to end by itself."""
    box = []

    def run():
        try:
            box.append(check())
        except Exception as e:  # noqa: BLE001 (any failure of the check is a failed check, told)
            box.append((False, f"{type(e).__name__}: {e}", "network"))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(0.1, timeout))
    return box[0] if box else (False, f"no answer in {round(timeout)} s", "network")


def wait_remote(check, wait=None, every=None, sleep=time.sleep, clock=time.monotonic, timeout=None):
    """Asks check() -> (ok, error, kind) again every `every` seconds for up to `wait` seconds, while kind is
    'network' (no route, no name, no answer). A refusal of the server (kind 'refused') ends the wait at once.
    Each check is bounded by `timeout` and by what is left of the wait. Returns (ok, error, kind, tries, seconds).
    A KeyboardInterrupt (Ctrl+C) ends the wait: (False, 'stopped by the user', 'stopped', ...)."""
    wait = REMOTE_WAIT if wait is None else wait
    every = REMOTE_EVERY if every is None else every
    timeout = CHECK_TIMEOUT if timeout is None else timeout
    t0, tries = clock(), 0
    try:
        while True:
            left = wait - (clock() - t0)
            ok, err, kind = bounded(check, min(timeout, max(left, 0.1)))
            tries += 1
            if ok:
                return True, None, None, tries, round(clock() - t0, 1)
            left = wait - (clock() - t0)
            if kind != "network" or left <= 0:
                return False, err, kind, tries, round(clock() - t0, 1)
            sleep(min(every, left))
    except KeyboardInterrupt:
        return False, "stopped by the user", "stopped", tries, round(clock() - t0, 1)


# --- the read-ahead ----------------------------------------------------------------------------------------------

def _kv(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and k and not k.startswith("#"):
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def llama_setup():
    """What the local model's speed depends on besides the model: the graphics card setting and the threads, as
    osyr-llama reads them (llama.conf, the person's cap, the battery profile). Strings, as written."""
    conf = _kv(LLAMA_CONF)
    conf.update({k: v for k, v in _kv(LLAMA_POWER_CONF).items() if k in ("THREADS", "THREADS_BATCH")})
    cap = _kv(LLAMA_THREADS_CONF).get("CAP_THREADS", "")
    return {"gpu": conf.get("GPU") or "off", "threads": conf.get("THREADS") or "auto",
            "threads_batch": conf.get("THREADS_BATCH") or "auto", "cap": cap}


def _norm(m):
    return (m or "").lower().removesuffix(".gguf")


def measured_speed(speed, model, setup=None, now=None):
    """The reading speed of ai-speed.json if it is this model's, with this setup, recent and not taken right after
    a resume: (tokens/s or None, why)."""
    if not speed or not speed.get("read_tps"):
        return None, "speed not measured"
    if _norm(speed.get("model")) != _norm(model):
        return None, "speed measured with another model"
    if "setup" not in speed or speed["setup"] != (setup if setup is not None else llama_setup()):
        return None, "speed measured with another graphics card or threads setting"
    now = time.time() if now is None else now
    if not speed.get("when") or now - speed["when"] > SPEED_DAYS * 86400:
        return None, "speed measured too long ago"
    if speed.get("after_resume_s") is not None and speed["after_resume_s"] < SPEED_AFTER_RESUME:
        return None, "speed measured right after a resume"
    return speed["read_tps"], "measured"


def usable_speed(speed, model, setup=None, now=None, replies=None):
    """The speed to plan with: (tokens/s or None, why). speed: ai-speed.json (measured_speed); replies: read_record(),
    the speeds the replies really read at. The slower of the two that count; "replies" when that is the replies'."""
    setup = setup if setup is not None else llama_setup()
    tps, why = measured_speed(speed, model, setup, now)
    got = replies_speed(replies, model, setup, now)
    if got and (tps is None or got < tps):
        return got, "replies"
    return tps, why


def read_state(name):
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr", name)


def _load_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _save_json(path, data):
    """Written whole under another name and renamed (a cache: a failure only loses it)."""
    try:
        from . import ownfolders
        ownfolders.makedirs(os.path.dirname(path))
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError:
        pass


def read_record():
    """The reading speeds of the last replies of the local model (ai-read-speed.json, beside ai-speed.json):
    {"model", "setups": {setup key: [[when, tokens, tokens/s], ...]}}, or None. Only replies: the read-ahead's own
    pieces read from the prompt's start, faster than a reply deep in a conversation, and are not mixed in."""
    return _load_json(read_state("ai-read-speed.json"))


def _setup_key(setup):
    return json.dumps(setup, sort_keys=True)


def record_read(model, tokens, tps, setup=None, now=None, after_resume_s="?"):
    """One reply's read (its prompt_n and prompt_per_second): kept when it is READ_MIN tokens or more and not right
    after a resume (the A8 read at half speed then); a new model starts the record again, each setup keeps its own.
    after_resume_s: seconds since the last resume (None: none; "?": read now). Returns whether it was kept."""
    try:
        tokens, tps = int(tokens or 0), float(tps or 0)
    except (TypeError, ValueError):
        return False
    if tokens < READ_MIN or tps <= 0 or not model:
        return False
    if after_resume_s == "?":
        after_resume_s = since_resume(uptime())
    if after_resume_s is not None and after_resume_s < SPEED_AFTER_RESUME:
        return False
    setup = setup if setup is not None else llama_setup()
    now = time.time() if now is None else now
    rec = read_record() or {}
    if _norm(rec.get("model")) != _norm(model) or not isinstance(rec.get("setups"), dict):
        rec = {"model": model, "setups": {}}
    key = _setup_key(setup)
    reads = rec["setups"].pop(key, None)
    reads = reads if isinstance(reads, list) else []
    rec["setups"][key] = (reads + [[int(now), tokens, round(tps, 2)]])[-READ_SAMPLES:]   # (the newest setup last)
    rec["setups"] = dict(list(rec["setups"].items())[-READ_SETUPS:])
    _save_json(read_state("ai-read-speed.json"), rec)
    return True


def replies_speed(rec, model, setup=None, now=None):
    """The low quartile of the recent reads in rec (read_record()) for this model and setup, or None (fewer than
    READ_TRUST of them)."""
    if not rec or _norm(rec.get("model")) != _norm(model) or not isinstance(rec.get("setups"), dict):
        return None
    reads = rec["setups"].get(_setup_key(setup if setup is not None else llama_setup()))
    now = time.time() if now is None else now
    try:
        got = sorted(float(r[2]) for r in reads or ()
                     if now - float(r[0]) <= SPEED_DAYS * 86400 and float(r[2]) > 0)
    except (TypeError, ValueError, IndexError):
        return None
    return round(got[(len(got) - 1) // 4], 1) if len(got) >= READ_TRUST else None


def plan(tokens, read_tps, limit=WARM_LIMIT):
    """Whether to read the fixed prompt ahead: (go, seconds it should take or None, why).
    limit None: no limit (bench/real_remote.py warm). Without a measured speed it goes, within its limit."""
    if limit is None:
        return True, None, "no limit"
    if not read_tps or read_tps <= 0 or not tokens:
        return True, None, "speed not measured"
    need = tokens / read_tps
    if need * MARGIN > limit:
        return False, round(need), f"{tokens} tokens at {read_tps:g} tokens/s need ~{round(need)} s, over the {limit} s limit"
    return True, round(need), "fits"


def chunk_ends(start, end, read_tps):
    """Where each piece of a read from token start to end stops: FIRST_CHUNK tokens first while the speed is not
    known, then CHUNK."""
    out, n = [], start
    while n < end:
        n = min(end, n + (CHUNK if read_tps or out else FIRST_CHUNK))
        out.append(n)
    return out


def chunk_timeout(tokens, read_tps, left=None):
    """How long one piece of the read may take: CHUNK_SLACK times what the speed says (at least CHUNK_MIN_S), never
    past what is left of the limit (left None: no limit); without a speed, what is left (or an hour)."""
    t = max(CHUNK_MIN_S, tokens / read_tps * CHUNK_SLACK) if read_tps else None
    if left is not None:
        t = left if t is None else min(t, left)
    return max(min(5.0, CHUNK_MIN_S), t if t is not None else 3600.0)


def request_needs(kind, request_tools, tools, head_tools, request_system=None, system=None):
    """A question is waiting for the read-ahead (the chat's first request; request_tools: its tools, None when not
    known; request_system: its system message). Does it read this stage's tokens anyway? The whole prefix when its
    tools and system message (the memory notes are in it) are the read-ahead's; the head when its first head_tools
    tools are (an opened application changes only what comes after; the system message comes after the tools). Then
    the stage is finished and saved; otherwise the read-ahead stops at the end of the piece it is reading."""
    if request_tools is None:
        return False
    dump = lambda t: json.dumps(t, sort_keys=True)  # noqa: E731
    if kind == "prefix":
        return dump(request_tools) == dump(tools) and request_system is not None and request_system == system
    return bool(head_tools) and dump(list(request_tools)[:head_tools]) == dump(list(tools)[:head_tools])


# --- The states this account saw saved ---------------------------------------------------------------------------
# llama-server answers 400 to a restore of a file that does not exist ("Unable to restore slot, no available space in
# KV cache or invalid slot save file", ERROR_TYPE_INVALID_REQUEST) and empties the slot. The saved states live in
# the model's service folder (/var/cache/private, which the chat cannot list), so the chat keeps its own record of
# what it saved or restored (warm-saved.json: {file: tokens}) and asks only for those. Without a record (the first
# start of v0.73.0: states saved by v0.72.0 may be there) every state is tried once.

SAVED_KEEP = 16


def load_saved():
    """{file name: tokens} this account saw saved or restored, or None when there is no record yet."""
    rec = _load_json(read_state("warm-saved.json"))
    return None if rec is None else {k: v for k, v in rec.items() if isinstance(v, int)}


def may_restore(rec, name):
    """rec: the record as it was when this start began (load_saved): None, no record yet, tries every state."""
    return bool(name) and (rec is None or name in rec)


def remember_saved(rec, name, tokens):
    """rec with name saved with that many tokens (the newest SAVED_KEEP kept), written. Returns the new record."""
    rec = dict(rec or {})
    rec.pop(name, None)
    rec[name] = int(tokens)
    rec = dict(list(rec.items())[-SAVED_KEEP:])
    _save_json(read_state("warm-saved.json"), rec)
    return rec


def forget_saved(rec, name):
    """rec without name (gone: llama-server said so), written; a record is made if there was none."""
    rec = {k: v for k, v in (rec or {}).items() if k != name}
    _save_json(read_state("warm-saved.json"), rec)
    return rec


# What the read-ahead learnt about this computer (warm-notes.json): saving refused (the guard's 403 with more than one
# person, a full disk), and a head whose save failed. Kept until the boot changes (the condition may have changed).

def boot_id(path="/proc/sys/kernel/random/boot_id"):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def load_notes(boot=None):
    """The notes of this boot ({} after a new boot)."""
    rec = _load_json(read_state("warm-notes.json")) or {}
    return rec if rec.get("boot") == (boot_id() if boot is None else boot) else {}


def note(key, value, boot=None):
    """Sets (value None: clears) one note of this boot. Returns the notes."""
    rec = load_notes(boot)
    rec["boot"] = boot_id() if boot is None else boot
    if value is None:
        rec.pop(key, None)
    else:
        rec[key] = value
    _save_json(read_state("warm-notes.json"), rec)
    return rec


def save_refused(notes, one_person=True):
    """Why nothing can be saved here (the read-ahead then gets SHORT_LIMIT), or None."""
    if not one_person:
        return "more than one person on this computer"
    if notes.get("save_refused"):
        return f"saving refused this boot ({notes['save_refused']})"
    return None


def slot_name(model, size, build, prefix, uid=None, kind="prefix"):
    """The saved state's file name: whose it is (the account's uid: several people may share the computer one day,
    and each keeps their own newest states, osyr-llama), then a hash of the model file (name and size), the llama.cpp
    build and the prompt. llama-server takes a bare file name in one folder (--slot-save-path), so the uid is in the
    name, not a folder of its own. kind "head": the prompt's head (head_text), kept, pruned and carried apart from the
    whole prefixes (osyr-llama, image.carry_llama_slot)."""
    key = "\0".join((model or "", str(size or ""), build or "", prefix))
    uid = os.getuid() if uid is None else int(uid)
    return f"{'head' if kind == 'head' else 'prefix'}-u{uid}-" + hashlib.sha256(key.encode()).hexdigest()[:16] + ".bin"


# --- The start of the prompt, saved in two pieces ----------------------------------------------------------------
#
# The local 4B's memory is partly recurrent (llama.cpp's llama_memory_recurrent): llama-server cannot take back part
# of what it read, only go back to a "context checkpoint", which it makes at the end of each request's prompt (8 at
# most, the oldest dropped first). A request whose prompt differs from the last one before the oldest checkpoint is
# read again from its first token. Seen on the i5-1035G1 laptop on 22 Dec 2026: an application opened under the
# "named" form puts its tools in the place of its use_ tool, inside the tool list at the very start of the prompt
# (Qwen3.5's template writes the tools first); the next request had only its first 2,615 tokens in common with the
# 8,045 read, and its ~10,000 tokens were read from zero (about 10 minutes at full CPU).
#
# So two states of the chat's fixed prompt are saved (osyr-chat warm_prefix): "head", the tokens before the first
# use_ tool (template, the osyr tool: ~2,450 tokens), which no opened application changes, and "prefix", the whole
# fixed prompt, as before. Before a request whose start changed (the tools, the system prompt, or the first
# message: older turns dropped, a new conversation), the chat restores the longest saved state that is still the
# start of the new prompt (restore_choice); llama-server then reads from there, not from zero. A wrong choice costs
# speed only, never the answer: llama-server compares the tokens itself and reads from the first one that differs.

# llama-server's context checkpoints per slot (its default, --ctx-checkpoints) and how near the end of the system
# message a change must be for one of them to come before it (restore_choice)
CHECKPOINTS = 8
NEAR_END = 2000


def first_stub(tools, stubs):
    """The index of the first tool whose place can change (an application's use_ tool, replaced by its tools when it
    opens), or None when there is none."""
    for i, t in enumerate(tools or ()):
        name = ((t or {}).get("function") or {}).get("name") if isinstance(t, dict) else None
        if name in stubs:
            return i
    return None


def head_text(prefix, tools, stubs):
    """The fixed prompt's text before the first use_ tool's line (the head), or None if it cannot be told safely:
    no use_ tool, its name not found once in the text, or a head too short to be worth a saved state."""
    i = first_stub(tools, stubs)
    if not i:
        return None
    mark = '"name": "' + tools[i]["function"]["name"] + '"'
    at = prefix.find(mark)
    if at < 0 or prefix.find(mark, at + 1) >= 0:
        return None
    cut = prefix.rfind("\n", 0, at)
    return prefix[:cut] if cut >= 200 else None


def common_tokens(a, b):
    """How many leading tokens two token lists share (the head is read as the full prefix's first tokens: the text
    cut alone may end in a token that the full text joins with the next character)."""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def start_of(body):
    """What a request's prompt starts with, to compare with the next one: its tools, its system message and the first
    message after it (JSON text: compared, never kept anywhere but in memory)."""
    import json
    msgs = body.get("messages") or []
    system = msgs[0].get("content") if msgs and msgs[0].get("role") == "system" else None
    first = msgs[1] if msgs and msgs[0].get("role") == "system" and len(msgs) > 1 else (msgs[0] if msgs else None)
    return {"tools": json.dumps(body.get("tools") or [], sort_keys=True),
            "system": system if isinstance(system, str) else json.dumps(system, sort_keys=True),
            "first": json.dumps(first, sort_keys=True)}


def changed(last, now):
    """Where the new request's start differs from the last one's: "tools", "system", "first" or None (the same
    start: llama-server's own cache and checkpoints do better than any saved state). last None: nothing sent yet
    (then only a saved state can be behind, and the start is compared with it by restore_choice). A last "first" of
    None is not compared (the chat's first request after the read-ahead)."""
    if last is None:
        return "tools"
    for k in ("tools", "system"):
        if last.get(k) != now.get(k):
            return k
    if last.get("first") is not None and last.get("first") != now.get("first"):
        return "first"
    return None


def restore_choice(last, now, saved):
    """The saved state to restore before a request, or None. saved: what warm_prefix left
    {"prefix": file or None, "head": file or None, "tools": [...], "system": str, "head_tools": n, "requests": requests
    since the warm-up or the last restore}, files known to exist; now and last: start_of().
    The whole prefix when this request's tools and system message are the saved prompt's, else the head when its
    first head_tools tools are the saved ones (an opened application changes only what comes after), else None."""
    import json
    what = changed(last, now)
    if not saved or what is None:
        return None
    if what == "system" and last and saved.get("requests", 0) < CHECKPOINTS:
        # Only the system message changed (its end holds the memory notes): llama-server keeps a checkpoint at the end
        # of each request's prompt but its last batch (n_batch, 512 tokens here), the last few still there. A change
        # in the last NEAR_END characters is behind one of them: better than the head, so nothing is restored.
        a, b = last.get("system") or "", now.get("system") or ""
        if len(os.path.commonprefix([a, b])) >= len(a) - NEAR_END:
            return None
    tools = json.loads(now["tools"])
    if (saved.get("prefix") and now["tools"] == json.dumps(saved.get("tools") or [], sort_keys=True)
            and now["system"] == saved.get("system")):
        return saved["prefix"]
    n = saved.get("head_tools") or 0
    if saved.get("head") and n and json.dumps(tools[:n], sort_keys=True) == json.dumps((saved.get("tools") or [])[:n],
                                                                                    sort_keys=True):
        return saved["head"]
    return None
