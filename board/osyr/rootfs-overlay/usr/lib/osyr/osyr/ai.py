"""osyr ai — AI model: the local one (llama-server) and external providers.

Providers are servers with an OpenAI-compatible API; Anthropic's is used through its own
Messages API instead, for prompt caching (claude.py, messages_api below). They are stored in
~/.config/osyr/ai.json (0600: it holds the keys). Each one's context size is
worked out when it is added:
  1. llama.cpp:   /props -> n_ctx (the server's real one)
  2. /v1/models:  context_length / max_model_len / max_input_tokens (Anthropic) / meta.n_ctx, if given
  3. Ollama (also Ollama Cloud): /api/show -> model_info.<arch>.context_length
  4. table of known models
  5. the user is asked (or --context N)
The chat trims the conversation to that context and, if the server still
rejects it as too long, trims and retries.
"""
import json
import os
import re
import secrets
import socket
import ssl
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from osyr import yesno

from . import llamaclient, ownfolders
from . import multiuser as mu
from .result import Result, fail

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                      "osyr", "ai.json")
# The local model, through the model guard's socket (osyr/llamaclient.py: importing it lets urllib reach the guard)
LOCAL = {"url": llamaclient.base("llama") + "/v1", "model": "local", "context": "auto", "local": True}
# Known contexts (tokens), by model name prefix
KNOWN_CONTEXT = [
    ("gpt-4.1", 1047576), ("gpt-4o", 128000), ("gpt-5", 400000), ("o3", 200000), ("o4", 200000),
    ("claude", 200000), ("gemini-2", 1048576), ("gemini-1.5", 1048576),
    ("deepseek", 128000), ("mistral-large", 128000), ("qwen3", 32768), ("llama-3", 128000),
]


def load():
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):   # (a file that parses but is not what osyr ai writes: nothing in it is used)
        cfg = {}
    cfg.setdefault("active", "local")
    cfg.setdefault("providers", {})
    return cfg


STALE_TMP = re.compile(r"^ai\.json\.[0-9a-f]{12}\.tmp$")


def _clean_stale_tmp(older_than=60):
    """Removes the temporary files an earlier save left behind when it was killed (they hold what ai.json holds,
    API keys included, 0600). Only a regular file or a link of this account's own, in CONFIG's folder, whose name is
    exactly the one save() makes, and not touched for a minute (another save may be running). Nothing is opened or
    followed: lstat and unlink act on the name itself, so a link is removed, never what it points to."""
    folder, base = os.path.dirname(CONFIG), os.path.basename(CONFIG)
    try:
        names = os.listdir(folder)
    except OSError:
        return
    now = time.time()
    for name in names:
        if not (name.startswith(base + ".") and STALE_TMP.match(name)):
            continue
        path = os.path.join(folder, name)
        try:
            st = os.lstat(path)
            if st.st_uid == os.geteuid() and not stat.S_ISDIR(st.st_mode) and now - st.st_mtime > older_than:
                os.unlink(path)
        except OSError:
            pass


def save(cfg):
    ownfolders.makedirs(os.path.dirname(CONFIG))
    _clean_stale_tmp()
    # (never through a link: a planted CONFIG.tmp is refused, and replacing a link in CONFIG's place replaces the
    # link itself, not what it points to)
    tmp = f"{CONFIG}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(cfg, f, indent=1)
        os.replace(tmp, CONFIG)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def provider(name=None):
    """The active provider (or the one asked for), with 'name'; local if it does not exist."""
    cfg = load()
    name = name or cfg["active"]
    p = cfg["providers"].get(name)
    if name == "local" or p is None:
        return dict(LOCAL, name="local")
    return dict(p, name=name, local=False)


# --- The name shown for the assistant (the bar, osyr-status; the chat's start screen, osyr/welcome.py) -------------

QUANT_TAG = re.compile(r"^(UD|GGUF|IQ\d\w*|Q\d(_\w+)*|BF16|F16|F32|A\d+(\.\d+)?B|\d{5}|of)$", re.I)


def short_model(model):
    """A readable short name for a model file name: 'Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf' -> 'Qwen4 35B'.
    Drops the folder, .gguf, the shard numbers, the quantisation (UD, Q4_K_M, F16...), -GGUF and the active-expert
    suffix (A3B), and keeps family, version and size. Names that are not a model file (an API model such as
    'claude-sonnet-5-5') are returned as they are."""
    name = (model or "").rsplit("/", 1)[-1]
    parts = name.split("-")
    gguf = name.lower().endswith(".gguf")
    if gguf:
        parts = name[:-5].split("-")
    if not gguf and not any(QUANT_TAG.match(x) for x in parts[1:]):
        return name
    keep = [x for x in parts if not QUANT_TAG.match(x)]
    return " ".join(keep) or name


def remote_label(p):
    """The provider and its model, 'CLAUDE SONNET-5-5': the model without its folder
    ('qwen/qwen3.6-35b' -> 'qwen3.6-35b') and without the provider's name repeated in front,
    cut so the bar still fits a small screen."""
    name = (p.get("name") or "").upper()
    model = short_model(p.get("model") or "").upper()
    if model.startswith(name) and model[len(name):len(name) + 1] in ("-", "_", ":", " "):
        model = model[len(name) + 1:]
    if not model or model == name:
        return name
    return f"{name} {model[:24]}"


