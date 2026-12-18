#!/usr/bin/env python3
"""OSYR — image tests ('make test'). Two phases:

  native  the image's real binaries run on the VPS (fast):
          the agent with the real model using tools, 'look' with
          vision, speech recognition and the chat against an external provider.
  vm      the image booted in QEMU on a 16 GiB disk (a qcow2 over it: the image is not modified):
          tests/vm-checks.sh over the serial console, first boot, and from
          outside the audio recorded by QEMU and a screenshot of the session.

  install osyr-install from the USB stick to a second disk, and that disk booted
          in BIOS and in UEFI (/home passphrase over the serial console).

Usage: tests/run.py [native|vm|install|all], or tests/run.py boot DISK [format]
(boots a publishable disk in BIOS and UEFI, used by scripts/publish.sh). Results in build/test-results/;
what is printed also goes, with the time, to run-DATE-PHASE.log there, so a run that is cut keeps
what it had got to.

Without KVM the whole run takes about two hours, nearly all of it in the vm phase. To try one
piece, ONLY=name,name runs only those parts (make test-vm ONLY=models,firstboot):
  vm       the sections of tests/vm-checks.sh ('# --- [name]'), and 'firstboot'
  install  'install' (encrypted and plain installs and their boots) and 'update-image'
           (the plain install, then the image update on it; its file-by-file checks,
           update-image-files-*, mount the image's root with sudo and are skipped without it)
  multiuser the multi-user machine (docs/MULTIUSER-PLAN.md): installs on a second disk with a first person
           typed by name and an encrypted /home, adds a second person, boots it and runs the '[multiuser]'
           section of tests/vm-checks.sh once as each of them (over the serial console, TAG admin-/other-).
           Part of 'install' and 'all'; alone: ONLY=multiuser tests/run.py install
The native phase has no parts and is skipped by 'all' when ONLY is given. Before publishing,
the whole run.
"""
import base64
import glob
import hashlib
import json
import lzma
import os
import pty
import re
import select
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time
import urllib.request
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import procguard  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "build", "output")
TARGET = os.path.join(OUT, "target")
IMAGE = os.path.join(OUT, "images", "osyr.img")
# The vm phase's disk: the image on a device of this size, like a USB stick (osyr-growroot grows into it)
VM_DISK_GIB = 16
RESULTS = os.path.join(ROOT, "build", "test-results")
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
MODELS = os.path.join(TARGET, "usr", "share", "osyr", "models")

ONLY = [x for x in re.split(r"[,\s]+", os.environ.get("ONLY", "")) if x]
INSTALL_PARTS = ("install", "update-image", "multiuser")

results = []
log = None


def say(text):
    print(text, flush=True)
    if log:
        for line in text.split("\n"):
            log.write(f"{time.strftime('%H:%M:%S')} {line}\n")
        log.flush()


def report(name, ok, detail=""):
    results.append((name, ok, detail))
    say(f"{'PASS' if ok else 'FAIL'} {name}" + (f": {detail}" if detail and not ok else ""))


def cases_detail(p):
    """What a *_cases.py run says when it fails: the end of what it printed and, when it ended
    without its summary line (a crash, a signal), its exit code and the end of its errors. On
    8 Dec box-cases failed on Lambda with nothing printed, and nothing to go on."""
    out = p.stdout.strip()
    if p.returncode != 0 and not re.search(r"(cases pass|passed|failed)\s*$", out):
        out += f"\n[exit {p.returncode}] " + p.stderr.strip()[-600:]
    return out[-900:]


def want(part):
    return not ONLY or part in ONLY


def vm_sections():
    """tests/vm-checks.sh cut at its '# --- [name]' headers: what comes before the first one,
    and the (name, text) of each section in order."""
    parts = re.split(r"^(?=# --- \[[\w-]+\])", open(f"{ROOT}/tests/vm-checks.sh").read(), flags=re.M)
    return parts[0], [(re.match(r"# --- \[([\w-]+)\]", x)[1], x) for x in parts[1:]]


# Sections that only make sense on the installed two-person machine: not part of the USB-stick run
# (tests/run.py multiuser() runs them, by name)
MULTIUSER_SECTIONS = ("multiuser",)


def vm_script(only=None):
    """The checks to run in the VM: every section (but the multi-user ones), or the ONLY ones; with
    `only`, exactly those sections. Each announces itself with the time, to know afterwards how
    long it took."""
    head, sections = vm_sections()
    return head + "".join(f'echo "SECTION {name} $(date +%s)"\n{text}' for name, text in sections
                          if name == "end" or (name in only if only else
                                               want(name) and name not in MULTIUSER_SECTIONS))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# Without KVM, QEMU's default CPU (qemu64), as before v0.60. "-cpu qemu64,+aes" was tried (14 Dec 2026) so that the
# kernel's xts-aes-aesni driver would be used: Python services and sudo then died with "Illegal instruction" all over
# the image. Without KVM the AES checks (homekey-aesni, boot.aes_ni_in_use) only report when the CPU has no AES.
NO_KVM_CPU = []


def cpu_variant():
    """The ggml variant for the VPS CPU (the image ships all of them)."""
    flags = open("/proc/cpuinfo").read()
    return "haswell" if " avx2" in flags else "sandybridge" if " avx" in flags else "x64"


def target_cmd(binary, *args):
    """Runs an image binary on the VPS with its own libraries.
    the speech recogniser (/opt/asr) carries its own ggml with the same names as llama.cpp's: its
    libraries go first, as its RPATH does in the image."""
    libs = [f"{TARGET}/usr/lib", f"{TARGET}/lib"]
    if "/opt/asr/" in binary:
        libs.insert(0, f"{TARGET}/opt/asr/lib")
    libs = ":".join(libs)
    return [f"{TARGET}/lib/ld-linux-x86-64.so.2", "--library-path", libs, binary, *args]


def wait_http(url, seconds, proc=None):
    end = time.time() + seconds
    while time.time() < end:
        if proc and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(1)
    return False


def pty_run(argv, env, script, timeout=600):
    """Conversation over a pseudoterminal: script = [(wait_regex, text_to_send)]."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update(env)
        os.execvp(argv[0], argv)
    out = b""
    end = time.time() + timeout

    def read_until(pat):
        nonlocal out
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    out += os.read(fd, 65536)
                except OSError:
                    return False
            # without colours: the chat prints "[N tokens, X tok/s]" in grey
            if re.search(pat, re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", out[-4000:])):
                return True
        return False

    ok = True
    for pat, send in script:
        if not read_until(pat):
            ok = False
            break
        if send is not None:
            os.write(fd, send.encode() + b"\r")
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except OSError:
        pass
    return ok, re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out.decode(errors="replace"))


# --- Native phase -----------------------------------------------------------------------

def native():
    say("== native: the image's binaries on this machine")
    tmp = tempfile.mkdtemp(prefix="osyr-test-")
    procs = []
    try:
        variant = cpu_variant()
        model = sorted(f for f in glob.glob(f"{MODELS}/*.gguf") if "mmproj" not in f)[0]
        mmproj = glob.glob(f"{MODELS}/*mmproj*.gguf")[0]
        port = free_port()
        env = dict(os.environ, GGML_BACKEND_PATH=f"{TARGET}/usr/lib/ggml/libggml-cpu-{variant}.so")
        # Like osyr-llama: template with a stable history and states saved to disk
        tpl, slots = f"{tmp}/chat-template.jinja", f"{tmp}/slots"
        os.makedirs(slots)
        subprocess.run(["python3", "-I", f"{LIB}/osyr/gguf.py", "template", model, tpl])
        # Like VISION=ondemand: the agent without the projector and vision on another server
        vport = free_port()
        vision = subprocess.Popen(target_cmd(f"{TARGET}/usr/bin/llama-server", "-m", model, "--mmproj", mmproj,
                                             "--host", "127.0.0.1", "--port", str(vport), "-c", "8192",
                                             "-t", str(min(8, os.cpu_count())), "-np", "1", "--jinja"),
                                  env=env, stdout=open(f"{tmp}/vision.log", "w"), stderr=subprocess.STDOUT)
        procs.append(vision)
        llama = subprocess.Popen(target_cmd(f"{TARGET}/usr/bin/llama-server", "-m", model,
                                            "--host", "127.0.0.1", "--port", str(port), "-c", "8192",
                                            "-t", str(min(8, os.cpu_count())), "-np", "2", "--kv-unified", "--jinja",
                                            *(["--chat-template-file", tpl] if os.path.exists(tpl) else []),
                                            "--slot-save-path", slots),
                                 env=env, stdout=open(f"{tmp}/llama.log", "w"), stderr=subprocess.STDOUT)
        procs.append(llama)
        report("native-llama-server", wait_http(f"http://127.0.0.1:{port}/health", 300, llama),
               "did not start; see llama.log")
        report("native-vision-server", wait_http(f"http://127.0.0.1:{vport}/health", 300, vision),
               "did not start; see vision.log")

        # Test 'osyr': the overlay's CLI, with a fake /sys (brightness at 50 %)
        sysfs = f"{tmp}/sys/class/backlight/intel_backlight"
        os.makedirs(sysfs)
        for k, v in (("type", "raw"), ("max_brightness", "1000"), ("brightness", "500")):
            open(f"{sysfs}/{k}", "w").write(v + "\n")
        bindir = f"{tmp}/bin"
        os.makedirs(bindir)
        with open(f"{bindir}/osyr", "w") as f:
            f.write(f"#!/bin/sh\nexec python3 -B -c \"import sys; sys.path.insert(0, '{LIB}'); "
                    f"from osyr.cli import main; sys.exit(main())\" \"$@\"\n")
        os.chmod(f"{bindir}/osyr", 0o755)
        chat_env = {"OSYR_LLAMA_PORT": str(port), "OSYR_LIB": LIB, "OSYR_SYSFS": f"{tmp}/sys",
                    "PATH": f"{bindir}:{os.environ['PATH']}", "TERM": "dumb", "HOME": tmp,
                    "XDG_RUNTIME_DIR": tmp, "XDG_CONFIG_HOME": f"{tmp}/cfg"}
        chat = ["python3", "-B", f"{OVERLAY}/usr/bin/osyr-chat"]

        # Agent: a query (without asking) and a change (asks for confirmation)
        ok, out = pty_run(chat, chat_env, [
            (rb"> $", "¿Qué brillo tiene la pantalla ahora mismo? Usa la herramienta."),
            (rb"tok/s\]\s*\r?\n\s*> $", "Pon el brillo al 80 por ciento."),
            (rb"\[y/(a/)?N\] $", "y"),
            (rb"tok/s\]\s*\r?\n\s*> $", "/exit")], timeout=600)
        open(f"{RESULTS}/native-agent.txt", "w").write(out)
        report("agent-reads-with-tool", "[osyr ui brightness]" in out and "50" in out, "no tool call or no 50%")
        report("agent-asks-before-change", "Run 'osyr ui brightness 80'" in out, "no confirmation prompt")
        now = int(open(f"{sysfs}/brightness").read())
        report("agent-change-applied", now == 800, f"brightness is {now}")
        report("chat-history-saved", bool(glob.glob(f"{tmp}/.local/share/osyr/chats/*.json")), "no history file")

        # osyr files: words as people say them, and a file read by its bare name
        os.makedirs(f"{tmp}/Documents/old")
        open(f"{tmp}/Documents/factura-luz-marzo.txt", "w").write("Total: 48,20 euros.\n")
        open(f"{tmp}/Documents/nota.txt", "w").write("Sala 4471.\n")
        for d in ("Documents", "Documents/old"):
            open(f"{tmp}/{d}/twice.txt", "w").write("x\n")

        def osyr_json(*args):
            p = subprocess.run([f"{bindir}/osyr", *args, "--json"], env=dict(os.environ, **chat_env),
                               capture_output=True, text=True)
            return json.loads(p.stdout or "{}")
        found = osyr_json("files", "find", "factura de la luz")
        report("files-find-phrase", [f["path"] for f in found.get("data", {}).get("files", [])]
               == ["~/Documents/factura-luz-marzo.txt"] and not found["data"].get("partial"), str(found)[:200])
        found = osyr_json("files", "find", "factura", "agua")
        report("files-find-partial", found.get("data", {}).get("partial") is True, str(found)[:200])
        got = osyr_json("files", "read", "nota.txt")
        report("files-read-by-name", "4471" in got.get("data", {}).get("text", ""), str(got)[:200])
        report("files-read-several", osyr_json("files", "read", "twice.txt").get("code") == "FILES_SEVERAL")

        # Shell tool: the classifier's table, then the agent with the real model: a read
        # (no question), a change (asks; "a" saves the permission) and the saved rule
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/shellguard_cases.py"], capture_output=True, text=True)
        report("shellguard-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/edits_cases.py"], capture_output=True, text=True)
        report("edits-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/archive_cases.py"], capture_output=True, text=True)
        report("archive-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/zones_cases.py"], capture_output=True, text=True)
        report("zones-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/turn_cases.py"], capture_output=True, text=True)
        report("turn-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/chat_input_cases.py"], capture_output=True, text=True)
        report("chat-input-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/box_cases.py"], capture_output=True, text=True)
        report("box-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/image_cases.py"], capture_output=True, text=True)
        report("image-cases", p.returncode == 0, cases_detail(p))
        # The build's own guards (post-build.sh's FTS5 and uaccess checks, per-package-stale.py) on fake trees
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/buildchecks_cases.py"], capture_output=True, text=True)
        report("buildchecks-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/update_cases.py"], capture_output=True, text=True)
        report("update-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/install_cases.py"], capture_output=True, text=True)
        report("install-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/doc_cases.py"], capture_output=True, text=True)
        report("doc-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/version_cases.py"], capture_output=True, text=True)
        report("version-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/advise_cases.py"], capture_output=True, text=True)
        report("advise-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/print_cases.py"], capture_output=True, text=True)
        report("print-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/pdf_cases.py"], capture_output=True, text=True)
        report("pdf-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/models_cases.py"], capture_output=True, text=True)
        report("models-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/provider_cases.py"], capture_output=True, text=True)
        report("provider-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sandbox_cases.py"], capture_output=True, text=True)
        report("sandbox-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/bench_cases.py"], capture_output=True, text=True)
        report("bench-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/security_cases.py"], capture_output=True, text=True)
        report("security-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/memory_cases.py"], capture_output=True, text=True)
        report("memory-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/falken_cases.py"], capture_output=True, text=True)
        report("falken-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/idle_cases.py"], capture_output=True, text=True)
        report("idle-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sleeplock_cases.py"], capture_output=True, text=True)
        report("sleeplock-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/wififind_cases.py"], capture_output=True, text=True)
        report("wififind-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/settings_cases.py"], capture_output=True, text=True)
        report("settings-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/diag_cases.py"], capture_output=True, text=True)
        report("diag-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/trace_cases.py"], capture_output=True, text=True)
        report("trace-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/privatenames_cases.py"], capture_output=True, text=True)
        report("privatenames-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/clipboard_cases.py"], capture_output=True, text=True)
        report("clipboard-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/inputrc_cases.py"], capture_output=True, text=True)
        report("inputrc-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/factory_cases.py"], capture_output=True, text=True)
        report("factory-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/growroot_cases.py"], capture_output=True, text=True)
        report("growroot-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/notify_cases.py"], capture_output=True, text=True)
        report("notify-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/routine_cases.py"], capture_output=True, text=True)
        report("routine-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/brief_cases.py"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=600)
        report("brief-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/schedule_cases.py"], capture_output=True, text=True)
        report("schedule-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/screenrec_cases.py"], capture_output=True, text=True)
        report("screenrec-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/bt_cases.py"], capture_output=True, text=True)
        report("bt-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/call_cases.py"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        report("call-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/callprivate_cases.py"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=300)
        report("callprivate-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/mailring_cases.py"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=300)
        report("mailring-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/callgroup_cases.py"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=300)
        report("callgroup-cases", p.returncode == 0, cases_detail(p))
        # (against a real baresip when OSYR_TEST_BARESIP names a build; skipped, and passing, without one)
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/call_baresip_real.py"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        report("call-real", p.returncode == 0, (p.stdout + p.stderr).strip()[-300:])
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/display_cases.py"], capture_output=True, text=True)
        report("display-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/a11y_cases.py"], capture_output=True, text=True)
        report("a11y-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/backup_cases.py"], capture_output=True, text=True)
        report("backup-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/share_cases.py"], capture_output=True, text=True)
        report("share-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/boxchat_cases.py"], capture_output=True, text=True)
        report("boxchat-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sync_crypto_cases.py"], capture_output=True, text=True)
        report("sync-crypto-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sync_pq_cases.py"], capture_output=True, text=True)
        report("sync-pq-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sync_server_cases.py"], capture_output=True, text=True)
        report("sync-server-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sync_engine_cases.py"], capture_output=True, text=True)
        report("sync-engine-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/sync_e2e_cases.py"], capture_output=True, text=True)
        report("sync-e2e-cases", p.returncode == 0, cases_detail(p))
        # The camera: photos asked every time, the bar's ● CAM from every open of a camera node, the browser's
        # question per site (tests/camera_cases.py: a pretend /dev and /sys, no camera opened)
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/camera_cases.py"], capture_output=True, text=True)
        report("camera-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/passwords_cases.py"], capture_output=True, text=True)
        report("passwords-cases", p.returncode == 0, cases_detail(p))
        p = subprocess.run(["python3", "-B", f"{ROOT}/tests/passwords_kdbx_cases.py"], capture_output=True, text=True)
        report("passwords-kdbx-cases", p.returncode == 0, cases_detail(p))
        # Every other tests/*_cases.py, so that a suite nobody wrote into this list still runs (12 Dec 2026: 51 of
        # the 106 suites were in no list, and one had failed for days without a run saying so). tests/cases.py
        # runs them all without the image, a few at a time.
        with open(__file__) as f:
            listed = set(re.findall(r"tests/(\w+_cases)\.py", f.read()))
        for path in sorted(glob.glob(f"{ROOT}/tests/*_cases.py")):
            suite = os.path.basename(path)[:-3]
            if suite in listed:
                continue
            try:
                p = subprocess.run(["python3", "-B", path], capture_output=True, text=True, timeout=1800)
                report(suite.replace("_", "-"), p.returncode == 0, cases_detail(p))
            except subprocess.TimeoutExpired:
                report(suite.replace("_", "-"), False, "no end after 30 minutes")
        os.makedirs(f"{tmp}/work")
        ok, out = pty_run(chat, chat_env, [
            (rb"> $", "How much free space is left on the disk? Use the shell tool."),
            (rb"tok/s\]\s*\r?\n\s*> $", "Usa la shell: ve a la carpeta work (cd work) y crea dentro una carpeta llamada alpha."),
            (rb"\[y/a/N\] $", "a"),
            (rb"tok/s\]\s*\r?\n\s*> $", "/permissions"),
            (rb"> $", "/exit")], timeout=900)
        open(f"{RESULTS}/native-shell.txt", "w").write(out)
        first = out.split("mkdir")[0]  # (the long second line is echoed shortened by readline)
        report("shell-reads-without-asking", "[shell: df" in first and "[y/" not in first, out[-300:])
        report("shell-asks-before-change", ok and os.path.isdir(f"{tmp}/work/alpha"), out[-300:])
        # The write tool is off by default (the untrained model misuses it): tested switched on
        ok, wout = pty_run(chat, dict(chat_env, OSYR_WRITE="1"), [
            (rb"> $", "Crea el archivo ~/work/lista.txt con dos lineas: pan y leche. Usa la herramienta write."),
            (rb"\[y/(a/)?N\] $", "y"),
            (rb"tok/s\]\s*\r?\n\s*> $", "/exit")], timeout=600)
        open(f"{RESULTS}/native-write.txt", "w").write(wout)
        out += wout
        try:
            lista = open(f"{tmp}/work/lista.txt").read().lower()
        except OSError:
            lista = ""
        report("write-creates-file", "[write:" in out and "pan" in lista and "leche" in lista, out[-300:])
        report("shell-permission-saved", "1. 'mkdir' in ~/work" in out, out[-300:])

        # /install: the installer in the same window (fake sudo: only checks that it is launched)
        fakebin = f"{tmp}/fakesudo"
        os.makedirs(fakebin, exist_ok=True)
        with open(f"{fakebin}/sudo", "w") as f:
            f.write('#!/bin/sh\necho "FAKE-SUDO $*"\n')
        os.chmod(f"{fakebin}/sudo", 0o755)
        with open(f"{fakebin}/osyr-diag", "w") as f:
            f.write('#!/bin/sh\necho "FAKE-DIAG $*"\n')
        os.chmod(f"{fakebin}/osyr-diag", 0o755)
        # /install, /update, /update undo and /report: each launches its own program in the same window
        ok, out = pty_run(chat, dict(chat_env, PATH=f"{fakebin}:{chat_env['PATH']}", OSYR_TEST_SUDO=f"{fakebin}/sudo"), [
            (rb"> $", "/install"),
            (rb"FAKE-SUDO osyr-install\s*\r?\n\s*> $", "/update"),
            (rb"FAKE-SUDO osyr update apply\s*\r?\n\s*> $", "/update undo"),
            (rb"FAKE-SUDO osyr update undo\s*\r?\n\s*> $", "/report"),
            (rb"FAKE-DIAG\s*\r?\n\s*> $", "/exit")], timeout=120)
        open(f"{RESULTS}/native-install.txt", "w").write(out)
        report("chat-install-runs-installer", "FAKE-SUDO osyr-install" in out, "the installer was not started")
        report("chat-update-runs-update", "FAKE-SUDO osyr update apply" in out
               and "FAKE-SUDO osyr update undo" in out, "/update or /update undo did not run")
        report("chat-report-runs-diag", "FAKE-DIAG" in out, "/report did not run osyr-diag")

        # Update without rebooting: if the chat changed, it relaunches itself with the same conversation
        livebin = f"{tmp}/fakesudo-live"
        os.makedirs(livebin, exist_ok=True)
        reload_file = f"{tmp}/session-reload"
        with open(f"{livebin}/sudo", "w") as f:
            f.write(f'#!/bin/sh\necho "FAKE-SUDO $*"\n'
                    f'[ "$*" = "osyr update apply" ] && printf \'{{"id": %s, "actions": ["chat"]}}\' "$(date +%s%N)" > {reload_file}\n'
                    f'exit 0\n')
        os.chmod(f"{livebin}/sudo", 0o755)
        before = set(glob.glob(f"{tmp}/.local/share/osyr/chats/*.json"))
        ok, out = pty_run(chat, dict(chat_env, PATH=f"{livebin}:{chat_env['PATH']}", OSYR_TEST_SUDO=f"{livebin}/sudo", OSYR_SESSION_RELOAD=reload_file), [
            (rb"> $", "Hola, di solo: vale."),
            (rb"tok/s\]\s*\r?\n\s*> $", "/update"),
            (rb"conversation goes on \(1 earlier questions\)\]\s*> $", "/exit")], timeout=600)
        open(f"{RESULTS}/native-live-update.txt", "w").write(out)
        after = set(glob.glob(f"{tmp}/.local/share/osyr/chats/*.json"))
        report("chat-update-relaunches", ok and "restarting the chat with the new version" in out
               and "Restart now?" not in out and len(after - before) == 1, out[-400:])

        # Memory: it saves something when asked and knows it in another conversation
        ok, out = pty_run(chat, chat_env, [
            (rb"> $", "Recuerda que mi hermana se llama Ana."),
            (rb"tok/s\]\s*\r?\n\s*> $", "/exit")], timeout=600)
        open(f"{RESULTS}/native-memory.txt", "w").write(out)
        try:
            saved = " ".join(i["text"] for i in json.load(open(f"{tmp}/.local/share/osyr/memory.json")))
        except (OSError, ValueError, KeyError, TypeError):
            saved = ""
        report("memory-saved", "Ana" in saved, f"memory.json: {saved[:120]!r}")
        ok, out = pty_run(chat, chat_env, [
            (rb"> $", "¿Cómo se llama mi hermana?"),
            (rb"tok/s\]\s*\r?\n\s*> $", "/exit")], timeout=600)
        open(f"{RESULTS}/native-memory2.txt", "w").write(out)
        report("memory-recalled", "Ana" in out.split("¿Cómo se llama mi hermana?", 1)[-1], out[-200:])

        # Vision: the screenshot of the OSYR session
        p = subprocess.run(["python3", "-B", "-c", f"import sys; sys.path.insert(0,'{LIB}'); "
                            "from osyr.cli import main; sys.exit(main())",
                            "ai", "look", "--file", f"{ROOT}/tests/data/osyr-session.png",
                            "What words are written at the top of the screen?", "--json"],
                           capture_output=True, text=True, timeout=600,
                           env=dict(os.environ, OSYR_LLAMA_PORT=str(port), OSYR_VISION_PORT=str(vport),
                                    XDG_CONFIG_HOME=f"{tmp}/cfg"))
        try:
            ans = json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            ans = {}
        text = (ans.get("data") or {}).get("answer", "")
        open(f"{RESULTS}/native-look.txt", "w").write(text or p.stdout + p.stderr)
        report("look-sees-screen", ans.get("ok") and re.search(r"OSYR|TERMINAL|LOGON", text, re.I),
               (text or p.stderr)[-200:])

        # Voice: the image's espeak says a sentence, the image's asr-server (Cohere Transcribe) transcribes it,
        # through OSYR's own path (talk.Stt on a Unix socket)
        spoken = f"{tmp}/voice.wav"
        espeak_env = dict(os.environ, ESPEAK_DATA_PATH=f"{TARGET}/usr/share")
        subprocess.run(target_cmd(f"{TARGET}/usr/bin/espeak", "-v", "es", "-s", "140", "-w", spoken,
                                  "Hola, esto es una prueba de voz del sistema."),
                       env=espeak_env, capture_output=True, timeout=60)
        resample_16k(spoken, f"{tmp}/voice16.wav")
        asr = f"{tmp}/asr-server"
        with open(asr, "w") as f:
            f.write("#!/bin/sh\nexec env GGML_BACKEND_PATH=" + shlex.quote(f"{TARGET}/opt/asr/lib/libggml-cpu-{variant}.so")
                    + " " + shlex.join(target_cmd(f"{TARGET}/opt/asr/bin/asr-server")) + ' "$@"\n')
        os.chmod(asr, 0o755)
        p = subprocess.run(["python3", "-B", "-c", f"""
