#!/usr/bin/env python3
"""A stand-in for podman, for tests/box_cases.py: remembers one container in
$FAKE_PODMAN_STATE (a folder), writes every call to calls.log there and answers
the few commands osyr box and osyr app use, with a pretend Debian inside."""
import json
import os
import sys

STATE = os.environ["FAKE_PODMAN_STATE"]
ARGS = sys.argv[1:]
KNOWN = {"hello": [], "vlc": ["vlc"], "ffmpeg": [], "xeyes": ["xeyes"], "python3-pygame": [], "firefox-esr": [], "yt-dlp": [], "vlc-plugin-base": []}  # package: its .desktop files


def get(name, default=None):
    try:
        return json.load(open(os.path.join(STATE, name)))
    except (OSError, ValueError):
        return default


def put(name, value):
    json.dump(value, open(os.path.join(STATE, name), "w"))


with open(os.path.join(STATE, "calls.log"), "a") as f:
    f.write(json.dumps(ARGS) + "\n")
# podman's settings each call came with (osyr/box.py podman_env), and the variables that would send it elsewhere
with open(os.path.join(STATE, "env.log"), "a") as f:
    f.write(json.dumps({"args": ARGS[:2], **{k: v for k, v in os.environ.items()
                                             if k.startswith(("CONTAINER", "REGISTR", "STORAGE_", "DOCKER_"))}}) + "\n")
box = get("box.json")
# podman unshare: as the box's administrator (here: as the person), rm and chown on the person's own paths
if ARGS[0] == "unshare":
    if ARGS[1:4] == ["rm", "-rf", "--"]:
        import shutil
        for p in ARGS[4:]:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            elif os.path.lexists(p):
                os.unlink(p)
    sys.exit(0)
X11_DIR = os.environ.get("OSYR_X11_DIR", "/tmp/.X11-unix")
NAME = os.environ.get("OSYR_BOX_NAME", "osyr-box")
# osyr box convert: the image with LibreOffice (made once from Debian's), and a container of its own per
# conversion that writes a small file of the kind asked for into the folder mounted at /work/out
CONVERT = os.path.join(STATE, "convert-image")
if ARGS[:2] == ["image", "exists"]:
    sys.exit(0 if os.path.exists(CONVERT) else 1)
if ARGS[0] == "rm" and ARGS[-1].startswith("osyr-convert"):
    sys.exit(0)
if ARGS[0] == "commit" and ARGS[1] == "osyr-convert-make":
    open(CONVERT, "w").write(ARGS[2])
    sys.exit(0)
if ARGS[0] == "run" and "osyr-convert-make" in ARGS:
    if os.path.exists(os.path.join(STATE, "offline")):
        print("E: Unable to fetch some archives", file=sys.stderr)
        sys.exit(100)
    put("convert-made.json", {"script": ARGS[-1]})
    sys.exit(0)
if ARGS[0] == "run" and "soffice" in ARGS:
    if not os.path.exists(CONVERT):
        print("Error: localhost/osyr-convert: image not known", file=sys.stderr)
        sys.exit(125)
    mounts = {}
    for i, a in enumerate(ARGS):
        if i and ARGS[i - 1] == "-v":
            src, dest = a.split(":")[:2]
            mounts[dest] = src
    if os.path.exists(os.path.join(STATE, "convert-slow")):
        import time
        time.sleep(30)
    if os.path.exists(os.path.join(STATE, "convert-fail")):
        print("Error: source file could not be loaded", file=sys.stderr)
        sys.exit(1)
    for flag in ("--memory=", "--pids-limit="):   # podman 5's spelling, as the image's podman takes them
        if any(a.startswith(flag) for a in ARGS) and not any(
                a.startswith(flag) and a[len(flag):].rstrip("kmg").isdigit() for a in ARGS):
            print(f"Error: invalid {flag}", file=sys.stderr)
            sys.exit(125)
    outdir = ARGS[ARGS.index("--outdir") + 1]
    if outdir != "/work/out":   # a memory folder: the command must copy the result out of it
        tmpfs = [ARGS[i + 1].split(":")[0] for i, a in enumerate(ARGS[:-1]) if a == "--tmpfs"]
        if outdir not in tmpfs or not any(f"cp {outdir}/" in a for a in ARGS):
            print("Error: the result would be lost", file=sys.stderr)
            sys.exit(1)
    fmt = ARGS[ARGS.index("--convert-to") + 1].split(":")[0]
    src = os.path.join(mounts["/work/in"], os.path.basename(ARGS[-1]))
    out = os.path.join(mounts["/work/out"], "input." + fmt)
    data = open(src, "rb").read()
    if fmt == "pdf":
        open(out, "wb").write(b"%PDF-1.4\n% made by the stand-in\n%%EOF\n")
    elif fmt in ("odt", "ods", "odp", "docx", "xlsx", "pptx"):
        import zipfile
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("[Content_Types].xml" if fmt.endswith("x") else "mimetype", "stand-in")
    else:
        open(out, "wb").write(data)
    sys.exit(0)