def local_label():
    """The local model's short name ('Qwen3.5 4B'), from what osyr-llama is told to load (llama.conf's MODEL, else
    the image's own model): a file read, never a question to the server. '' when nothing says."""
    from . import models as local_models
    model = local_models.conf_values()["MODEL"] or local_models.image_models()[0]
    return short_model(os.path.basename(model)) if model else ""


def assistant_label(p):
    """The one name of the assistant that answers, for every place that shows it (the bar, the chat's footer and
    its THIS COMPUTER card): a remote provider's remote_label, else the local model's short name."""
    return local_label() if p.get("local", True) else remote_label(p)


# --- The assistant's status dot: one rule for the bar (osyr-status) and the chat's footer (osyr/welcome.py) ------

def local_only(p=None):
    """True when nothing is set up to send a conversation out: the active provider is the local model and there is no
    second provider (osyr ai second; second() also counts the only outside provider configured). Reads the config
    only. The chat's strictly_local() adds that it is not on a fallback; the dot and every "stays on this computer"
    sentence need this, so they cannot disagree."""
    p = p or provider()
    return bool(p["local"]) and second() is None   # (no default: a provider without the key is not called local)


def dot_tone(kind, up=True, local_only=True):
    """'good' (green), 'warn' (amber) or 'bad' (red) for the assistant's state, the same everywhere it is drawn.
    kind: 'ready' (the local model answers; green only when local_only(): nothing is set up to send a conversation
    out, else amber: a second, outside provider can take a task), 'loading' (it is starting), 'off' (it is not
    running) or 'remote' (an outside provider: conversations are sent to a server; amber while it answers, red when
    it does not; up None = not asked, as on the start screen, which makes no network call)."""
    if kind == "remote":
        return "bad" if up is False else "warn"
    if kind == "ready":
        return "good" if local_only else "warn"
    return {"loading": "warn", "off": "bad"}[kind]


def second(cfg=None):
    """The second model: the provider the local model hands a task to when the task is
    beyond it (the ask_server tool of the chat). The one chosen with 'osyr ai second';
    otherwise, the only provider there is. None if there is none, or it is 'off'."""
    cfg = cfg or load()
    name, remote = cfg.get("second"), cfg["providers"]
    if name == "off":
        return None
    if name not in remote:
        name = next(iter(remote)) if len(remote) == 1 else None
    return dict(remote[name], name=name, local=False) if name else None


def second_cmd(args):
    cfg = load()
    if args.name:
        if args.name != "off" and args.name not in cfg["providers"]:
            return unknown_provider(args.name)
        cfg["second"] = args.name
        save(cfg)
    p = second(cfg)
    data = {"second": p["name"] if p else None, "url": p["url"] if p else None}
    return Result(True, "OK", data, text=(f'Tasks beyond the local model can be handed to {p["name"]} ({p["url"]}); '
                                           "the assistant asks first." if p else
                                           "No second model: the local model does everything itself. "
                                           "Add one with /pair in the chat."))


# --- The temperature of the chat's answers (osyr ai temperature) -----------------------------------------------
TEMPERATURE_ENV = "OSYR_TEMPERATURE"   # wins over the saved value (the benchmark and the tests set it)
TEMPERATURE_DEFAULT = 0.0              # the best measured (docs/TRAINING-LOG.md, 12 Dec 2026, section 2)
TEMPERATURE_MAX = 2.0


def parse_temperature(text):
    """A number from 0 to 2 ('0,3' is 0.3: people type commas), or None. No underscores ('0.0_5' is not a number
    anyone typed), and -0 is 0."""
    t = str(text).strip().replace(",", ".")
    if "_" in t:
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v + 0.0 if 0 <= v <= TEMPERATURE_MAX else None  # (NaN and infinity never pass; -0.0 + 0.0 is 0.0)


def _file_config():
    """(the content of ai.json as a dict, None) or (None, why it cannot be used). Missing is an empty one."""
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError):
        return None, "ai.json cannot be read"
    return (cfg, None) if isinstance(cfg, dict) else (None, "ai.json is not what osyr ai writes")


def _saved(cfg):
    """The saved temperature of a config: a float, or None (none saved, or not a number from 0 to 2)."""
    v = (cfg or {}).get("temperature")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return parse_temperature(v)


def temperature_setting(env=None):
    """(value, source, problem) for the chat: the environment variable (a bad one raises ValueError, as it always
    did), then the value saved with 'osyr ai temperature', then 0. A saved value that is not a number from 0 to 2,
    or an ai.json that cannot be read, is ignored: the default and the problem (a sentence) come back, for the
    chat to say and trace. Never raises for the file."""
    env = os.environ if env is None else env
    if env.get(TEMPERATURE_ENV):
        return float(env[TEMPERATURE_ENV]), "environment", None
    cfg, why = _file_config()
    if cfg is None:
        return TEMPERATURE_DEFAULT, "default", f"{why}; using the temperature {TEMPERATURE_DEFAULT:g}"
    if "temperature" not in cfg:
        return TEMPERATURE_DEFAULT, "default", None
    v = _saved(cfg)
    if v is None:
        return TEMPERATURE_DEFAULT, "default", ("the saved temperature in ai.json is not a number from 0 to 2; "
                                                f"using {TEMPERATURE_DEFAULT:g} (osyr ai temperature default removes it)")
    return v, "saved", None


