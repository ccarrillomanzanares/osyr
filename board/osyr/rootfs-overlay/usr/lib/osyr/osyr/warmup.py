"""The local model's fixed prompt read ahead (osyr-chat's warm_prefix), and the wait for a remote provider at start.

Seen on the owner's laptop on 10 Dec 2026 (AMD A8, 1.4 tokens/s reading after a resume): the chat opened at boot
before the wifi was up, found its remote provider (the VPS's 35B) unreachable, fell back to the local model and
started reading its 4,758-token fixed prompt with a 300 s limit. That needs ~24 min there: the chat gave up at
300 s, but llama-server only stops between batches and burnt all four cores for ~10 more minutes. Nothing was
saved, and the saved state lives in the root slot, so every image update started again from nothing.

What is decided here (pure functions; osyr-chat does the requests and traces each decision in chat.log):

- wait_remote: at start, a remote provider that does not answer while the computer has just booted (the network
  is still coming up) is asked again every few seconds for up to REMOTE_WAIT seconds before falling back.
- A fallback to the local model never reads the fixed prompt ahead (osyr-chat: warmer); the first message to the
  local model reads it, as any message would.
- plan: the read-ahead is skipped when the measured reading speed (osyr ai advise, ai-speed.json) says it cannot
  finish within its limit; a request that will be cancelled is never started.
- slot_name: the saved state's file name is a hash of the model file (name and size), the llama.cpp build and the
  prompt itself, so a state from another model, another llama.cpp or another prompt is never restored.
- The saved state is carried to the new system on an image update (osyr/image.py, migrate: SLOTS_DIR).
"""
import hashlib
import os
import time

# How long the chat waits at start for a remote provider that does not answer yet, and how often it asks
REMOTE_WAIT = int(os.environ.get("OSYR_REMOTE_WAIT") or 120)
REMOTE_EVERY = 5
# The wait is only for a computer that has just started (its network is still coming up): seconds since boot
BOOT_WINDOW = 600
# The read-ahead's limit, and the margin over the time the measured speed predicts
WARM_LIMIT = 300
MARGIN = 1.25
# The saved states of the local model's fixed prompt, relative to a system's root (osyr-llama's CacheDirectory
# with DynamicUser=yes lives in /var/cache/private; /var/cache/osyr-llama is a link to it)
SLOTS_DIR = "var/cache/private/osyr-llama/slots"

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


def uptime(proc="/proc"):
    """Seconds since boot, or None if it cannot be read."""
    try:
        with open(os.path.join(proc, "uptime")) as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def network_starting(up=None):
    """True while the computer has just started (the wifi of the A8 laptop took ~4.5 min to connect)."""
    up = uptime() if up is None else up
    return up is not None and up < BOOT_WINDOW


def wait_remote(check, wait=None, every=None, sleep=time.sleep, clock=time.monotonic):
    """Asks check() -> (ok, error) again every `every` seconds for up to `wait` seconds.
    Returns (ok, error, tries, seconds). A KeyboardInterrupt (Ctrl+C) ends the wait: (False, 'stopped by the user')."""
    wait = REMOTE_WAIT if wait is None else wait
    every = REMOTE_EVERY if every is None else every
    t0, tries, err = clock(), 0, None
    try:
        while True:
            ok, err = check()
            tries += 1
            if ok:
                return True, None, tries, round(clock() - t0, 1)
            left = wait - (clock() - t0)
            if left <= 0:
                return False, err, tries, round(clock() - t0, 1)
            sleep(min(every, left))
    except KeyboardInterrupt:
        return False, "stopped by the user", tries, round(clock() - t0, 1)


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


def slot_name(model, size, build, prefix):
    """The saved state's file name: the model file (name and size), the llama.cpp build and the prompt."""
    key = "\0".join((model or "", str(size or ""), build or "", prefix))
    return "prefix-" + hashlib.sha256(key.encode()).hexdigest()[:16] + ".bin"


def newest_slot(root):
    """The most recently written saved state under a system's root (carried on an image update), or None."""
    folder = os.path.join(root, SLOTS_DIR)
    try:
        files = [os.path.join(folder, n) for n in os.listdir(folder) if n.startswith("prefix-") and n.endswith(".bin")]
    except OSError:
        return None
    files = [f for f in files if os.path.isfile(f) and not os.path.islink(f)]
    return max(files, key=os.path.getmtime) if files else None