# osyr box term --camera: the program in a container of its own on the box's files (--rootfs), with the camera node;
# what it was given is written to camera-run.json, and whether the camera was marked in use meanwhile
CAMERA = NAME + "-camera"
if ARGS[:2] == ["container", "exists"] and ARGS[2] == CAMERA:
    sys.exit(0 if os.path.exists(os.path.join(STATE, "camera-left")) else 1)
if ARGS[0] == "rm" and ARGS[-1] == CAMERA:
    if os.path.exists(os.path.join(STATE, "camera-left")):
        os.unlink(os.path.join(STATE, "camera-left"))
    sys.exit(0)
if ARGS[0] == "run" and "--rootfs" in ARGS:
    if not (box and box["running"]):
        print("Error: the box's files are not mounted", file=sys.stderr)
        sys.exit(125)
    cmd = ARGS[ARGS.index("--rootfs") + 2:]
    use = os.path.join(os.environ["HOME"], ".local", "share", "osyr", "box", "camera.use")
    put("camera-run.json", {"args": ARGS, "in_use": os.path.exists(use)})
    sys.exit(3 if cmd[0].endswith("exits3") else 0)
if ARGS[:2] == ["container", "exists"]:
    other = os.path.exists(os.path.join(STATE, "box-old.json")) if ARGS[2] == NAME + "-old" else bool(box)
    sys.exit(0 if other else 1)
if ARGS[0] == "inspect":
    fmt = ARGS[ARGS.index("--format") + 1] if "--format" in ARGS else ""
    if "Labels" in fmt:
        print((box or {}).get("layout", ""))
    elif ".Mounts" in fmt:
        print(X11_DIR if box and box.get("x11") else "/home")
    elif "OomScoreAdj" in fmt:
        print((box or {}).get("oom", "0"))
    elif "MergedDir" in fmt:
        print("/fake/storage/overlay/1a2b/merged")
    elif ".SizeRw" in fmt:
        print("1048576")
    else:
        print("true" if box and box["running"] else "false")
    sys.exit(0 if box else 125)
if ARGS[0] == "commit":
    put("image.json", {"packages": box["packages"]})
    sys.exit(0)
if ARGS[0] == "rename":
    if ARGS[1] == NAME:
        os.rename(os.path.join(STATE, "box.json"), os.path.join(STATE, "box-old.json"))
    else:
        os.rename(os.path.join(STATE, "box-old.json"), os.path.join(STATE, "box.json"))
    sys.exit(0)
if ARGS[0] == "rmi":
    sys.exit(0)
if ARGS[0] == "pull":
    sys.exit(1 if os.path.exists(os.path.join(STATE, "offline")) else 0)