def temperature_cmd(args):
    try:
        v, source, problem = temperature_setting()
    except ValueError:
        return fail("AI_TEMPERATURE_ENV", f"Unset {TEMPERATURE_ENV} or give it a number from 0 to 2",
                    {"variable": TEMPERATURE_ENV})
    cfg, why = _file_config()
    if args.value is not None:
        if source == "environment":
            problem = None   # (the variable still wins: the value is saved anyway, and the answer says so below)
        word = args.value.strip().lower()
        if word == "default":
            new = None
        else:
            new = parse_temperature(word)
            if new is None:
                return fail("AI_TEMPERATURE_RANGE", "Give a number from 0 to 2 (0 = always the same answer; "
                            "0.7 = more varied), or 'default'", {"value": args.value[:40]})
        if cfg is None:
            # (saving would write the file again without what could not be read: the providers and their keys)
            return fail("AI_CONFIG_UNREADABLE", "Fix or remove ~/.config/osyr/ai.json first", {})
        cfg = load()
        if new is None:
            cfg.pop("temperature", None)
        else:
            cfg["temperature"] = new
        try:
            save(cfg)
        except OSError as e:
            return fail("AI_CONFIG_NOT_SAVED", "Check the free space and the folder ~/.config/osyr", {"error": str(e)})
        v, source, problem = temperature_setting()
        later = "It takes effect the next time the chat is opened (/new does not re-read it)."
        if source == "environment":
            later = f"Saved, but {TEMPERATURE_ENV} is set and wins: unset it for the saved value to count."
        what = "Back to the default" if new is None else "Saved"
        return Result(True, "OK", {"temperature": v, "source": source, "saved": new},
                      text=f"{what}: temperature {v:g} ({source}). {later}")
    where = {"environment": f"from {TEMPERATURE_ENV}", "saved": "saved with osyr ai temperature",
             "default": "the default"}[source]
    text = f"Temperature {v:g}, {where}. Local model and OpenAI-compatible providers only; Anthropic's are never sent one."
    saved = _saved(cfg)
    if source == "environment" and saved is not None:
        text += f"\nSaved value: {saved:g} (not used while {TEMPERATURE_ENV} is set)."
    if problem:
        text += "\n" + problem
    return Result(True, "OK", {"temperature": v, "source": source, "saved": saved} | ({"warning": problem} if problem else {}),
                  text=text)


# Cloudflare (in front of ccmai.org and many providers) answers 403 to
# Python's default user agent ("Python-urllib"): identify as OSYR
USER_AGENT = "OSYR/1.0"


# Anthropic's API answers chat/completions in the OpenAI way, but its /v1/models is its own:
# without "anthropic-version" it answers 400, and its keys go in "x-api-key". Both headers are
# accepted on every endpoint there, so they are always sent to it (1 Dec 2026: pairing Claude
# failed with HTTP 400 on the first /models).
ANTHROPIC_HOSTS = ("api.anthropic.com",)
ANTHROPIC_VERSION = "2023-06-01"


API_KINDS = ("anthropic", "openai")   # a provider's optional "api" field (is_anthropic, messages_api)


def send_notice(p):
    """What `osyr ai use` (and the installer, carrying a USB's providers) says before conversations leave the computer."""
    return f'Your conversations will be sent to {p["url"]} ({p.get("model") or "remote model"}).'


def is_anthropic(p):
    """Anthropic's API: by its host, or "api": "anthropic" in the provider (the tests' stand-in)."""
    return (p.get("api") == "anthropic"
            or (urllib.parse.urlsplit(p.get("url") or "").hostname or "") in ANTHROPIC_HOSTS)


def messages_api(p):
    """Whether the chat talks to the provider through Anthropic's own Messages API (claude.py:
    prompt caching) rather than its OpenAI-compatible layer. "api": "openai" in the provider
    (ai.json) goes back to the OpenAI-compatible layer."""
    return is_anthropic(p) and p.get("api") != "openai"


def headers(p, kind=None):
    """The request headers for provider p. kind ("chat" or "side"): which slot of the local model the request is for,
    told to the model guard (X-OSYR-Slot); only for the local provider, and without it the guard takes "side"."""
    h = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if kind and p.get("local"):
        h[mu.SLOT_HEADER] = kind if kind in mu.SLOTS else mu.SLOT_DEFAULT
    if is_anthropic(p):
        h["anthropic-version"] = ANTHROPIC_VERSION
        if p.get("api_key"):
            h["x-api-key"] = p["api_key"]
        return h
    if p.get("api_key"):
        hdr = p.get("key_header") or "Authorization"
        h[hdr] = ("Bearer " + p["api_key"]) if hdr.lower() == "authorization" else p["api_key"]
    return h


def server_root(url):
    """http://host:port/v1 -> http://host:port (where llama.cpp serves /props)."""
    u = url.rstrip("/")
    return u[:-3] if u.endswith("/v1") else u


def ssl_context(p):
    if not p.get("insecure"):
        return None
    ctx = ssl.create_default_context()  # self-signed certificate (e.g. a home server)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def get_json(url, p, timeout=10):
    req = urllib.request.Request(url, headers=headers(p))
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context(p)) as r:
        return json.load(r)