import sys, wave
sys.path.insert(0, {LIB!r})
from osyr import talk, voice
voice.MODEL_DIR = {MODELS + '/stt'!r}
s = talk.Stt(server={asr!r}, threads=4)
if not s.start(wait=180):
    sys.exit("start: " + str(s.why))
w = wave.open({tmp + '/voice16.wav'!r})
try:
    print(s.transcribe(w.readframes(w.getnframes()), "auto")[0])
finally:
    s.stop()
"""], capture_output=True, text=True, timeout=400, env=dict(os.environ, XDG_RUNTIME_DIR=tmp))
        open(f"{RESULTS}/native-voice.txt", "w").write(p.stdout + "\n---\n" + p.stderr[-2000:])
        report("voice-transcribes", "prueba" in p.stdout.lower(), p.stdout.strip()[:120] or p.stderr[-200:])

        # Chat against an external provider (simulated OpenAI server with X-API-Key)
        mport = free_port()
        mock = subprocess.Popen(["python3", "-B", f"{ROOT}/tests/mock_openai.py", str(mport)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(mock)
        time.sleep(1)
        cli = ["python3", "-B", "-c", f"import sys; sys.path.insert(0,'{LIB}'); from osyr.cli import main; sys.exit(main())"]
        cenv = dict(os.environ, XDG_CONFIG_HOME=f"{tmp}/cfg")
        subprocess.run(cli + ["ai", "add", "mock", "--url", f"http://127.0.0.1:{mport}/v1", "--api-key",
                              "secret123", "--key-header", "X-API-Key"], env=cenv, capture_output=True)
        subprocess.run(cli + ["ai", "use", "mock", "--confirm", "send-mock"], env=cenv, capture_output=True)
        # (the conversations above were held with the local model: the chat asks before it tells
        # a remote provider about the last one; no, and the conversation that follows is the mock's)
        ok, out = pty_run(chat, dict(chat_env, XDG_CONFIG_HOME=f"{tmp}/cfg"),
                          [(rb"to mock, so the assistant remembers it\? \[y/N\] $", "n"), (rb"> $", "hello"),
                           (rb"Remote answer", "/exit")], timeout=60)
        # (17 Dec 2026: the start screen's footer names the provider, in the chat's language, as the bar names it:
        # "● Assistant: MOCK 35B", osyr/ai.py assistant_label)
        report("chat-remote-provider", ok and re.search(r"● \w+: MOCK 35B", out), out[-200:])
        report("chat-remote-asks-before-digest", "held on this computer" in out, out[-400:])

        # Switching to a remote provider while the local model is still warming up
        # (/pair right after opening the chat on a slow CPU): the remote answers at once
        sport = free_port()
        slow = subprocess.Popen(["python3", "-B", f"{ROOT}/tests/slow_llama.py", str(sport), "60"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(slow)
        time.sleep(1)
        subprocess.run(cli + ["ai", "use", "local"], env=cenv, capture_output=True)
        t0 = time.time()
        ok, out = pty_run(chat, dict(chat_env, OSYR_LLAMA_PORT=str(sport), XDG_CONFIG_HOME=f"{tmp}/cfg"),
                          [(rb"> $", "/ai mock"), (rb"\[y/N\]", "y"), (rb"> $", "hello"),
                           (rb"(Remote answer|Local answer)", "/exit")], timeout=50)
        report("chat-switch-during-warmup", ok and "Remote answer" in out and time.time() - t0 < 30,
               f"{time.time() - t0:.0f} s; " + out[-200:])

        # Code update without a restart: the files of v0.30.1 (fonts, a unit, the chat).
        # It asked for one because etc/fonts was unknown
        p = subprocess.run(["python3", "-B", "-c", "import json,sys; sys.path.insert(0, sys.argv[1]); "
                            "from osyr import live; print(json.dumps(live.plan(sys.argv[2:])))", LIB,
                            "etc/fonts/local.conf", "etc/osyr/diag.conf", "usr/bin/osyr-chat",
                            "etc/systemd/system/osyr-update-check.service", "usr/share/osyr/help.md"],
                           capture_output=True, text=True)
        plan = json.loads(p.stdout or "{}")
        report("live-update-no-reboot", plan.get("reboot") == [] and plan.get("units") == ["osyr-update-check.service"],
               p.stdout.strip() or p.stderr[-200:])

        # Saved fixed prompt: the first time it is processed and saved; the second time
        # it is restored and a new message only processes the question
        probe = (f"import importlib.machinery as M, importlib.util as U, json\n"
                 f"l=M.SourceFileLoader('c','{OVERLAY}/usr/bin/osyr-chat'); m=U.module_from_spec(U.spec_from_loader('c',l)); l.exec_module(m)\n"
                 f"m.warm_prefix(); m.warm_prefix()\n"
                 # another request in between (like /look or the diag): it goes to slot 1 and does not clear the chat's
                 f"m.local_post('/completion', {{'prompt': 'An unrelated request. ' * 40, 'n_predict': 1, 'id_slot': 1}})\n"
                 f"r=m.local_post('/v1/chat/completions', {{'messages': [{{'role':'system','content':m.system_prompt()}}, {{'role':'user','content':'Hello'}}], "
                 f"'tools': m.tools_now(), 'max_tokens': 8, 'chat_template_kwargs': {{'enable_thinking': False}}, 'id_slot': m.SLOT}})\n"
                 f"print(json.dumps(r['timings']))")
        r = subprocess.run(["python3", "-B", "-c", probe], capture_output=True, text=True, timeout=600,
                           env=dict(chat_env, OSYR_LLAMA_PORT=str(port)))
        saved = glob.glob(f"{slots}/prefix-*.bin")
        try:
            processed = json.loads(r.stdout.strip().splitlines()[-1])["prompt_n"]
        except (ValueError, IndexError, KeyError):
            processed = None
        report("prefix-warm", processed is not None and processed < 60,
               f"processed={processed} saved_to_disk={len(saved)} {r.stderr[-200:]}")
        # Without --mmproj on the agent's server, llama.cpp does save the state to disk
        # (one per distinct fixed prompt: before and after the memory test)
        report("prefix-saved-to-disk", len(saved) >= 1, f"saved_to_disk={len(saved)}")

        # osyr-hwtest: the model test (two messages; the second does not reread everything)
        hw_state = f"{tmp}/hwstate"
        r = subprocess.run(["python3", "-B", f"{OVERLAY}/usr/bin/osyr-hwtest", "--auto", "--no-send", "--only", "model"],
                           capture_output=True, text=True, timeout=900,
                           env=dict(chat_env, OSYR_LLAMA_PORT=str(port), PYTHONPATH=LIB, XDG_STATE_HOME=hw_state))
        try:
            hw = {x["test"]: x for x in json.load(open(f"{hw_state}/osyr/hwtest/last.json"))["results"]}
        except (OSError, ValueError, KeyError):
            hw = {}
        report("hwtest-model", hw.get("model", {}).get("state") == "ok"
               and hw.get("model-cache", {}).get("state") == "ok", (r.stdout + r.stderr)[-300:])
    except (IndexError, OSError) as e:
        report("native-setup", False, str(e))
    finally:
        for p in procs:
            p.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def resample_16k(src, dst):
    """Mono WAV at 16 kHz (what the speech recogniser wants), with linear interpolation."""
    try:
        with wave.open(src) as w:
            rate, n = w.getframerate(), w.getnframes()
            data = struct.unpack(f"<{n}h", w.readframes(n))
    except (OSError, wave.Error, struct.error):
        return
    out_n = int(n * 16000 / rate)
    res = []
    for i in range(out_n):
        x = i * rate / 16000
        j = int(x)
        a, b = data[min(j, n - 1)], data[min(j + 1, n - 1)]
        res.append(int(a + (b - a) * (x - j)))
    with wave.open(dst, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack(f"<{len(res)}h", *res))


# --- VM phase ----------------------------------------------------------------------------

class Serial:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(path)
        self.s.settimeout(1)
        self.buf = b""

    def wait(self, pat, seconds):
        end = time.time() + seconds
        while time.time() < end:
            try:
                d = self.s.recv(65536)
                if d:
                    self.buf += d
            except socket.timeout:
                pass
            if re.search(pat, self.buf):
                return True
        return False

    def send(self, text, seconds=120):
        """Types text and Enter on the serial line. QEMU stops reading the socket while the guest's serial port is
        full (a busy guest without KVM reads it late), so a short stall is waited out, up to `seconds`: with sendall
        and the 1 s timeout, one such stall ended the whole part (18 Dec 2026, "install-setup: timed out")."""
        data = memoryview(text.encode() + b"\r")
        end = time.time() + seconds
        while data:
            try:
                data = data[self.s.send(data):]
            except socket.timeout:
                if time.time() >= end:
                    raise

    def text(self):
        txt = re.sub(r"\x1b(\[[0-9;?]*[A-Za-z]|\][^\\]*\\)", "", self.buf.decode(errors="replace"))
        return txt.replace("\r", "")


def monitor(path, cmd):
    m = socket.socket(socket.AF_UNIX)
    m.connect(path)
    time.sleep(0.5)
    m.recv(4096)
    m.send((cmd + "\n").encode())
    time.sleep(2)
    m.close()


def screenshot(mon, dest, tmp):
    """The VM's screen through the QEMU monitor, saved as PNG at dest (as PPM beside it without PIL). Never fails."""
    ppm = os.path.join(tmp, f"screendump-{os.getpid()}-{time.time_ns()}.ppm")
    try:
        monitor(mon, f"screendump {ppm}")
        try:
            from PIL import Image  # only to save the screenshot as PNG
            Image.open(ppm).save(dest)
        except Exception:
            shutil.copy(ppm, os.path.splitext(dest)[0] + ".ppm")
    except OSError:
        pass


def noboot(s, mon, tmp, name):
    """A boot that never reached its login prompt: the serial text so far goes to {name}-serial-noboot.txt and the
    screen to {name}-noboot.png in the results (15 Dec 2026: 'no login prompt' and nothing kept to look at). Returns
    the serial's last 300 characters, for the failure's detail."""
    text = s.text()
    try:
        with open(f"{RESULTS}/{name}-serial-noboot.txt", "w") as f:
            f.write(text)
    except OSError:
        pass
    screenshot(mon, f"{RESULTS}/{name}-noboot.png", tmp)
    return text[-300:]


QEMU_KEYS = {"\n": "ret", " ": "spc", "-": "minus", "_": "shift-minus", ".": "dot", ",": "comma", "/": "slash",
             "=": "equal", "+": "shift-equal", ";": "semicolon", ":": "shift-semicolon", "'": "apostrophe",
             '"': "shift-apostrophe", "!": "shift-1", "@": "shift-2", "#": "shift-3", "$": "shift-4",
             "%": "shift-5", "^": "shift-6", "&": "shift-7", "*": "shift-8", "(": "shift-9", ")": "shift-0",
             "?": "shift-slash", "\t": "tab"}


# The keys that type ch on a Spanish layout where it differs from US (the login screen follows the console's
# keymap, /etc/vconsole.conf: es after the first start's default; QEMU's sendkey names US positions)
QEMU_KEYS_ES = {"-": "slash", "_": "shift-slash", "\n": "ret", " ": "spc", ".": "dot", ",": "comma"}


def qemu_key(ch, layout="us"):
    """The QEMU monitor's name of the key that types ch on the guest's layout (us or es)."""
    if layout == "es":
        if ch in QEMU_KEYS_ES:
            return QEMU_KEYS_ES[ch]
        if not (ch.isascii() and ch.isalnum()):
            raise ValueError(f"no es key for {ch!r}")
    if ch in QEMU_KEYS:
        return QEMU_KEYS[ch]
    if ch.isascii() and ch.isalnum():
        return f"shift-{ch.lower()}" if ch.isupper() else ch
    raise ValueError(f"no key for {ch!r}")


def sendkeys(path, text, layout="us"):
    """Types text on the VM's keyboard (tty1) through the QEMU monitor; a newline is Enter. layout: the guest's
    keyboard layout (guest_layout())."""
    m = socket.socket(socket.AF_UNIX)
    m.connect(path)
    time.sleep(0.5)
    m.recv(4096)
    for ch in text:
        m.send(f"sendkey {qemu_key(ch, layout)}\n".encode())
        time.sleep(0.15)
    time.sleep(1)
    m.close()


def monitor_keys(path, *names):
    """Presses keys by their QEMU names (arrows, ret, esc) on the VM's keyboard through the monitor."""
    m = socket.socket(socket.AF_UNIX)
    m.connect(path)
    time.sleep(0.5)
    m.recv(4096)
    for k in names:
        m.send(f"sendkey {k}\n".encode())
        time.sleep(0.3)
    time.sleep(1)
    m.close()


def guest_layout(s):
    """The login screen's keyboard layout on the guest: the console's keymap (login.console_keyboard), us or es."""
    out = serial_run(s, "sed -n 's/^KEYMAP=\"\\{0,1\\}\\([a-z-]*\\).*/LAYOUT=\\1/p' /etc/vconsole.conf")
    m = re.search(r"^LAYOUT=(\S+)", out, re.M)
    return "es" if m and m.group(1) == "es" else "us"


def serve_repo(tmp):
    """A git repo that can be served over HTTP: the current one + a test commit."""
    repo = f"{tmp}/www/osyr.git"
    subprocess.run(["git", "clone", "-q", "--bare", ROOT, repo], check=True)
    work = f"{tmp}/work"
    subprocess.run(["git", "clone", "-q", repo, work], check=True)
    f = f"{work}/board/osyr/rootfs-overlay/usr/bin/osyr-test-update"
    open(f, "w").write("#!/bin/sh\necho 'update OK'\n")
    os.chmod(f, 0o755)
    g = ["git", "-C", work, "-c", "user.name=test", "-c", "user.email=test@osyr"]
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["commit", "-qm", "test update"], check=True)
    subprocess.run(g + ["push", "-q", "origin", "HEAD:main"], check=True)
    subprocess.run(["git", "-C", repo, "update-server-info"], check=True)
    open(f"{tmp}/www/vm-checks.sh", "w").write(vm_script())