if ARGS[0] == "create":
    covered = [a.split("destination=")[1].split(",")[0] for a in ARGS if a.startswith("type=tmpfs,destination=")]
    image = ARGS[ARGS.index("sleep") - 1]
    if image == "osyr-box-base" and os.path.exists(os.path.join(STATE, "fail-create-from-saved")):
        print("Error: cannot create", file=sys.stderr)
        sys.exit(125)
    packages = get("image.json", {})["packages"] if image == "osyr-box-base" else []
    mounts = [a.split(",") for i, a in enumerate(ARGS) if i and ARGS[i - 1] == "--mount"]   # in the order asked
    label = next((a.split("=", 1)[1] for i, a in enumerate(ARGS) if i and ARGS[i - 1] == "--label"), "")
    # Whether each destination was a folder when the box was made: the real engine mounts on what is there
    existed = {}
    for m in mounts:
        dest = next(x.split("=", 1)[1] for x in m if x.startswith("destination="))
        existed[dest] = os.path.isdir(dest) or (",ro=true" in ",".join(m) and os.path.isfile(dest))
    put("box.json", {"running": False, "packages": packages, "covered": covered, "made_by_engine": [],
                     "x11": f"{X11_DIR}:{X11_DIR}" in ARGS, "mounts": mounts, "existed": existed, "layout": label,
                     "oom": next((a.split("=", 1)[1] for a in ARGS if a.startswith("--oom-score-adj=")), "0")})
    sys.exit(0)
if ARGS[0] in ("start", "stop"):
    if ARGS[0] == "start":
        # The real engine makes a missing mount point itself, as the box's administrator: the
        # folder is then not the user's (a subordinate uid). Here it is only written down
        for d in box.get("covered", []):
            if not os.path.isdir(d) or os.stat(d).st_uid != os.getuid():
                box["made_by_engine"].append(d)
                os.makedirs(d, exist_ok=True)
        # A bind mount whose source is missing: the real engine does not start the box
        for m in box.get("mounts", []):
            src = next((x.split("=", 1)[1] for x in m if x.startswith("source=")), None)
            if m[0] == "type=bind" and src and not os.path.exists(src):
                print(f"Error: statfs {src}: no such file or directory", file=sys.stderr)
                sys.exit(125)
    box["running"] = ARGS[0] == "start"
    put("box.json", box)
    sys.exit(0)
if ARGS[0] == "rm":
    name = "box-old.json" if ARGS[-1] == NAME + "-old" else "box.json"
    if os.path.exists(os.path.join(STATE, name)):
        os.unlink(os.path.join(STATE, name))
    sys.exit(0)
if ARGS[0] == "top":
    print("HPID COMMAND")
    for mark, comm in (("vlc-running", "vlc"), ("game-running", "python3")):
        try:
            pid = int(open(os.path.join(STATE, mark)).read())
            os.kill(pid, 0)
            print(f"{pid} {comm}")
        except (OSError, ValueError):
            pass
    sys.exit(0)
