#!/usr/bin/env python3
"""A double for podman, as 'osyr box' and 'osyr app' use it: the box where the
programs that are not in OSYR get installed (a Debian container on a real
laptop). Nothing is downloaded and nothing runs: the box is a table in the
doubles' state file ($OSYR_DOUBLES_STATE, from the scenario), like the rest of
the pretend machine (hw.py):

  "box": {
    "created": true, "running": true,      (both taken as true when "packages" is not empty)
    "packages": ["vlc"],                   what is installed
    "offline": false,                      true: nothing can be downloaded. Left out: offline when the
                                           pretend machine has no network (no wifi joined, no cable)
    "broken": ["steam"],                   packages whose installation fails
    "convert": true,                       LibreOffice for osyr box convert is there (the default)
    "catalogue": {"miprog": {"about": "A program", "apps": ["miprog"], "commands": ["miprog"],
                             "size": "12.4 MB"}}      added to CATALOGUE below
  }

and it writes down what a verifier may ask: "ran" (the commands run in the
box with 'osyr box run', one list of words each), "opened" (the graphical
programs started) and "upgraded" (how many times the box was updated).

A package of the catalogue has "about" (one line, as in Debian), "apps" (the
names of its .desktop files, programs with a window), "commands" (what it puts
in the PATH; its own name when left out) and "size". A program started with a
window stays as a real, sleeping process, so that 'osyr app stop' has something
to end. A command run in the box answers its version and nothing else: the
files a real ffmpeg or pandoc would write are not written. A limit.

'box.py init' (sandbox/inside.sh) writes what 'osyr box' keeps in the home
folder for a box that the scenario starts with programs in.

Standard library only.
"""
import json
import os
import re
import signal
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from hw import Machine, die  # noqa: E402

NAME = os.environ.get("OSYR_BOX_NAME", "osyr-box")