# llama.cpp only gives the training context in /v1/models (meta.n_ctx_train), not the
# server's real one (-c). Behind a proxy that only exposes /v1 (/props unreachable) it is
# all there is, and it is usually much larger: it is not trusted, the user is asked.
TRAINING = "server /models (training context)"


def detect_context(p):
    """(context, where it came from) or (None, reason). If it is TRAINING, it is only the model's maximum."""
    try:
        props = get_json(server_root(p["url"]) + "/props", p)
        n = (props.get("default_generation_settings") or {}).get("n_ctx") or props.get("n_ctx")
        if n:
            return int(n), "server /props"
    except (urllib.error.URLError, OSError, ValueError):
        pass
    try:
        models = get_json(p["url"].rstrip("/") + "/models", p).get("data", [])
        for m in models:
            if p.get("model") in (None, "", m.get("id")) or len(models) == 1:
                for k in ("context_length", "max_model_len", "context_window", "max_input_tokens"):
                    if m.get(k):
                        return int(m[k]), "server /models"
                meta = m.get("meta") or {}
                if meta.get("n_ctx_train"):
                    return int(meta["n_ctx_train"]), TRAINING
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        pass
    if p.get("model"):
        try:
            req = urllib.request.Request(server_root(p["url"]) + "/api/show", headers=headers(p),
                                         data=json.dumps({"model": p["model"]}).encode())
            with urllib.request.urlopen(req, timeout=10, context=ssl_context(p)) as r:
                info = json.load(r).get("model_info") or {}
            n = next((v for k, v in info.items() if k.endswith(".context_length")), None)
            if n:
                return int(n), "server /api/show (Ollama)"
        except (urllib.error.URLError, OSError, ValueError, AttributeError):
            pass
    model = (p.get("model") or "").lower()
    for prefix, n in KNOWN_CONTEXT:
        if model.startswith(prefix):
            return n, "known model table"
    return None, "unknown"


def is_llama_cpp(p):
    """Whether the provider is a llama.cpp server (OSYR's own kind, e.g. the user's 35B):
    it takes the chat's request not to reason, which a strict API would reject."""
    return llama_cpp_probe(p) is True


def llama_cpp_probe(p):
    """is_llama_cpp, with None when the server could not be asked (offline, a timeout, a broken answer): a caller
    that keeps the answer for the session asks again later instead of keeping a failure as a "no"."""
    if p.get("local"):
        return True
    try:
        models = get_json(p["url"].rstrip("/") + "/models", p, timeout=5).get("data", [])
        return any(isinstance(m.get("meta"), dict) and "n_ctx_train" in m["meta"] for m in models)
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return None


def context_of(p):
    """The provider's context in tokens (for the local one, the server is asked)."""
    if p.get("context") not in (None, "auto"):
        # a server that says its own size (llama.cpp's /props) is believed over the number written when
        # it was paired: the VPS's 35B went from 32,768 to 65,536 and the chat kept trimming at 32,768
        if not p.get("local"):
            try:  # (only /props, and briefly: offline, the chat must not wait at the start)
                props = get_json(server_root(p["url"]) + "/props", p, timeout=3)
                n = (props.get("default_generation_settings") or {}).get("n_ctx") or props.get("n_ctx")
                if n:
                    return int(n)
            except (urllib.error.URLError, OSError, ValueError, AttributeError):
                pass
        return int(p["context"])
    n, _ = detect_context(p)
    return n or 16384


def reachable(p):
    ok, err, _ = probe(p)
    return ok, err


def probe(p, timeout=5):
    """(ok, error, kind): kind 'network' when the server could not be reached (no route, no name, no answer in
    time: worth asking again while the network comes up), 'refused' when it answered no (HTTP 401, 403, 404, 5xx,
    a certificate that does not hold, an answer that is not JSON: asking again would not help)."""
    d = probe_detail(p, timeout)
    return d["ok"], d["error"], d["wire"]


# What went wrong, in the person's words, by kind of failure (probe_detail's "kind"): what to check. One line
# each: the chat's model reads them as hints.
URL_FORM = "https://host[:port]/v1"
ADVICE = {
    "key": "The server did not accept the key: is it the current one, whole, with no spaces?",
    "not-found": "Nothing is at that address: check it (most servers' address ends in /v1).",
    "forbidden": "The server (or the service in front of it) refused: check the address, or it may refuse this computer.",
    "address": "The server did not take the request: check the address (most servers' address ends in /v1).",
    "name": "The server's name was not found: check how the address is written.",
    "network": "The server did not answer: check the Internet connection and the port in the address.",
    "certificate": "The server's certificate is not valid (an expired or self-made one?).",
    "server": "The server has a fault of its own: try again later.",
    "answer": "That address answers, but not like an AI server: check it (most servers' address ends in /v1).",
}
KEY_HEADERS = ("Authorization", "X-API-Key", "api-key")  # the ways servers take a key (the pairing page offers these)


