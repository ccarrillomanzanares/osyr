"""The local model's fixed prompt read ahead (osyr-chat's warm_prefix), and the wait for a remote provider at start.

Seen on the owner's laptop on 10 Dec 2026 (AMD A8, 1.4 tokens/s reading after a resume): the chat opened at boot
before the wifi was up, found its remote provider (the VPS's 35B) unreachable, fell back to the local model and
started reading its 4,758-token fixed prompt with a 300 s limit. That needs ~24 min there: the chat gave up at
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
- plan: the read-ahead is skipped when the measured reading speed (osyr ai advise, ai-speed.json) says it cannot
  finish within its limit; a request that will be cancelled is never started. usable_speed takes the measurement
  only for the same model, graphics card setting and threads, not older than SPEED_DAYS and not taken right
  after a resume (the A8 read at half speed then).
- slot_name: the saved state's file name is a hash of the model file (name and size), the llama.cpp build and the
  prompt itself, so a state from another model, another llama.cpp or another prompt is never restored.
- The saved state is carried to the new system on an image update (osyr/image.py, carry_llama_slot: SLOTS_DIR).
"""
import hashlib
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
# The read-ahead's limit, and the margin over the time the measured speed predicts
WARM_LIMIT = 300
MARGIN = 1.25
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


def since_resume(up, path=None):
    """Seconds since the last resume (the image's sleep hook writes the uptime then), or None if there was none."""
    try:
        with open(path or RESUMED) as f:
            at = float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return up - at if up is not None and 0 <= at <= up else None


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


def usable_speed(speed, model, setup=None, now=None):
    """The reading speed of ai-speed.json if it is this model's, with this setup, recent and not taken right after
    a resume: (tokens/s or None, why)."""
    if not speed or not speed.get("read_tps"):
        return None, "speed not measured"
    norm = lambda m: (m or "").lower().removesuffix(".gguf")  # noqa: E731
    if norm(speed.get("model")) != norm(model):
        return None, "speed measured with another model"
    if "setup" not in speed or speed["setup"] != (setup if setup is not None else llama_setup()):
        return None, "speed measured with another graphics card or threads setting"
    now = time.time() if now is None else now
    if not speed.get("when") or now - speed["when"] > SPEED_DAYS * 86400:
        return None, "speed measured too long ago"
    if speed.get("after_resume_s") is not None and speed["after_resume_s"] < SPEED_AFTER_RESUME:
        return None, "speed measured right after a resume"
    return speed["read_tps"], "measured"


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