# name: (about, apps, commands, installed size). Debian stable's own names and one-line descriptions.
CATALOGUE = {
    "vlc": ("multimedia player and streamer", ["vlc"], ["vlc", "cvlc"], "228 MB"),
    "mpv": ("video player based on MPlayer/mplayer2", ["mpv"], ["mpv"], "96.3 MB"),
    "gimp": ("GNU Image Manipulation Program", ["gimp"], ["gimp"], "412 MB"),
    "inkscape": ("vector-based drawing program", ["org.inkscape.Inkscape"], ["inkscape"], "386 MB"),
    "krita": ("pixel-based image manipulation program", ["org.kde.krita"], ["krita"], "534 MB"),
    "darktable": ("virtual lighttable and darkroom for photographers", ["org.darktable.darktable"], ["darktable"], "187 MB"),
    "libreoffice": ("office productivity suite (metapackage)", ["libreoffice-writer", "libreoffice-calc", "libreoffice-impress"],
                    ["libreoffice", "soffice", "lowriter", "localc"], "1,024 MB"),
    "libreoffice-writer": ("office productivity suite -- word processor", ["libreoffice-writer"], ["libreoffice", "lowriter"], "512 MB"),
    "libreoffice-calc": ("office productivity suite -- spreadsheet", ["libreoffice-calc"], ["libreoffice", "localc"], "498 MB"),
    "audacity": ("fast, cross-platform audio editor", ["audacity"], ["audacity"], "143 MB"),
    "kdenlive": ("non-linear video editor", ["org.kde.kdenlive"], ["kdenlive"], "742 MB"),
    "obs-studio": ("recorder and streamer for live video content", ["com.obsproject.Studio"], ["obs"], "318 MB"),
    "blender": ("Very fast and versatile 3D modeller/renderer", ["blender"], ["blender"], "911 MB"),
    "thunderbird": ("mail/news client with RSS, chat and integrated spam filter support", ["thunderbird"], ["thunderbird"], "276 MB"),
    "chromium": ("web browser", ["chromium"], ["chromium"], "389 MB"),
    "keepassxc": ("Cross Platform Password Manager", ["org.keepassxc.KeePassXC"], ["keepassxc", "keepassxc-cli"], "121 MB"),
    "transmission-gtk": ("lightweight BitTorrent client (GTK+ interface)", ["transmission-gtk"], ["transmission-gtk"], "48.2 MB"),
    "filezilla": ("Full-featured graphical FTP/FTPS/SFTP client", ["filezilla"], ["filezilla"], "63.9 MB"),
    "calibre": ("powerful and easy to use e-book manager", ["calibre-gui"], ["calibre", "ebook-convert"], "457 MB"),
    "gnome-calculator": ("GNOME desktop calculator", ["org.gnome.Calculator"], ["gnome-calculator"], "38.4 MB"),
    "evince": ("Document (PostScript, PDF) viewer", ["org.gnome.Evince"], ["evince"], "71.5 MB"),
    "simple-scan": ("Simple Scanning Utility", ["simple-scan"], ["simple-scan"], "44.0 MB"),
    "telegram-desktop": ("fast and secure messaging application", ["org.telegram.desktop"], ["telegram-desktop"], "152 MB"),
    "gnome-chess": ("simple chess game", ["org.gnome.Chess"], ["gnome-chess"], "29.7 MB"),
    "supertuxkart": ("3D arcade racer with a variety of characters, tracks, and modes to play", ["supertuxkart"], ["supertuxkart"], "688 MB"),
    "xeyes": ("X11 eyes that follow the mouse (only X11)", ["xeyes"], ["xeyes"], "0.3 MB"),
    "ffmpeg": ("Tools for transcoding, streaming and playing of multimedia files", [], ["ffmpeg", "ffprobe", "ffplay"], "92.1 MB"),
    "imagemagick": ("image manipulation programs -- binaries", [], ["convert", "magick", "identify", "mogrify"], "31.6 MB"),
    "git": ("fast, scalable, distributed revision control system", [], ["git"], "49.8 MB"),
    "htop": ("interactive processes viewer", [], ["htop"], "0.4 MB"),
    "python3": ("interactive high-level object-oriented language (default python3 version)", [], ["python3"], "38.2 MB"),
    "python3-pip": ("Python package installer", [], ["pip", "pip3"], "112 MB"),
    "python3-pygame": ("SDL bindings for games development (Python 3)", [], [], "12.3 MB"),
    "python3-tk": ("Tkinter - Writing Tk applications with Python 3.x", [], [], "3.1 MB"),
    "python3-numpy": ("Fast array facility to the Python 3 language", [], [], "21.4 MB"),
    "nodejs": ("evented I/O for V8 javascript - runtime executable", [], ["node", "nodejs"], "76.4 MB"),
    "npm": ("package manager for Node.js", [], ["npm", "npx"], "58.7 MB"),
    "build-essential": ("Informational list of build-essential packages", [], ["gcc", "g++", "make"], "246 MB"),
    "gcc": ("GNU C compiler", [], ["gcc", "cc"], "121 MB"),
    "pandoc": ("general markup converter", [], ["pandoc"], "198 MB"),
    "yt-dlp": ("downloader of videos from YouTube and other sites", [], ["yt-dlp"], "24.5 MB"),
    "poppler-utils": ("PDF utilities (based on Poppler)", [], ["pdftotext", "pdfunite", "pdfseparate", "pdfinfo", "pdftoppm"], "1.2 MB"),
    "pdftk-java": ("pdftk port to java", [], ["pdftk"], "22.8 MB"),
    "p7zip-full": ("transitional package", [], ["7z", "7za"], "6.1 MB"),
    "unrar-free": ("Unarchiver for .rar files", [], ["unrar", "unrar-free"], "0.3 MB"),
    "rsync": ("fast, versatile, remote (and local) file-copying tool", [], ["rsync"], "0.9 MB"),
    "curl": ("command line tool for transferring data with URL syntax", [], ["curl"], "1.4 MB"),
    "wget": ("retrieves files from the web", [], ["wget"], "3.7 MB"),
    "nmap": ("The Network Mapper", [], ["nmap"], "27.3 MB"),
    "sqlite3": ("Command line interface for SQLite 3", [], ["sqlite3"], "0.8 MB"),
    "jq": ("lightweight and flexible command-line JSON processor", [], ["jq"], "0.4 MB"),
    "tree": ("displays an indented directory tree, in color", [], ["tree"], "0.1 MB"),
    "hello": ("example package based on GNU hello", [], ["hello"], "0.3 MB"),
    "cowsay": ("configurable talking cow", [], ["cowsay", "cowthink"], "0.1 MB"),
    "texlive": ("TeX Live: A decent selection of the TeX Live packages", [], ["pdflatex", "latex", "tex"], "912 MB"),
    "default-jre": ("Standard Java or Java compatible Runtime", [], ["java"], "214 MB"),
    "r-base": ("GNU R statistical computation and graphics system", [], ["R", "Rscript"], "163 MB"),
    "locales": ("GNU C Library: National Language (locale) data [support]", [], [], "16.5 MB"),
}
# Titles of the applications, where the .desktop file's name says little
TITLES = {"vlc": "VLC media player", "gimp": "GNU Image Manipulation Program", "org.inkscape.Inkscape": "Inkscape",
          "org.kde.krita": "Krita", "org.darktable.darktable": "darktable", "libreoffice-writer": "LibreOffice Writer",
          "libreoffice-calc": "LibreOffice Calc", "libreoffice-impress": "LibreOffice Impress", "audacity": "Audacity",
          "org.kde.kdenlive": "Kdenlive", "com.obsproject.Studio": "OBS Studio", "blender": "Blender",
          "thunderbird": "Thunderbird", "chromium": "Chromium", "org.keepassxc.KeePassXC": "KeePassXC",
          "transmission-gtk": "Transmission", "filezilla": "FileZilla", "calibre-gui": "calibre",
          "org.gnome.Calculator": "Calculator", "org.gnome.Evince": "Document Viewer", "simple-scan": "Document Scanner",
          "org.telegram.desktop": "Telegram Desktop", "org.gnome.Chess": "Chess", "supertuxkart": "SuperTuxKart",
          "mpv": "mpv Media Player", "xeyes": "xeyes", "thunar": "Thunar File Manager", "org.xfce.mousepad": "Mousepad",
          "geany": "Geany", "firefox-esr": "Firefox ESR"}