def probe_detail(p, timeout=5):
    """probe, in full: {"ok", "error", "wire" (probe's kind), "status" (the HTTP code or None), "kind" (a key of
    ADVICE, None when it works), "reason" (a short fixed word for tools.log: "HTTP 401", "network", "name",
    "certificate", "answer")}. One request."""
    out = {"ok": False, "error": None, "wire": "refused", "status": None, "kind": None, "reason": None}
    try:
        get_json(p["url"].rstrip("/") + "/models", p, timeout=timeout)
        return out | {"ok": True, "wire": None}
    except urllib.error.HTTPError as e:
        # (as before: 'osyr ai status' reads "HTTP 503" as loading)
        kind = {401: "key", 403: "forbidden", 404: "not-found"}.get(e.code, "server" if e.code >= 500 else "address")
        return out | {"error": f"HTTP {e.code}", "status": e.code, "kind": kind, "reason": f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLError):
            return out | {"error": str(reason), "kind": "certificate", "reason": "certificate"}
        name = isinstance(reason, socket.gaierror)
        return out | {"error": str(reason), "wire": "network", "kind": "name" if name else "network",
                      "reason": "name" if name else "network"}
    except ValueError as e:
        return out | {"error": f"not an API answer ({e})"[:200], "kind": "answer", "reason": "answer"}
    except OSError as e:
        return out | {"error": str(e), "wire": "network", "kind": "network", "reason": "network"}


def url_problem(url):
    """None when the address has the shape https://host[:port]/v1 (http too; the path is free), else what is wrong,
    in a sentence. Nothing is corrected: the person is told. The same rule is in scripts/pair.html."""
    u = (url or "").strip()
    if not u:
        return "The address is empty."
    if any(c.isspace() or not c.isprintable() for c in u):
        return "The address has a space in it."
    m = re.fullmatch(r"(?i)(https?)://([^/?#]*)([/?#].*)?", u)
    if not m:
        return "The address must start with https:// (or http://)."
    auth = m.group(2)
    if "@" in auth:
        return "The address must not hold a user name or key before the server's name; the key is asked apart."
    hp = re.fullmatch(r"(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9][A-Za-z0-9._-]*)(?::(.*))?", auth)
    if not hp:
        return "The address has no valid server name after https://."
    port = hp.group(2)
    if port is not None:
        if port == "":
            return ("The port is empty: there is a ':' with no number after it (the port goes right after the "
                    "colon, with no slash).")
        if not port.isascii() or not port.isdigit() or not 0 < int(port) < 65536:
            return "The port must be a number from 1 to 65535."
    return None


def bad_url(url):
    """The failure for an address with the wrong shape (None when it is fine). Its text says what is wrong."""
    why = url_problem(url)
    if why is None:
        return None
    r = fail("AI_BAD_URL", f"Type it again as {URL_FORM}, for example https://example.com:8443/v1.",
             {"why": why, "expected": URL_FORM, "kind": "bad-url"},
             text=f"{why} Expected form: {URL_FORM}")
    r.trace = "reason=bad url"
    return r


def connect(p, timeout=5):
    """Reach provider p, working out what the server wants. probe_detail's answer of the last try plus "p" (p, with the
    address or the key header that worked), "notes" (what was changed, in words) and "requests". At most 4 requests:
    the first; on 404 without /v1 one with /v1 added; on 401 or 403 when a key was given one with each other way of
    sending it. The key goes only to the address the person gave (or that address with /v1 added), in a header.
    Anthropic and the local model are asked once."""
    q = dict(p)
    notes, n = [], 1
    d = probe_detail(q, timeout)
    if d["ok"] or q.get("local") or is_anthropic(q):
        return d | {"p": q, "notes": notes, "requests": n}
    if d["status"] == 404 and not q["url"].rstrip("/").endswith("/v1"):
        t = dict(q, url=q["url"].rstrip("/") + "/v1")
        n += 1
        d2 = probe_detail(t, timeout)
        if d2["ok"] or d2["status"] in (401, 403):  # the address was the problem (a key problem may follow)
            q, d = t, d2
            notes.append("the server's address ends in /v1: added it")
    if not d["ok"] and d["status"] in (401, 403) and q.get("api_key"):
        cur = q.get("key_header") or "Authorization"
        for h in KEY_HEADERS:
            if h.lower() == cur.lower():
                continue
            t = dict(q, key_header=h)
            n += 1
            d2 = probe_detail(t, timeout)
            if d2["ok"]:
                q, d = t, d2
                notes.append(f"the server takes the key in {h}")
                break
    return d | {"p": q, "notes": notes, "requests": n}


def unreachable(url, d, lead):
    """The failure of connect()'s last try d: the old code AI_UNREACHABLE, the kind and status in data, advice in
    the hint, and the reason for tools.log (never the key, the address or a header)."""
    kind = d.get("kind") or "network"
    advice = ADVICE.get(kind, ADVICE["address"])
    r = fail("AI_UNREACHABLE", advice, {"url": url, "error": d.get("error"), "status": d.get("status"), "kind": kind},
             text=f'{lead} {url}: {d.get("error")}\n{advice}')
    r.trace = f'reason={d.get("reason") or "network"} requests={d.get("requests", 1)}'
    return r


def unknown_provider(name, cfg=None):
    """AI_UNKNOWN_PROVIDER, saying which providers this computer has and how to add one (short: the model reads it)."""
    have = ["local"] + sorted((cfg or load())["providers"])
    shown = ", ".join(have[:8]) + (f" and {len(have) - 8} more" if len(have) > 8 else "")
    return fail("AI_UNKNOWN_PROVIDER",
                f"Providers on this computer: {shown}. To add one: osyr ai pair (or /pair in the chat).",
                {"name": name, "providers": have}, text=f'There is no provider called "{name}" on this computer.')