if ARGS[0] == "exec":
    if not (box and box["running"]):
        print("Error: container state improper", file=sys.stderr)
        sys.exit(125)
    if "sh" in ARGS and "-c" in ARGS:
        script = ARGS[ARGS.index("-c") + 1]
        if script.startswith('case "$1"'):
            # the file a name runs in the box (box.RESOLVE), as the person: a pretend PATH, or a path of the home
            name = ARGS[-1]
            bins = {"python3": "/usr/bin/python3.13", "cheese": "/usr/bin/cheese", "exits3": "/usr/bin/exits3",
                    "env": "/usr/bin/env", "hello": "/usr/bin/hello"}
            if "/" in name:
                path = os.path.realpath(os.path.join(ARGS[ARGS.index("-w") + 1], name))
                if os.path.exists(path):
                    print(path)
                    sys.exit(0)
                sys.exit(1)
            if name in bins:
                print(bins[name])
                sys.exit(0)
            sys.exit(127)
        if script.startswith("apt-get update"):
            sys.exit(0)
        if script.startswith("apt-get install"):
            names = [w for w in script.split()[2:] if not w.startswith("-") and w not in ("&&",)]
            if "locales" in names:
                sys.exit(0)
            missing = [n for n in names if n not in KNOWN]
            if missing:
                print(f"E: Unable to locate package {missing[0]}", file=sys.stderr)
                sys.exit(100)
            new = [n for n in names if n not in box["packages"]]
            if not new:
                print(f"{names[0]} is already the newest version (1.0).")
            else:
                print("Need to get 56.1 kB of archives.\nAfter this operation, 284 kB of additional disk space will be used.")
            box["packages"] += new
            put("box.json", box)
            sys.exit(0)
        if script.startswith("apt-get remove"):
            box["packages"] = [n for n in box["packages"] if n not in script.split()]
            put("box.json", box)
            sys.exit(0)
        if script.startswith("apt-get upgrade"):
            print("3 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")
            sys.exit(0)
        if script.startswith("apt-cache show"):
            name = script.split()[-1]
            if name in KNOWN:
                print(f"Package: {name}")
                sys.exit(0)
            print("E: No packages found", file=sys.stderr)
            sys.exit(100)
        if script.startswith("apt-cache search --names-only"):
            import re
            pat = script.split(" -- ", 1)[1]
            for n in ("vlc", "vlc-data", "vlc-plugin-base", "libvlc-dev", "mpv", "yt-dlp"):
                if re.search(pat, n):
                    print(f"{n} - stand-in description")
            sys.exit(0)
        if script.startswith("apt-cache search"):
            print("libvlc-dev - development files for libvlc\nvlc - multimedia player and streamer\n"
                  "vlc-data - common data for VLC\nmpv - video player based on MPlayer/mplayer2")
            sys.exit(0)
        if script.startswith("for f in /usr/share/applications"):
            for pkg in box["packages"]:
                for app in KNOWN.get(pkg, []):
                    print(f"@@ /usr/share/applications/{app}.desktop\n[Desktop Entry]\nType=Application\n"
                          f"Name=VLC media player\nName[es]=Reproductor multimedia VLC\nComment=Play your media\n"
                          f"Exec=/usr/bin/{app} --started-from-file %U\nTerminal=false\n\n[Desktop Action x]\nExec=nope")
            print("@@ /usr/share/applications/hidden.desktop\n[Desktop Entry]\nName=Hidden\nExec=x\nNoDisplay=true")
            sys.exit(0)
        sys.exit(0)
    # a program run for the user: everything after the container's name
    cmd = ARGS[ARGS.index(os.environ.get("OSYR_BOX_NAME", "osyr-box")) + 1:]
    if cmd[0] == "hello":
        print("Hello, world!")
        sys.exit(0)
    if cmd[0] == "/usr/bin/vlc":
        open(os.path.join(STATE, "vlc-running"), "w").write(str(os.getpid()))
        import time
        time.sleep(30)
        sys.exit(0)
    if cmd[0] == "python3" and len(cmd) > 1:
        # A script: one that imports pygame needs python3-pygame in the box, and opens a window
        # (written in windows.json, which the stand-in for swaymsg in box_cases.py reads) until ended
        text = open(cmd[1]).read() if os.path.exists(cmd[1]) else ""
        if "import pygame" in text:
            if "python3-pygame" not in box["packages"]:
                print("Traceback (most recent call last):\nModuleNotFoundError: No module named 'pygame'",
                      file=sys.stderr)
                sys.exit(1)
            print("pygame 2.6.1 (SDL 2.32.4, Python 3.13.5)", flush=True)
            open(os.path.join(STATE, "game-running"), "w").write(str(os.getpid()))
            wins = get("windows.json", {"focused": 1, "windows": []})
            wins["windows"].append({"id": 600 + len(wins["windows"]), "pid": os.getpid(), "ws": wins["focused"]})
            put("windows.json", wins)
            import time
            time.sleep(30)
        sys.exit(0)
    if cmd[0] == "slowcli":
        # A command with no window that takes a while; --host-window: meanwhile a window of the system
        # (not the box's) opens, which must not be taken for its own
        if "--host-window" in cmd:
            wins = get("windows.json", {"focused": 1, "windows": []})
            wins["windows"].append({"id": 700 + len(wins["windows"]), "pid": os.getppid(), "ws": wins["focused"]})
            put("windows.json", wins)
        import time
        time.sleep(2)
        print("done")
        sys.exit(0)
    if cmd[0] == "bash" or cmd[0] == "exits3":
        # a terminal of the person (osyr box shell, osyr box term): nothing is typed here
        sys.exit(3 if cmd[0] == "exits3" else 0)
    if cmd[0] == "/usr/bin/xeyes":
        print("Error: Can't open display: ", file=sys.stderr)
        sys.exit(1)
    print(f"sh: {cmd[0]}: not found", file=sys.stderr)
    sys.exit(127)
sys.exit(0)