X11_ONLY = {"xeyes"}
# What a bare Debian has: the commands a model may try in the box before installing anything
BARE = {"sh", "bash", "ls", "cat", "echo", "true", "env", "id", "whoami", "uname", "pwd", "date", "grep", "sed",
        "find", "which", "apt", "apt-get", "apt-cache", "dpkg", "dpkg-query", "tar", "gzip", "mkdir", "rm", "cp", "mv"}


class Box:
    """The box's table, held like hw.Machine. What only fills in a default is not written back:
    asking about a box does not change the machine."""

    def __enter__(self):
        self.m = Machine()
        s = self.m.__enter__()
        self.s, self.had = s, "box" in s
        b = s.setdefault("box", {})
        self.given = {k: b.get(k) for k in ("packages", "created", "running")}
        b.setdefault("packages", [])
        b.setdefault("created", bool(b["packages"]))
        b.setdefault("running", b["created"])
        self.online = bool(s.get("wifi", {}).get("connected") or any(w.get("cable") for w in s.get("wired", [])))
        self.b, self.filled = b, json.dumps(b, sort_keys=True)
        b["_online"] = self.online
        return b

    def __exit__(self, *exc):
        b = self.b
        b.pop("_online", None)
        if json.dumps(b, sort_keys=True) == self.filled:
            for k, v in self.given.items():      # nothing happened: as the scenario had it
                if v is None:
                    b.pop(k, None)
            if not self.had and not b:
                del self.s["box"]
        return self.m.__exit__(*exc)


def offline(b):
    return b["offline"] if "offline" in b else not b.get("_online", True)


def catalogue(b):
    out = {k: {"about": v[0], "apps": v[1], "commands": v[2], "size": v[3]} for k, v in CATALOGUE.items()}
    for name, p in b.get("catalogue", {}).items():
        out[name] = {"about": p.get("about", name), "apps": p.get("apps", []),
                     "commands": p.get("commands", [name]), "size": p.get("size", "4.2 MB")}
    return out


def commands_of(b):
    cat = catalogue(b)
    return {c: name for name in b["packages"] for c in cat.get(name, {}).get("commands", [])}


def desktop(app, cat_entry):
    title = TITLES.get(app, app.split(".")[-1].capitalize())
    binary = cat_entry["commands"][0] if cat_entry["commands"] else app
    return (f"@@ /usr/share/applications/{app}.desktop\n[Desktop Entry]\nType=Application\nName={title}\n"
            f"Comment={cat_entry['about']}\nExec=/usr/bin/{binary} %U\nTerminal=false\n")


# --- what 'osyr box' runs as the box's administrator -----------------------------------