def model_ids(p):
    """Models offered by the server (empty list if it does not say)."""
    try:
        data = get_json(p["url"].rstrip("/") + "/models", p).get("data", [])
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return []
    return sorted({m.get("id") for m in data if isinstance(m, dict) and m.get("id")})


def local_model_name(p, timeout=3):
    """The model the local server has loaded ("Qwen3.5-4B-Q4_K_M"), or None if it does not answer.
    Requests name it "local" whatever it is; this is the name to show."""
    try:
        data = get_json(p["url"].rstrip("/") + "/models", p, timeout=timeout).get("data", [])
        name = os.path.basename(str(data[0].get("id") or ""))
    except (urllib.error.URLError, OSError, ValueError, AttributeError, IndexError):
        return None
    return (name[:-5] if name.lower().endswith(".gguf") else name) or None


# --- commands ------------------------------------------------------------------------

def local_up():
    """True when the local model is loaded and answering now, asked in a way that never loads it and never keeps it
    loaded (the guard answers a poll of /health from what runs: 502 when the model is not running). False when it is
    not, or when it cannot be asked (tests, an image from before: no guard behind)."""
    try:
        with llamaclient.urlopen(llamaclient.base("llama") + "/health", timeout=2, poll=True) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def public(p, ask_model=None):
    """What is shown of a provider: never its key; for the local one, the model really loaded. Asking the local model
    its name loads it (22 Dec 2026: `osyr ai list` woke the 5 GB model on a computer using a remote provider), so it is
    asked only when the person is using it (it is the active provider) or when it is loaded already; otherwise the
    configured name is shown. ask_model: True or False to decide it here."""
    d = {k: v for k, v in p.items() if k != "api_key"} | {"api_key": bool(p.get("api_key"))}
    if p.get("local"):
        if ask_model is None:
            ask_model = bool(provider().get("local")) or local_up()
        d["model"] = (local_model_name(p) if ask_model else None) or p.get("model")
    return d


def local_loading():
    """True when the local model is chosen and is not ready yet: it is not started at boot but on demand (osyr-llama-wake),
    so this asks for it (it stays 10 min) and looks, without waiting, whether it answers. False when it answers, or when
    there is no on-demand model here (tests, an image from before): the ordinary check then says what it says."""
    h = llamaclient.hold()
    if h is None:
        return False
    h.sock.close()   # (not released: it stays loaded for the idle time, as after any use)
    try:
        with llamaclient.urlopen(llamaclient.base("llama") + "/health", timeout=2, poll=True) as r:
            return r.status != 200
    except urllib.error.HTTPError:
        return True   # (502 not started yet, 503 loading)
    except OSError:
        return True


def status(args):
    p = provider()
    if p["local"] and local_loading():
        # (public(p) would ask the model its name, and so wait for it: while it loads that gave the configured name)
        data = {k: v for k, v in p.items() if k != "api_key"} | {"api_key": bool(p.get("api_key")),
                                                                 "reachable": False, "context": p.get("context")}
        text = (f'AI: {p["name"]} (on this computer), model {data.get("model")}, context {data["context"]} tokens')
        return Result(False, "AI_LOADING", data, "Wait a few seconds; the model is loading.",
                      text=text + "\nThe model is still loading.")
    ok, err = reachable(p)
    data = public(p) | {"reachable": ok, "context": context_of(p) if ok else p.get("context")}
    where = "on this computer" if p["local"] else f'remote: {p["url"]}'
    text = f'AI: {p["name"]} ({where}), model {data.get("model")}, context {data["context"]} tokens'
    if not ok and p["local"] and err == "HTTP 503":
        return Result(False, "AI_LOADING", data, "Wait a few seconds; the model is loading.",
                      text=text + "\nThe model is still loading.")
    if not ok:
        return Result(False, "AI_UNREACHABLE", data | {"error": err},
                      "Run: osyr ai use local" if not p["local"] else "Run: systemctl status osyr-llama",
                      text=text + f"\nNot reachable: {err}")
    return Result(True, "OK", data, text=text)


def list_providers(args):
    cfg = load()
    items = [public(provider("local"))] + [public(provider(n)) for n in sorted(cfg["providers"])]
    lines = [f'{"*" if i["name"] == cfg["active"] else " "} {i["name"]:<12} {i["url"]}  '
             f'model={i.get("model")} context={i.get("context")}' for i in items]
    return Result(True, "OK", {"active": cfg["active"], "providers": items}, text="\n".join(lines))