def vm():
    say("== vm: the image in QEMU (16 GiB disk over it)" + (f", only {' '.join(ONLY)}" if ONLY else ""))
    if not os.path.exists(IMAGE):
        report("vm-image", False, "no image: run 'make' first")
        return
    tmp = tempfile.mkdtemp(prefix="osyr-vm-")
    procs = []
    try:
        serve_repo(tmp)
        hport, mport = free_port(), free_port()
        web = subprocess.Popen(["python3", "-m", "http.server", str(hport), "--bind", "127.0.0.1",
                                "--directory", f"{tmp}/www"],
                               stdout=subprocess.DEVNULL, stderr=open(f"{RESULTS}/vm-http.log", "w"))
        procs.append(web)
        procs.append(subprocess.Popen(["python3", "-B", f"{ROOT}/tests/mock_openai.py", str(mport)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        # Pairing receiver (osyr ai pair) like the one on the VPS
        pport = free_port()
        os.makedirs(f"{tmp}/diag")
        open(f"{tmp}/diag.token", "w").write("test-token-0123456789")
        procs.append(subprocess.Popen(["python3", "-I", f"{ROOT}/scripts/diag-server.py", "--port", str(pport),
                                       "--dir", f"{tmp}/diag", "--token-file", f"{tmp}/diag.token",
                                       "--public-url", f"http://10.0.2.2:{pport}"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        ser, mon, wav = f"{tmp}/serial.sock", f"{tmp}/monitor.sock", f"{RESULTS}/vm-audio.wav"
        kvm = ["-enable-kvm", "-cpu", "host"] if os.access("/dev/kvm", os.W_OK) else NO_KVM_CPU
        # Without KVM each virtual CPU is a VPS thread: more CPUs, faster test.
        # 12 of 16 by default: the VPS also runs the llama of llama-hardened.
        smp = os.environ.get("OSYR_TEST_SMP", "12")
        # USB stick (FAT, label OSYRTEST, with hello.txt): it has to mount by itself.
        # With a partition table (MBR, one FAT32 partition from 1 MiB), like a real
        # one: without it, Linux sometimes takes the boot sector for a table
        stick = f"{tmp}/stick.img"
        size = 64 * 1024 ** 2
        with open(stick, "wb") as f:
            f.truncate(size)
            f.seek(446)
            f.write(bytes([0, 0, 0, 0, 0x0c, 0, 0, 0]) + (2048).to_bytes(4, "little")
                    + (size // 512 - 2048).to_bytes(4, "little"))
            f.seek(510)
            f.write(b"\x55\xaa")
        part = f"{stick}@@1M"
        subprocess.run(["mformat", "-i", part, "-F", "-v", "OSYRTEST", "::"], check=True)
        with open(f"{tmp}/hello.txt", "w") as f:
            f.write("hello from the stick\n")
        subprocess.run(["mcopy", "-i", part, f"{tmp}/hello.txt", "::hello.txt"], check=True)
        # The VM's disk is the image on a 16 GiB device, as on a USB stick: a qcow2 file over it
        # (osyr.img is never written), larger than the image, so osyr-growroot grows the root
        # into it at boot ([system] disk-grown). Without qemu-img: the image itself, in snapshot.
        overlay = f"{tmp}/disk.qcow2"
        mk = subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", IMAGE, "-F", "raw", overlay,
                             str(VM_DISK_GIB) + "G"], capture_output=True, text=True) \
            if shutil.which("qemu-img") else None
        if mk is not None and mk.returncode == 0:
            disk = f"file={overlay},format=qcow2,if=virtio"
        else:
            say(f"INFO no {VM_DISK_GIB} GiB disk for the VM ({(mk.stderr.strip() if mk else 'no qemu-img')[-200:]}): "
                "the image as it is")
            disk = f"file={IMAGE},format=raw,if=virtio,snapshot=on"
        qemu = subprocess.Popen(["qemu-system-x86_64", *kvm, "-m", "6G", "-smp", smp,
                                 "-drive", disk,
                                 "-device", "qemu-xhci,id=xhci",
                                 "-drive", f"if=none,id=stick,file={stick},format=raw",
                                 "-device", "usb-storage,bus=xhci.0,drive=stick",
                                 # two displays: extend, mirror, turn one off
                                 "-device", "virtio-vga,max_outputs=2", "-display", "none",
                                 "-audiodev", f"wav,id=snd0,path={wav}",
                                 "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0",
                                 "-monitor", f"unix:{mon},server,nowait",
                                 "-serial", f"unix:{ser},server,nowait",
                                 "-nic", "user,model=virtio-net-pci"],
                                stdout=subprocess.DEVNULL, stderr=open(f"{RESULTS}/qemu.log", "w"))
        procs.append(qemu)
        time.sleep(2)
        s = Serial(ser)
        # (without KVM 600 s ran out on a loaded VPS, 15 Dec 2026: 900)
        end = time.time() + (600 if kvm else 900)
        while not s.wait(rb"login: $", 15):
            s.send("")
            if time.time() > end or qemu.poll() is not None:
                tail = noboot(s, mon, tmp, "vm")   # (the screen only while QEMU still runs)
                report("vm-boots", False, f"no login prompt{' (QEMU ended)' if qemu.poll() is not None else ''}; "
                                          f"serial's end: {tail}")
                return
        report("vm-boots", True)
        time.sleep(60)  # graphical session, user services and model
        s.send("osyr")
        s.wait(rb"Password: ", 30)
        s.send("osyr")
        s.wait(rb"\$ $", 60)
        s.buf = b""
        # Downloaded to a file and with stdin from /dev/null: with 'curl | sh', a
        # command that reads standard input eats a piece of the script itself
        s.send(f"curl -s -o /tmp/vm-checks.sh http://10.0.2.2:{hport}/vm-checks.sh && HOST=10.0.2.2 "
               f"GITPORT={hport} MOCKPORT={mport} PAIRPORT={pport} sh /tmp/vm-checks.sh </dev/null 2>&1; "
               f"echo CHECKS-END")
        # (\n in front: not the echo of the command. 120 min: without KVM the checks took 46 min
        # before the box ones, which download Debian and install two programs)
        # (without KVM, v0.60's sections took about three and a half hours on the VPS, 15 Dec 2026: five then)
        s.wait(rb"\nCHECKS-END\r?\n", 7200 if kvm else 18000)
        out = s.text()
        open(f"{RESULTS}/vm-checks.txt", "w").write(out)
        for m in re.finditer(r"^(PASS|FAIL) (\S+)(?:: (.*))?$", out, re.M):
            report(m.group(2), m.group(1) == "PASS", m.group(3) or "")
        if "CHECKS DONE" not in out:
            report("vm-checks-complete", False, "the script did not finish")
        # What the checks measured (the box's room, the voice's speed) and whether the host's web server
        # (the git repository of [update]) was still there: on Lambda only this log comes back, and on
        # 7 and 8 Dec [update] could not reach it (connection refused) with nothing else to go on
        for m in re.finditer(r"^INFO .*$", out, re.M):
            say(m.group(0)[:300])
        say(f"INFO the VM's web server on the host: "
            + ("running" if web.poll() is None else f"ended with {web.returncode}")
            + f", {open(f'{RESULTS}/vm-http.log', errors='replace').read().count(' HTTP/')} requests, last lines: "
            + " | ".join(open(f"{RESULTS}/vm-http.log", errors="replace").read().splitlines()[-3:])[:400])
        marks = [(m[1], int(m[2])) for m in re.finditer(r"^SECTION (\S+) (\d+)$", out, re.M)]
        took = sorted(((b[1] - a[1], a[0]) for a, b in zip(marks, marks[1:])), reverse=True)
        if took:
            say("Minutes per section: " + ", ".join(f"{name} {secs / 60:.1f}" for secs, name in took))

        # First boot: new password and root locked
        if want("firstboot"):
            s.buf = b""
            s.send("osyr-firstboot --force")
            # (the sentence that the password is known to everyone comes first: the image is as it ships)
            steps = [(rb"known to everyone until you change it(.|\n)*can make mistakes(.|\n)*Press Enter to continue\. $", ""),
                     (rb"Language \(number, Enter to keep\): $", ""),
                     (rb"Keyboard \(number, Enter to keep\): $", ""),
                     (rb"Time zone \(number, Enter to keep\): $", ""),
                     # the password step cannot be skipped: Enter, the factory one and a keyboard row are
                     # refused, each time with the reason, and the question comes back
                     # (v0.60: 12 characters at least, osyr/factorypw.py)
                     (rb"New password: $", ""),
                     (rb"At least 12 characters\.\r?\nNew password: $", "osyrosyrosyr"),
                     (rb"Not that one(.|\n)*New password: $", "qwertyuiop12"),
                     (rb"Too easy(.|\n)*New password: $", FIRSTBOOT_PW),
                     # one * per character: you can see that you are typing
                     (rb"New password: \*{16}\r?\nRepeat it: $", FIRSTBOOT_PW),
                     (rb"Repeat it: \*{16}\r?\n", None), (rb"Password changed", None)]
            ok = True
            for pat, ans in steps:
                if not s.wait(pat, 120):
                    ok = False
                    break
                if ans is not None:
                    s.send(ans)
            report("firstboot-password", ok, s.text()[-300:])
            # Last step: the model is measured (slow without KVM) and the choices are shown;
            # when a server is recommended it asks whether to pair now (Enter: no)
            shown = s.wait(rb"another machine now\? \[y/N\] $|in the chat: /ai advise\r?\n", 1200)
            if re.search(rb"\[y/N\] $", s.buf):
                s.send("")
            report("firstboot-assistant", shown and "Could not check it now" not in s.text(), s.text()[-400:])
            s.wait(rb"\$ $", 120)
            s.buf = b""
            s.send(f"echo {FIRSTBOOT_PW} | sudo -S -p '' grep '^root:' /etc/shadow | cut -d: -f2 | cut -c1; echo FB-END")
            s.wait(rb"\nFB-END\r?\n", 60)
            report("firstboot-root-locked", re.search(r"^!$", s.text(), re.M) is not None, s.text()[-200:])
            # The factory password no longer opens anything; root is locked for passwd too
            s.buf = b""
            # (v0.60: passwd is OSYR's wrapper and answers only about the caller: root's line read from /etc/shadow)
            s.send("echo osyr | sudo -S -k -p '' true; echo FACTORY-RC=$?; "
                   f"echo ROOTPW=$(echo {FIRSTBOOT_PW} | sudo -S -p '' sh -c \"grep '^root:' /etc/shadow | cut -d: -f2 | cut -c1\"); "
                   "echo FB-END")
            s.wait(rb"\nFB-END\r?\n", 60)
            report("firstboot-factory-sudo-refused", re.search(r"FACTORY-RC=[1-9]", s.text()) is not None
                   and re.search(r"^ROOTPW=!", s.text(), re.M) is not None, s.text()[-300:])
            # The warning of `osyr sys status` goes away by itself when the password changes
            # (osyr-factory-check.path watches /etc/shadow)
            time.sleep(5)
            s.buf = b""
            s.send("osyr sys status; test -e /run/osyr/factory-password; echo FLAG-RC=$?; echo FB-END")
            s.wait(rb"\nFB-END\r?\n", 60)
            report("firstboot-factory-warning-cleared", "Nothing needs your attention" in s.text()
                   and "FLAG-RC=1" in s.text(), s.text()[-300:])
            # `osyr security status` now passes the two checks that [secstatus] (run before this, with the factory
            # password) must see fail: no account with the factory password, root locked
            s.buf = b""
            s.send(f"echo {FIRSTBOOT_PW} | sudo -S -p '' osyr security status --all --json 2>/dev/null | tail -1 | python3 -c "
                   "'import json,sys; d=json.loads(sys.stdin.read()); "
                   "print(\"SS\", *sorted(c[\"id\"]+\"=\"+c[\"state\"] for c in d[\"data\"][\"checks\"] "
                   "if c[\"id\"] in (\"login.no_factory_password\", \"admin.root_login_off\")))'; echo FB-END")
            s.wait(rb"\nFB-END\r?\n", 120)
            report("firstboot-secstatus-factory-gone",
                   "SS admin.root_login_off=pass login.no_factory_password=pass" in s.text(), s.text()[-300:])

        monitor(mon, f"screendump {tmp}/screen.ppm")
        try:
            from PIL import Image  # only to save the screenshot as PNG
            Image.open(f"{tmp}/screen.ppm").save(f"{RESULTS}/vm-screen.png")
        except Exception:
            shutil.copy(f"{tmp}/screen.ppm", f"{RESULTS}/vm-screen.ppm")
        monitor(mon, "quit")
        qemu.wait(30)
        if want("sound"):
            report("audio-reaches-speakers", audio_has_sound(wav), "the recorded output is silent")
    except (OSError, subprocess.SubprocessError) as e:
        report("vm-setup", False, str(e))
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
        shutil.rmtree(tmp, ignore_errors=True)


# --- Install phase: osyr-install from the USB stick to a second disk -----------------

# Seat devices for a boot that logs people in by the login screen: a sound card (no sound out of it) and a GPU with a
# render node. A camera is QEMU-less: device_access() loads vivid, the kernel's test camera.
SEAT_DEVICES = ["-audiodev", "none,id=snd0", "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0",
                "-vga", "none", "-device", "virtio-vga"]


def device_access(s, sudo):
    """{device: [user, ...]}: who has logind's access list (uaccess) on the sound card, the render node and a camera.
    v0.60: people are in none of audio/video/render; only the person of seat0's active session may open them."""
    out = serial_run(s, f"{sudo} sh -c 'test -e /dev/video0 || modprobe vivid n_devs=1 node_types=0x1; "
                        "udevadm settle -t 30'; sleep 2; "
                        "for d in /dev/snd/controlC0 /dev/snd/pcmC0D0p /dev/dri/renderD128 /dev/video0; do "
                        "echo ACL $d $(getfacl -cp $d 2>&1 | sed -n 's/^user:\\([^:][^:]*\\):.*/\\1/p' | tr '\\n' ,).; done",
                     120)
    found = {}
    for m in re.finditer(r"^ACL (\S+) (\S*)\.$", out, re.M):
        found[m.group(1)] = [u for u in m.group(2).split(",") if u]
    return found, out

def qemu_boot(tmp, drives, uefi=False, name="vm", fmt="raw", devices=()):
    """QEMU with some disks (the first one boots), the serial console on a socket and the
    monitor on {tmp}/{name}-monitor.sock (sendkeys: typing at tty1). devices: more QEMU arguments."""
    ser = f"{tmp}/{name}.sock"
    fw = []
    if uefi:
        code = "/usr/share/OVMF/OVMF_CODE_4M.fd"
        shutil.copy("/usr/share/OVMF/OVMF_VARS_4M.fd", f"{tmp}/{name}-vars.fd")
        fw = ["-drive", f"if=pflash,format=raw,readonly=on,file={code}",
              "-drive", f"if=pflash,format=raw,file={tmp}/{name}-vars.fd"]
    kvm = ["-enable-kvm", "-cpu", "host"] if os.access("/dev/kvm", os.W_OK) else NO_KVM_CPU
    disks = []
    for path, snapshot in drives:
        disks += ["-drive", f"file={path},format={fmt},if=virtio" + (",snapshot=on" if snapshot else "")]
    q = subprocess.Popen(["qemu-system-x86_64", *kvm, "-m", "6G", "-smp", os.environ.get("OSYR_TEST_SMP", "12"),
                          *fw, *disks, *devices, "-display", "none", "-serial", f"unix:{ser},server,nowait",
                          "-monitor", f"unix:{tmp}/{name}-monitor.sock,server,nowait",
                          "-nic", "user,model=virtio-net-pci"],
                         stdout=subprocess.DEVNULL, stderr=open(f"{RESULTS}/qemu-{name}.log", "w"))
    time.sleep(2)
    return q, Serial(ser)


# The installer refuses to copy the factory password to a disk, so the tests that install first
# give the USB system a password of its own (and lock root, as the first start does)
INSTALL_PW = "install-test-pw1"
# The stick's password chosen in osyr-firstboot ([firstboot] of the vm phase): passes the v0.60 rule
FIRSTBOOT_PW = "willow-beacon-27"
# v0.60: osyr-install makes the disk's first person (an administrator) by name; the USB's osyr is not carried. Its
# password passes the rule (12 characters, not the name, not mostly easy words), and the recovery phrase is written
# to a NEW file (--user-phrase-file) instead of being typed back. Not "ana": the M2 block adds an "ana".
INSTALL_USER = "kim"
INSTALL_USER_PW = "copper-lantern-fjord-63"
INSTALL_USER_ARGS = "--user kim --user-password-file /tmp/upw --user-phrase-file"


def user_files(s, phrase="/tmp/uph"):
    """The first person's password file (and the phrase file's name, which must not exist yet)."""
    serial_run(s, f"umask 077; printf '%s\\n' '{INSTALL_USER_PW}' > /tmp/upw; "
                  f"echo {INSTALL_PW} | sudo -S -p '' rm -f {phrase}; sudo -k")
# The /home passphrase of the encrypted install: it must pass the installer's rule (12 characters, not mostly easy
# words: "test-passphrase" no longer does, it is "test" once "passphrase" is taken out)
INSTALL_PP = "kettle-river-lamp-7"
# osyr/privstate.py: the system's personal places bound from the encrypted /home
PRIVATE_PLACES = ("/var/lib/iwd", "/var/lib/bluetooth", "/var/spool/cron", "/var/log/journal", "/var/cache/private/osyr-llama")


# The USB's first start answered before the encrypted install (osyr/carry.py carries it to the first person): a
# language (English: the checks after it read English messages), a keyboard, a look, a provider WITH a key (a test value,
# the active one on the stick: the install is scripted, so it is carried but the disk starts with the local model), its flag; and a chat, which must NOT be carried. The plain install runs from a fresh USB (snapshot):
# nothing answered there, nothing carried.
CARRY_KEY = "sk-qemu-carry-test-0123456789abcdef"
CARRY_AI = json.dumps({"active": "carrytest", "providers": {"carrytest": {
    "url": "https://llm.invalid/v1", "model": "m", "key_header": "Authorization", "api_key": CARRY_KEY,
    "context": 8192}}})


def stick_answers(s):
    """As osyr-firstboot and /pair leave the USB's home (written directly: the wizard waits in the desktop's window)."""
    return serial_run(s, "mkdir -p ~/.config/osyr ~/.config/sway/config.d ~/.local/state/osyr ~/.local/share/osyr/chats; "
                         "printf 'LANG=en_US.UTF-8\\n' > ~/.config/osyr/lang; "
                         "printf 'input type:keyboard xkb_layout fr\\n' > ~/.config/sway/config.d/10-osyr-keyboard.conf; "
                         "printf 'THEME=light\\nACCENT=teal\\n' > ~/.config/osyr/theme.conf; "
                         f"(umask 077; printf '%s' '{CARRY_AI}' > ~/.config/osyr/ai.json); "
                         "echo private > ~/.local/share/osyr/chats/carry-test.txt; "
                         "touch ~/.local/state/osyr/firstboot-done; echo STICK-ANSWERED")


def carry_checks(s, password, carried=True):
    """On the disk, logged in as the first person: what the USB's first start answered is in their home (the provider's
    key in ai.json 0600, theirs), the chat is not, both first-start flags are there, osyr-firstboot asks nothing, and
    the key is nowhere outside the home. carried=False (the USB's first start not done): no flag, nothing carried."""
    sudo = f"echo '{password}' | sudo -S -p ''"
    out = serial_run(s, "cat ~/.config/osyr/lang 2>&1; grep -o 'xkb_layout [a-z]*' ~/.config/sway/config.d/10-osyr-keyboard.conf; "
                        "grep '^THEME=' ~/.config/osyr/theme.conf; stat -c 'AI=%U %a' ~/.config/osyr/ai.json; "
                        "osyr ai list --json | tail -1; "
                        "test -e ~/.local/state/osyr/firstboot-done && echo HOME-FLAG; "
                        "test -e /var/lib/osyr/machine-setup-done && echo MACHINE-FLAG; "
                        "test -e ~/.local/share/osyr/chats/carry-test.txt && echo CHAT-CARRIED; "
                        "timeout 60 osyr-firstboot </dev/null > /tmp/fb-out 2>&1; echo FB-RC=$?; "
                        "echo FB-SAID=$(grep -c 'FIRST START' /tmp/fb-out); "
                        # (the key in a file of the person's /run/user, given to grep with -f: on sudo's command
                        # line it would be in the journal, which is searched too)
                        f"(umask 077; printf '%s\\n' '{CARRY_KEY}' > /run/user/$(id -u)/carry-key); "
                        f"echo LEAK=$({sudo} grep -rlsF -f /run/user/$(id -u)/carry-key /etc /var /root /home/.osyr-state "
                        "2>/dev/null | wc -l); rm -f /run/user/$(id -u)/carry-key",
                     300)
    open(f"{RESULTS}/install-carry{'' if carried else '-none'}.txt", "w").write(out)
    if carried:
        me = INSTALL_USER
        report("install-carry-answers", re.search(r"^LANG=en_US\.UTF-8\r?$", out, re.M) is not None
               and "xkb_layout fr" in out and re.search(r"^THEME=light\r?$", out, re.M) is not None, out[-500:])
        report("install-carry-provider-key", f"AI={me} 600" in out and '"carrytest"' in out
               and re.search(r'"name": "carrytest"[^}]*"api_key": true', out) is not None
               # (scripted install: carried, not in use; the question is only asked at a terminal)
               and re.search(r'"active": "local"', out) is not None, out[-500:])
        report("install-carry-flags", said(out, "HOME-FLAG") and said(out, "MACHINE-FLAG"), out[-300:])
        report("install-carry-first-start-asks-nothing", "FB-RC=0" in out and "FB-SAID=0" in out, out[-300:])
        report("install-carry-nothing-else", not said(out, "CHAT-CARRIED"), out[-300:])
        report("install-carry-key-only-in-home", "LEAK=0" in out, out[-300:])
    else:
        report("install-carry-none-without-first-start", not said(out, "HOME-FLAG") and not said(out, "MACHINE-FLAG")
               # (a line of its own: the echoed command holds "AI=%U" too)
               and re.search(r"^AI=\S+ \d+\r?$", out, re.M) is None, out[-400:])


def own_password(s):
    serial_run(s, f"echo osyr | sudo -S -p '' sh -c 'echo osyr:{INSTALL_PW} | chpasswd; usermod -L root'; sudo -k")


def serial_login(s, q, seconds=900, passphrase=None, password="osyr", user="osyr", new_password=None):
    """Waits for the login (first answering the /home passphrase if asked) and logs in as `user`
    (the USB stick and the older installs: osyr). new_password: the person's first login after an administrator
    chose `password` (osyr people add): the first-login steps are answered (first_login_change)."""
    end = time.time() + seconds
    asked = 0
    while time.time() < end and q.poll() is None:
        if passphrase and s.wait(rb"passphrase for", 5) and asked < 5:
            # wrong the first time: tries=0 must ask again
            s.send("wrong-passphrase" if asked == 0 else passphrase)
            asked += 1
            # when typing, systemd redraws the prompt (erases "press TAB"): it is not a
            # new question. If the new one arrived within these 2 s and were lost,
            # the Enter below counts as an empty attempt and it asks again.
            time.sleep(2)
            s.wait(rb"$^", 0.5)
            s.buf = s.buf.replace(b"passphrase for", b"")
            continue
        if s.wait(rb"login: $", 10):
            s.send(user)
            s.wait(rb"Password: ", 30)
            if new_password:
                s.buf = b""        # (the login's own "Password: " is not the first step's question)
                s.send(password)
                return first_login_change(s, password, new_password), asked
            # (the prompt waited for below must be the new shell's: the one of the shell before, printed after the
            # logout cleared the buffer, matched at once, and the next command was typed while login was still
            # checking the password: its first characters were lost, 16 Dec 2026 "ana@osyr:~$ o RUN-END")
            s.buf = b""
            s.send(password)
            # osyr's prompt is coloured: "$\e[0m ". Up to 5 min: without KVM the login
            # coincides with the start of the tty1 session (user services, model)
            return s.wait(rb"\$(\x1b\[[0-9;]*m)* ", 300), asked
        s.send("")
    return False, asked


PHRASE_RE = r"(?:[0-9A-Z]{4}-){13}[0-9A-Z]{4}"
# people.confirm_phrase's question (English on every console)
TYPE_BACK_RE = rb"type group number (\d+) of (\d+) \(Enter to see the phrase again, 'cancel' to stop\): $"


def console_prompt(key):
    """A regex for the text console's prompt `key` of the first-login steps (osyr/login.py CONSOLE_WORDS: current,
    new, again), exactly, at the end of what the console printed: the VM's language (the login mirror, else
    /etc/locale.conf, es_ES on the image) decides which of the seven shows, so any of them counts."""
    sys.path.insert(0, LIB)
    from osyr import login  # (standard library only)
    words = sorted({w[key] for w in login.CONSOLE_WORDS.values()}, key=len, reverse=True)
    return b"(?:^|\n)(?:" + b"|".join(re.escape(w.encode()) for w in words) + b")$"


def first_login_change(s, old, new, seconds=900):
    """The first login on a text console of a person an administrator made (/etc/profile.d/osyr-home.sh runs
    osyr-session --first-login): the current password, the new one and the new one again (login.CONSOLE_WORDS'
    exact prompts, each waited for: a serial read can end anywhere, after "Last login: " too; echo is already off
    when a prompt shows, so what is typed then is kept), then the person's own new recovery phrase shown once and two
    of its groups typed back (read from the console). True at the shell's prompt, with the phrase step done
    ("Recovery phrase checked")."""
    for key, secret in (("current", old), ("new", new), ("again", new)):
        if not s.wait(console_prompt(key), seconds):
            return False
        s.buf = b""
        s.send(secret)
    phrase = None
    end = time.time() + seconds
    while time.time() < end:
        if not s.wait(TYPE_BACK_RE + rb"|(\$(\x1b\[[0-9;]*m)* $)", max(1, end - time.time())):
            return False
        t = s.text()
        phrase = (re.findall(PHRASE_RE, t) or [phrase])[-1]
        m = re.search(TYPE_BACK_RE.decode(), t)
        if not m:
            return "Recovery phrase checked" in t
        if not phrase:
            return False
        s.buf = b""
        s.send(phrase.split("-")[int(m.group(1)) - 1])
    return False


def said(out, word):
    """True when the guest printed word on a line of its own (not just the echoed command that would print it)."""
    return re.search(rf"^{re.escape(word)}\r?$", out, re.M) is not None


def serial_run(s, cmd, seconds=120):
    s.buf = b""
    s.send(f"{cmd}; echo RUN-END")
    s.wait(rb"\nRUN-END\r?\n", seconds)
    return s.text()


def greeter_wait(pw, tries=180):
    """Shell: waits for the login screen's 'ready' mark. Its folder is the screen's own (0750 osyr-greeter): a person
    cannot look in it, so through sudo (the person's password once, then -n; each use renews sudo's five minutes)."""
    return (f"echo '{pw}' | sudo -S -p '' -v; for i in $(seq {tries}); do sudo -n test -e /run/osyr-greeter/ready && "
            "break; sleep 2; done")


def m2_user_units(s, q, mon, kb, ana_pw, keys, log_out_by_keys):
    """The units ana enabled (osyr-m2-probe.service, osyr-m2-once.service, osyr-m2-tick.timer: see m2-units-enabled)
    after the computer restarts: she logs in by the screen, then, logged out, on a text console (the serial line).
    Each time they are active, each started once (the counts in her new runtime folder), the timer waits for its time
    (its service never ran), and her session's osyr-user-units left its line. Before the fix (17 Dec 2026) none of
    them started: the user manager read its units while her home was still locked."""
    sudo = f"echo {INSTALL_USER_PW} | sudo -S -p ''"
    check = ("U=$(id -u ana); for i in $(seq 90); do sudo -n test -s /run/user/$U/m2-probe.count && "
             "sudo -n test -s /run/user/$U/m2-once.count && break; sleep 2; done; sleep 5; "
             "sudo -n -u ana env XDG_RUNTIME_DIR=/run/user/$U systemctl --user is-active osyr-m2-probe.service "
             "osyr-m2-tick.timer | sed 's/^/ACTIVE /'; "
             "echo COUNTS=$(sudo -n cat /run/user/$U/m2-probe.count 2>/dev/null | wc -l)"
             ",$(sudo -n cat /run/user/$U/m2-once.count 2>/dev/null | wc -l)"
             ",$(sudo -n cat /run/user/$U/m2-tick.count 2>/dev/null | wc -l); "
             "sudo -n grep -h '\"user-units\"' /home/ana/.local/state/osyr/tools.log | tail -n 2; "
             "echo UULINES=$(sudo -n grep -c '\"user-units\"' /home/ana/.local/state/osyr/tools.log)")

    def judge(name, out):
        ok = (len(re.findall(r"^ACTIVE active\r?$", out, re.M)) == 2 and re.search(r"^COUNTS=1,1,0\r?$", out, re.M)
              is not None and re.search(r'"tool": "user-units", "event": "ok", "code": "OK"', out) is not None)
        report(name, ok, out[-500:])

    s.buf = b""
    s.send(f"{sudo} systemctl reboot; echo REBOOT-RC=$?")
    ok, _ = serial_login(s, q, password=INSTALL_USER_PW, user=INSTALL_USER)
    open(f"{RESULTS}/m2-units-reboot.txt", "w").write(s.text())
    report("m2-units-reboot", ok, s.text()[-300:])
    if not ok:
        return
    # the screen: ana picked in its list, her password
    serial_run(s, greeter_wait(INSTALL_USER_PW, 150), 400)
    listed = serial_run(s, "/usr/lib/osyr/osyr-getty --people | sed 's/^/PERSON /'", 60)
    people = re.findall(r"^PERSON ([a-z_][a-z0-9_-]*)\s*$", listed, re.M)
    if "ana" not in people:
        report("m2-units-screen-login", False, listed[-300:])
        return
    # (the screen's ready mark is written once it is drawn; a margin as screen_back's before the first key)
    time.sleep(3)
    # The screen answers every typed password in its journal (accepted, wrong, locked, error); none means the keys
    # did not reach it (18 Dec 2026, v0.63.0: after the restart nothing was logged, ana's desktop never came and the
    # step could not tell why). Its answers are counted before and waited for after.
    answers = (f"echo '{INSTALL_USER_PW}' | sudo -S -p '' journalctl -b -t osyr-greeter --no-pager | grep -cE "
               "'login accepted|wrong password|login refused|login error|forgot password' | sed 's/^/ANSWERS=/'")

    def answered(before, seconds=180):
        out = ""
        for _ in range(seconds // 5):
            time.sleep(5)
            out = serial_run(s, answers + "; pgrep -u ana -x sway >/dev/null && echo ANA''-SWAY", 60)
            m = re.search(r"^ANSWERS=(\d+)", out, re.M)
            if (m and int(m.group(1)) > before) or said(out, "ANA-SWAY"):
                return True, out
        return False, out

    m = re.search(r"^ANSWERS=(\d+)", serial_run(s, answers, 60), re.M)
    before = int(m.group(1)) if m else 0
    keys(*(["down"] * people.index("ana")), "ret")
    time.sleep(3)
    sendkeys(mon, ana_pw + "\n", kb)
    ok, out = answered(before)
    report("m2-units-screen-keys-answered", ok, out[-300:])
    if not ok:
        # what the screen showed and whether the VM had a keyboard at all, then the keys once more (the first try
        # stays a failure above): the password alone (the list's Enter came, the password's did not), then Esc and
        # the list again (with nothing reached, that Enter chose the first person: Esc puts the list back on them)
        screenshot(mon, f"{RESULTS}/m2-units-screen-no-answer.png", os.path.dirname(mon))
        diag_out = serial_run(s, f"{sudo} -v; date +T=%T; sudo -n grep -E '^(N: Name|H: Handlers)' /proc/bus/input/devices; "
                                 "sudo -n dmesg | grep -iE 'i8042|atkbd|serio|input:' | tail -n 15; "
                                 "sudo -n journalctl -b -t osyr-greeter -t osyr-login -t greetd --no-pager "
                                 "-o short-precise | tail -n 15", 120)
        open(f"{RESULTS}/m2-diag-units-keys.txt", "w").write(diag_out)
        sendkeys(mon, ana_pw + "\n", kb)
        ok, out = answered(before)
        if not ok:
            screenshot(mon, f"{RESULTS}/m2-units-screen-no-answer-2.png", os.path.dirname(mon))
            keys("esc")
            time.sleep(3)
            keys(*(["down"] * people.index("ana")), "ret")
            time.sleep(3)
            sendkeys(mon, ana_pw + "\n", kb)
            ok, out = answered(before)
        open(f"{RESULTS}/m2-diag-units-keys.txt", "a").write(f"\n--- typed again: answered={ok}\n" + out)
    # (sudo primed again before the check: its five minutes run out while sway is waited for, 18 Dec 2026: every
    # sudo -n of the check then said "a password is required" and the counts read 0 whatever had started)
    out = serial_run(s, f"{sudo} -v; for i in $(seq 120); do pgrep -u ana -x sway >/dev/null && break; sleep 5; done; "
                        "pgrep -u ana -x sway >/dev/null && echo ANA''-SWAY; " + f"{sudo} -v; " + check, 900)
    open(f"{RESULTS}/m2-units-screen.txt", "w").write(out)
    report("m2-units-screen-login", said(out, "ANA-SWAY"), out[-300:])
    # (the console's check below reads only the user-units lines written after these: the screen login's own line
    # must not answer for the console's)
    m = re.search(r"^UULINES=(\d+)", out, re.M)
    uu_before = int(m.group(1)) if m else 0
    judge("m2-units-start-after-screen-login", out)
    # ana logs out (her units end with her manager, her runtime folder goes), then logs in on a text console
    log_out_by_keys("ana", "units")
    out = serial_run(s, f"{sudo} -v; U=$(id -u ana); for i in $(seq 60); do [ -d /run/user/$U ] || break; sleep 2; done; "
                        "[ -d /run/user/$U ] && echo RUNTIME''-LEFT", 200)
    report("m2-units-logout-ends-them", not said(out, "RUNTIME-LEFT"), out[-300:])
    s.buf = b""
    s.send("exit")       # (the serial console's first person logs out: the line's login comes back)
    ok, _ = serial_login(s, q, password=ana_pw, user="ana")
    open(f"{RESULTS}/m2-units-console-login.txt", "w").write(s.text())
    report("m2-units-console-login", ok, s.text()[-300:])
    if not ok:
        return
    # as ana herself: her own manager and runtime folder
    out = serial_run(s, "for i in $(seq 90); do [ -s $XDG_RUNTIME_DIR/m2-probe.count ] && "
                        "[ -s $XDG_RUNTIME_DIR/m2-once.count ] && break; sleep 2; done; sleep 5; "
                        "systemctl --user is-active osyr-m2-probe.service osyr-m2-tick.timer | sed 's/^/ACTIVE /'; "
                        "echo COUNTS=$(cat $XDG_RUNTIME_DIR/m2-probe.count 2>/dev/null | wc -l)"
                        ",$(cat $XDG_RUNTIME_DIR/m2-once.count 2>/dev/null | wc -l)"
                        ",$(cat $XDG_RUNTIME_DIR/m2-tick.count 2>/dev/null | wc -l); "
                        f"grep -h '\"user-units\"' ~/.local/state/osyr/tools.log | tail -n +{uu_before + 1}", 300)
    open(f"{RESULTS}/m2-units-console.txt", "w").write(out)
    judge("m2-units-start-after-console-login", out if uu_before else "no count of the screen's lines: " + out)
    s.buf = b""
    s.send("exit")
    serial_login(s, q, password=INSTALL_USER_PW, user=INSTALL_USER)


# --- M1 begin ---
def m1_people_checks(s, name, password, second="bob", second_pw="second-person-pw-4"):
    """docs/MULTIUSER-PLAN.md M1, on an installed disk that osyr-install made with `--user NAME
    --user-password-file F --user-phrase-file R`, logged in on the serial console as that first person (an
    administrator). Call it after the disk boots (BIOS run). Checks: the first person is the record's administrator,
    in wheel and osyr-people, with a 0700 home of their own; the USB's osyr account is not on the disk; `osyr people
    add` (scripted: password and phrase files) makes a second person who exists with no password ageing, a 0700
    encrypted home and a subordinate id range, and cannot read the first person's home; `osyr people list`; the
    second person removed with --keep goes to /home/.osyr-removed with its key file beside it; linger cleared at boot."""
    sudo = f"echo {password} | sudo -S -p ''"
    out = serial_run(s, f"cat /etc/osyr/install.conf; id {name}; stat -c 'HOME=%U %a' /home/{name}; "
                        "grep -c '^osyr:' /etc/passwd; ls -a /etc/skel; systemctl is-active osyr-linger-clear; "
                        f"{sudo} stat -c 'REMOVEDMODE=%a' /home/.osyr-removed 2>&1 | tail -1")
    open(f"{RESULTS}/m1-first-person.txt", "w").write(out)
    report("m1-first-person-admin", f"ADMINS={name}" in out and "LOGIN_USER" not in out
           and re.search(r"groups=.*\bwheel\b", out) is not None and "osyr-people" in out, out[-400:])
    report("m1-first-person-home", f"HOME={name} 700" in out, out[-300:])
    report("m1-stick-account-not-carried", name == "osyr" or re.search(r"^0$", out, re.M) is not None, out[-300:])
    report("m1-skel", ".bash_profile" in out and ".bashrc" in out, out[-300:])
    report("m1-linger-clear-ran", re.search(r"^(active|inactive)$", out, re.M) is not None, out[-300:])
    out = serial_run(s, f"umask 077; printf '%s\\n' '{second_pw}' > /tmp/m1-pw; rm -f /tmp/m1-phrase; "
                        f"{sudo} -v; osyr people add {second} --password-file /tmp/m1-pw --phrase-file /tmp/m1-phrase; "
                        "echo ADD-RC=$?; rm -f /tmp/m1-pw; "
                        f"{sudo} stat -c 'PHRASEMODE=%a' /tmp/m1-phrase; osyr people list --json; "
                        f"id {second}; {sudo} stat -c 'HOME2=%U %a' /home/{second}; "
                        f"grep -c '^{second}:' /etc/subuid; "
                        f"{sudo} awk -F: '$1==\"{second}\" {{print \"AGE=[\" $4 $5 $6 $7 $8 \"]\"}}' /etc/shadow; "
                        f"{sudo} /usr/lib/osyr/osyr-homekey status {second}; "
                        f"{sudo} sudo -u {second} ls /home/{name} 2>&1 | tail -1", 600)
    open(f"{RESULTS}/m1-people-add.txt", "w").write(out)
    report("m1-add-second", "ADD-RC=0" in out and "PHRASEMODE=600" in out
           and re.search(rf'"name": "{second}", "uid": \d+, "admin": false', out) is not None
           and re.search(rf"uid=\d+\({second}\).*osyr-people", out) is not None
           and re.search(rf"uid=\d+\({second}\).*\bwheel\b", out) is None, out[-500:])
    report("m1-second-home-encrypted", f"HOME2={second} 700" in out and '"encrypted": true' in out, out[-400:])
    report("m1-second-subids", re.search(r"^1$", out, re.M) is not None, out[-300:])
    report("m1-no-ageing", "AGE=[]" in out, out[-300:])
    report("m1-second-cannot-read-first", "Permission denied" in out, out[-300:])
    report("m1-password-not-shown", second_pw not in out.replace(f"'{second_pw}'", ""), "")
    out = serial_run(s, f"{sudo} /usr/lib/osyr/osyr-people-root remove {second} --keep; echo RM-RC=$?; "
                        f"grep -c '^{second}:' /etc/passwd; "
                        f"{sudo} sh -c 'ls -d /home/.osyr-removed/{second}-* ; ls /home/.osyr-removed'; "
                        f"{sudo} /usr/lib/osyr/osyr-people-root remove {name} --delete; echo LAST-RC=$?")
    open(f"{RESULTS}/m1-people-remove.txt", "w").write(out)
    report("m1-remove-keep", "RM-RC=0" in out and re.search(rf"/home/.osyr-removed/{second}-\d{{8}}-\d{{6}}$", out, re.M)
           is not None and re.search(rf"/home/\.osyr-removed/{second}-\d{{8}}-\d{{6}}\.json$", out, re.M) is not None,
           out[-400:])   # (the key file beside the home; `ls` on the serial console prints in columns: the full path)
    report("m1-last-admin-or-self-refused", "LAST-RC=1" in out, out[-300:])
# --- M1 end ---


def install():
    say("== install: osyr-install from the USB stick to a second disk (QEMU)"
        + (f", only {' '.join(ONLY)}" if ONLY else ""))
    if not os.path.exists(IMAGE):
        report("install-image", False, "no image: run 'make' first")
        return
    # the target disk takes ~7 GB: in build/, not in /tmp (it may be tmpfs)
    tmp = tempfile.mkdtemp(prefix="osyr-install-", dir=os.path.join(ROOT, "build"))
    disk = f"{tmp}/disk.img"
    q = None
    try:
        with open(disk, "wb") as f:
            f.truncate(30 * 1024 ** 3)
        if want("install"):
            q, s = qemu_boot(tmp, [(IMAGE, True), (disk, False)], name="usb")
            ok, _ = serial_login(s, q)
            report("install-usb-boots", ok, s.text()[-300:] if ok else noboot(s, f"{tmp}/usb-monitor.sock", tmp, "usb"))
            if not ok:
                return
            out = serial_run(s, "osyr-install --list --json")
            m = re.search(r"^\[.*\]$", out, re.M)
            lst = {d["name"]: d for d in json.loads(m.group(0))} if m else {}
            report("install-list", lst.get("vda", {}).get("usable") is False and lst.get("vdb", {}).get("usable"),
                   out[-300:])
            # With root still on the factory password it refuses before looking at any disk, and says what to do.
            # (v0.60: only root's counts: the USB's own account, factory password or not, is not copied any more)
            serial_run(s, f"echo osyr | sudo -S -p '' sh -c 'echo osyr:{INSTALL_PW} | chpasswd'; sudo -k")
            user_files(s)
            out = serial_run(s, f"echo {INSTALL_PW} | sudo -S -p '' osyr-install --disk /dev/vdb --confirm vdb "
                                f"--no-encrypt {INSTALL_USER_ARGS} /tmp/uph; echo RC=$?")
            report("install-refuses-factory-root", "RC=1" in out and "root account" in out
                   and "usermod -L root" in out and "Installing OSYR" not in out, out[-400:])
            serial_run(s, f"echo {INSTALL_PW} | sudo -S -p '' usermod -L root; sudo -k")
            out = serial_run(s, f"echo {INSTALL_PW} | sudo -S -p '' osyr-install --disk /dev/vdb --confirm vda "
                                f"--passphrase-file /dev/null {INSTALL_USER_ARGS} /tmp/uph; echo RC=$?")
            report("install-refuses-mismatch", "RC=1" in out and "Not confirmed" in out, out[-300:])
            # A passphrase the rule refuses, and no file for the recovery key: refused before touching the disk
            out = serial_run(s, f"printf 'osyr-osyr-2026\\n' > /tmp/pp-weak; echo {INSTALL_PW} | sudo -S -p '' "
                                "osyr-install --disk /dev/vdb --confirm vdb --passphrase-file /tmp/pp-weak "
                                f"--recovery-key-file /tmp/rk-weak {INSTALL_USER_ARGS} /tmp/uph; echo RC=$?; "
                                "ls /tmp/rk-weak 2>&1")
            report("install-refuses-weak-passphrase", "RC=1" in out and "too easy" in out and "No such file" in out,
                   out[-300:])
            out = serial_run(s, f"printf '{INSTALL_PP}\\n' > /tmp/pp; echo {INSTALL_PW} | sudo -S -p '' "
                                f"osyr-install --disk /dev/vdb --confirm vdb --passphrase-file /tmp/pp {INSTALL_USER_ARGS} "
                                "/tmp/uph; echo RC=$?")
            report("install-needs-recovery-key-file", "RC=1" in out and "--recovery-key-file" in out, out[-300:])
            user_files(s)
            report("install-carry-stick-answered", said(stick_answers(s), "STICK-ANSWERED"), "")
            out = serial_run(s, f"echo {INSTALL_PW} | sudo -S -p '' osyr-install --disk /dev/vdb --confirm vdb "
                                f"--passphrase-file /tmp/pp --recovery-key-file /tmp/rk {INSTALL_USER_ARGS} /tmp/uph; "
                                "echo RC=$?; "
                                f"echo PHRASEMODE=$(echo {INSTALL_PW} | sudo -S -p '' stat -c %a /tmp/uph); "
                                f"echo RKMODE=$(echo {INSTALL_PW} | sudo -S -p '' stat -c %a /tmp/rk); "
                                f"echo RK=$(echo {INSTALL_PW} | sudo -S -p '' cat /tmp/rk)", 3600)
            open(f"{RESULTS}/install-run.txt", "w").write(out)
            report("install-runs", "RC=0" in out and "OSYR is installed" in out, out[-400:])
            m = re.search(r"^RK=([b-x2-9]{5}(?:-[b-x2-9]{5}){5})\s*$", out, re.M)
            recovery_key = m.group(1) if m else None
            report("install-recovery-key-file", recovery_key is not None and "RKMODE=600" in out, out[-300:])
            report("install-first-person-phrase-file", "PHRASEMODE=600" in out, out[-300:])
            report("install-carry-said", f"Carried from this USB's first start to {INSTALL_USER}:" in out
                   and "Nothing is asked again" in out and "in use: the local model" in out
                   and "the disk starts with the local model" in out and CARRY_KEY not in out, out[-400:])
            q.kill()
            q.wait()
            if "RC=0" not in out:
                return

            # The disk alone, in BIOS: /home passphrase (one wrong, one right), session and mounts. Written for real
            # (no snapshot): the UEFI start below must find this start's journal (install-journal-previous-boot)
            q, s = qemu_boot(tmp, [(disk, False)], name="disk-bios")
            ok, asked = serial_login(s, q, passphrase=INSTALL_PP, password=INSTALL_USER_PW, user=INSTALL_USER)
            open(f"{RESULTS}/install-serial-bios.txt", "w").write(s.text())
            report("install-boots-bios", ok, s.text()[-300:] if ok else
                   noboot(s, f"{tmp}/disk-bios-monitor.sock", tmp, "disk-bios"))
            report("install-asks-again", asked >= 2, f"passphrase asked {asked} times")
            if ok:
                out = serial_run(s, "findmnt -no SOURCE /; findmnt -no SOURCE,FSTYPE /home; "
                                    "ls -a ~ | grep -c bash_profile; cat /etc/osyr/install.conf")
                open(f"{RESULTS}/install-bios.txt", "w").write(out)
                report("install-root-on-disk", re.search(r"^/dev/vda2$", out, re.M) is not None, out[-300:])
                mounts = out   # (the /home checks below read this, not the outputs after it: 8 Dec night test)
                # Encrypted (v0.60): no automatic login, ever. tty1 shows the login screen, which asks (greetd up, the
                # screen ready, no person's session on tty1, nothing logged in by itself), and --decide says password
                out = serial_run(s, greeter_wait(INSTALL_USER_PW) + "; "
                                    "ls /run/osyr/autologin-done 2>&1; echo AUTOLOGIN=$(ps -eo args | grep -c '[a]getty.*--autologin'); "
                                    "echo SESSIONS=$(loginctl list-sessions --no-legend | grep tty1 | grep -vc osyr-greeter); "
                                    "/usr/lib/osyr/osyr-getty --decide; sudo -n ls /run/osyr-greeter/ready; "
                                    "pgrep -x greetd >/dev/null && echo GREETD-UP; cat /run/osyr/greeter-failed 2>&1", 400)
                open(f"{RESULTS}/install-encrypted-login-screen.txt", "w").write(out)
                report("install-encrypted-no-autologin", "No such file" in out and "AUTOLOGIN=0" in out
                       and "SESSIONS=0" in out and re.search(r"^password$", out, re.M) is not None
                       and said(out, "GREETD-UP") and re.search(r"^/run/osyr-greeter/ready$", out, re.M) is not None,
                       out[-400:])
                report("install-home-encrypted", re.search(r"^/dev/mapper/home ext4$", mounts, re.M) is not None,
                       mounts[-300:])
                # docs/SECURITY-PLAN.md 3.2: the LUKS parameters named, two key slots, no discard, /home nosuid,nodev,
                # the file system ready for per-person encryption
                sudo = f"echo {INSTALL_USER_PW} | sudo -S -p ''"
                out = serial_run(s, f"{sudo} cryptsetup luksDump /dev/vda4; findmnt -no OPTIONS /home; "
                                    f"{sudo} grep '^home ' /etc/crypttab; grep ' /home ' /etc/fstab; "
                                    f"{sudo} dumpe2fs -h /dev/mapper/home 2>/dev/null | grep -iE '^(Filesystem features|Block size)'")
                open(f"{RESULTS}/install-luks.txt", "w").write(out)
                report("install-luks-parameters", re.search(r"^\s+cipher:\s+aes-xts-plain64", out, re.M) is not None
                       and len(re.findall(r"^\s+Key:\s+512 bits", out, re.M)) == 2
                       and len(re.findall(r"^\s+PBKDF:\s+argon2id", out, re.M)) == 2
                       and re.search(r"^\s+1: luks2", out, re.M) is not None, out[-600:])
                report("install-home-nosuid-nodev", re.search(r"^\S*nosuid\S*$", out, re.M) is not None
                       and re.search(r"^\S*nodev\S*$", out, re.M) is not None
                       and "defaults,nosuid,nodev" in out, out[-400:])
                report("install-no-discard", re.search(r"^home UUID=\S+ none luks,tries=0$", out, re.M) is not None,
                       out[-300:])
                report("install-home-fs-encrypt-feature", re.search(r"^Filesystem features:.*\bencrypt\b", out, re.M)
                       is not None and re.search(r"^Block size:\s+4096$", out, re.M) is not None, out[-300:])
                # The recovery key opens the volume; a wrong one does not (never on a command line: a file in /run)
                if recovery_key:
                    out = serial_run(s, f"umask 077; printf %s '{recovery_key}' > /run/user/$(id -u)/rk; "
                                        f"{sudo} cryptsetup open --test-passphrase --key-file /run/user/$(id -u)/rk "
                                        "/dev/vda4; echo RKOPEN=$?; printf %s 'bbbbb-ccccc-ddddd-eeeee-fffff-ggggg' "
                                        f"> /run/user/$(id -u)/rk; {sudo} cryptsetup open --test-passphrase --key-file "
                                        "/run/user/$(id -u)/rk /dev/vda4; echo RKBAD=$?; rm -f /run/user/$(id -u)/rk")
                    report("install-recovery-key-opens", "RKOPEN=0" in out and "RKBAD=0" not in out
                           and re.search(r"RKBAD=[1-9]", out) is not None, out[-300:])
                # 3.1, the small way: the personal places are bound from the encrypted volume, the store is root's
                # 0700, the service ran, and under the binds the clear root holds nothing
                out = serial_run(s, "systemctl is-active osyr-private-state; "
                                    + "; ".join(f"echo {p}=$(findmnt -no SOURCE {p})" for p in PRIVATE_PLACES)
                                    + f"; {sudo} stat -c 'STORE=%U %a' /home/.osyr-state; {sudo} stat -c 'KEYS=%U %a' /home/.osyr-state/homekeys; "
                                    f"{sudo} ls /home/.osyr-state; "
                                    f"{sudo} sh -c 'mkdir -p /run/rootview && mount --bind / /run/rootview && "
                                    "echo CLEAR=$(find /run/rootview/var/lib/iwd /run/rootview/var/lib/bluetooth "
                                    "/run/rootview/var/spool/cron /run/rootview/var/log/journal "
                                    "/run/rootview/var/cache/private/osyr-llama -mindepth 1 2>/dev/null | wc -l); "
                                    "umount /run/rootview'; journalctl --list-boots --no-pager | wc -l")
                open(f"{RESULTS}/install-private-state.txt", "w").write(out)
                report("install-private-state-bound", re.search(r"^active$", out, re.M) is not None
                       # (findmnt names a bind's source with its folder: /dev/mapper/home[/.osyr-state/iwd])
                       and all(re.search(rf"^{re.escape(p)}=/dev/mapper/home(\[[^]]*\])?$", out, re.M)
                               for p in PRIVATE_PLACES)
                       and "STORE=root 700" in out and "KEYS=root 700" in out, out[-600:])
                report("install-private-state-nothing-in-clear", re.search(r"^CLEAR=0$", out, re.M) is not None, out[-300:])
                # The USB's first-start answers came with the first person: nothing is asked again
                carry_checks(s, INSTALL_USER_PW)
                # M1: the first person by name, an administrator; osyr people add / list / remove
                m1_people_checks(s, INSTALL_USER, INSTALL_USER_PW)
                serial_run(s, f"echo {INSTALL_USER_PW} | sudo -S -p '' journalctl --sync; sync", 120)
            q.kill()
            q.wait()

            # UEFI with the USB stick also plugged in: the disk boots, not the stick. Opened with the RECOVERY KEY
            # at the boot prompt this time (as a person who forgot the passphrase would)
            q, s = qemu_boot(tmp, [(disk, True), (IMAGE, True)], uefi=True, name="disk-uefi")
            ok, _ = serial_login(s, q, passphrase=recovery_key or INSTALL_PP, password=INSTALL_USER_PW,
                                 user=INSTALL_USER)
            open(f"{RESULTS}/install-serial-uefi.txt", "w").write(s.text())
            report("install-boots-uefi", ok, s.text()[-300:] if ok else
                   noboot(s, f"{tmp}/disk-uefi-monitor.sock", tmp, "disk-uefi"))
            if recovery_key:
                report("install-recovery-key-at-boot", ok, s.text()[-300:])
            if ok:
                out = serial_run(s, "findmnt -no SOURCE /; cat /proc/cmdline")
                report("install-uefi-not-usb", re.search(r"^/dev/vda2$", out, re.M) is not None
                       and "a105a105" not in out, out[-300:])
                # the journal is kept on the encrypted volume: this start sees the one before
                # (v0.60: people are not in systemd-journal, the journal is read through sudo: the person is an administrator)
                jsudo = f"echo {INSTALL_USER_PW} | sudo -S -p ''"
                out = serial_run(s, f"{jsudo} journalctl -b -1 -q -n 1 --no-pager > /tmp/prev-boot; rc=$?; echo PREV=$(wc -l < /tmp/prev-boot) PREV-RC=$rc; "
                                    f"echo BOOTS=$({jsudo} journalctl --list-boots -q --no-pager | grep -c .); "
                                    "echo J=$(findmnt -no SOURCE /var/log/journal)")
                report("install-journal-previous-boot", re.search(r"^PREV=1 PREV-RC=0$", out, re.M) is not None
                       and re.search(r"^BOOTS=([2-9]|[1-9][0-9]+)$", out, re.M) is not None
                       and "J=/dev/mapper/home" in out, out[-300:])
            q.kill()
            q.wait()

        # Unencrypted (--no-encrypt), over the encrypted installation: boots without a passphrase.
        # Always: the image update is tried on this disk
        q, s = qemu_boot(tmp, [(IMAGE, True), (disk, False)], name="usb-plain")
        ok, _ = serial_login(s, q)
        if not ok:
            report("install-plain-runs", False, noboot(s, f"{tmp}/usb-plain-monitor.sock", tmp, "usb-plain"))
            return
        own_password(s)
        user_files(s)
        out = serial_run(s, f"echo {INSTALL_PW} | sudo -S -p '' osyr-install --disk /dev/vdb --confirm vdb "
                            f"--no-encrypt {INSTALL_USER_ARGS} /tmp/uph; echo RC=$?; ls /run/osyr/no-idle 2>&1", 3600)
        open(f"{RESULTS}/install-plain-run.txt", "w").write(out)
        report("install-plain-runs", "RC=0" in out and "OSYR is installed" in out, out[-400:])
        report("install-idle-resumed", "No such file" in out, out[-200:])
        q.kill()
        q.wait()
        if "RC=0" not in out:
            return
        if want("install"):
            # a sound card and a GPU with a render node (virtio-vga): who may open them follows the screen's person
            q, s = qemu_boot(tmp, [(disk, True)], name="disk-plain", devices=SEAT_DEVICES)
            ok, asked = serial_login(s, q, password=INSTALL_USER_PW, user=INSTALL_USER)
            open(f"{RESULTS}/install-serial-plain.txt", "w").write(s.text())
            report("install-plain-boots", ok and asked == 0, f"passphrase asked {asked} times; "
                   + (s.text()[-300:] if ok else noboot(s, f"{tmp}/disk-plain-monitor.sock", tmp, "disk-plain")))
            if ok:
                out = serial_run(s, "findmnt -no SOURCE,FSTYPE /home; grep ENCRYPTED /etc/osyr/install.conf; "
                                    "ls /etc/crypttab 2>&1")
                report("install-home-plain", re.search(r"^/dev/vda4 ext4$", out, re.M) is not None
                       and "ENCRYPTED=no" in out and "No such file" in out, out[-300:])
                # this USB's first start was never done: nothing carried, the disk's first start will ask
                carry_checks(s, INSTALL_USER_PW, carried=False)
                # unencrypted: /home nosuid,nodev too, and the personal places stay where they are (nothing bound;
                # v0.60: the state folder exists on every install, for the home keys, but holds no bound places)
                out = serial_run(s, "findmnt -no OPTIONS /home; systemctl is-active osyr-private-state; "
                                    "findmnt /var/lib/iwd >/dev/null && echo IWD-BOUND || echo IWD-NOT-BOUND; "
                                    f"echo '{INSTALL_USER_PW}' | sudo -S -p '' ls /home/.osyr-state 2>&1 | sed 's/^/STATE:/'")
                report("install-plain-nosuid-and-no-binds", "nosuid" in out and "nodev" in out
                       and "IWD-NOT-BOUND" in out and re.search(r"^(inactive|failed)$", out, re.M) is not None
                       and "STATE:homekeys" in out and "STATE:iwd" not in out and "STATE:journal" not in out,
                       out[-300:])
                # Unencrypted: tty1 does not log in by itself: no flag, no automatic login, no person's
                # session on tty1; the graphical login screen asks (greetd, the screen shown, nothing failed)
                out = serial_run(s, greeter_wait(INSTALL_USER_PW) + "; "
                                    "ls /run/osyr/autologin-done 2>&1; ps -eo args | grep '[a]getty.*tty1'; "
                                    "echo SESSIONS=$(loginctl list-sessions --no-legend | grep tty1 | grep -vc osyr-greeter); "
                                    "/usr/lib/osyr/osyr-getty --decide; sudo -n ls /run/osyr-greeter/ready; "
                                    "pgrep -x greetd >/dev/null && echo GREETD-UP; cat /run/osyr/greeter-failed 2>&1", 400)
                open(f"{RESULTS}/install-plain-login-screen.txt", "w").write(out)
                report("install-plain-asks-password-on-screen", "No such file" in out
                       and "--autologin" not in out and "SESSIONS=0" in out
                       and re.search(r"^password$", out, re.M) is not None and said(out, "GREETD-UP")
                       and re.search(r"^/run/osyr-greeter/ready$", out, re.M) is not None, out[-400:])
                # The person types the password at the screen: the desktop starts as after the console's login
                # (typed on the screen's layout: the console's keymap)
                kb = guest_layout(s)
                sendkeys(f"{tmp}/disk-plain-monitor.sock", "wrong-pw\n", kb)
                time.sleep(8)
                sendkeys(f"{tmp}/disk-plain-monitor.sock", INSTALL_USER_PW + "\n", kb)
                out = serial_run(s, "for i in $(seq 120); do pgrep -x sway >/dev/null && break; sleep 5; done; "
                                    "pgrep -x sway >/dev/null && echo SWAY-UP; "
                                    "loginctl list-sessions --no-legend | grep tty1; "
                                    f"echo '{INSTALL_USER_PW}' | sudo -S -p '' journalctl -b -t osyr-greeter --no-pager | tail -5", 700)
                open(f"{RESULTS}/install-plain-login-screen-session.txt", "w").write(out)
                report("install-plain-screen-logs-in", said(out, "SWAY-UP") and "wrong password (try 1" in out
                       and INSTALL_USER_PW not in out.replace(f"echo '{INSTALL_USER_PW}'", ""), out[-400:])
                # The person logged in by the screen reaches the sound card, the GPU and a camera (logind's uaccess;
                # 15 Dec 2026: systemd without ACL gave nobody any of them), and nobody else does
                acl, out = device_access(s, f"echo '{INSTALL_USER_PW}' | sudo -S -p ''")
                open(f"{RESULTS}/install-plain-device-access.txt", "w").write(out)
                report("install-plain-screen-person-reaches-devices", len(acl) == 4
                       and all(users == [INSTALL_USER] for users in acl.values()), str(acl) + out[-300:])
                # --- M2 begin ---
                # Two people on the login screen (docs/MULTIUSER-PLAN.md 2.2, M2): a second person made with the
                # helper (as osyr people add does, but without --must-change: no forced new password at ana's first
                # login, which these screen steps do not answer), each logs in by the screen in turn, logout brings the screen
                # back and locks the home again, a wrong password is refused, a home whose key file is gone lands
                # in the notice from /usr (osyr-session --locked-home), never in the home's shell.
                mon = f"{tmp}/disk-plain-monitor.sock"
                sudo = f"echo {INSTALL_USER_PW} | sudo -S -p ''"
                ana_pw = "quartz-meadow-tilt-93"   # (the rule: 12 characters, not the name, not easy words)

                def keys(*names):      # QEMU key names (arrows, esc), not characters
                    m = socket.socket(socket.AF_UNIX)
                    m.connect(mon)
                    time.sleep(0.5)
                    m.recv(4096)
                    for k in names:
                        m.send(f"sendkey {k}\n".encode())
                        time.sleep(0.3)
                    time.sleep(1)
                    m.close()

                def swept():
                    """How many times osyr-getty swept the homes on the screen's return (its journal line)."""
                    out = serial_run(s, f"{sudo} journalctl -b -t osyr-login --no-pager | grep -c 'homes swept (screen back)' "
                                        "| sed 's/^/SWEPT=/'", 60)
                    m = re.search(r"^SWEPT=(\d+)", out, re.M)
                    return int(m.group(1)) if m else 0

                def diag(person, why):
                    """What was on and around the screen, saved when a step fails (16 Dec 2026: the evidence did not
                    say where the keys went): the greeter's marks, tty1's sessions, the person's traces and sway.log,
                    the login journal, sway's focused window, tty1's text (/dev/vcs1)."""
                    home = f"/home/{person}/.local/state/osyr"
                    out = serial_run(s, f"{sudo} -v; date +T=%T; sudo -n ls -l --time-style=+%T /run/osyr-greeter/; "
                                        "loginctl list-sessions --no-legend; "
                                        "for i in $(loginctl list-sessions --no-legend | awk '$7==\"tty1\" {print $1}'); do "
                                        "loginctl session-status $i --no-pager 2>&1 | head -n 25; done; "
                                        f"echo '--- tools.log'; sudo -n tail -n 8 {home}/tools.log; "
                                        f"echo '--- sway.log'; sudo -n tail -n 15 {home}/sway.log; "
                                        f"echo '--- focus'; sudo -n sh -c 'for k in /run/user/$(id -u {person})/sway-ipc.*.sock; do "
                                        "SWAYSOCK=$k swaymsg -r -t get_tree; done' 2>&1 | python3 -c \"import json,sys; "
                                        "f=lambda n: [print('FOCUS', n.get('type'), n.get('app_id'), n.get('name')) "
                                        "if n.get('focused') else 0] + [f(k) for k in (n.get('nodes') or []) + "
                                        "(n.get('floating_nodes') or [])]; f(json.load(sys.stdin))\" 2>&1 | tail -n 3; "
                                        "echo '--- journal'; sudo -n journalctl -b -t osyr-login -t osyr-greeter -t greetd "
                                        "--no-pager -o short-precise | tail -n 30; "
                                        "echo '--- tty1'; sudo -n sh -c 'stty -F /dev/tty1 -a | head -n 4; "
                                        "fold -w $(stty -F /dev/tty1 size | cut -d\" \" -f2) /dev/vcs1' | sed 's/ *$//' | grep .",
                                     180)
                    open(f"{RESULTS}/m2-diag-{why}.txt", "w").write(out)
                    return out

                def log_out_by_keys(person, why):
                    """The real log out: Super+Shift+E, then "Log out" (the second line of the question, below
                    "Cancel", in every language). The screen must come back and nothing of the person stay on tty1
                    (16 Dec 2026: before, sway's end left the person's shell there). If it does not, logind ends the
                    session so the rest of M2 can go on. Only meaningful with the person's desktop on the screen and
                    the question shown: without either the keys go to the login screen (16 Dec 2026: ana's log out
                    "passed" with no session of hers, and its Enter was a wrong try on the screen)."""
                    before = swept()
                    up = serial_run(s, f"pgrep -u {person} -x sway >/dev/null && echo DESKTOP''-UP", 60)
                    if not said(up, "DESKTOP-UP"):
                        diag(person, f"{why}-no-desktop")
                        report(f"m2-logout-by-keys-{why}", False, f"no desktop of {person} on the screen: " + up[-200:])
                        return screen_back(f"{why}-keys")
                    keys("meta_l-shift-e")
                    # osyr-logout reads the windows (swaymsg -t get_tree), then osyr-menu starts wmenu: two Python
                    # start-ups on TCG, so wait for the menu's own process (up to 90 s), then a moment for it to
                    # show and take the keyboard
                    menu = serial_run(s, f"for i in $(seq 90); do pgrep -u {person} -x wmenu >/dev/null && break; "
                                         f"sleep 1; done; pgrep -u {person} -x wmenu >/dev/null && echo MENU''-UP", 150)
                    time.sleep(3)
                    keys("down", "ret")
                    out = menu + screen_back(f"{why}-keys", before)
                    # logind keeps a session "closing" while its processes end (KillUserProcesses=yes): up to 30 s
                    left = serial_run(s, f"for i in $(seq 15); do loginctl list-sessions --no-legend | "
                                         f"awk '$3==\"{person}\" && $7==\"tty1\"' | grep -q . || break; sleep 2; done; "
                                         f"pgrep -u {person} -t tty1 -a; "
                                         f"loginctl list-sessions --no-legend | awk '$3==\"{person}\" && $7==\"tty1\"' "
                                         "| grep -q . && echo TTY1-SESSION-LEFT; echo LEFT-END; "
                                         # (the traces, for the record: readable while the home is still open,
                                         # i.e. for the first person, whose serial console keeps it open)
                                         f"{sudo} grep -h logout /home/{person}/.local/state/osyr/tools.log "
                                         "2>/dev/null | tail -n 2", 90)
                    open(f"{RESULTS}/m2-logout-keys-{why}.txt", "w").write(out + left)
                    ok = (said(menu, "MENU-UP") and "/run/osyr-greeter/ready" in out and not said(out, "SWAY-STILL")
                          and not said(out, "SCREEN-NOT-BACK")
                          and not said(left, "TTY1-SESSION-LEFT")
                          and not re.search(rf"^\d+ ", left.split("LEFT-END")[0], re.M))
                    report(f"m2-logout-by-keys-{why}", ok, (out[-200:] + left[-300:]))
                    if not ok:
                        diag(person, f"{why}-keys")
                        before = swept()
                        serial_run(s, f"{sudo} loginctl terminate-session $(loginctl list-sessions --no-legend | "
                                      f"awk '$3==\"{person}\" && $7==\"tty1\" {{print $1}}')", 60)
                        out = screen_back(f"{why}-forced", before)
                    return out

                def screen_back(why, swept_before=None):
                    """Waits for the login screen of a new round: its ready mark there and the session mark gone (the
                    screen removes both when it starts again and writes only ready when shown: a ready mark alone is
                    the one of the round before, still there while the person's session ends — 16 Dec 2026: the
                    keys for ana were typed before the screen came back, and lost), no sway, and, given the count
                    before, osyr-getty's sweep on the screen's return logged. SCREEN-NOT-BACK when it did not."""
                    cond = ("sudo -n test -e /run/osyr-greeter/ready && ! sudo -n test -e /run/osyr-greeter/session && "
                            "! pgrep -x sway >/dev/null")
                    count = ("sudo -n journalctl -b -t osyr-login --no-pager | grep -c 'homes swept (screen back)'")
                    if swept_before is not None:
                        cond += f" && [ $({count}) -gt {swept_before} ]"
                    out = serial_run(s, f"echo '{INSTALL_USER_PW}' | sudo -S -p '' -v; for i in $(seq 150); do "
                                        f"{cond} && break; sleep 2; done; "
                                        f"{cond} || echo SCREEN''-NOT-BACK; "
                                        "sudo -n ls /run/osyr-greeter/ready; pgrep -x sway >/dev/null && echo SWAY-STILL; "
                                        f"{count}", 400)
                    open(f"{RESULTS}/m2-screen-back-{why}.txt", "w").write(out)
                    time.sleep(3)     # (a margin: the screen reads keys from just before it writes ready)
                    return out

                first = serial_run(s, "/usr/lib/osyr/osyr-getty --people | head -n 1").split("\n")
                first = next((x.strip() for x in first if re.fullmatch(r"[a-z_][a-z0-9_-]*", x.strip())), "osyr")
                # sudo primed first (its password on stdin), then -n: the helper's own stdin is the new password
                out = serial_run(s, f"{sudo} -v && sudo -n useradd -M -G osyr-people -s /bin/bash ana && "
                                    f"printf '%s\\n' {ana_pw} | sudo -n sh -c '/usr/lib/osyr/osyr-homekey create ana "
                                    "3>/root/ana-phrase'; echo CREATE=$?; "
                                    f"echo ana:{ana_pw} | sudo -n chpasswd; /usr/lib/osyr/osyr-getty --people | tr '\\n' ' '",
                                 300)
                report("m2-second-person", "CREATE=0" in out and re.search(rf"\b{first} ana\b", out) is not None,
                       out[-300:])
                # the first person logs out the real way (Super+Shift+E, "Log out"): the screen comes back and
                # nothing of theirs stays on tty1 (only the screen's session ends: the test's own serial console is
                # the same person's)
                out = log_out_by_keys(first, "first")
                # (the first person's home stays open: the test's serial console is still theirs; the home locking
                # again after the last session is checked with ana below, who has only the screen's session)
                report("m2-logout-screen-back", "/run/osyr-greeter/ready" in out and not said(out, "SWAY-STILL")
                       and not said(out, "SCREEN-NOT-BACK")
                       and re.search(r"^[1-9]", out.split("ready")[-1].strip(), re.M) is not None, out[-300:])
                # ana: second in the list; a wrong password first (counted against the wrong tries before: the
                # install step's own one is in the same journal)

                def wrong(o):
                    m = re.search(r"^WRONG=(\d+)", o, re.M)
                    return int(m.group(1)) if m else -1

                wrong_cmd = (f"echo '{INSTALL_USER_PW}' | sudo -S -p '' journalctl -b -t osyr-greeter --no-pager | "
                             "grep -c 'wrong password' | sed 's/^/WRONG=/'")
                wrong_before = wrong(serial_run(s, wrong_cmd))
                keys("down", "ret")
                sendkeys(mon, "not-ana-password\n", kb)
                # (the screen says "wrong password" after the key stretching: 8 s were not enough on a loaded host
                # without KVM, 17 Dec 2026, and the right password was then typed over the wrong one: up to 2 min)
                for _ in range(24):
                    time.sleep(5)
                    out = serial_run(s, f"{wrong_cmd}; pgrep -u ana -x sway >/dev/null && echo ANA-SWAY")
                    if wrong(out) != wrong_before or said(out, "ANA-SWAY"):
                        break
                report("m2-wrong-password-refused", not said(out, "ANA-SWAY") and wrong(out) == wrong_before + 1,
                       f"wrong tries before {wrong_before}: " + out[-200:])
                sendkeys(mon, ana_pw + "\n", kb)
                out = serial_run(s, "for i in $(seq 120); do pgrep -u ana -x sway >/dev/null && break; sleep 5; done; "
                                    "pgrep -u ana -x sway >/dev/null && echo ANA-SWAY; "
                                    f"pgrep -u {first} -x sway >/dev/null && echo FIRST-SWAY; "
                                    "loginctl list-sessions --no-legend | grep tty1", 700)
                open(f"{RESULTS}/m2-ana-session.txt", "w").write(out)
                report("m2-second-person-logs-in", said(out, "ANA-SWAY") and not said(out, "FIRST-SWAY"), out[-300:])
                if not said(out, "ANA-SWAY"):
                    diag("ana", "ana-login")
                # The devices went with the screen: ana has them, the first person (still logged in on the serial
                # console, not on the seat) has lost them
                acl, out = device_access(s, sudo)
                open(f"{RESULTS}/m2-device-access.txt", "w").write(out)
                report("m2-devices-follow-the-screen", len(acl) == 4 and all(users == ["ana"] for users in acl.values()),
                       str(acl) + out[-300:])
                # ana enables a service, a oneshot and a timer of her own (17 Dec 2026: the user manager starts before
                # the home's key is added and never saw ~/.config/systemd/user, so units a person enabled did not
                # start at login). Not started now: they must start by themselves at her next logins (after the
                # restart below, on the screen and on a text console), once each. Each run counts itself in her
                # runtime folder (%t, new at each login) and writes in her home (%h: only possible once it is open).
                units = {
                    "osyr-m2-probe.service": "[Unit]\nDescription=M2 probe\n[Service]\nExecStart=/bin/sh -c \"echo x "
                                             ">> %t/m2-probe.count; echo x >> %h/.local/state/m2-probe.log && exec "
                                             "sleep infinity\"\n[Install]\nWantedBy=default.target\n",
                    "osyr-m2-once.service": "[Unit]\nDescription=M2 oneshot\n[Service]\nType=oneshot\nExecStart=/bin/sh "
                                            "-c \"echo x >> %t/m2-once.count\"\n[Install]\nWantedBy=default.target\n",
                    "osyr-m2-tick.service": "[Unit]\nDescription=M2 tick\n[Service]\nType=oneshot\nExecStart=/bin/sh "
                                            "-c \"echo x >> %t/m2-tick.count\"\n",
                    "osyr-m2-tick.timer": "[Unit]\nDescription=M2 tick timer\n[Timer]\nOnCalendar=*-*-* 04:00:00\n"
                                          "[Install]\nWantedBy=timers.target\n",
                }
                ana_ctl = "sudo -n -u ana env XDG_RUNTIME_DIR=/run/user/$(id -u ana) systemctl --user"
                cmd = (f"{sudo} -v; sudo -n -u ana mkdir -p /home/ana/.config/systemd/user /home/ana/.local/state; "
                       + "".join(f"echo {base64.b64encode(t.encode()).decode()} | python3 -m base64 -d | "
                                 f"sudo -n -u ana tee /home/ana/.config/systemd/user/{n} >/dev/null; "
                                 for n, t in units.items())
                       + f"{ana_ctl} enable osyr-m2-probe.service osyr-m2-once.service osyr-m2-tick.timer; "
                       "echo ENABLE=$?; sudo -n ls /home/ana/.config/systemd/user/default.target.wants "
                       "/home/ana/.config/systemd/user/timers.target.wants")
                out = serial_run(s, cmd, 180)
                open(f"{RESULTS}/m2-units-enable.txt", "w").write(out)
                units_on = "ENABLE=0" in out and "osyr-m2-tick.timer" in out.split("ENABLE=0")[-1]
                report("m2-units-enabled", units_on, out[-400:])
                # ana logs out the real way too: she has only the screen's session, so her home locks (key gone)
                out = log_out_by_keys("ana", "ana")
                time.sleep(3)
                st = serial_run(s, f"{sudo} /usr/lib/osyr/osyr-homekey status ana")
                report("m2-second-logout-screen-back", "/run/osyr-greeter/ready" in out and not said(out, "SWAY-STILL")
                       and not said(out, "SCREEN-NOT-BACK")
                       and '"key_loaded": false' in st.replace('"key_loaded":false', '"key_loaded": false'),
                       out[-300:] + st[-300:])
                # ana's key file gone: the login lands in the notice, nothing from her home runs
                hid = re.search(r'"home_id": *"([0-9a-f]{32})"',
                                serial_run(s, f"{sudo} /usr/lib/osyr/osyr-homekey status ana"))
                hid = hid.group(1) if hid else "none"
                out = serial_run(s, f"{sudo} mv /home/.osyr-state/homekeys/{hid}.json /root/ana-key.json && echo MOVED")
                keys("down", "ret")
                sendkeys(mon, ana_pw + "\n", kb)
                out += serial_run(s, "for i in $(seq 60); do pgrep -u ana -f 'osyr-session --locked-home' >/dev/null && break; "
                                     "pgrep -u ana -x sway >/dev/null && break; pgrep -u ana -x bash >/dev/null && break; "
                                     "sleep 5; done; sleep 10; "
                                     "pgrep -u ana -af 'osyr-session --locked-home' >/dev/null && echo NOTICE; "
                                     "pgrep -u ana -x sway >/dev/null && echo ANA-SWAY; "
                                     "pgrep -u ana -x bash >/dev/null && echo ANA-BASH; "
                                     # (her own units, enabled above, never run on a home that stayed locked)
                                     "sudo -n test -e /run/user/$(id -u ana)/m2-probe.count && echo PROBE''-RAN; "
                                     f"echo '{INSTALL_USER_PW}' | sudo -S -p '' journalctl -b -t osyr-login --no-pager | grep -c 'locked home'; "
                                     f"echo '{INSTALL_USER_PW}' | sudo -S -p '' journalctl -b -t osyr-greeter --no-pager | tail -6", 600)
                open(f"{RESULTS}/m2-locked-home.txt", "w").write(out)
                report("m2-locked-home-notice", said(out, "MOVED") and not said(out, "ANA-SWAY") and not said(out, "ANA-BASH")
                       and said(out, "NOTICE") and not said(out, "PROBE-RAN"), out[-400:])
                if not said(out, "NOTICE"):
                    diag("ana", "locked-home")
                # cara, made as `osyr people add` does (create --must-change): her first login by the screen asks for a
                # password of her own (the same one again is refused) and gives her a recovery phrase of her own;
                # here she leaves the phrase's typing back (Ctrl+D): the session goes on, the phrase stays owed for
                # her next login, and the phrase the administrator saw already opens nothing.
                # Made BEFORE ana's notice ends: the screen reads its list of people when it starts, so the round
                # that comes back after ana lists her (made while a screen is shown, she is not on it, and the keys
                # below would pick "Forgot your password?")
                cara_tmp, cara_pw = "lantern-pebble-quiet-27", "harvest-violin-stone-84"
                # cara's recovery protectors, from her own key file only (16 Dec 2026: read from every key file, the
                # "before" missed ana's, moved away above, so "after" had two new ones and the check failed)
                cara_rec = ("h=$(sudo -n /usr/lib/osyr/osyr-homekey status cara | grep -o '\"home_id\": *\"[0-9a-f]*\"' "
                            "| grep -o '[0-9a-f]\\{32\\}'); sudo -n cat \"/home/.osyr-state/homekeys/$h.json\" | "
                            "grep -o '\"kind\":\"recovery\",\"nonce\":\"[0-9a-f]*\"' | sed 's/^/REC /'; ")
                out = serial_run(s, f"{sudo} -v && sudo -n useradd -M -G osyr-people -s /bin/bash cara && "
                                    f"printf '%s\\n' {cara_tmp} | sudo -n sh -c '/usr/lib/osyr/osyr-homekey create cara "
                                    "--must-change 3>/root/cara-phrase'; echo CREATE=$?; " + cara_rec +
                                    "/usr/lib/osyr/osyr-getty --people | tr '\\n' ' '; echo", 300)
                rec_before = set(re.findall(r"^REC (.*)$", out, re.M))
                order = next((ln.split() for ln in out.splitlines()
                              if re.fullmatch(r"[a-z_][a-z0-9_-]*( [a-z_][a-z0-9_-]*)*", ln.strip())
                              and "cara" in ln.split()), [])
                report("m2-third-person-must-change", "CREATE=0" in out and "cara" in order, out[-300:])
                before = swept()
                serial_run(s, f"{sudo} mv /root/ana-key.json /home/.osyr-state/homekeys/{hid}.json; "
                              f"{sudo} loginctl terminate-user ana", 60)
                back = screen_back("locked", before)
                if said(back, "SCREEN-NOT-BACK"):
                    diag("ana", "locked-screen-back")
                if "cara" in order:
                    keys(*(["down"] * order.index("cara")), "ret")
                    sendkeys(mon, cara_tmp + "\n", kb)
                    out = serial_run(s, "for i in $(seq 120); do pgrep -u cara -f forced_change_main >/dev/null && break; "
                                        "sleep 5; done; pgrep -u cara -f forced_change_main >/dev/null && echo ASKED", 700)
                    asked_ = said(out, "ASKED")
                    # the same password again (refused by the screen's step: current, new, again, then "same" and the
                    # three questions once more), then her own one. Each one typed only once its question waits on
                    # tty1: echo off (login.Console.ask turns it off before showing the question, so what is typed
                    # from then on is kept) and the screen changed since the last one was typed (the question before
                    # also had echo off). Read as root over the serial console, up to 120 s each (TCG is slow).
                    last, typed_ok = "", True
                    for typed_ in (cara_tmp, cara_tmp, cara_tmp, cara_tmp, cara_pw, cara_pw):
                        w = serial_run(s, f"{sudo} -v; for i in $(seq 120); do "
                                          "st=$(sudo -n md5sum /dev/vcsa1 | cut -c1-32); "
                                          "sudo -n stty -F /dev/tty1 -a 2>/dev/null | grep -qw -- -echo && "
                                          f"[ \"$st\" != '{last}' ] && break; sleep 1; done; "
                                          "sudo -n stty -F /dev/tty1 -a 2>/dev/null | grep -qw -- -echo && echo ECHO''-OFF; "
                                          "echo \"SCREEN=$st\"", 200)
                        m = re.search(r"^SCREEN=([0-9a-f]{32})$", w, re.M)
                        if not (said(w, "ECHO-OFF") and m and m.group(1) != last):
                            typed_ok = False
                            break
                        last = m.group(1)
                        sendkeys(mon, typed_ + "\n", kb)
                    report("m2-first-login-questions-waited", asked_ and typed_ok, w[-300:])
                    if not (asked_ and typed_ok):
                        diag("cara", "cara-questions")
                    out = serial_run(s, f"{sudo} -v; for i in $(seq 120); do sudo -n journalctl -b -t osyr-login "
                                        "--no-pager | grep -q 'forced password change: OK' && break; sleep 5; done; "
                                        "sleep 20; sudo -n stty -F /dev/tty1 -a | head -n 4; echo '--- tty1'; "
                                        "sudo -n cat /dev/vcs1 | fold -w 160 | grep -v '^ *$' | tail -n 12; "
                                        "date +CTRLD=%s", 700)
                    # (what tty1 showed and its modes when Ctrl+D was pressed: 16 Dec 2026, the step ended only at
                    # its 600 s timeout, 10 min after the change, not at the Ctrl+D)
                    open(f"{RESULTS}/m2-first-login-before-ctrl-d.txt", "w").write(out)
                    m = re.search(r"^CTRLD=(\d+)$", out, re.M)
                    ctrl_d_at = int(m.group(1)) if m else None
                    keys("ctrl-d")       # leaves the phrase's typing back
                    out = serial_run(s, "for i in $(seq 120); do pgrep -u cara -x sway >/dev/null && break; sleep 5; done; "
                                        "pgrep -u cara -x sway >/dev/null && echo CARA-SWAY; "
                                        f"{sudo} -v; sudo -n journalctl -b -t osyr-login --no-pager | grep -E "
                                        "'forced password change|own recovery phrase' | sed 's/^/J /'; "
                                        "sudo -n journalctl -b -t osyr-login --no-pager -o short-unix | "
                                        "grep 'own recovery phrase' | tail -n 1 | sed 's/^\\([0-9]*\\).*/PHRASE-END=\\1/'; "
                                        "sudo -n /usr/lib/osyr/osyr-homekey status cara; "
                                        "sudo -n test -e /home/cara/.local/state/osyr/phrase-due && echo PHRASE''-OWED; "
                                        + cara_rec +
                                        "sudo -n sh -c 'printf \"cara\\n%s\\nsome-other-pass-55\\n\" \"$(cat /root/cara-phrase)\" | "
                                        "/usr/lib/osyr/osyr-homekey recover'", 900)
                    open(f"{RESULTS}/m2-first-login-own-password.txt", "w").write(out)
                    rec_after = set(re.findall(r"^REC (.*)$", out, re.M))
                    report("m2-first-login-asks-own-password", asked_ and said(out, "CARA-SWAY")
                           and re.search(r"^J .*forced password change: OK", out, re.M) is not None
                           and '"must_change": false' in out, out[-600:])
                    if not said(out, "CARA-SWAY"):
                        diag("cara", "cara-session")
                    m = re.search(r"^PHRASE-END=(\d+)$", out, re.M)
                    report("m2-first-login-ctrl-d-ends-phrase", ctrl_d_at is not None and m is not None
                           and 0 <= int(m.group(1)) - ctrl_d_at < 300,
                           f"Ctrl+D at {ctrl_d_at}, phrase step ended at {m.group(1) if m else None}")
                    # her one recovery protector replaced: the administrator's gone, a new one in its place
                    report("m2-first-login-new-phrase", len(rec_before) == 1 and len(rec_after) == 1
                           and rec_after != rec_before
                           and re.search(r"^J .*own recovery phrase: PHRASE_NOT_CONFIRMED", out, re.M) is not None
                           and said(out, "PHRASE-OWED") and '"code": "BAD_SECRET"' in out, out[-600:])
                    serial_run(s, f"{sudo} loginctl terminate-user cara", 60)
                    screen_back("cara")
                if units_on:
                    m2_user_units(s, q, mon, kb, ana_pw, keys, log_out_by_keys)
                # --- M2 end ---
            q.kill()
            q.wait()
        if want("update-image"):
            update_image_test(tmp, disk)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        # (where it stopped: "timed out" alone did not say which step, 18 Dec 2026)
        import traceback
        try:
            serial_text = s.text()[-4000:]      # (the VM's serial line at that moment, when one was up)
        except NameError:
            serial_text = ""
        open(f"{RESULTS}/install-setup-error.txt", "w").write(traceback.format_exc() + "\n--- serial\n" + serial_text)
        report("install-setup", False, f"{e} ({traceback.extract_tb(e.__traceback__)[-1].lineno if e.__traceback__ else '?'})")
    finally:
        if q and q.poll() is None:
            q.kill()
        shutil.rmtree(tmp, ignore_errors=True)


# --- Multi-user phase: the installed machine with an encrypted /home and two people -------------------
# docs/MULTIUSER-PLAN.md. What the installer and `osyr people add` must offer for a run without a person at the
# keyboard (files, never argv: the passwords and the phrases are secrets):
#   osyr-install ... --user NAME --user-password-file FILE --user-phrase-file FILE
#       the first person's name and password; the recovery phrase is written to the file (0600, root) and the
#       "type back two groups" step is skipped. --passphrase-file and --recovery-key-file keep their meaning
#       (the start-up passphrase of the encrypted /home, and the volume's recovery key).
#   osyr people add NAME [--admin] --password-file FILE --phrase-file FILE     (run through sudo by an administrator)
#       the same two files for the new person; without --admin they are an ordinary person.
# The first person is an administrator (wheel); the second, ordinary.
MU_FIRST, MU_SECOND = "ana", "ben"
# (12 or more characters, not mostly easy words: the installer's and passwd's rule)
MU_PW = {MU_FIRST: "marble-otter-sprint-41", MU_SECOND: "violet-canyon-drift-58"}
MU_ROLE = {MU_FIRST: "admin", MU_SECOND: "other"}
# The password the administrator gives the second person with `osyr people add`: at the second person's first login
# (the serial console: /etc/profile.d/osyr-home.sh) they choose MU_PW and get a recovery phrase of their own
MU_ADD_PW = {MU_SECOND: "copper-meadow-lantern-63"}


def mu_logout(s, seconds=180):
    """Ends the serial console's session and waits for the next login prompt."""
    s.buf = b""
    s.send("exit")
    return s.wait(rb"login: $", seconds)


def mu_login(s, q, person, passphrase=None, seconds=900, first=False):
    """Logs in as one of the two people on the serial console (the start-up /home passphrase first, if asked).
    first: the second person's first login, with the administrator's password (MU_ADD_PW) changed to MU_PW."""
    if first:
        return serial_login(s, q, seconds, passphrase, MU_ADD_PW[person], person, new_password=MU_PW[person])
    return serial_login(s, q, seconds, passphrase, MU_PW[person], person)


def run_as_person(s, q, person, cmd, seconds=120, passphrase=None):
    """One command as `person`: logs in, runs it, logs out; returns what it printed. For the checks of a whole
    section use mu_checks (one login). The console must be at its login prompt."""
    ok, _ = mu_login(s, q, person, passphrase)
    if not ok:
        return f"LOGIN-FAILED {person}: {s.text()[-200:]}"
    out = serial_run(s, cmd, seconds)
    mu_logout(s)
    return out


def checks_results(out):
    """Reports the PASS and FAIL lines the checks script printed; True when it ran to its end."""
    for m in re.finditer(r"^(PASS|FAIL) (\S+)(?:: (.*))?$", out, re.M):
        report(m.group(2), m.group(1) == "PASS", m.group(3) or "")
    return "CHECKS DONE" in out


def mu_checks(s, hport, person, other, seconds=3600):
    """The [multiuser] section as `person` (already logged in on the serial console): every check name starts
    with the role (admin- or other-), so the two runs report separately."""
    role = MU_ROLE[person]
    # the shell must be reading the console: right after a first login what is typed can be thrown away (ben's
    # command arrived without its first 60 characters, 15 Dec 2026); a probe that comes back whole says it is
    for _ in range(20):
        if said(serial_run(s, "echo MU''-READY", 30), "MU-READY"):
            break
        time.sleep(5)
    s.buf = b""
    # (test passwords of a throwaway machine; the checks script is downloaded to a file, stdin from /dev/null)
    # (a file of the person's own: the other person's /tmp/vm-checks.sh, left from their run, cannot be overwritten)
    s.send(f"f=$(mktemp /tmp/vm-checks-XXXXXX.sh) && curl -sS -m 300 -o $f http://10.0.2.2:{hport}/vm-checks.sh && "
           f"HOST=10.0.2.2 PW={MU_PW[person]} TAG={role}- ROLE={role} OTHER={other} OTHER_PW={MU_PW[other]} "
           f"sh $f </dev/null 2>&1; echo CHECKS-END")
    s.wait(rb"\nCHECKS-END\r?\n", seconds)
    out = s.text()
    open(f"{RESULTS}/multiuser-{role}.txt", "w").write(out)
    if not checks_results(out):
        report(f"{role}-multiuser-checks-complete", False, "the script did not finish")
    for m in re.finditer(r"^INFO .*$", out, re.M):
        say(m.group(0)[:300])
    return out


def multiuser():
    say("== multiuser: install with a first person by name, add a second, run [multiuser] as each (QEMU)")
    if not os.path.exists(IMAGE):
        report("multiuser-image", False, "no image: run 'make' first")
        return
    tmp = tempfile.mkdtemp(prefix="osyr-multiuser-", dir=os.path.join(ROOT, "build"))
    disk = f"{tmp}/disk.img"
    q = web = None
    try:
        os.makedirs(f"{tmp}/www")
        open(f"{tmp}/www/vm-checks.sh", "w").write(vm_script(MULTIUSER_SECTIONS))
        hport = free_port()
        web = subprocess.Popen(["python3", "-m", "http.server", str(hport), "--bind", "127.0.0.1",
                                "--directory", f"{tmp}/www"], stdout=subprocess.DEVNULL,
                               stderr=open(f"{RESULTS}/multiuser-http.log", "w"))
        with open(disk, "wb") as f:
            f.truncate(30 * 1024 ** 3)
        # 1. install from the stick: the volume's passphrase and recovery key as before, plus the first person
        q, s = qemu_boot(tmp, [(IMAGE, True), (disk, False)], name="mu-usb")
        ok, _ = serial_login(s, q)
        report("multiuser-usb-boots", ok, s.text()[-300:] if ok else noboot(s, f"{tmp}/mu-usb-monitor.sock", tmp, "mu-usb"))
        if not ok:
            return
        own_password(s)
        sudo = f"echo {INSTALL_PW} | sudo -S -p ''"
        first = MU_FIRST
        out = serial_run(s, f"umask 077; printf '{INSTALL_PP}\\n' > /tmp/pp; printf '{MU_PW[first]}\\n' > /tmp/upw; "
                            f"{sudo} osyr-install --disk /dev/vdb --confirm vdb --passphrase-file /tmp/pp "
                            f"--recovery-key-file /tmp/rk --user {first} --user-password-file /tmp/upw "
                            f"--user-phrase-file /tmp/uph; echo RC=$?; "
                            f"echo PHRASE-MODE=$({sudo} stat -c %a /tmp/uph)", 3600)
        open(f"{RESULTS}/multiuser-install-run.txt", "w").write(out)
        report("multiuser-install-runs", "RC=0" in out and "OSYR is installed" in out, out[-400:])
        report("multiuser-install-phrase-file", "PHRASE-MODE=600" in out, out[-200:])
        q.kill()
        q.wait()
        if "RC=0" not in out:
            return
        # 2. the disk alone (BIOS): the start-up passphrase, then the first person at the login prompt. Not in
        # snapshot mode: the second person is added in this boot and the disk keeps them
        q, s = qemu_boot(tmp, [(disk, False)], name="mu-disk")
        ok, _ = mu_login(s, q, first, passphrase=INSTALL_PP)
        open(f"{RESULTS}/multiuser-serial.txt", "w").write(s.text())
        report("multiuser-first-person-logs-in", ok, s.text()[-300:] if ok else
               noboot(s, f"{tmp}/mu-disk-monitor.sock", tmp, "mu-disk"))
        if not ok:
            return
        # 3. the administrator adds the second person (an ordinary one)
        second = MU_SECOND
        pw = MU_PW[first]
        out = serial_run(s, f"umask 077; d=$(mktemp -d); printf '{MU_ADD_PW[second]}\\n' > $d/pw; "
                            f"echo {pw} | sudo -S -p '' osyr people add {second} --password-file $d/pw "
                            f"--phrase-file $d/ph; echo RC=$?; rm -rf $d; osyr people list", 600)
        open(f"{RESULTS}/multiuser-people-add.txt", "w").write(out)
        report("multiuser-second-person-added", "RC=0" in out and re.search(rf"\b{second}\b", out) is not None,
               out[-400:])
        if "RC=0" not in out:
            return
        # 4. the checks as the administrator, then as the other person (a fresh login: the first one's home is
        # closed when their session ends)
        mu_checks(s, hport, first, second)
        report("multiuser-first-person-logs-out", mu_logout(s), s.text()[-200:])
        # (his first login: the administrator's password, then his own and his own recovery phrase, typed back)
        ok, _ = mu_login(s, q, second, first=True)
        report("multiuser-second-person-logs-in", ok, s.text()[-300:])
        if ok:
            st = serial_run(s, "sudo -n /usr/lib/osyr/osyr-homekey status; "
                               "test -e ~/.local/state/osyr/phrase-due && echo PHRASE''-OWED", 120)
            open(f"{RESULTS}/multiuser-first-login.txt", "w").write(s.text()[-3000:] + st)
            report("multiuser-second-first-login-own-password-and-phrase", '"must_change": false' in st
                   and not said(st, "PHRASE-OWED"), st[-400:])
        if ok:
            mu_checks(s, hport, second, first)
            # The note of account changes not yet carried to the other slot (/home/.osyr-accounts, made when the
            # second person was added) is root's 0700: an ordinary person can neither list it nor make a folder
            # beside it in /home (root's, not writable by others)
            out = serial_run(s, "stat -c 'ACC=%U %a' /home/.osyr-accounts; stat -c 'HOMEDIR=%U %a' /home; "
                                "ls /home/.osyr-accounts; echo LS-RC=$?; mkdir /home/.osyr-accounts2; echo MKDIR-RC=$?", 60)
            open(f"{RESULTS}/multiuser-accounts-folder.txt", "w").write(out)
            report("other-accounts-folder-closed", "ACC=root 700" in out and re.search(r"^HOMEDIR=root ", out, re.M)
                   and re.search(r"^LS-RC=[1-9]", out, re.M) is not None
                   and re.search(r"^MKDIR-RC=[1-9]", out, re.M) is not None
                   and len(re.findall(r"Permission denied", out)) >= 2, out[-400:])
            mu_logout(s)
        # 5. the first person gets in again after a logout
        out = run_as_person(s, q, first, "echo BACK=$(id -un)", 60)
        report("multiuser-first-person-back", f"BACK={first}" in out, out[-200:])
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        report("multiuser-setup", False, str(e))
    finally:
        for p in (q, web):
            if p and p.poll() is None:
                p.kill()
        shutil.rmtree(tmp, ignore_errors=True)


FILES_MARK = "usr/share/osyr/file-update-test"  # a file only the file-by-file version has
FILES_CHANGED = "usr/lib/os-release"              # a file of the image, longer in that version
FILES_DAMAGED = "etc/osyr/update.conf"            # the test edits it in the VM: always downloaded


def files_release(tmp, www, commit):
    """The image under test as a version published file by file (scripts/image-files.py,
    as scripts/publish.sh files_build runs it): its root mounted read-only with two changes
    on top (an overlay: one new file, one longer), the list and the objects written to www.
    Returns {"list": path, "sha": {path: sha256}, "csize": {path: object size}} for the
    three FILES_* paths, or None without sudo (mounting needs it)."""
    try:
        if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
            raise OSError("sudo asks for a password")
    except OSError as e:
        say(f"SKIP update-image-files-*: the file-by-file update is not tried ({e}; "
            "making its list needs the image's root mounted, with sudo)")
        return None
    with open(IMAGE, "rb") as f:  # partition 2 of the MBR table, as publish.sh reads it
        entry = f.read(512)[446 + 16:446 + 32]
    lba, n = struct.unpack("<II", entry[8:16])
    low, up, work, new = (f"{tmp}/files-{x}" for x in ("image", "upper", "work", "root"))
    for d in (low, up, work, new):
        os.makedirs(d)
    mounted = []
    try:
        subprocess.run(["sudo", "mount", "-o", f"ro,loop,noload,offset={lba * 512},sizelimit={n * 512}",
                        IMAGE, low], check=True, capture_output=True)
        mounted.append(low)
        # The overlay's "/" takes the owner and mode of its upper folder: made by this user it would be
        # uid 1001 mode 775, the list would say so and the new slot's "/" would become that. systemd-tmpfiles
        # then refuses every path under it ("unsafe path transition"): no /run/osyr-greeter, no login
        # screen (15 Dec 2026). The image's own root is root's, 755: so is the upper folder.
        subprocess.run(["sudo", "chown", "0:0", up], check=True, capture_output=True)
        subprocess.run(["sudo", "chmod", "755", up], check=True, capture_output=True)
        subprocess.run(["sudo", "mount", "-t", "overlay", "overlay", "-o",
                        f"lowerdir={low},upperdir={up},workdir={work}", new], check=True, capture_output=True)
        mounted.append(new)
        subprocess.run(["sudo", "sh", "-c", f"echo 'file-by-file v99' > '{new}/{FILES_MARK}' && "
                        f"echo OSYR_TEST=v99 >> '{new}/{FILES_CHANGED}'"], check=True, capture_output=True)
        subprocess.run(["sudo", "python3", "-B", f"{ROOT}/scripts/image-files.py", "build", new, www,
                        "--commit", commit], check=True, capture_output=True)
    finally:
        for d in reversed(mounted):
            subprocess.run(["sudo", "umount", d], capture_output=True)
        # what root wrote: the overlay's layers go, the list and the objects become ours
        subprocess.run(["sudo", "rm", "-rf", up, work], capture_output=True)
        subprocess.run(["sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", www], capture_output=True)
    lst = f"{www}/osyr-{commit[:12]}.files.xz"
    out = {"list": lst, "sha": {}, "csize": {}}
    for line in subprocess.run(["xz", "-dc", lst], capture_output=True, text=True, check=True).stdout.split("\n"):
        f = line.split("\t")
        if len(f) == 11 and f[0] == "f" and f[10] in (FILES_MARK, FILES_CHANGED, FILES_DAMAGED):
            out["sha"][f[10]], out["csize"][f[10]] = f[6], int(f[7])
    if len(out["sha"]) != 3:
        raise ValueError(f"the list of files lacks one of the test's paths: {sorted(out['sha'])}")
    return out


def damage_object(www, sha, csize):
    """Replaces a published object with the xz of another content, of the same size as
    the listed one: only its sha256 gives it away."""
    path = f"{www}/objects/{sha[:2]}/{sha}.xz"
    good = lzma.decompress(open(path, "rb").read())
    for i in range(len(good)):
        for c in b"xyz#":
            bad = lzma.compress(good[:i] + bytes([c]) + good[i + 1:], preset=6)
            if good[i] != c and len(bad) == csize:
                open(path, "wb").write(bad)
                return
    raise ValueError("no damaged object of the same size was found")


# Holds osyr update image's slot lock the way apply does (image.slot_locked: flock on SLOT_LOCK, as root) until killed
# by the PID it writes; and a probe that says whether the lock is free. Sent to the guest in base64 (no quoting).
SLOT_LOCK = "/run/osyr-update-slot.lock"
SLOT_HOLDER_PID = "/run/osyr-qt-slot-holder.pid"
SLOT_HOLD_PY = f"""import fcntl, os, time
fd = os.open("{SLOT_LOCK}", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
with open("{SLOT_HOLDER_PID}", "w") as f:
    f.write(str(os.getpid()))
time.sleep(1800)
"""
SLOT_FREE_PY = f"""import fcntl, os
fd = os.open("{SLOT_LOCK}", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("LOCK-" + "FREE")
except BlockingIOError:
    print("LOCK-" + "HELD")
"""
# The people of the accounts checks (made with useradd before the first update, so slot B gets them too): REMQ is
# removed on B and ADMQ demoted there (accounts-removed-does-not-return-on-rollback); GONQ is removed on A while the
# slot is held (accounts-pending-survives-a-crash); NEWQ is added there by `osyr people add`, and changes its password
NEWQ_PW, NEWQ_PW2 = "amber-thistle-orbit-36", "harbor-pebble-violet-72"
# A refusal of apply while this system is on trial (UPDATE_IMAGE_TRIAL) or a keep or rollback is armed and not
# restarted yet (UPDATE_IMAGE_RESTART_FIRST): apply never resets grubenv
APPLY_REFUSED_TRIAL = r'"ok": false, "code": "UPDATE_IMAGE_TRIAL"'
APPLY_REFUSED_ARMED = r'"ok": false, "code": "UPDATE_IMAGE_RESTART_FIRST"'


def update_image_test(tmp, disk):
    """osyr update image on the installed (unencrypted) disk: a new version in slot B
    with the password, the wifi and a changed setting kept; rolling back; and a broken B
    that does not boot falls back to A by itself. The "new" image is the same one, signed
    by a test key and announced with a later commit (the one from serve_repo).

    Then the same version published file by file (files_release: the manifest gains FILES
    and the root it lists has two files changed, so the path that made a slot shows in
    it): the small estimate, B built from A's files plus the downloaded objects, its boot
    with the state kept. The last update, of the whole image, then starts from B and has
    a damaged object in the way: it must say so and write the whole image all the same.
    Without sudo that part is skipped and the last update is the one from A, as before.

    Between the first update and the file-by-file one, the slot lock and the accounts of the two slots: on B's trial
    start and with a rollback armed, apply refuses (update-image-apply-refused-*); with the slot held, keep and rollback
    answer UPDATE_IMAGE_BUSY (update-image-busy-refuses-keep-rollback); a person removed and an administrator demoted
    on B stay so after the rollback to A (accounts-removed-does-not-return-on-rollback); on A, account changes made
    with the slot held are written down in /home/.osyr-accounts/pending and carried to B at the start after a hard
    reset (accounts-pending-*: one more start of A, the only boot these checks add); osyr security status does not
    flag that folder (accounts-folder-not-flagged)."""
    www = f"{tmp}/www"
    os.makedirs(www, exist_ok=True)
    serve_repo(tmp)
    newer = subprocess.run(["git", "-C", f"{www}/osyr.git", "rev-parse", "main"],
                           capture_output=True, text=True, check=True).stdout.strip()
    xz = f"{www}/osyr.img.xz"
    subprocess.run(f"xz -T0 -1 -c '{IMAGE}' > '{xz}'", shell=True, check=True)
    key = f"{tmp}/testkey"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", key], check=True)
    def manifest(small, files=None):
        # small: with osyr-update.img.xz (the root without models); otherwise, only the whole image
        # files: with the list of files_release (FILES, FILES_SHA256, FILES_SIZE, OBJECTS)
        subprocess.run(["python3", f"{ROOT}/scripts/image-manifest.py", IMAGE, xz, "v99.0.0-test", newer,
                        f"{xz}.manifest", "--key", key] + (["--update", f"{www}/osyr-update.img.xz"] if small else [])
                       + (["--files", files["list"]] if files else []), check=True, capture_output=True)
    manifest(True)
    try:
        files = files_release(tmp, www, newer)
        if files:
            report("update-image-files-release", True)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        files = None
        report("update-image-files-release", False,
               f"{e} {(getattr(e, 'stderr', None) or b'')[-300:].decode(errors='replace')}")
    listed = re.search(r"^MODELS=(.*)$", open(f"{xz}.manifest").read(), re.M)[1]
    sums = {p: d for p, d, _ in (x.rsplit(":", 2) for x in listed.split(","))}
    pub = open(key + ".pub").read().split()
    port = free_port()
    httplog = f"{RESULTS}/update-image-http.log"  # every request: what an update downloaded
    # 127.0.0.1 only: the guest reaches it at 10.0.2.2, and nobody else must (it serves the whole repository)
    http = subprocess.Popen(["python3", "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", www],
                            stdout=subprocess.DEVNULL, stderr=open(httplog, "w"))
    host = f"http://10.0.2.2:{port}"

    def served(since):
        """[(path, status)] of the requests logged after that offset of the log."""
        with open(httplog) as f:
            f.seek(since)
            return re.findall(r'"GET (\S+) HTTP/[0-9.]+" (\d+)', f.read())
    q = None
    try:
        q, s = qemu_boot(tmp, [(disk, False)], name="upd-a")
        # (v0.60: the disk's person is the installer's first one, INSTALL_USER; their password is never changed with
        # chpasswd here: it also opens their encrypted home, and only osyr-homekey passwd may change it)
        ok, _ = serial_login(s, q, password=INSTALL_USER_PW, user=INSTALL_USER)
        report("update-image-boots", ok, s.text()[-300:] if ok else noboot(s, f"{tmp}/upd-a-monitor.sock", tmp, "upd-a"))
        if not ok:
            return
        sudo = f"echo {INSTALL_USER_PW} | sudo -S -p ''"
        setup = (# sh -c and not "... | sudo tee": with "echo PASSWORD | sudo" in front, tee would read the password
                 f"{sudo} sh -c 'echo test@osyr namespaces=\\\"osyr-image\\\" {pub[0]} {pub[1]} >> /etc/osyr/update-signers; "
                 # (a test system: its addresses need not be https, and its signers and update.conf
                 # stay across the image updates below; no published image has this file)
                 f"touch /etc/osyr/testing; "
                 f"printf \"REPO={host}/osyr.git\\nIMAGE_URL={host}/osyr.img.xz\\n\" >> /etc/osyr/update.conf; "
                 f"mkdir -p /var/lib/iwd; echo test-psk > /var/lib/iwd/test.psk'; "
                 f"{sudo} sed -i 's/^CTX=auto/CTX=8192/' /etc/osyr/llama.conf; "
                 # an installation from before v0.60.0: its /home line without nosuid,nodev (the update adds them)
                 f"{sudo} sed -i 's/ defaults,nosuid,nodev / defaults /' /etc/fstab")
        serial_run(s, setup, 120)
        mon = f"{tmp}/upd-a-monitor.sock"
        # the lock holder and probe, in the person's own runtime folder (never a fixed name in /tmp). Written again
        # before each use: /run/user is a tmpfs, empty after every restart (16 Dec 2026: written once on A, gone on B,
        # and the busy checks ran with nothing holding the lock)
        rt = "/run/user/$(id -u)"
        scripts = (f"echo {base64.b64encode(SLOT_HOLD_PY.encode()).decode()} | base64 -d > {rt}/qt-hold.py; "
                   f"echo {base64.b64encode(SLOT_FREE_PY.encode()).decode()} | base64 -d > {rt}/qt-free.py")

        def hold_slot():
            """Holds SLOT_LOCK from a root process of its own (as an apply would); True once it holds it."""
            out = serial_run(s, f"{scripts}; {sudo} rm -f {SLOT_HOLDER_PID}; ({sudo} python3 -I {rt}/qt-hold.py >/dev/null 2>&1 &); "
                                f"for i in $(seq 60); do {sudo} test -s {SLOT_HOLDER_PID} && break; sleep 1; done; "
                                f"{sudo} test -s {SLOT_HOLDER_PID} && echo SLOT''-HELD", 180)
            return said(out, "SLOT-HELD")

        def release_slot():
            """Kills the holder by the PID it wrote (only that process); the probe's answer."""
            return serial_run(s, f"{scripts}; {sudo} sh -c 'kill $(cat {SLOT_HOLDER_PID}); rm -f {SLOT_HOLDER_PID}'; sleep 2; "
                                 f"{sudo} python3 -I {rt}/qt-free.py", 60)

        def grubenv():
            """(slot, try) of grubenv on the ESP, as the start would read it."""
            out = serial_run(s, f"{sudo} mount /dev/vda1 /mnt; head -3 /mnt/osyr/grub/grubenv; {sudo} umount /mnt", 120)
            sl, tr = re.search(r"^slot=(\w*)$", out, re.M), re.search(r"^try=(\w*)$", out, re.M)
            return (sl[1] if sl else None, tr[1] if tr else None)

        def apply_refused(name, target):
            """`osyr update image apply` (confirmed for `target`) that must refuse before it changes anything. The
            whole image is moved out of the web server's reach meanwhile, so that an apply which did not refuse
            stops at its download instead of writing the other slot. Returns its output."""
            manifest(False)
            os.rename(xz, xz + ".away")
            try:
                tok = hashlib.sha256(f"{newer}:{target}".encode()).hexdigest()[:8]
                out = serial_run(s, f"{sudo} osyr update image apply --confirm {tok} --json; echo RC=$?", 1800)
            finally:
                os.rename(xz + ".away", xz)
                manifest(True)
            open(f"{RESULTS}/{name}.txt", "w").write(out)
            return out

        # The people of the accounts checks (NEWQ_PW's comment): on A, carried to B by the first update
        serial_run(s, f"for n in remq admq gonq; do {sudo} useradd -m -G osyr-people $n; "
                      f"echo \"$n:$(echo x | openssl passwd -6 -stdin)\" | {sudo} chpasswd -e; done; "
                      f"{sudo} usermod -aG wheel admq", 120)
        out = serial_run(s, f"{sudo} osyr update image check; echo RC=$?", 600)
        report("update-image-check", "v99.0.0-test" in out and "RC=0" in out, out[-400:])
        # The manifest altered after signing it (the signature is from the good key) is rejected
        with open(f"{xz}.manifest", "a") as f:
            f.write("VERSION=v100.0.0-evil\n")
        out = serial_run(s, f"{sudo} osyr update image check; echo RC=$?", 600)
        report("update-image-tampered", "RC=0" not in out and "not signed" in out, out[-400:])
        manifest(True)

        def apply(name):
            out = serial_run(s, f"tok=$({sudo} osyr update apply --json | tail -1 | "
                                f"python3 -c 'import json,sys; print(json.load(sys.stdin)[\"confirm\"])'); "
                                f"{sudo} osyr update image apply --confirm $tok; echo RC=$?", 3600)
            open(f"{RESULTS}/{name}.txt", "w").write(out)
            return out
        out = apply("update-image-apply")
        report("update-image-apply", "RC=0" in out and "is ready (system B" in out, out[-500:])
        # the models are not downloaded: they come from the current slot
        report("update-image-small", re.search(r"Copying Qwen3\.5-4B-\S*Q4_K_M\.gguf", out) is not None
               and re.search(r"Downloading OSYR v99.0.0-test \(0\.[0-9] GB", out) is not None, out[-500:])
        if "RC=0" not in out:
            return

        n = [0]

        def tty1_login(password=INSTALL_USER_PW):
            """The person logs in at tty1's login screen (QEMU monitor); osyr-boot-ok keeps the slot once sway runs.
            With one person the screen asks the password at once; with more it shows the list first (osyr-greeter's
            Screen: "list" mode, the first name chosen): the disk's person is picked in it by position (16 Dec 2026:
            with the accounts checks' people the password was typed into the list, and no trial was ever kept)."""
            # (up to 120 tries of sudo + 2 s: the serial wait must outlast it, or the next command's output shifts)
            ready = serial_run(s, greeter_wait(password, 120) + "; sudo -n ls /run/osyr-greeter/ready 2>&1; "
                               "cat /run/osyr/greeter-failed 2>&1; sudo -n journalctl -b --no-pager -t osyr-getty "
                               "-t osyr-greeter | tail -15", 900)
            listed = serial_run(s, "/usr/lib/osyr/osyr-getty --people | sed 's/^/PERSON /'", 60)
            people = re.findall(r"^PERSON ([a-z_][a-z0-9_-]*)\s*$", listed, re.M)
            open(f"{RESULTS}/update-image-tty1-ready-{n[0]}.txt", "w").write(ready + listed)
            if len(people) > 1:
                monitor_keys(f"{tmp}/upd-a-monitor.sock",
                             *(["down"] * (people.index(INSTALL_USER) if INSTALL_USER in people else 0)), "ret")
                time.sleep(3)
            sendkeys(f"{tmp}/upd-a-monitor.sock", password + "\n", guest_layout(s))
            out = serial_run(s, "for i in $(seq 120); do systemctl is-active -q osyr-boot-ok || break; sleep 5; done; "
                                "systemctl is-active osyr-boot-ok; pgrep -x sway >/dev/null && echo SWAY-UP; "
                                "tail -5 /home/.osyr-update.log", 660)
            open(f"{RESULTS}/update-image-tty1-{n[0]}.txt", "w").write(out)
            # the trial saw the login at tty1 (not the serial one) and then kept the version
            report(f"update-image-tty1-login-{n[0]}", said(out, "SWAY-UP") and '"event": "login"' in out
                   and re.search(r'"command": "update image confirm", "event": "ok"', out) is not None, out[-500:])

        def reboot(password=INSTALL_USER_PW):
            n[0] += 1
            s.buf = b""
            s.send(f"{sudo} systemctl reboot; echo REBOOT-RC=$?")
            ok = serial_login(s, q, password=password, user=INSTALL_USER)[0]
            open(f"{RESULTS}/update-image-reboot{n[0]}.txt", "w").write(s.text())
            if not ok:
                noboot(s, f"{tmp}/upd-a-monitor.sock", tmp, f"update-image-reboot{n[0]}")
            return ok
        ok = reboot()
        report("update-image-boots-b", ok, s.text()[-300:])
        if not ok:
            return
        # 9 Dec 2026: a disk without encryption asks the password at tty1, and the trial must wait for it
        # (the serial login above does not count: it starts no desktop). Then the person logs in at tty1.
        # More than 6 minutes, as on the laptop on 9 Dec (362 s): the old check had given up by then.
        # This costs about 6 minutes of the test; the shorter wait of the file-by-file update below does not.
        time.sleep(380)
        out = serial_run(s, f"{sudo} mount /dev/vda1 /mnt; head -3 /mnt/osyr/grub/grubenv; {sudo} umount /mnt; "
                            "systemctl is-active osyr-boot-ok", 120)
        report("update-image-waits-login", re.search(r"^slot=a$", out, re.M) is not None
               and re.search(r"^active$", out, re.M) is not None, out[-300:])
        # update-image-apply-refused-on-trial: B started on trial and not confirmed yet (it waits for the login): a
        # new apply refuses, and neither grubenv nor the trial record changes (an apply here would write over A, the
        # one version known to start)
        trial = "cat /home/.osyr-image-trial | sed 's/^/TRIAL /'"
        before = serial_run(s, trial, 60)
        env0 = grubenv()
        out = apply_refused("update-image-apply-refused-on-trial", "a")
        env1 = grubenv()
        after = serial_run(s, trial, 60)
        rec = [re.findall(r"^TRIAL .*$", x, re.M) for x in (before, after)]
        report("update-image-apply-refused-on-trial", re.search(APPLY_REFUSED_TRIAL, out) is not None
               and re.search(r"^RC=[1-9]", out, re.M) is not None and "Downloading OSYR" not in out
               and env0 == env1 == ("a", "") and rec[0] == rec[1] and rec[0]
               and '"state": "waiting"' in rec[0][0],
               f"grubenv {env0} -> {env1}; trial {rec[0]} -> {rec[1]}; " + out[-400:])
        tty1_login()
        out = serial_run(s, f"findmnt -no SOURCE /; {sudo} cat /var/lib/iwd/test.psk; grep ^CTX /etc/osyr/llama.conf; "
                            f"grep SLOT /etc/osyr/install.conf; {sudo} mount /dev/vda1 /mnt; "
                            f"head -3 /mnt/osyr/grub/grubenv; {sudo} umount /mnt; findmnt -no SOURCE /home; "
                            "echo HOMEOPTS=$(findmnt -no OPTIONS /home)", 120)
        open(f"{RESULTS}/update-image-b.txt", "w").write(out)
        report("update-image-home-nosuid-added", re.search(r"^HOMEOPTS=\S*nosuid\S*nodev", out, re.M) is not None, out[-300:])
        report("update-image-root-b", re.search(r"^/dev/vda3$", out, re.M) is not None, out[-300:])
        report("update-image-kept-state", "test-psk" in out and "CTX=8192" in out
               and re.search(r"^/dev/vda4$", out, re.M) is not None, out[-300:])
        out2 = serial_run(s, "sha256sum " + " ".join(f"/{p}" for p in sums), 1800)
        report("update-image-models", all(f"{d}  /{p}" in out2 for p, d in sums.items()), out2[-400:])
        report("update-image-confirmed", re.search(r"^slot=b$", out, re.M) is not None
               and re.search(r"^try=$", out, re.M) is not None and "SLOT=b" in out, out[-300:])

        # On B, kept. A person removed here and an administrator demoted here are carried to A at once (A's accounts
        # marked stale, the removed person dropped there); the rollback below must not bring either back
        # (accounts-removed-does-not-return-on-rollback, checked on A after it)
        out = serial_run(s, f"echo PRE remq=$(grep -c '^remq:' /etc/passwd) admq=$(id -nG admq | tr ' ' '\\n' | grep -c '^wheel$'); "
                            f"{sudo} /usr/lib/osyr/osyr-people-root remove remq --delete; echo REMQ-RC=$?; "
                            f"{sudo} /usr/lib/osyr/osyr-people-root admin admq off; echo ADMQ-RC=$?", 300)
        open(f"{RESULTS}/update-image-accounts-changed-on-b.txt", "w").write(out)
        changed_on_b = (re.search(r"^PRE remq=1 admq=1$", out, re.M) is not None and "REMQ-RC=0" in out
                        and "ADMQ-RC=0" in out, out[-400:])

        # The token of the rollback (its question comes before it takes the slot: v060-fixes3)
        tok = serial_run(s, f"{sudo} osyr update image rollback --json | python3 -c "
                            f"'import json,sys; print(\"TOK=\" + str(json.loads(sys.stdin.read().strip().splitlines()[-1]).get(\"confirm\")))'",
                         300)
        tok = (re.search(r"^TOK=([0-9a-f]{8})$", tok, re.M) or [None, ""])[1]
        rollback = f"{sudo} osyr update image rollback --confirm {tok}; echo RC=$?"

        # update-image-busy-refuses-keep-rollback: while the other slot is held (as apply holds it the whole time it
        # writes there), rollback and keep refuse at once with UPDATE_IMAGE_BUSY and change nothing; once it is let go
        # the lock is free and keep answers again (nothing to keep: B is the confirmed one)
        env0 = grubenv()
        held = hold_slot()
        out = serial_run(s, f"{sudo} osyr update image rollback --confirm {tok} --json; echo RB-RC=$?; "
                            f"{sudo} osyr update image keep --json; echo KEEP-RC=$?", 600)
        env1 = grubenv()
        free = release_slot()
        later = serial_run(s, f"{sudo} osyr update image keep --json; echo LATER-RC=$?", 300)
        open(f"{RESULTS}/update-image-busy.txt", "w").write(out + free + later)
        report("update-image-busy-refuses-keep-rollback", held and tok != "" and "RB-RC=1" in out and "KEEP-RC=1" in out
               and len(re.findall(r'"ok": false, "code": "UPDATE_IMAGE_BUSY"', out)) == 2
               and env0 == env1 == ("b", "") and said(free, "LOCK-FREE")
               and '"ok": true, "code": "UPDATE_IMAGE_NOTHING_TO_KEEP"' in later and "LATER-RC=0" in later,
               f"held={held} tok={tok!r} grubenv {env0} -> {env1}; " + (out + free + later)[-600:])

        # update-image-apply-refused-while-armed: a rollback armed (slot=a) and not restarted yet: apply refuses
        # (restart first) and the armed start stays as it is. The rollback below re-arms the same thing.
        out = serial_run(s, rollback, 600)
        armed = grubenv()
        out2 = apply_refused("update-image-apply-refused-while-armed", "a")
        env1 = grubenv()
        report("update-image-apply-refused-while-armed", "RC=0" in out and armed == ("a", "")
               and re.search(APPLY_REFUSED_ARMED, out2) is not None and re.search(r"^RC=[1-9]", out2, re.M) is not None
               and "Downloading OSYR" not in out2 and env1 == armed,
               f"grubenv armed {armed} -> {env1}; " + out[-200:] + out2[-400:])

        # Without a terminal it asks for the token (like apply); with it, it goes back to the other slot. (Already
        # armed just above, and still so: not asked again, a restart is what it waits for)
        out = "RC=0" if env1 == ("a", "") else serial_run(s, rollback, 600)
        ok = "RC=0" in out and reboot()
        # 180 s: right after the boot the first command can wait on a busy machine (the night of
        # 4 Dec nothing came back in 60 s on the instance, and the later checks showed slot A running)
        out = serial_run(s, f"findmnt -no SOURCE /; {sudo} cat /var/lib/iwd/test.psk", 180) if ok else s.text()
        report("update-image-rollback", ok and re.search(r"^/dev/vda2$", out, re.M) is not None
               and "test-psk" in out, out[-300:])
        if not ok:
            return

        # accounts-removed-does-not-return-on-rollback: on A, the person removed on B is in none of the account files
        # nor in `osyr people list`, and the administrator demoted on B is not in wheel here
        out = serial_run(s, f"echo GONE passwd=$({sudo} grep -c '^remq:' /etc/passwd) shadow=$({sudo} grep -c '^remq:' "
                            f"/etc/shadow) group=$({sudo} grep -cw remq /etc/group); osyr people list --json; "
                            "echo WHEEL=$(grep '^wheel:' /etc/group | cut -d: -f4); echo ADMQ-GROUPS=$(id -nG admq)", 120)
        open(f"{RESULTS}/update-image-accounts-after-rollback.txt", "w").write(out)
        wheel = (re.search(r"^WHEEL=(.*)$", out, re.M) or [None, "?admq"])[1].split(",")
        groups = (re.search(r"^ADMQ-GROUPS=(.*)$", out, re.M) or [None, "wheel"])[1].split()
        report("accounts-removed-does-not-return-on-rollback", changed_on_b[0]
               and re.search(r"^GONE passwd=0 shadow=0 group=0$", out, re.M) is not None
               and '"name": "remq"' not in out and re.search(r'"name": "admq", "uid": \d+, "admin": false', out)
               and "admq" not in wheel and "wheel" not in groups and "osyr-people" in groups,
               ("on B: " + changed_on_b[1] + " | on A: " + out[-400:]) if not changed_on_b[0] else out[-500:])

        # accounts-pending-survives-a-crash: on A, with B holding the older system, the slot held (as by an apply) so
        # the carry cannot happen: a person added, a password changed and a person removed are written down in
        # /home/.osyr-accounts/pending (root's 0700 folder, 0600 file). Then a hard reset, nothing stopped first: at
        # the start, osyr-accounts-merge carries the note to B (B marked stale by A, the removed person dropped there)
        # and the note is gone. (B's own account files get the new person and password at B's next start: its merge)
        pre = serial_run(s, f"{sudo} mount -o ro /dev/vda3 /mnt; echo BGONQ=$({sudo} grep -c '^gonq:' /mnt/etc/passwd); "
                            f"{sudo} umount /mnt", 120)
        held = hold_slot()
        out = serial_run(s, f"umask 077; d=$(mktemp -d); printf '%s\\n' '{NEWQ_PW}' > $d/pw; {sudo} -v; "
                            f"osyr people add newq --password-file $d/pw --phrase-file $d/ph; echo ADD-RC=$?; rm -rf $d; "
                            f"{sudo} -v; printf '%s\\n%s\\n' '{NEWQ_PW}' '{NEWQ_PW2}' | sudo -n sudo -u newq sudo -n "
                            # (newq's first change: the helper also makes a new phrase, in its answer: not kept)
                            "/usr/lib/osyr/osyr-homekey passwd >/dev/null; echo PASSWD-RC=$?; "
                            f"{sudo} /usr/lib/osyr/osyr-people-root remove gonq --delete; echo GONQ-RC=$?; "
                            f"{sudo} stat -c 'DIR=%U %a' /home/.osyr-accounts; "
                            f"{sudo} stat -c 'NOTE=%U %a' /home/.osyr-accounts/pending; "
                            f"{sudo} cat /home/.osyr-accounts/pending | sed 's/^/LINE /'; "
                            f"echo HASH-A=$({sudo} grep '^newq:' /etc/shadow | cut -d: -f2); "
                            # (A's own account files written out: what is tested is the note on /home, not ext4's commit)
                            "sync -f /etc/passwd", 1200)
        open(f"{RESULTS}/accounts-pending-written.txt", "w").write(pre + out)
        hash_a = (re.search(r"^HASH-A=(\S+)$", out, re.M) or [None, None])[1]
        report("accounts-pending-written", held and "BGONQ=1" in pre and "ADD-RC=0" in out and "PASSWD-RC=0" in out
               and "GONQ-RC=0" in out and "DIR=root 700" in out and "NOTE=root 600" in out
               and re.search(r"^LINE a -$", out, re.M) is not None
               and re.search(r"^LINE a gonq \d+$", out, re.M) is not None and hash_a is not None,
               f"held={held} " + pre[-100:] + out[-500:])
        n[0] += 1
        s.buf = b""
        monitor(mon, "system_reset")
        ok = serial_login(s, q, password=INSTALL_USER_PW, user=INSTALL_USER)[0]
        open(f"{RESULTS}/update-image-reset{n[0]}.txt", "w").write(s.text())
        if not ok:
            report("accounts-pending-survives-a-crash", False,
                   "no login after the reset: " + noboot(s, mon, tmp, f"update-image-reset{n[0]}"))
            return
        out = serial_run(s, f"{sudo} test -e /home/.osyr-accounts/pending || echo NOTE''-GONE; "
                            f"{sudo} test -e /home/.osyr-accounts/pending.taking || echo TAKING''-GONE; "
                            f"echo HASH-A=$({sudo} grep '^newq:' /etc/shadow | cut -d: -f2); findmnt -no SOURCE /; "
                            f"{sudo} mount -o ro /dev/vda3 /mnt; echo MARK=$({sudo} cat /mnt/var/lib/osyr/accounts-stale); "
                            f"for f in passwd shadow group; do echo B-$f=$({sudo} grep -cw gonq /mnt/etc/$f); done; "
                            f"{sudo} umount /mnt; systemctl show -p Result osyr-accounts-merge; "
                            f"{sudo} journalctl -b -u osyr-accounts-merge --no-pager | tail -5", 300)
        open(f"{RESULTS}/accounts-pending-after-reset.txt", "w").write(out)
        report("accounts-pending-survives-a-crash", said(out, "NOTE-GONE") and said(out, "TAKING-GONE")
               and re.search(r"^/dev/vda2$", out, re.M) is not None and hash_a is not None
               and re.search(rf"^HASH-A={re.escape(hash_a)}$", out, re.M) is not None
               and re.search(r"^MARK=a$", out, re.M) is not None
               and all(re.search(rf"^B-{f}=0$", out, re.M) for f in ("passwd", "shadow", "group"))
               and re.search(r"^Result=success$", out, re.M) is not None, out[-600:])

        # accounts-folder-not-flagged: with /home/.osyr-accounts there (root's 0700), no check of osyr security status
        # fails or cannot tell because of it (no check walks /home's entries today: this keeps it so)
        out = serial_run(s, f"{sudo} osyr security status --all --json 2>/dev/null | tail -1 | python3 -c "
                            "'import json,sys; d=json.loads(sys.stdin.read()); cs=d[\"data\"][\"checks\"]; "
                            "print(\"SS-COUNT\", len(cs)); "
                            "[print(\"SS-FLAG\", c[\"id\"], c[\"state\"]) for c in cs if \".osyr-accounts\" in json.dumps(c)]'; "
                            f"{sudo} stat -c 'ACC=%U %a' /home/.osyr-accounts", 900)
        open(f"{RESULTS}/accounts-folder-secstatus.txt", "w").write(out)
        flagged = [m.group(0) for m in re.finditer(r"^SS-FLAG (\S+) (\S+)$", out, re.M) if m.group(2) != "pass"]
        report("accounts-folder-not-flagged", re.search(r"^SS-COUNT [1-9]\d*$", out, re.M) is not None
               and not flagged and "ACC=root 700" in out, (", ".join(flagged) + " " + out[-400:]).strip())

        # The same version published file by file. A runs, B holds the root written above.
        cur = "a"
        if files:
            manifest(True, files)
            out = serial_run(s, f"{sudo} osyr update image check; echo RC=$?", 600)
            m = re.search(r"New OSYR version: v99\.0\.0-test \(about ([0-9.]+) MB to download\)", out)
            report("update-image-files-check", "RC=0" in out and m is not None and float(m[1]) < 20, out[-400:])
            before = os.path.getsize(httplog)
            out = apply("update-image-files-apply")
            got = re.search(r"(\d+) files from this system, (\d+) downloaded \(([0-9.]+) MB\)", out)
            report("update-image-files-apply", "RC=0" in out and got is not None
                   and "Building the new system on /dev/vda3 from this one" in out
                   and "Checking every file of the new system" in out and "is ready (system B" in out
                   and not re.search(r"not possible|Downloading OSYR|Writing the new system|Copying ", out),
                   out[-500:])
            # what the web server was asked for: the list and a few objects, no image
            asked = served(before)
            objects = {p for p, _ in asked if p.startswith("/objects/")}
            wanted = {"/objects/%s/%s.xz" % (d[:2], d) for p, d in files["sha"].items() if p != FILES_DAMAGED}
            size = sum(os.path.getsize(www + p) for p in objects if os.path.exists(www + p))
            report("update-image-files-download", got is not None and wanted <= objects
                   and len(objects) <= int(got[2]) and size < 20e6
                   and all(code == "200" for p, code in asked if p in objects)
                   and ("/" + os.path.basename(files["list"]), "200") in asked
                   and not any(p.endswith(".img.xz") for p, _ in asked),
                   f"{len(objects)} objects, {size} bytes; {sorted(set(asked) - {(p, '200') for p in objects})}")
            if "RC=0" in out and got is not None:
                ok = reboot()
                if ok:
                    tty1_login()  # osyr-boot-ok keeps it once the person logs in and the desktop starts
                out = serial_run(s, f"findmnt -no SOURCE /; cat /{FILES_MARK}; grep OSYR_TEST /{FILES_CHANGED}; "
                                    f"{sudo} cat /var/lib/iwd/test.psk; grep ^CTX /etc/osyr/llama.conf; "
                                    f"grep SLOT /etc/osyr/install.conf; {sudo} mount /dev/vda1 /mnt; "
                                    f"head -3 /mnt/osyr/grub/grubenv; {sudo} umount /mnt; findmnt -no SOURCE /home",
                                 120) if ok else s.text()
                open(f"{RESULTS}/update-image-files-b.txt", "w").write(out)
                on_b = ok and re.search(r"^/dev/vda3$", out, re.M) is not None
                report("update-image-files-boots-b", on_b, out[-300:])
                report("update-image-files-changed", on_b and re.search(r"^file-by-file v99$", out, re.M) is not None
                       and re.search(r"^OSYR_TEST=v99$", out, re.M) is not None, out[-300:])
                report("update-image-files-kept-state", on_b and "test-psk" in out and "CTX=8192" in out
                       and re.search(r"^/dev/vda4$", out, re.M) is not None, out[-300:])
                report("update-image-files-confirmed", on_b and re.search(r"^slot=b$", out, re.M) is not None
                       and re.search(r"^try=$", out, re.M) is not None and "SLOT=b" in out, out[-300:])
                if not ok:
                    return
                cur = "b" if on_b else "a"

        # A new version that does not boot (no kernel): GRUB boots the previous one and does not try it again.
        # This time with the whole image (manifest without the small one, like those of v0.27). After the
        # file-by-file update it goes from B to A, and the manifest still has the list, with one of the
        # objects this machine needs damaged: the update says so and writes the whole image.
        new = "a" if cur == "b" else "b"
        part = {"a": "/dev/vda2", "b": "/dev/vda3"}
        if files:
            damage_object(www, files["sha"][FILES_DAMAGED], files["csize"][FILES_DAMAGED])
        manifest(False, files)
        # --- M5 begin ---
        # Two people on the running system (M9: make them with `osyr people add`, so each has a key file and an
        # encrypted home; useradd stands in for the accounts here): the update to the other slot must carry both,
        # with their subordinate ranges, and every login file the merge touches must keep its mode.
        # (ranges far above useradd's own: the people of the accounts checks above took 100000 up to ~460000)
        serial_run(s, f"for n in anaq benq; do {sudo} useradd -m -G osyr-people $n; "
                      f"echo \"$n:$(echo x | openssl passwd -6 -stdin)\" | {sudo} chpasswd -e; done; "
                      f"{sudo} usermod --add-subuids 800000-865535 --add-subgids 800000-865535 anaq; "
                      f"{sudo} usermod --add-subuids 900000-965535 --add-subgids 900000-965535 benq", 60)
        # --- M5 end ---
        out = apply("update-image-apply2")
        report("update-image-full", "RC=0" in out and "Copying" not in out
               and re.search(r"Downloading OSYR v99.0.0-test \([3-9]\.[0-9] GB", out) is not None, out[-300:])
        # --- M5 begin ---
        # (through sudo: shadow is root's 0600. The ranges are counted on the running system too: useradd gives
        # each person one of its own before the test adds a second, so the new slot must hold the same lines)
        out5 = serial_run(s, f"{sudo} mount -o ro {part[new]} /mnt; for f in passwd shadow subuid subgid; do "
                             f"echo \"COUNT $f $({sudo} grep -c '^anaq:\\|^benq:' /etc/$f) "
                             f"$({sudo} grep -c '^anaq:\\|^benq:' /mnt/etc/$f)\"; done; "
                             f"grep osyr-people /mnt/etc/group; stat -c '%a' /mnt/etc/shadow; {sudo} umount /mnt", 60)
        open(f"{RESULTS}/update-image-people.txt", "w").write(out5)
        counts = {m.group(1): (int(m.group(2)), int(m.group(3)))
                  for m in re.finditer(r"^COUNT (\w+) (\d+) (\d+)\r?$", out5, re.M)}
        report("update-image-people-kept", len(counts) == 4 and all(a == b for a, b in counts.values())
               and counts["passwd"] == (2, 2) and counts["shadow"] == (2, 2)
               and counts["subuid"][1] >= 2 and counts["subgid"][1] >= 2
               and re.search(r"^osyr-people:.*\banaq\b", out5, re.M) is not None
               and re.search(r"^osyr-people:.*\bbenq\b", out5, re.M) is not None
               and re.search(r"^600\r?$", out5, re.M) is not None, out5[-400:])
        # --- M5 end ---
        if files:
            # the slot is the whole image's root: without the two files of the list (/boot: root only)
            out2 = serial_run(s, f"{sudo} mount -o ro {part[new]} /mnt; ls /mnt/{FILES_MARK}; "
                                 f"grep -c OSYR_TEST /mnt/{FILES_CHANGED}; {sudo} ls /mnt/boot/bzImage; "
                                 f"{sudo} umount /mnt", 60)
            report("update-image-files-damaged", "RC=0" in out
                   and re.search(rf"Updating file by file was not possible \(the downloaded {FILES_DAMAGED} is not "
                                 r"the file in the signed list\): downloading the whole system", out) is not None
                   and "No such file" in out2 and re.search(r"^0$", out2, re.M) is not None
                   and re.search(r"^/mnt/boot/bzImage$", out2, re.M) is not None, out[-600:] + out2[-300:])
        if "RC=0" not in out:
            report("update-image-fallback", False, out[-300:])
            return
        serial_run(s, f"{sudo} mount {part[new]} /mnt && {sudo} rm /mnt/boot/bzImage; {sudo} umount /mnt", 60)
        ok = reboot()
        out = serial_run(s, f"findmnt -no SOURCE /; {sudo} mount /dev/vda1 /mnt; head -3 /mnt/osyr/grub/grubenv; "
                            f"{sudo} umount /mnt", 60) if ok else s.text()
        open(f"{RESULTS}/update-image-fallback.txt", "w").write(out)
        report("update-image-fallback", ok and re.search(rf"^{part[cur]}$", out, re.M) is not None
               and re.search(rf"^slot={cur}$", out, re.M) is not None and re.search(r"^try=$", out, re.M) is not None,
               out[-300:])
        if not ok:
            return
        # It is said: the version that did not start is recorded as not kept, logged, and the notice and
        # the status say so; 'keep' refuses, because that slot has no kernel to start
        time.sleep(20)  # osyr-boot-ok on the previous version
        out = serial_run(s, f"cat /home/.osyr-image-trial; echo; grep -c '\"event\": \"fallback\"' "
                            f"/home/.osyr-update.log; osyr update image status; osyr update image notice; "
                            f"{sudo} osyr update image keep; echo KEEP-RC=$?", 180)
        open(f"{RESULTS}/update-image-not-kept.txt", "w").write(out)
        report("update-image-not-kept-told", '"state": "unkept"' in out and "did not start" in out
               and re.search(r"^[1-9]$", out, re.M) is not None
               and out.count("The new OSYR version was not kept") >= 2, out[-600:])
        report("update-image-keep-no-kernel", "no longer on this computer" in out
               and re.search(r"KEEP-RC=[1-9]", out) is not None, out[-300:])
    finally:
        if q and q.poll() is None:
            q.kill()
        http.kill()


def boot_check(path, fmt):
    """Boots a publishable disk (e.g. the .ova's VMDK) in BIOS and in UEFI up to
    logging in as osyr: used by scripts/publish.sh before publishing."""
    say(f"== boot: {path} ({fmt})")
    tmp = tempfile.mkdtemp(prefix="osyr-boot-", dir=os.path.join(ROOT, "build"))
    try:
        for uefi in (False, True):
            name = "uefi" if uefi else "bios"
            q, s = qemu_boot(tmp, [(path, True)], uefi=uefi, name=f"boot-{name}", fmt=fmt)
            ok, _ = serial_login(s, q)
            if ok:
                out = serial_run(s, "cat /etc/osyr/build-info")
                ok = "COMMIT=" in out
            report(f"boot-{name}", ok, s.text()[-300:] if ok else
                   noboot(s, f"{tmp}/boot-{name}-monitor.sock", tmp, f"boot-{name}"))
            q.kill()
            q.wait()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def audio_has_sound(path):
    """Is there sound in what QEMU recorded from the sound card (osyr audio test, aplay)?"""
    try:
        with wave.open(path) as w:
            n, width, ch = w.getnframes(), w.getsampwidth(), w.getnchannels()
            data = w.readframes(n)
    except (OSError, wave.Error):
        return False
    if width != 2 or not data:
        return False
    samples = struct.unpack(f"<{len(data) // 2}h", data)
    loud = sum(1 for x in samples if abs(x) > 1000)
    return loud > 0.01 * len(samples) / ch * 0.1


def main():
    global log
    procguard.install()  # helpers and /tmp folders go with the run, SIGTERM and SIGINT included
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    vm_parts = [name for name, _ in vm_sections()[1] if name != "end" and name not in MULTIUSER_SECTIONS] + ["firstboot"]
    unknown = [x for x in ONLY if x not in vm_parts and x not in INSTALL_PARTS]
    if unknown:
        print(f"ONLY: no part called {', '.join(unknown)}.\n  vm: {' '.join(vm_parts)}\n"
              f"  install: {' '.join(INSTALL_PARTS)}")
        return 2
    os.makedirs(RESULTS, exist_ok=True)
    log = open(f"{RESULTS}/run-{time.strftime('%Y%m%d-%H%M')}-{which}.log", "w")
    if os.path.exists(f"{TARGET}/etc/osyr/build-info"):
        say("Image: " + " ".join(open(f"{TARGET}/etc/osyr/build-info").read().split()))
    if which == "boot":  # tests/run.py boot DISK [format]
        boot_check(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "raw")
    if which == "native" or which == "all" and not ONLY:
        native()
    if which in ("vm", "all") and (not ONLY or any(x in vm_parts for x in ONLY)):
        vm()
    if which in ("install", "all") and (not ONLY or any(x in ("install", "update-image") for x in ONLY)):
        install()
    if which in ("install", "all") and want("multiuser"):
        multiuser()
    failed = [r for r in results if not r[1]]
    say(f"\n{len(results) - len(failed)}/{len(results)} passed"
        + (f" (only {' '.join(ONLY)})" if ONLY else "") + f". Details in {RESULTS}/")
    for name, _, detail in failed:
        say(f"  FAIL {name}: {detail}")
    return 1 if failed or not results else 0


if __name__ == "__main__":
    sys.exit(main())