def apt(script, b):
    """One 'sh -c' line of osyr box: (exit code, stdout, stderr)."""
    cat = catalogue(b)
    words = script.replace("&&", " && ").split()
    if script.startswith("apt-get update"):
        if offline(b):
            return 100, "", ("Err:1 http://deb.debian.org/debian stable InRelease\n  Temporary failure resolving "
                             "'deb.debian.org'\nE: Failed to fetch http://deb.debian.org/debian/dists/stable/InRelease")
        return 0, "Hit:1 http://deb.debian.org/debian stable InRelease\nReading package lists...\n", ""
    if script.startswith("apt-get install"):
        names = []
        for w in words[2:]:
            if w == "&&":
                break
            if not w.startswith("-"):
                names.append(w)
        missing = [n for n in names if n not in cat]
        if missing:
            return 100, "Reading package lists...\nBuilding dependency tree...\n", f"E: Unable to locate package {missing[0]}"
        if offline(b):
            return 100, "", "E: Failed to fetch http://deb.debian.org/debian/pool: Temporary failure resolving 'deb.debian.org'"
        bad = [n for n in names if n in b.get("broken", [])]
        if bad:
            return 100, "", (f"dpkg: error processing package {bad[0]} (--configure):\n installed {bad[0]} package "
                             f"post-installation script subprocess returned error exit status 1\n"
                             f"E: Sub-process /usr/bin/dpkg returned an error code (1)")
        new = [n for n in names if n not in b["packages"] and n != "locales"]   # (the box's own language set-up)
        if "locales" in names:
            return 0, "", ""
        if not new:
            return 0, "\n".join(f"{n} is already the newest version (1.0-1)." for n in names) + "\n", ""
        b["packages"] += new
        total = sum(float(cat[n]["size"].split()[0].replace(",", "")) for n in new)
        return 0, (f"The following NEW packages will be installed:\n  {' '.join(new)}\n"
                   f"Need to get {total / 3:.1f} MB of archives.\n"
                   f"After this operation, {total:.1f} MB of additional disk space will be used.\n"
                   + "".join(f"Setting up {n} (1.0-1) ...\n" for n in new)), ""
    if script.startswith("apt-get remove") or script.startswith("apt-get purge"):
        gone = [w for w in words[2:] if not w.startswith("-") and w in b["packages"]]
        b["packages"] = [n for n in b["packages"] if n not in gone]
        return 0, "".join(f"Removing {n} (1.0-1) ...\n" for n in gone), ""
    if script.startswith("apt-get upgrade"):
        if offline(b):
            return 100, "", "E: Failed to fetch: Temporary failure resolving 'deb.debian.org'"
        n = b.pop("upgradable", 3 if b["packages"] else 0)
        b["upgraded"] = b.get("upgraded", 0) + 1
        b["upgradable"] = 0
        return 0, f"{n} upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n", ""
    if script.startswith("apt-cache search"):
        asked = [w.lower() for w in words[2:] if w != "--"]
        found = [f"{n} - {p['about']}" for n, p in sorted(cat.items())
                 if all(w in n.lower() or w in p["about"].lower() for w in asked)]
        return 0, "\n".join(found) + ("\n" if found else ""), ""
    if script.startswith("for f in /usr/share/applications"):
        out = "".join(desktop(app, cat[n]) for n in b["packages"] if n in cat for app in cat[n]["apps"])
        return 0, out, ""
    return 0, "", ""


# --- what the user's programs do -------------------------------------------------------

