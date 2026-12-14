"""look — looks at the screen: captures it with grim and asks the model (local,
with the Qwen3.5 vision projector, no network).

The capture is scaled down to MAX_WIDTH: fewer image tokens, which is what costs
on a CPU. Locally, if the agent's server does not have the vision projector
(VISION=ondemand in /etc/osyr/llama.conf), the vision server is asked instead
(through the model guard's vision socket, osyr/llamaclient.py): systemd starts it on
the first request and it stops by itself. Used
from the chat (/look and the agent's tool) and from 'osyr ai look'.
"""
import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

from . import ai as aiconf
from . import claude
from . import llamaclient
from .result import Result, fail

MAX_WIDTH = 1024
MAX_SIDE = 1024          # the longest side of the picture sent to the model
MAX_TOKENS = 600         # a description of a screen; the model does not reason here
MAX_TOKENS_REASONING = 2048  # a server that may reason before answering (not llama.cpp)
TOTAL_SECONDS = 90       # the whole answer; Cloudflare's own limit is 100 s without a byte
READ_SECONDS = 60        # silence from the server (the first piece, while it reads the picture)
VISION_URL = llamaclient.base("vision") + "/v1"   # the guard's vision socket (OSYR_VISION_PORT: tests, benchmark)


def wayland_env():
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")  # from a tty or the serial console
    return env


def screen_width(env):
    try:
        out = subprocess.run(["swaymsg", "-t", "get_outputs", "-r"], capture_output=True,
                             text=True, timeout=5, env=env).stdout
        widths = [o["current_mode"]["width"] for o in json.loads(out) if o.get("active")]
        return max(widths) if widths else None
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None


class PasswordOnScreen(RuntimeError):
    """A password may be on the screen (passwords/onscreen.py): no picture is taken."""


def guard():
    from .passwords import onscreen
    code = onscreen.reason()
    if code:
        e = PasswordOnScreen(onscreen.why(code))
        e.code = code
        raise e


def capture(path=None):
    """PNG of the screen (bytes), scaled down to MAX_WIDTH. path: use that file instead. Refused (PasswordOnScreen)
    while a password may be on the screen."""
    if path:
        with open(path, "rb") as f:
            return f.read()
    guard()
    env = wayland_env()
    width = screen_width(env)
    scale = min(1.0, MAX_WIDTH / width) if width else 0.75
    p = subprocess.run(["grim", "-s", f"{scale:.3f}", "-"], capture_output=True,
                       timeout=20, env=env)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError(p.stderr.decode(errors="replace").strip() or "grim failed")
    return p.stdout


def shrink(png):
    """(bytes, mime) of the picture to send: at most MAX_SIDE on the longest side, as PNG or as JPEG
    (quality 85, text stays legible), whichever is smaller. Without Pillow, or if it cannot read the
    bytes, the picture as it is."""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(png))
        im.load()
        resized = max(im.size) > MAX_SIDE
        if resized:
            k = MAX_SIDE / max(im.size)
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "PNG", optimize=True)
        best, mime = out.getvalue(), "image/png"
        out = io.BytesIO()
        im.convert("RGB").save(out, "JPEG", quality=85)
        if len(out.getvalue()) < len(best):
            best, mime = out.getvalue(), "image/jpeg"
        return (best, mime) if resized or len(best) < len(png) else (png, "image/png")
    except Exception:
        return png, "image/png"


class EmptyAnswer(Exception):
    pass


def has_vision(p):
    """Does the agent's local server already have the projector loaded?"""
    try:
        base = p["url"].rstrip("/").removesuffix("/v1")
        with urllib.request.urlopen(base + "/props", timeout=5) as r:
            return bool(json.load(r).get("modalities", {}).get("vision"))
    except (urllib.error.URLError, OSError, ValueError, AttributeError):
        return False


LLAMA_CONF = "/etc/osyr/llama.conf"
MODELS = "/usr/share/osyr/models"
VISION_SOCKET = "osyr-llama-vision-proxy.socket"