def add(args):
    if args.name == "local":
        return fail("AI_RESERVED_NAME", "Choose another name.", text='"local" is the built-in model.')
    refused = bad_url(args.url)
    if refused:
        return refused
    p = {"url": args.url.strip().rstrip("/"), "model": args.model or "", "key_header": args.key_header}
    if args.insecure:
        p["insecure"] = True
    key = args.api_key
    if getattr(args, "api_key_stdin", False):  # never on the command line
        key = sys.stdin.readline().strip() or None
    if key is None and not args.no_key:
        if args.json or not sys.stdin.isatty():
            return fail("AI_NEEDS_KEY", f"Run it in a terminal (it asks for the key), or use: osyr ai pair "
                        f"(or --no-key if {args.url} has none).",
                        text="The provider needs an API key.")
        import getpass  # (here, not at the top: the agent's core imports this module without a terminal)
        key = getpass.getpass("API key (empty for none): ").strip()
    if key:
        p["api_key"] = key

    d = connect(p)
    if not d["ok"]:
        return unreachable(p["url"], d, "Cannot reach")
    p, notes = d["p"], d["notes"]
    if not p["model"]:
        try:  # only one model on the server: use it
            models = get_json(p["url"] + "/models", p).get("data", [])
            if len(models) == 1:
                p["model"] = models[0].get("id", "")
        except (urllib.error.URLError, OSError, ValueError):
            pass

    source = "given"
    if args.context:
        p["context"] = args.context
    else:
        n, source = detect_context(p)
        if n is None or source == TRAINING:
            why = ("The server only reports the model's maximum context "
                   f"({n} tokens); its real limit is often lower."
                   if n else "The server does not report its context size.")
            if args.json or not sys.stdin.isatty():
                return fail("AI_NEEDS_CONTEXT", why + " Add --context <tokens>.",
                            {"url": p["url"], "model": p["model"], "model_max": n},
                            text="Unknown context size for this provider.")
            print(why + " Ask whoever runs the server (llama-server: the -c value).")
            while True:
                ans = yesno.typed("Context size of this model in tokens (e.g. 32768): ").strip()
                if ans.isdigit() and int(ans) >= 1024:
                    n, source = int(ans), "asked"
                    break
        p["context"] = n
    cfg = load()
    cfg["providers"][args.name] = p
    save(cfg)
    res = Result(True, "OK", public(dict(p, name=args.name)) | {"context_source": source, "fixed": notes},
                 f"Run: osyr ai use {args.name}",
                 text=f'Added "{args.name}": {p["url"]}, model {p["model"] or "?"}, '
                      f'context {p["context"]} tokens ({source}).' + "".join(f"\nNote: {n}." for n in notes))
    if notes:
        res.trace = "fixed=" + ",".join("key-header" if "key in" in n else "v1" for n in notes)
    return res


def models(args):
    p = provider(args.name)
    if args.name and args.name != "local" and args.name not in load()["providers"]:
        return unknown_provider(args.name)
    ids = model_ids(p)
    data = {"name": p["name"], "model": p.get("model"), "models": ids}
    if not ids:
        return Result(False, "AI_NO_MODEL_LIST", data, "Set one with: osyr ai use <provider> --model <id>",
                      text=f'{p["name"]} does not list its models.')
    lines = [f'{"*" if i == p.get("model") else " "} {i}' for i in ids]
    return Result(True, "OK", data, f'Run: osyr ai use {p["name"]} --model <id>', text="\n".join(lines))


def use(args):
    cfg = load()
    if args.name != "local" and args.name not in cfg["providers"]:
        return unknown_provider(args.name)
    if getattr(args, "model", None):
        if args.name == "local":
            return fail("AI_LOCAL_MODEL", "Run: osyr ai local list",
                        text="The local model is chosen with: osyr ai local use <small|large>")
        q = cfg["providers"][args.name]
        if q.get("model") != args.model:
            ids = model_ids(dict(q, name=args.name))
            if ids and args.model not in ids:
                return fail("AI_UNKNOWN_MODEL", f"Run: osyr ai models {args.name}",
                            {"model": args.model, "models": ids[:50]},
                            text=f'{args.name} has no model "{args.model}".')
            q["model"] = args.model
            n, source = detect_context(q)  # another model, maybe another context
            if n and source != TRAINING:
                q["context"] = n
            save(cfg)
    p = provider(args.name)
    if not p["local"] and cfg["active"] != args.name:
        # Data leaves the computer: explicit confirmation (contract: token)
        token = "send-" + args.name
        if args.confirm != token:
            msg = send_notice(p)
            if not args.json and sys.stdin.isatty() and args.confirm is None:
                print(msg)
                if not yesno.yes(yesno.typed("Continue? [y/N] ")):
                    return Result(True, "AI_CANCELLED", text="Still using " + cfg["active"] + ".")
            else:
                return Result(False, "CONFIRM_REQUIRED", {"name": args.name, "url": p["url"]},
                              f"Run: osyr ai use {args.name} --confirm {token}", confirm=token,
                              text=msg)
    cfg["active"] = args.name
    save(cfg)
    return Result(True, "OK", public(p), "The OSYR chat switches to it by itself.",
                  text=f'Using "{args.name}".')


def remove(args):
    cfg = load()
    if args.name not in cfg["providers"]:
        return unknown_provider(args.name)
    del cfg["providers"][args.name]
    if cfg["active"] == args.name:
        cfg["active"] = "local"
    save(cfg)
    return Result(True, "OK", {"removed": args.name, "active": cfg["active"]},
                  text=f'Removed "{args.name}" (and its API key). Using "{cfg["active"]}".')


NAME_MAX = 24


def simple_name(name):
    """A provider's name: letters, digits, '-' and '_' only, at most NAME_MAX characters."""
    return (isinstance(name, str) and 0 < len(name) <= NAME_MAX
            and all(c.isascii() and (c.isalnum() or c in "-_") for c in name))