def as_user(cmd, b):
    """A program run in the box for the user: (exit code, stdout, stderr), or None for one that
    has a window and stays open."""
    prog = os.path.basename(cmd[0])
    mine = commands_of(b)
    cat = catalogue(b)
    apps = {os.path.basename(cat[n]["commands"][0]): n for n in b["packages"] if n in cat and cat[n]["apps"]
            and cat[n]["commands"]}
    if prog in ("sh", "bash") and "-c" in cmd:
        return as_user(cmd[cmd.index("-c") + 1].split() or ["true"], b)
    if prog in ("apt", "apt-get", "dpkg") and any(w in cmd for w in ("install", "remove", "purge", "upgrade", "update", "-i")):
        return 100, "", ("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)\n"
                         "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?")
    if prog in ("dpkg", "dpkg-query", "apt") and any(w in cmd for w in ("-l", "--list", "list")):
        rows = "".join(f"ii  {n:<24} 1.0-1        amd64        {cat.get(n, {}).get('about', '')}\n" for n in sorted(b["packages"]))
        return 0, "Desired=Unknown/Install/Remove/Purge/Hold\n||/ Name                     Version      Architecture Description\n" + rows, ""
    if prog in ("which", "command", "type"):
        asked = [w for w in cmd[1:] if not w.startswith("-")]
        hits = [f"/usr/bin/{w}" for w in asked if w in mine or w in BARE]
        return (0 if hits and len(hits) == len(asked) else 1), "\n".join(hits) + ("\n" if hits else ""), ""
    if prog in BARE:
        return 0, "", ""
    if prog in ("python3", "python") and any(n.startswith("python3") for n in b["packages"]):
        return script(cmd, b)
    if prog not in mine:
        return 127, "", f"sh: 1: {cmd[0]}: not found"
    if prog in apps and not any(w in ("--version", "-version", "-V", "--help", "-h") for w in cmd[1:]):
        if prog in X11_ONLY:
            return 1, "", "Error: Can't open display: "
        return None
    if any(w in ("--version", "-version", "-V", "version") for w in cmd[1:]):
        return 0, f"{prog} 1.0 (Debian 1.0-1)\n", ""
    return 0, "", ""


PY_MODULES = {"pygame": "python3-pygame", "tkinter": "python3-tk", "numpy": "python3-numpy"}


def script(cmd, b):
    """python3 in the box (a python3-* package brings it). A script is not run: what it imports is
    read. One that imports a module whose package is missing fails as Python would; one that uses
    pygame or tkinter opens a window (None, as a program with a window); the rest end at once."""
    args = [w for w in cmd[1:] if not w.startswith("-")]
    if "--version" in cmd or "-V" in cmd:
        return 0, "Python 3.13.5\n", ""
    if not args:
        return 0, "", ""
    try:
        with open(args[0], errors="replace") as f:
            text = f.read()
    except OSError as e:
        return 2, "", f"python3: can't open file '{args[0]}': [Errno {e.errno}] {e.strerror}"
    used = set(re.findall(r"^\s*(?:import|from)\s+(\w+)", text, re.M))
    for module, package in PY_MODULES.items():
        if module in used and package not in b["packages"]:
            return 1, "", ("Traceback (most recent call last):\n  File \"" + args[0] + "\", line 1, in <module>\n"
                           f"ModuleNotFoundError: No module named '{module}'")
    if used & {"pygame", "tkinter"}:
        return None
    return 0, "", ""


def stay_open(prog, args=()):
    """A program with a window: a process of that name that sleeps until it is ended. A program with a window
    model (gui.py: the method experiment's) gets its window, read from its files as they are now."""
    try:
        with open("/proc/self/comm", "w") as f:
            f.write(prog[:15])
    except OSError:
        pass
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    with Machine() as s:
        # on the workspace that is in front now: 'osyr app run' has just moved to a free one
        s.setdefault("box", {}).setdefault("opened", []).append(
            {"app": prog, "pid": os.getpid(), "workspace": s.get("desktop", {}).get("workspace", 3)})
        import gui
        gui.opened(s, prog, args)
    while True:
        time.sleep(3600)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def init(argv):
    """What 'osyr box' keeps in the home folder, for a box that starts with programs in it."""
    with Box() as b:
        packages = list(b["packages"])
    if not packages:
        return 0
    sys.path.insert(0, "/usr/lib/osyr")
    try:
        from osyr import box as real
    except ImportError:
        return 0
    real.save("installed.json", sorted(packages))
    os.makedirs(real.state_dir(), exist_ok=True)
    open(os.path.join(real.state_dir(), "lists"), "w").close()
    os.makedirs(os.path.join(real.runtime_dir(), "osyr"), exist_ok=True)
    open(os.path.join(real.runtime_dir(), "osyr", "box-started"), "w").close()
    real.refresh_apps()
    return 0