def unit_state(unit):
    """What systemd says of a unit's enabling ('enabled', 'masked-runtime', 'disabled'...), '' if it
    cannot say. Only asks: nothing is started (a connection to the vision socket would start the
    vision server, a second model in memory)."""
    try:
        return subprocess.run(["systemctl", "is-enabled", unit], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def llama_conf(path=None):
    """The lines NAME=value of /etc/osyr/llama.conf (a shell file: quotes taken off)."""
    conf = {}
    try:
        with open(path or LLAMA_CONF, encoding="utf-8") as f:
            for line in f:
                name, eq, value = line.strip().partition("=")
                if eq and name.isidentifier():
                    conf[name] = value.split(" #")[0].strip().strip("'\"")
    except OSError:
        pass
    return conf


def projector_present(conf):
    """Is there a vision projector for the vision server, found as osyr-llama finds it: MMPROJ (a
    name in the image's models folder or a full path), else any *mmproj*.gguf in that folder?"""
    name = conf.get("MMPROJ", "")
    if name and os.path.isfile(name if name.startswith("/") else os.path.join(MODELS, name)):
        return True
    try:
        return any("mmproj" in f and f.endswith(".gguf") for f in os.listdir(MODELS))
    except OSError:
        return False


def vision_server_configured():
    """Is the image's on-demand vision server set up: its socket (the guard's vision.sock) enabled (not masked, as
    the bench does) and a projector there for it? Decided from configuration only, never by
    connecting: a connection to the socket starts the server."""
    if unit_state(VISION_SOCKET) not in ("enabled", "enabled-runtime"):
        return False
    return projector_present(llama_conf())


def can_look(p):
    """Can a look at the screen be answered for this provider? False only when it is sure it
    cannot: the local server answers /props and says it has no vision (no projector), and the
    image's own on-demand vision server is not configured (vision_server_configured). A remote
    provider, or a server that does not answer, counts as able (as before)."""
    if not p.get("local"):
        return True
    try:
        base = p["url"].rstrip("/").removesuffix("/v1")
        with urllib.request.urlopen(base + "/props", timeout=5) as r:
            props = json.load(r)
    except (urllib.error.URLError, OSError, ValueError, AttributeError, KeyError):
        return True
    if not isinstance(props, dict) or "modalities" not in props:
        return True  # an older server that does not say
    if (props.get("modalities") or {}).get("vision"):
        return True
    return vision_server_configured()


def describe(question, png, provider=None, usage=None):
    """Asks the model about the image; returns the text of the answer. A dict given as
    usage gets the server's token counts (prompt_tokens, completion_tokens), also when
    the answer is empty: those tokens were spent all the same."""
    p = provider or aiconf.provider()
    if aiconf.messages_api(p):  # Claude: its own API (the image as a base64 image block)
        answer = claude.describe_image(question, png, p, usage=usage)
        if not answer:
            raise EmptyAnswer("the model gave an empty answer")
        return answer
    picture, mime = shrink(png)
    url = f"data:{mime};base64," + base64.b64encode(picture).decode()
    llama = aiconf.is_llama_cpp(p)
    body = {"messages": [{"role": "user", "content": [
        {"type": "text", "text": question},
        {"type": "image_url", "image_url": {"url": url}}]}],
        "max_tokens": MAX_TOKENS if llama else MAX_TOKENS_REASONING, "stream": True,
        "stream_options": {"include_usage": True}}
    if llama:
        body["chat_template_kwargs"] = {"enable_thinking": False}  # (as the chat does: no reasoning on a CPU)
    if p["local"]:
        if has_vision(p):
            body["id_slot"] = 1  # not the chat's (0): does not wipe its already processed prompt
        else:
            p = dict(p, url=VISION_URL)
    elif p.get("model"):
        body["model"] = p["model"]
    req = urllib.request.Request(p["url"].rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode(), headers=aiconf.headers(p, "side"))
    deadline = time.monotonic() + TOTAL_SECONDS
    text, thought = [], False
    with urllib.request.urlopen(req, timeout=READ_SECONDS, context=aiconf.ssl_context(p)) as r:
        # Streamed: a remote server behind Cloudflare is cut off at 100 s of silence (HTTP 524), and a
        # whole answer in one piece is silent until it ends. Pieces keep the connection alive.
        for raw in r:
            if time.monotonic() > deadline:
                raise EmptyAnswer(f"the model took longer than {TOTAL_SECONDS} s to answer; try again, "
                                  "or ask something shorter")
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if usage is not None and isinstance(chunk.get("usage"), dict):
                usage.update(chunk["usage"])
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
            if delta.get("content"):
                text.append(delta["content"])
            elif delta.get("reasoning_content") or delta.get("reasoning"):
                thought = True
    answer = "".join(text).strip()
    if not answer:
        if thought:
            raise EmptyAnswer("the model spent its whole answer thinking and gave no reply; ask again "
                             "with a shorter question, or use another model")
        raise EmptyAnswer("the model gave an empty answer: it may not support images")
    return answer


def look(args):
    question = args.question or "Describe what is on the screen."
    try:
        png = capture(args.file)
    except PasswordOnScreen as e:
        if getattr(e, "code", None) == "video":     # (VIDEO-CALLS-PLAN 7.3: never other people's faces to a model)
            return fail("LOOK_CALL_VIDEO", "The screen is not looked at while a call shows video or shares a screen. "
                        "Tell the user; try again after the video or the share is off.", {"error": str(e)},
                        text=f"Not looking at the screen: {e}.")
        return fail("LOOK_PASSWORD_ON_SCREEN", "The screen is not looked at while a password may be on it. Try again "
                    "once it is hidden.", {"error": str(e)}, text=f"Not looking at the screen: {e}.")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        return fail("LOOK_NO_SCREEN", "Run it inside the graphical session.", {"error": str(e)},
                    text=f"Could not capture the screen: {e}")
    try:
        answer = describe(question, png)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        name = aiconf.provider().get("name") or "the provider"
        if e.code in (401, 403):
            # (the provider's own no: its key is wrong, has run out, or does not cover images)
            hint = f"'{name}' did not accept the key for this. Tell the user; another provider: osyr ai use"
            text = f"The model could not look at the screen: '{name}' refused the key (HTTP {e.code})"
        else:
            hint = "The model in use may not support images." if e.code in (400, 500) else "Run: osyr ai status"
            text = f"The model could not look at the screen: HTTP {e.code}"
        return fail("LOOK_MODEL_FAILED", hint, {"error": f"HTTP {e.code}: {body}", "provider": name}, text=text)
    except (EmptyAnswer, claude.ClaudeError) as e:
        return fail("LOOK_MODEL_FAILED", "Try /look again, or another model with: osyr ai use",
                    {"error": str(e)}, text=f"The model could not look at the screen: {e}")
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        return fail("AI_UNREACHABLE", "Run: osyr ai status", {"error": str(e)})
    return Result(True, "OK", {"question": question, "answer": answer}, text=answer)