def suggest_name(url, taken=()):
    """A name for a server paired without one, from its address: the first label of the host that
    is not 'api' or 'www' (webuillama.ccmai.org -> webuillama); 'server' for an IP or nothing usable.
    Never "local" or one in 'taken': -2, -3... is added."""
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    labels = [] if host.replace(".", "").isdigit() or ":" in host else host.split(".")
    if len(labels) > 1 and labels[0] in ("api", "www"):
        labels = labels[1:]
    base = "".join(c for c in (labels[0] if labels else "") if c.isascii() and (c.isalnum() or c in "-_"))
    base = (base[:NAME_MAX - 3].strip("-_")) or "server"
    name, n = base, 1
    while name == "local" or name in taken:
        n += 1
        name = f"{base}-{n}"
    return name


def rename(args):
    old, new = args.old, args.new
    cfg = load()
    if old == "local":
        return fail("AI_RESERVED_NAME", "Only added providers can be renamed.",
                    text='"local" is the built-in model: it cannot be renamed.')
    if old not in cfg["providers"]:
        return unknown_provider(old, cfg)
    if new == "local":
        return fail("AI_RESERVED_NAME", "Choose another name.", text='"local" is the built-in model.')
    if not simple_name(new):
        return fail("AI_BAD_NAME", f"Use letters, digits, - and _ (at most {NAME_MAX} characters).",
                    {"name": new}, text=f'"{new}" is not a simple name.')
    if new in cfg["providers"]:
        return fail("AI_NAME_TAKEN", "Choose another name: osyr ai list", {"name": new},
                    text=f'"{new}" already exists.')
    # The key travels with the entry (ai.json, 0600); nothing is printed
    cfg["providers"] = {(new if n == old else n): p for n, p in cfg["providers"].items()}
    for role in ("active", "second"):
        if cfg.get(role) == old:
            cfg[role] = new
    save(cfg)
    return Result(True, "OK", {"old": old, "new": new, "active": cfg["active"], "second": cfg.get("second")},
                  f"Run: osyr ai use {new}",
                  text=f'Renamed "{old}" to "{new}". (Past usage figures keep the old name.)')


def _pair(args):
    from . import pair  # pair imports this module
    return pair.pair(args)


def _look(args):
    from . import look  # look imports this module
    return look.look(args)


def _advise(args):
    from . import advise  # advise imports this module
    return advise.run(args)


def register(sub):
    p = sub.add_parser("ai", help="AI model: local or external providers")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("status", help="which model is in use and whether it answers").set_defaults(func=status)
    s.add_parser("list", help="configured providers").set_defaults(func=list_providers)
    a = s.add_parser("add", help="add an OpenAI-compatible provider")
    a.add_argument("name")
    a.add_argument("--url", required=True, help="base URL, e.g. https://api.example.com/v1")
    a.add_argument("--model")
    a.add_argument("--api-key", help="visible to other programs while it runs: better let it ask, or osyr ai pair")
    a.add_argument("--api-key-stdin", action="store_true", help="read the key from the first line of stdin")
    a.add_argument("--no-key", action="store_true", help="the server needs no key")
    a.add_argument("--key-header", default="Authorization",
                   help="header for the key (default: Authorization: Bearer)")
    a.add_argument("--context", type=int, help="context size in tokens, if the server does not say")
    a.add_argument("--insecure", action="store_true", help="accept a self-signed certificate")
    a.set_defaults(func=add)
    u = s.add_parser("use", help="switch to a provider (or 'local')")
    u.add_argument("name")
    u.add_argument("--model", help="model id on that provider (see: osyr ai models)")
    u.add_argument("--confirm", metavar="TOKEN")
    u.set_defaults(func=use)
    m = s.add_parser("models", help="models offered by a provider (default: the active one)")
    m.add_argument("name", nargs="?")
    m.set_defaults(func=models)
    pr = s.add_parser("pair", help="add a provider typing its API key on a phone or another computer")
    pr.add_argument("--server", help="pairing server (default: the OSYR one)")
    pr.set_defaults(func=_pair)
    lk = s.add_parser("look", help="ask the model about what is on the screen")
    lk.add_argument("question", nargs="?")
    lk.add_argument("--file", help="an image instead of a screen capture")
    lk.set_defaults(func=_look)
    ad = s.add_parser("advise", help="where the model should run on this computer: the choices and the recommended one")
    ad.add_argument("--measure", action="store_true", help="measure the local model's speed first (up to a few minutes)")
    ad.set_defaults(func=_advise)
    from . import models as local_models  # "models" is the command above
    local_models.register(s)
    from . import usage
    usage.register(s)
    tp = s.add_parser("temperature", help="how varied the chat's answers are: 0 to 2 (default 0); takes effect "
                                          "in the next chat; not used with Anthropic")
    tp.add_argument("value", nargs="?", help="a number from 0 to 2 ('0,3' works), or 'default'; none shows it")
    tp.set_defaults(func=temperature_cmd)
    sc = s.add_parser("second", help="the provider the local model hands hard tasks to (a name, or 'off')")
    sc.add_argument("name", nargs="?")
    sc.set_defaults(func=second_cmd)
    rn = s.add_parser("rename", help="give a provider another name (its key and roles go with it)")
    rn.add_argument("old")
    rn.add_argument("new")
    rn.set_defaults(func=rename)
    r = s.add_parser("remove", help="delete a provider and its API key")
    r.add_argument("name")
    r.set_defaults(func=remove)