def convert_standin(args):
    """osyr box convert's container, without LibreOffice: the image is there (unless the scenario's box says
    "convert": false), and a conversion writes a small valid file of the kind asked for (a PDF, or a zip with the
    parts that say what it is) into the folder mounted at /work/out. The real conversion is tested in QEMU."""
    with Box() as b:
        installed = b.get("convert", True)
    if args[0] == "image":
        return 0 if installed else 1
    if not installed:
        die("Error: localhost/osyr-convert: image not known", 125)
    mounts = {a.split(":")[1]: a.split(":")[0] for i, a in enumerate(args) if i and args[i - 1] == "-v"}
    fmt = args[args.index("--convert-to") + 1].split(":")[0]
    src = os.path.join(mounts["/work/in"], os.path.basename(args[-1]))
    out = os.path.join(mounts["/work/out"], "input." + fmt)
    if fmt == "pdf":
        with open(out, "wb") as f:
            f.write(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
                    b"trailer<</Root 1 0 R>>\n%%EOF\n")
        return 0
    import zipfile
    parts = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
    if fmt in parts:
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr(parts[fmt], "<stand-in/>")
        return 0
    with open(src, "rb") as a, open(out, "wb") as f:   # odt, csv, txt: what came in (a stand-in)
        f.write(a.read())
    return 0


def podman(args):
    if not args:
        die("Error: missing command 'podman COMMAND'", 125)
    if args[0] == "--version" or args[0] == "version":
        print("podman version 5.4.2")
        return 0
    if args[:2] == ["image", "exists"] or (args[0] == "run" and "soffice" in args):
        return convert_standin(args)
    with Box() as b:
        if args[:2] == ["container", "exists"]:
            # only the box itself: no copy from an interrupted 'osyr box upgrade' is ever left here
            return 0 if b["created"] and args[2:3] == [NAME] else 1
        if args[0] == "inspect":
            if not b["created"]:
                die(f"Error: no such container {NAME}", 125)
            if any("osyr.box.layout" in a for a in args):
                # the pretend box is always made the way this OSYR makes it (osyr/box.py: LAYOUT)
                sys.path.insert(0, "/usr/lib/osyr")
                from osyr import box as real
                print(real.LAYOUT)
                return 0
            print("true" if b["running"] else "false")
            return 0
        if args[0] == "pull":
            if offline(b):
                die("Error: initializing source docker://debian:stable: pinging container registry registry-1.docker.io: "
                    "dial tcp: lookup registry-1.docker.io: Temporary failure in name resolution", 125)
            return 0
        if args[0] == "create":
            b.update(created=True, running=False)
            return 0
        if args[0] in ("start", "stop"):
            if not b["created"]:
                die(f"Error: no container with name or ID \"{NAME}\" found: no such container", 125)
            b["running"] = args[0] == "start"
            return 0
        if args[0] == "rm":
            b.update(created=False, running=False, packages=[])
            return 0
        if args[0] == "top":
            print("HPID        COMMAND")
            for o in b.get("opened", []):
                if alive(o["pid"]):
                    print(f"{o['pid']:<11} {o['app'][:15]}")
            return 0
        if args[0] == "ps":
            print("CONTAINER ID  IMAGE                            COMMAND         CREATED      STATUS      PORTS  NAMES")
            if b["created"] and (b["running"] or "-a" in args or "--all" in args):
                print(f"3f1c9a0d7b21  docker.io/library/debian:stable  sleep infinity  2 weeks ago  "
                      f"{'Up 2 hours' if b['running'] else 'Exited (137) 2 hours ago'}         {NAME}")
            return 0
        if args[0] != "exec":
            return 0
        if not (b["created"] and b["running"]):
            die("Error: can only create exec sessions on running containers: container state improper", 255)
        if NAME not in args:
            die("Error: no such container", 125)
        cmd = args[args.index(NAME) + 1:]
        if "--user" in args and args[args.index("--user") + 1] == "0":
            script = cmd[cmd.index("-c") + 1] if "-c" in cmd else " ".join(cmd)
            rc, out, err = apt(script, b)
            sys.stdout.write(out)
            if err:
                print(err, file=sys.stderr)
            return rc
        b.setdefault("ran", []).append(cmd)
        done = as_user(cmd, b)
    if done is None:
        stay_open(os.path.basename(cmd[0]), cmd[1:])
    rc, out, err = done
    sys.stdout.write(out)
    if err:
        print(err, file=sys.stderr)
    return rc


def main():
    name, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
    if name != "podman" and argv and argv[0] == "init":
        return init(argv[1:])
    try:
        return podman(argv) or 0
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
