#!/usr/bin/env python3
"""A double for the windows of a few ordinary programs of the box, so that the benchmark can measure the
"person's way" of a task (open the program, look at its window, use its menus, fields and keys) against the
back-end way (its settings file, its command-line options, the shell). Written for the method experiment of
10 Dec 2026 (docs/TRAINING-LOG.md, "Person's way or back-end first").

What it stands in for:
- the windows themselves: a program the box double starts with a window (box.py stay_open) gets a window
  model here, kept in the doubles' state file under "gui" ({program: state}); swaymsg (hw.py) shows its title,
  its dialog as a floating window, and which window has the focus;
- wtype (called as 'wtype'): the keys 'osyr app key' and the text 'osyr app type' send go to the window that
  has the focus, and change it as the real program would: a menu opens, a field takes the text, OK saves the
  settings file in the program's own format;
- the picture of the screen, read by a perfect pair of eyes: describe() is what a vision model would say of
  the screen; bench/driver.py serves it on the vision server's port (8084) to the real 'look' tool. A real
  vision model reads worse than this: the person's way measured here is its best case.

The settings are read and written in each program's real file and format (Firefox's prefs.js and user.js,
Geany's geany.conf, VLC's vlcrc, Transmission's settings.json, LibreOffice's registrymodifications.xcu), so
the back-end way changes the same file the window does, and read_setting() judges both the same way
(bench/verify.py: 'setting APP KEY == VALUE').

Limits: keyboard only (OSYR's agent has no mouse); a text field takes text at its end or replaces what is
selected (no cursor in the middle); the programs never rewrite their files on exit as Firefox and Geany do.

Standard library only.
"""
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = os.path.expanduser("~")

# --- the settings files: read and write each program's own format -----------------------------------------

FIREFOX_DIR = ".mozilla/firefox/b3nch1x.default-esr"
FILES = {
    "firefox": [FIREFOX_DIR + "/prefs.js", FIREFOX_DIR + "/user.js"],
    "geany": [".config/geany/geany.conf"],
    "vlc": [".config/vlc/vlcrc"],
    "transmission": [".config/transmission/settings.json"],
    "libreoffice": [".config/libreoffice/4/user/registrymodifications.xcu"],
}
DEFAULTS = {
    ("firefox", "browser.startup.homepage"): "about:home",
    ("geany", "indentation.indent_width"): "4",
    ("vlc", "qt-continue"): "1",
    ("vlc", "one-instance"): "0",
    ("transmission", "download-dir"): "/home/osyr/Downloads",
    ("vlc", "qt-notification"): "1", ("vlc", "audio"): "1", ("vlc", "video"): "1", ("vlc", "osd"): "1",
    ("vlc", "fullscreen"): "0", ("vlc", "lang"): "0", ("vlc", "avcodec-hw"): "0", ("vlc", "hotkeys-y-wheel-mode"): "0",
    ("firefox", "home.mode"): "0", ("firefox", "search.engine"): "0",
    ("libreoffice", "givenname"): "",
    ("libreoffice", "sn"): "",
}
PREF = re.compile(r'^\s*user_pref\(\s*"([^"]+)"\s*,\s*(.+?)\s*\)\s*;', re.M)
LO_DATA = "/org.openoffice.UserProfile/Data"


def _pref_value(raw):
    try:
        v = json.loads(raw)
    except ValueError:
        return raw.strip("'\"")
    return ("true" if v else "false") if isinstance(v, bool) else str(v)


def _ini(text):
    """{section.key: value} of an ini file (Geany's), and {key: value} of the lines outside a section."""
    out, sec = {}, ""
    for line in text.splitlines():
        s = line.strip()
        if not s or s[0] in "#;":
            continue
        if s.startswith("[") and "]" in s:
            sec = s[1:s.index("]")].strip()
            continue
        k, eq, v = s.partition("=")
        if eq:
            out[f"{sec}.{k.strip()}" if sec else k.strip()] = v.strip()
    return out


def settings_of(app, texts):
    """{key: value} of a program's settings, from {relative path: text} of its files (a missing file: '')."""
    paths = FILES[app]
    if app == "firefox":
        out = {}
        for p in paths:           # user.js after prefs.js: Firefox applies it last, it wins
            out.update({k: _pref_value(v) for k, v in PREF.findall(texts.get(p, ""))})
        return out
    text = texts.get(paths[0], "")
    if app == "geany":
        return _ini(text)
    if app == "vlc":
        # every [section] key=value line that is not commented out; VLC keys are unique across sections
        return {k.split(".", 1)[-1]: v for k, v in _ini(text).items()}
    if app == "transmission":
        try:
            return {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in json.loads(text or "{}").items()}
        except ValueError:
            return {}
    if app == "libreoffice":
        out = {}
        for item in re.finditer(r'<item\s+oor:path="([^"]+)"\s*>(.*?)</item>', text, re.S):
            if item.group(1) != LO_DATA:
                continue
            for prop in re.finditer(r'<prop\s+oor:name="([^"]+)"[^>]*>\s*<value>(.*?)</value>\s*</prop>', item.group(2), re.S):
                out[prop.group(1)] = (prop.group(2).replace("&lt;", "<").replace("&gt;", ">")
                                      .replace("&quot;", '"').replace("&amp;", "&"))
        return out
    raise KeyError(app)


def read_setting(app, key, texts):
    """The value the program would use for KEY (its default when no file says it), as text."""
    return settings_of(app, texts).get(key, DEFAULTS.get((app, key), ""))


def _read_files(app, home):
    out = {}
    for p in FILES[app]:
        try:
            with open(os.path.join(home, p), encoding="utf-8") as f:
                out[p] = f.read()
        except OSError:
            pass
    return out


def load(app, home=None):
    home = home or HOME
    texts = _read_files(app, home)
    out = {k: v for (a, k), v in DEFAULTS.items() if a == app}
    out.update(settings_of(app, texts))
    return out


def _write(home, rel, text):
    path = os.path.join(home, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def save(app, values, home=None):
    """Writes the changed values into the program's file, as the program does when its settings are saved."""
    home = home or HOME
    texts = _read_files(app, home)
    rel = FILES[app][0]
    text = texts.get(rel, "")
    if app == "firefox":
        for k, v in values.items():
            line = f'user_pref("{k}", {json.dumps(v)});'
            pat = re.compile(r'^\s*user_pref\(\s*"' + re.escape(k) + r'"\s*,.*$', re.M)
            text = pat.sub(line, text) if pat.search(text) else text.rstrip("\n") + "\n" + line + "\n"
    elif app in ("geany", "vlc"):
        for k, v in values.items():
            sec, key = (k.split(".", 1) if app == "geany" else (None, k))
            pat = re.compile(r"^#?\s*" + re.escape(key) + r"\s*=.*$", re.M)
            if pat.search(text):
                text = pat.sub(f"{key}={v}", text, count=1)
            elif sec and f"[{sec}]" in text:
                text = text.replace(f"[{sec}]", f"[{sec}]\n{key}={v}", 1)
            else:
                text = text.rstrip("\n") + (f"\n\n[{sec}]" if sec else "") + f"\n{key}={v}\n"
    elif app == "transmission":
        try:
            data = json.loads(text or "{}")
        except ValueError:
            data = {}
        for k, v in values.items():
            data[k] = int(v) if v.isdigit() else (v == "true") if v in ("true", "false") else v
        text = json.dumps(data, indent=4, sort_keys=True) + "\n"
    elif app == "libreoffice":
        for k, v in values.items():
            esc = v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            item = (f'<item oor:path="{LO_DATA}"><prop oor:name="{k}" oor:op="fuse"><value>{esc}</value></prop></item>')
            pat = re.compile(r'<item oor:path="' + re.escape(LO_DATA) + r'"><prop oor:name="' + re.escape(k)
                             + r'"[^>]*>.*?</prop></item>', re.S)
            if pat.search(text):
                text = pat.sub(lambda m: item, text)
            elif "</oor:items>" in text:
                text = text.replace("</oor:items>", item + "\n</oor:items>")
            else:
                text = text + item + "\n"
    _write(home, rel, text)


# --- the programs' windows -----------------------------------------------------------------------------

def _menu(*items):
    """[(label, accelerator letter, shortcut shown or None, action or None)]"""
    return list(items)


EDIT_COMMON = [("Undo", "u", "Ctrl+Z", None), ("Redo", "r", "Ctrl+Y", None), ("Cut", "t", "Ctrl+X", None),
               ("Copy", "c", "Ctrl+C", None), ("Paste", "p", "Ctrl+V", None)]

# Settings programs: a main window, menus, and a settings dialog of pages of fields.
# Field: (label, kind, key, extra) with kind text | number | check | choice (extra: the choices, shown, in order of value)
SPECS = {
    "firefox-esr": {
        "conf": "firefox", "title": "Mozilla Firefox",
        "body": "A new tab with the Firefox Home page: a search box in the middle and shortcuts to a few sites. "
                "The address bar at the top is empty. No menu bar is shown (pressing Alt shows it).",
        "menubar_hidden": True, "location": True,
        "menus": [("File", "f", _menu(("New Tab", "t", "Ctrl+T", None), ("New Window", "n", "Ctrl+N", None),
                                      ("Close Tab", "c", "Ctrl+W", "close_tab"), ("Quit", "q", "Ctrl+Q", "quit"))),
                  ("Edit", "e", _menu(*EDIT_COMMON, ("Select All", "a", "Ctrl+A", None),
                                      ("Find in Page…", "f", "Ctrl+F", None), ("Settings", "n", None, "prefs"))),
                  ("View", "v", _menu(("Toolbars", "t", None, None), ("Zoom", "z", None, None))),
                  ("History", "s", _menu(("Show All History", "h", "Ctrl+Shift+H", None))),
                  ("Bookmarks", "b", _menu(("Bookmark Current Tab…", "b", "Ctrl+D", None))),
                  ("Tools", "t", _menu(("Downloads", "d", "Ctrl+Shift+Y", None),
                                       ("Add-ons and Themes", "a", "Ctrl+Shift+A", None),
                                       ("Settings", "s", None, "prefs"))),
                  ("Help", "h", _menu(("Get Help", "h", None, None), ("About Firefox", "a", None, None)))],
        "shortcuts": {"ctrl+w": "close_tab", "ctrl+q": "quit"},
        "prefs": {"title": "Settings", "in_tab": True, "instant": True, "buttons": [],
                  "pages": [("General", [("Open previous windows and tabs", "check", "browser.startup.page.restore", None),
                                         ("Always check if Firefox is your default browser", "check",
                                          "browser.shell.checkDefaultBrowser", None)]),
                            ("Home", [("Homepage and new windows", "choice", "home.mode",
                                       ["Firefox Home (Default)", "Custom URLs…", "Blank Page"]),
                                      ("Paste a URL…", "text", "browser.startup.homepage", None)]),
                            ("Search", [("Default Search Engine", "choice", "search.engine",
                                         ["Google", "Bing", "DuckDuckGo", "Wikipedia (en)"])]),
                            ("Privacy & Security", [("Delete cookies and site data when Firefox is closed", "check",
                                                     "network.cookie.lifetimePolicy.clear", None)])]},
    },
    "geany": {
        "conf": "geany", "title": "untitled - Geany",
        "body": "An empty document named 'untitled' in the editor, with line number 1 on the left. A toolbar under "
                "the menu bar with New, Open, Save, Close, Back, Forward, Compile, Build, Execute buttons.",
        "menus": [("File", "f", _menu(("New", "n", "Ctrl+N", None), ("Open…", "o", "Ctrl+O", None),
                                      ("Save", "s", "Ctrl+S", None), ("Quit", "q", "Ctrl+Q", "quit"))),
                  ("Edit", "e", _menu(*EDIT_COMMON, ("Delete", "d", None, None), ("Select All", "a", "Ctrl+A", None),
                                      ("Format", "f", None, None), ("Insert Comments", "i", None, None),
                                      ("Plugin Preferences", "l", None, None),
                                      ("Preferences", "e", "Ctrl+Alt+P", "prefs"))),
                  ("Search", "s", _menu(("Find…", "f", "Ctrl+F", None), ("Replace…", "e", "Ctrl+H", None))),
                  ("View", "v", _menu(("Change Font…", "c", None, None), ("Show Sidebar", "s", "Ctrl+Shift+B", None))),
                  ("Document", "d", _menu(("Line Wrapping", "w", None, None), ("Indent Type", "t", None, None))),
                  ("Project", "p", _menu(("New…", "n", None, None))),
                  ("Build", "b", _menu(("Compile", "c", "F8", None))),
                  ("Tools", "t", _menu(("Configuration Files", "c", None, None))),
                  ("Help", "h", _menu(("Help", "h", "F1", None), ("About", "a", None, None)))],
        "shortcuts": {"ctrl+q": "quit"},
        "prefs": {"title": "Preferences", "buttons": ["Apply", "Cancel", "OK"],
                  "pages": [("General", [("Load files from the last session", "check", "geany.pref_main_load_session", None)]),
                            ("Interface", [("Show sidebar", "check", "geany.sidebar_visible", None)]),
                            ("Toolbar", [("Show Toolbar", "check", "geany.pref_toolbar_show", None)]),
                            ("Editor", [("Line wrapping", "check", "geany.line_wrapping", None),
                                        ("Indentation width", "number", "indentation.indent_width", None),
                                        ("Indentation type", "choice", "indentation.indent_type",
                                         ["Tabs", "Spaces", "Tabs and Spaces"])]),
                            ("Files", [("Strip trailing spaces and tabs", "check", "files.pref_editor_trail_space", None)]),
                            ("Terminal", [("Font", "text", "VTE.font", None)])]},
    },
    "vlc": {
        "conf": "vlc", "title": "VLC media player",
        "body": "The VLC window with the traffic cone in the middle and the playback controls at the bottom "
                "(play, previous, stop, next, full screen, playlist, volume at 100%). Nothing is playing.",
        "menus": [("Media", "m", _menu(("Open File…", "o", "Ctrl+O", None), ("Open Network Stream…", "n", "Ctrl+N", None),
                                       ("Quit", "q", "Ctrl+Q", "quit"))),
                  ("Playback", "l", _menu(("Play", "p", None, None), ("Stop", "s", None, None))),
                  ("Audio", "a", _menu(("Increase Volume", "i", None, None), ("Mute", "m", None, None))),
                  ("Video", "v", _menu(("Fullscreen", "f", None, None))),
                  ("Subtitle", "t", _menu(("Add Subtitle File…", "a", None, None))),
                  ("Tools", "s", _menu(("Effects and Filters", "e", "Ctrl+E", None),
                                       ("Media Information", "i", "Ctrl+I", None),
                                       ("Messages", "m", "Ctrl+M", None),
                                       ("Preferences", "p", "Ctrl+P", "prefs"))),
                  ("View", "i", _menu(("Playlist", "p", "Ctrl+L", None), ("Minimal Interface", "m", "Ctrl+H", None))),
                  ("Help", "h", _menu(("Help", "h", "F1", None), ("About", "a", "Shift+F1", None)))],
        "shortcuts": {"ctrl+p": "prefs", "ctrl+q": "quit"},
        "prefs": {"title": "Simple Preferences", "buttons": ["Reset Preferences", "Cancel", "Save"],
                  "pages": [("Interface", [("Language", "choice", "lang", ["Auto", "English", "Español", "Français"]),
                                           ("Continue playback?", "choice", "qt-continue", ["Never", "Ask", "Always"]),
                                           ("Allow only one instance", "check", "one-instance", None),
                                           ("Show media change popup", "check", "qt-notification", None)]),
                            ("Audio", [("Enable audio", "check", "audio", None),
                                       ("Default volume", "number", "volume-default", None)]),
                            ("Video", [("Enable video", "check", "video", None),
                                       ("Fullscreen", "check", "fullscreen", None)]),
                            ("Subtitles / OSD", [("Enable On Screen Display (OSD)", "check", "osd", None)]),
                            ("Input / Codecs", [("Hardware-accelerated decoding", "choice", "avcodec-hw",
                                                 ["Automatic", "Disable"])]),
                            ("Hotkeys", [("Mouse wheel vertical axis control", "choice", "hotkeys-y-wheel-mode",
                                          ["Volume control", "Position control", "Ignore"])])]},
    },
    "transmission-gtk": {
        "conf": "transmission", "title": "Transmission",
        "body": "The Transmission window: a toolbar (Open, Start, Pause, Remove, Properties), a filter bar, and an "
                "empty list of torrents. The status bar says Ratio: None, 0 kB/s down, 0 kB/s up.",
        "menus": [("Torrent", "t", _menu(("Open…", "o", "Ctrl+O", None), ("Start", "s", "Ctrl+S", None),
                                         ("Quit", "q", "Ctrl+Q", "quit"))),
                  ("Edit", "e", _menu(("Select All", "a", "Ctrl+A", None), ("Deselect All", "d", "Ctrl+Shift+A", None),
                                      ("Edit Trackers", "t", None, None), ("Preferences", "p", None, "prefs"))),
                  ("View", "v", _menu(("Compact View", "c", "Alt+C", None), ("Toolbar", "t", None, None))),
                  ("Help", "h", _menu(("Message Log", "m", None, None), ("Contents", "c", "F1", None)))],
        "shortcuts": {"ctrl+q": "quit"},
        "prefs": {"title": "Transmission Preferences", "instant": True, "buttons": ["Help", "Close"],
                  "pages": [("Speed", [("Upload (kB/s)", "number", "speed-limit-up", None),
                                       ("Download (kB/s)", "number", "speed-limit-down", None)]),
                            ("Downloading", [("Automatically add .torrent files from", "check", "watch-dir-enabled", None),
                                             ("Show the Torrent Options dialog", "check", "show-options-window", None),
                                             ("Start added torrents", "check", "start-added-torrents", None),
                                             ("Save to Location", "text", "download-dir", None),
                                             ("Maximum active downloads", "number", "download-queue-size", None)]),
                            ("Seeding", [("Stop seeding at ratio", "check", "ratio-limit-enabled", None)]),
                            ("Privacy", [("Encryption mode", "choice", "encryption", ["Allow encryption", "Prefer encryption",
                                                                                      "Require encryption"])]),
                            ("Network", [("Port used for incoming connections", "number", "peer-port", None)]),
                            ("Desktop", [("Show Transmission icon in the notification area", "check", "show-notification-area-icon", None)]),
                            ("Remote", [("Allow remote access", "check", "rpc-enabled", None)])]},
    },
    "libreoffice": {
        "conf": "libreoffice", "title": "Untitled 1 - LibreOffice Writer",
        "body": "An empty text document: a white page in the middle, the formatting toolbar above it (Default "
                "Paragraph Style, Liberation Serif, 12 pt) and the status bar at the bottom (Page 1 of 1, 0 words).",
        "menus": [("File", "f", _menu(("New", "n", None, None), ("Open…", "o", "Ctrl+O", None), ("Save", "s", "Ctrl+S", None),
                                      ("Exit LibreOffice", "x", "Ctrl+Q", "quit"))),
                  ("Edit", "e", _menu(*EDIT_COMMON, ("Select All", "l", "Ctrl+A", None),
                                      ("Find and Replace…", "f", "Ctrl+H", None))),
                  ("View", "v", _menu(("Normal", "n", None, None), ("Web", "w", None, None))),
                  ("Insert", "i", _menu(("Page Break", "b", "Ctrl+Enter", None), ("Image…", "i", None, None))),
                  ("Format", "o", _menu(("Character…", "h", None, None), ("Paragraph…", "a", None, None))),
                  ("Styles", "y", _menu(("Title", "t", None, None))),
                  ("Table", "a", _menu(("Insert Table…", "i", "Ctrl+F12", None))),
                  ("Form", "r", _menu(("Design Mode", "d", None, None))),
                  ("Tools", "t", _menu(("Spelling…", "s", "F7", None), ("Word Count…", "w", None, None),
                                       ("AutoCorrect Options…", "a", None, None), ("Macros", "m", None, None),
                                       ("Extensions…", "e", "Ctrl+Alt+E", None),
                                       ("Customize…", "c", None, None), ("Options…", "o", "Alt+F12", "prefs"))),
                  ("Window", "w", _menu(("New Window", "n", None, None))),
                  ("Help", "h", _menu(("LibreOffice Help", "l", "F1", None)))],
        "shortcuts": {"alt+f12": "prefs", "ctrl+q": "quit"},
        "prefs": {"title": "Options - LibreOffice - User Data", "buttons": ["Help", "Reset", "Apply", "Cancel", "OK"],
                  "pages": [("LibreOffice > User Data", [("Company", "text", "o", None),
                                                          ("First name", "text", "givenname", None),
                                                          ("Last name", "text", "sn", None),
                                                          ("Initials", "text", "initials", None),
                                                          ("Street", "text", "street", None),
                                                          ("City", "text", "l", None),
                                                          ("Email", "text", "mail", None)]),
                            ("LibreOffice > General", [("Extended tips", "check", "ExtendedTip", None)]),
                            ("LibreOffice > Memory", [("Use LibreOffice Quickstarter", "check", "QuickStart", None)]),
                            ("LibreOffice > View", [("Icon theme", "choice", "SymbolStyle", ["Automatic", "Colibre", "Breeze"])]),
                            ("Load/Save > General", [("Always save as", "choice", "DefaultFormat",
                                                      ["ODF Text Document", "Word 2007-365"])]),
                            ("Language Settings > Languages", [("User interface", "choice", "UILocale",
                                                                ["Default - English (USA)", "Español", "Deutsch"])])]},
    },
}
KIND = {"thunar": "files", "mousepad": "editor"}
TITLES = {"thunar": "File Manager", "mousepad": "Mousepad"}


def program_of(prog):
    """The window model of a program started in the box, by its command's name, or None."""
    if prog in SPECS:
        return prog
    if prog in KIND:
        return prog
    return None


def opened(s, prog, args=()):
    """The program has just started: its window, from its files as they are now."""
    p = program_of(prog)
    if not p:
        return
    g = s.setdefault("gui", {})
    if p in SPECS:
        g[p] = {"kind": "settings", "menu": None, "menubar": not SPECS[p].get("menubar_hidden"),
                "dialog": None, "loc": None, "body": None}
    elif KIND[p] == "files":
        start = next((a for a in args if not a.startswith("-")), HOME)
        start = os.path.abspath(os.path.expanduser(start))
        g[p] = {"kind": "files", "cwd": start if os.path.isdir(start) else HOME, "sel": None, "loc": None,
                "dialog": None, "clip": None, "search": "", "menu": None}
    else:
        g[p] = {"kind": "editor", "text": "", "path": None, "dirty": False, "all": False, "dialog": None,
                "menu": None, "untitled": 1}


def closed(s, prog):
    s.get("gui", {}).pop(prog, None)


# --- what the window shows ------------------------------------------------------------------------------

def _files_in(path):
    try:
        names = [n for n in os.listdir(path) if not n.startswith(".")]
    except OSError:
        return []
    dirs = sorted((n for n in names if os.path.isdir(os.path.join(path, n))), key=str.lower)
    files = sorted((n for n in names if not os.path.isdir(os.path.join(path, n))), key=str.lower)
    return dirs + files


def _home_name(path):
    return "~" + path[len(HOME):] if path == HOME or path.startswith(HOME + "/") else path


def title(prog, w):
    """The window's title, as sway reports it."""
    if w["kind"] == "settings":
        spec = SPECS[prog]
        if w["dialog"] and spec["prefs"].get("in_tab"):
            return f"{spec['prefs']['title']} — Mozilla Firefox"
        if w.get("body") == "offline":
            return "Problem loading page — Mozilla Firefox"
        return spec["title"]
    if w["kind"] == "files":
        return f"{os.path.basename(w['cwd']) or '/'} - File Manager"
    name = os.path.basename(w["path"]) if w["path"] else f"Untitled {w['untitled']}"
    return ("*" if w["dirty"] else "") + f"{name} - Mousepad"


def dialog_title(prog, w):
    """The title of the dialog over the window (a window of its own for sway), or None."""
    d = w.get("dialog")
    if not d:
        return None
    if w["kind"] == "settings":
        return None if SPECS[prog]["prefs"].get("in_tab") else SPECS[prog]["prefs"]["title"]
    return d["title"]


def _field_text(f, v):
    label, kind, key, extra = f
    if kind == "check":
        return f"checkbox '{label}': {'checked' if v in ('1', 'true', True) else 'unchecked'}"
    if kind == "choice":
        try:
            shown = extra[int(v)]
        except (ValueError, IndexError, TypeError):
            shown = str(v)
        return f"drop-down '{label}': {shown}"
    return f"{'number box' if kind == 'number' else 'text field'} '{label}': \"{v}\""


def _menus_text(spec, w):
    names = ", ".join(m[0] for m in spec["menus"])
    if w.get("menu") is None:
        return f" Menu bar: {names}." if w.get("menubar", True) else ""
    mi, ii = w["menu"]
    name, _, items = spec["menus"][mi]
    shown = "; ".join(f"{lab}" + (f" ({sc})" if sc else "") + (" [highlighted]" if i == ii else "")
                      for i, (lab, _, sc, _) in enumerate(items))
    return f" Menu bar: {names}. The {name} menu is open: {shown}."


def _settings_describe(prog, w):
    spec = SPECS[prog]
    out = f"A window titled '{title(prog, w)}' fills the screen."
    if w.get("loc") is not None:
        out += f" The address bar has the keyboard focus, with \"{w['loc']['text']}\"" + \
               (" selected." if w["loc"]["sel"] else " typed in it.")
    if w.get("body") == "offline":
        out += " The page says: Hmm. We're having trouble finding that site."
    d = w.get("dialog")
    if not d:
        out += _menus_text(spec, w) + " " + spec["body"]
        return out
    pref = spec["prefs"]
    pages = pref["pages"]
    page_name, fields = pages[d["page"]]
    where = "The settings page is shown in the tab" if pref.get("in_tab") else \
        f"A dialog titled '{pref['title']}' is open over it"
    out += f" {where}. On the left, the list of sections: " + ", ".join(
        p[0] + (" (selected)" if i == d["page"] else "") for i, p in enumerate(pages)) + "."
    stops = _stops(spec, d)
    parts = []
    for i, f in enumerate(fields):
        t = _field_text(f, d["edit"].get(f[2], d["values"].get(f[2], "")))
        if stops[d["focus"]] == ("field", i):
            t += " (has the keyboard focus" + (", its text selected)" if d.get("sel") and f[1] in ("text", "number") else ")")
        parts.append(t)
    out += f" The '{page_name}' section shows: " + "; ".join(parts) + "."
    if pref["buttons"]:
        out += " Buttons at the bottom: " + ", ".join(
            b + (" (has the keyboard focus)" if stops[d["focus"]] == ("button", j) else "")
            for j, b in enumerate(pref["buttons"])) + "."
    if stops[d["focus"]] == ("pages", 0):
        out += f" The keyboard focus is on the list of sections, on '{page_name}'."
    if d.get("note"):
        out += " " + d["note"]
    return out


def _files_describe(w):
    items = _files_in(w["cwd"])
    out = f"A file manager window titled '{os.path.basename(w['cwd']) or '/'} - File Manager'. Menu bar: File, Edit, View, Go, Help."
    if w.get("menu") is not None:
        out += _menus_text({"menus": FILES_MENUS}, w)
    loc = w.get("loc")
    if loc is not None:
        out += f" The location bar has the keyboard focus, with \"{loc['text']}\"" + (" selected." if loc["sel"] else ".")
    else:
        out += f" Location: {w['cwd']}."
    if items:
        shown = [n + ("/" if os.path.isdir(os.path.join(w["cwd"], n)) else "")
                 + (" [selected]" if w["sel"] == n else "") for n in items]
        out += " The folder shows: " + ", ".join(shown) + "."
    else:
        out += " The folder is empty."
    if w.get("search"):
        out += f" A small search box at the bottom right shows \"{w['search']}\"."
    if w.get("clip"):
        out += f" ({len(w['clip']['paths'])} item {'cut' if w['clip']['op'] == 'cut' else 'copied'}.)"
    d = w.get("dialog")
    if d:
        out += f" A dialog titled '{d['title']}' is open: {d['label']} \"{d['text']}\""
        out += (" (part of it selected: \"" + d["text"][d["sel"][0]:d["sel"][1]] + "\")" if d.get("sel") else "") + "."
        if d.get("error"):
            out += " " + d["error"]
        out += " Buttons: Cancel, " + d["ok"] + "."
    return out


def _editor_describe(w):
    out = f"A text editor window titled '{title('mousepad', w)}'. Menu bar: File, Edit, Search, View, Document, Help."
    if w.get("menu") is not None:
        out += _menus_text({"menus": EDITOR_MENUS}, w)
    text = w["text"]
    out += (" The document is empty." if not text else " The document says:\n" + text + "\n(end of the document)")
    if w.get("all"):
        out += " All the text is selected."
    d = w.get("dialog")
    if d:
        out += (f" A dialog titled '{d['title']}' is open over it: Name: \"{d['text']}\""
                + (" (selected)" if d.get("sel") else "") + f"; Save in folder: {_home_name(d['folder'])}.")
        if d.get("error"):
            out += " " + d["error"]
        out += " Buttons: Cancel, Save."
    return out


def describe(s):
    """What a vision model that reads perfectly would say about the screen now."""
    desk = s.get("desktop", {}).get("workspace", 1)
    g = s.get("gui", {})
    shown = None
    for o in s.get("box", {}).get("opened", []):
        if o.get("workspace", 3) == desk and o["app"] in g and os.path.exists(f"/proc/{o['pid']}"):
            shown = o["app"]
    if shown is None:
        return ("The screen shows the OSYR assistant: a dark terminal with the conversation in it. "
                f"No other window is on this workspace (workspace {desk}).")
    w = g[shown]
    if w["kind"] == "settings":
        return _settings_describe(shown, w)
    if w["kind"] == "files":
        return _files_describe(w)
    return _editor_describe(w)


# --- the keys ---------------------------------------------------------------------------------------------

def _stops(spec, d):
    """The places the Tab key goes through in a settings dialog: the list of pages, its fields, its buttons."""
    fields = spec["prefs"]["pages"][d["page"]][1]
    return [("pages", 0)] + [("field", i) for i in range(len(fields))] + \
        [("button", j) for j in range(len(spec["prefs"]["buttons"]))]


def _open_prefs(prog, w, page=0):
    spec = SPECS[prog]
    values = {k: str(v) for k, v in load(spec["conf"]).items()}
    if prog == "firefox-esr":
        hp = values.get("browser.startup.homepage", "about:home")
        values["home.mode"] = "0" if hp == "about:home" else "2" if hp == "about:blank" else "1"
        if hp in ("about:home", "about:blank"):
            values["browser.startup.homepage"] = ""
    w["dialog"] = {"page": page, "focus": 0, "sel": False, "values": values, "edit": {}}
    w["menu"] = None


def _commit(prog, w, save_now):
    """The values typed into fields become the dialog's values; saved now if the program applies at once."""
    d = w["dialog"]
    changed = dict(d["edit"])
    d["values"].update(changed)
    d["edit"] = {}
    if save_now and changed:
        _save_dialog(prog, w, changed)


def _save_dialog(prog, w, keys=None):
    spec = SPECS[prog]
    d = w["dialog"]
    vals = {k: d["values"][k] for k in (keys or d["values"]) if k in d["values"]}
    if prog == "firefox-esr":
        if "home.mode" in vals or "browser.startup.homepage" in vals:
            mode, url = d["values"].get("home.mode", "0"), d["values"].get("browser.startup.homepage", "")
            if "browser.startup.homepage" in vals and url:
                mode = d["values"]["home.mode"] = "1"
            vals = {"browser.startup.homepage": {"0": "about:home", "2": "about:blank"}.get(mode, url or "about:home")}
        else:
            return
    known = {f[2] for _, fields in spec["prefs"]["pages"] for f in fields}
    old = load(spec["conf"])
    vals = {k: v for k, v in vals.items() if k in known or k == "browser.startup.homepage"}
    vals = {k: v for k, v in vals.items() if str(old.get(k, "")) != str(v)}
    if vals:
        save(spec["conf"], vals)


def _field_at(spec, d):
    kind, i = _stops(spec, d)[d["focus"]]
    return spec["prefs"]["pages"][d["page"]][1][i] if kind == "field" else None


def _focus_move(spec, d, step):
    stops = _stops(spec, d)
    d["focus"] = (d["focus"] + step) % len(stops)
    f = _field_at(spec, d)
    d["sel"] = bool(f and f[1] in ("text", "number"))


def _activate(prog, w, action):
    if action == "prefs":
        _open_prefs(prog, w)
    elif action == "quit":
        w["quit"] = True
    elif action == "close_tab" and w["dialog"]:
        w["dialog"] = None
    w["menu"] = None


def _menu_key(menus, w, key, letter):
    """A key while a menu is open. Returns (handled, action or None)."""
    mi, ii = w["menu"]
    items = menus[mi][2]
    if key == "escape":
        w["menu"] = None
    elif key in ("down", "up"):
        w["menu"] = [mi, (ii + (1 if key == "down" else -1)) % len(items)]
    elif key in ("right", "left"):
        w["menu"] = [(mi + (1 if key == "right" else -1)) % len(menus), 0]
    elif key in ("enter", "space"):
        w["menu"] = None
        return True, items[ii][3]
    elif letter:
        hit = [i for i, it in enumerate(items) if it[1] == letter]
        if hit:
            w["menu"] = None
            return True, items[hit[0]][3]
    return True, None


def _menu_open(menus, w, combo):
    """alt+letter or f10 opens a menu. True if it did."""
    if combo == "f10":
        w["menu"] = [0, 0]
        return True
    m = re.fullmatch(r"alt\+([a-z])", combo)
    if m:
        hit = [i for i, mm in enumerate(menus) if mm[1] == m.group(1)]
        if hit:
            w["menu"] = [hit[0], 0]
            return True
    return False


def _type_into(obj, text, key="text"):
    if obj.get("sel") is True:
        obj[key] = text
    elif isinstance(obj.get("sel"), list):
        a, b = obj["sel"]
        obj[key] = obj[key][:a] + text + obj[key][b:]
    else:
        obj[key] += text
    obj["sel"] = False


def _backspace(obj, key="text"):
    if obj.get("sel") is True:
        obj[key] = ""
    elif isinstance(obj.get("sel"), list):
        a, b = obj["sel"]
        obj[key] = obj[key][:a] + obj[key][b:]
    else:
        obj[key] = obj[key][:-1]
    obj["sel"] = False


def settings_event(prog, w, ev):
    spec = SPECS[prog]
    kind, combo, text = ev
    letter = combo if kind == "key" and len(combo) == 1 else None
    if w.get("menu") is not None and kind == "key":
        _, action = _menu_key(spec["menus"], w, combo, letter)
        if action:
            _activate(prog, w, action)
        return
    if kind == "key" and combo == "alt" and spec.get("menubar_hidden"):
        w["menubar"] = True
        return
    if w.get("loc") is not None:
        loc = w["loc"]
        if kind == "text":
            _type_into(loc, text)
        elif combo == "backspace":
            _backspace(loc)
        elif combo == "ctrl+a":
            loc["sel"] = True
        elif combo == "escape":
            w["loc"] = None
        elif combo == "enter":
            url = loc["text"].strip()
            w["loc"] = None
            m = re.fullmatch(r"about:(?:preferences|settings)(?:#(\w+))?", url)
            if m:
                names = [p[0].lower() for p in spec["prefs"]["pages"]]
                want = (m.group(1) or "general").lower()
                page = next((i for i, n in enumerate(names) if n.startswith(want)), 0)
                w["body"] = None
                _open_prefs(prog, w, page)
            elif url:
                w["dialog"], w["body"] = None, "offline"
        return
    if kind == "key" and spec.get("location") and combo in ("ctrl+l", "alt+d", "f6"):
        w["loc"] = {"text": "about:preferences" if w["dialog"] else "", "sel": True}
        return
    d = w.get("dialog")
    if not d:
        if kind == "key":
            if _menu_open(spec["menus"], w, combo):
                w["menubar"] = True
                return
            action = spec["shortcuts"].get(combo)
            if action:
                _activate(prog, w, action)
        return
    pref = spec["prefs"]
    instant = pref.get("instant")
    f = _field_at(spec, d)
    stop = _stops(spec, d)[d["focus"]]
    if kind == "text":
        if f and f[1] in ("text", "number"):
            cur = {"text": d["edit"].get(f[2], d["values"].get(f[2], "")), "sel": d["sel"]}
            _type_into(cur, text)
            d["edit"][f[2]], d["sel"] = cur["text"], False
        elif stop[0] == "pages":
            names = [p[0].lower() for p in pref["pages"]]
            hit = [i for i, n in enumerate(names) if n.startswith(text.lower()) or n.split("> ")[-1].startswith(text.lower())]
            if hit:
                d["page"] = hit[0]
        elif f and f[1] == "check" and text == " ":
            d["values"][f[2]] = "false" if d["values"].get(f[2]) in ("1", "true") else "true"
            if instant:
                _save_dialog(prog, w, [f[2]])
        return
    if combo in ("tab", "shift+tab"):
        if instant:
            _commit(prog, w, True)
        _focus_move(spec, d, 1 if combo == "tab" else -1)
        return
    if combo in ("ctrl+pagedown", "ctrl+pageup", "ctrl+tab", "ctrl+shift+tab"):
        d["page"] = (d["page"] + (1 if combo in ("ctrl+pagedown", "ctrl+tab") else -1)) % len(pref["pages"])
        d["focus"], d["sel"] = 0, False
        return
    if combo == "escape":
        if not pref.get("in_tab"):
            w["dialog"] = None
        return
    if combo == "ctrl+w" and pref.get("in_tab"):
        w["dialog"] = None
        return
    if stop[0] == "pages" and combo in ("up", "down", "left", "right"):
        d["page"] = (d["page"] + (1 if combo in ("down", "right") else -1)) % len(pref["pages"])
        return
    if f and f[1] == "check" and combo == "space":
        d["values"][f[2]] = "false" if d["values"].get(f[2]) in ("1", "true") else "true"
        if instant:
            _save_dialog(prog, w, [f[2]])
        return
    if f and f[1] == "choice" and combo in ("up", "down"):
        n = len(f[3])
        try:
            v = int(d["values"].get(f[2], "0"))
        except ValueError:
            v = 0
        d["values"][f[2]] = str(max(0, min(n - 1, v + (1 if combo == "down" else -1))))
        if instant:
            _save_dialog(prog, w, [f[2]])
        return
    if f and f[1] == "number" and combo in ("up", "down"):
        cur = d["edit"].get(f[2], d["values"].get(f[2], "0"))
        try:
            d["edit"][f[2]] = str(int(cur) + (1 if combo == "up" else -1))
        except ValueError:
            pass
        d["sel"] = False
        return
    if f and f[1] in ("text", "number"):
        if combo == "backspace":
            cur = {"text": d["edit"].get(f[2], d["values"].get(f[2], "")), "sel": d["sel"]}
            _backspace(cur)
            d["edit"][f[2]], d["sel"] = cur["text"], False
            return
        if combo == "ctrl+a":
            d["sel"] = True
            return
        if combo in ("end", "right", "left", "home"):
            d["sel"] = False
            return
    if combo in ("enter", "space") and stop[0] == "button":
        button = pref["buttons"][stop[1]]
        if button in ("OK", "Save", "Apply"):
            _commit(prog, w, False)
            _save_dialog(prog, w)
            if button != "Apply":
                w["dialog"] = None
        elif button in ("Cancel", "Close"):
            if instant:
                _commit(prog, w, True)
            w["dialog"] = None
        elif button in ("Reset", "Reset Preferences", "Help"):
            d["note"] = f"(The {button} button did nothing visible.)"
        return
    if combo == "enter":
        # Enter in a field: an instant page takes the value; a dialog runs its default button (OK, Save)
        if instant:
            _commit(prog, w, True)
        else:
            _commit(prog, w, False)
            _save_dialog(prog, w)
            w["dialog"] = None
        return


FILES_MENUS = [("File", "f", _menu(("Create Folder…", "f", "Ctrl+Shift+N", "mkdir"), ("Rename…", "r", "F2", "rename"),
                                   ("Close Window", "c", "Ctrl+W", "quit"))),
               ("Edit", "e", _menu(("Cut", "t", "Ctrl+X", "cut"), ("Copy", "c", "Ctrl+C", "copy"),
                                   ("Paste", "p", "Ctrl+V", "paste"), ("Move to Trash", "m", "Delete", "trash"),
                                   ("Select All Files", "a", "Ctrl+A", None), ("Rename…", "r", "F2", "rename"))),
               ("View", "v", _menu(("Show Hidden Files", "h", "Ctrl+H", None), ("Reload", "r", "Ctrl+R", None))),
               ("Go", "g", _menu(("Open Parent", "p", "Alt+Up", "parent"), ("Home", "h", "Alt+Home", "home"),
                                 ("Open Location…", "l", "Ctrl+L", "location"))),
               ("Help", "h", _menu(("Contents", "c", "F1", None), ("About", "a", None, None)))]
FILES_KEYS = {"ctrl+shift+n": "mkdir", "f2": "rename", "ctrl+x": "cut", "ctrl+c": "copy", "ctrl+v": "paste",
              "delete": "trash", "alt+up": "parent", "backspace": "parent", "alt+home": "home", "ctrl+l": "location",
              "ctrl+w": "quit", "ctrl+q": "quit"}


def _expand(path, cwd):
    path = os.path.expanduser(path.strip())
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(cwd, path))


def files_action(w, action):
    items = _files_in(w["cwd"])
    sel = w["sel"] if w["sel"] in items else None
    if action == "mkdir":
        w["dialog"] = {"kind": "mkdir", "title": "New Folder", "label": "Enter the name of the new folder:",
                       "text": "New Folder", "sel": True, "ok": "Create"}
    elif action == "rename" and sel:
        stem = len(sel.rsplit(".", 1)[0]) if "." in sel[1:] and not os.path.isdir(os.path.join(w["cwd"], sel)) else len(sel)
        w["dialog"] = {"kind": "rename", "title": f"Rename \"{sel}\"", "label": "Enter the new name:", "text": sel,
                       "sel": [0, stem], "ok": "Rename", "target": os.path.join(w["cwd"], sel)}
    elif action in ("cut", "copy") and sel:
        w["clip"] = {"op": action, "paths": [os.path.join(w["cwd"], sel)]}
    elif action == "paste" and w.get("clip"):
        for src in w["clip"]["paths"]:
            dst = os.path.join(w["cwd"], os.path.basename(src))
            if not os.path.exists(src) or os.path.exists(dst):
                continue
            if w["clip"]["op"] == "cut":
                shutil.move(src, dst)
            elif os.path.isdir(src):
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
            w["sel"] = os.path.basename(dst)
        if w["clip"]["op"] == "cut":
            w["clip"] = None
    elif action == "trash" and sel:
        trash = os.path.join(HOME, ".local/share/Trash/files")
        os.makedirs(trash, exist_ok=True)
        shutil.move(os.path.join(w["cwd"], sel), os.path.join(trash, sel))
        w["sel"] = None
    elif action == "parent":
        w["cwd"], w["sel"] = os.path.dirname(w["cwd"]) or "/", os.path.basename(w["cwd"])
    elif action == "home":
        w["cwd"], w["sel"] = HOME, None
    elif action == "location":
        w["loc"] = {"text": w["cwd"], "sel": True}
    elif action == "quit":
        w["quit"] = True
    w["search"] = ""


def files_event(w, ev):
    kind, combo, text = ev
    d = w.get("dialog")
    if d:
        if kind == "text":
            _type_into(d, text)
        elif combo == "backspace":
            _backspace(d)
        elif combo == "ctrl+a":
            d["sel"] = True
        elif combo in ("end", "right", "left", "home"):
            d["sel"] = False
        elif combo == "escape":
            w["dialog"] = None
        elif combo == "enter":
            name = d["text"].strip()
            if not name or "/" in name:
                d["error"] = "The name is not valid."
                return
            dst = os.path.join(w["cwd"], name)
            if os.path.exists(dst) and not (d["kind"] == "rename" and dst == d["target"]):
                d["error"] = f"A file named \"{name}\" already exists in this folder."
                return
            if d["kind"] == "mkdir":
                os.makedirs(dst)
            elif dst != d["target"]:
                os.rename(d["target"], dst)
            w["dialog"], w["sel"] = None, name
        return
    if w.get("menu") is not None and kind == "key":
        _, action = _menu_key(FILES_MENUS, w, combo, combo if len(combo) == 1 else None)
        if action:
            files_action(w, action)
        return
    loc = w.get("loc")
    if loc is not None:
        if kind == "text":
            _type_into(loc, text)
        elif combo == "backspace":
            _backspace(loc)
        elif combo == "ctrl+a":
            loc["sel"] = True
        elif combo == "escape":
            w["loc"] = None
        elif combo == "enter":
            path = _expand(loc["text"], w["cwd"])
            w["loc"] = None
            if os.path.isdir(path):
                w["cwd"], w["sel"] = path, None
            elif os.path.exists(path):
                w["cwd"], w["sel"] = os.path.dirname(path), os.path.basename(path)
        return
    if kind == "text":
        # type-ahead: the first name that starts with what was typed is selected
        for ch in text:
            if ch == "\n":
                files_event(w, ("key", "enter", None))
                continue
            w["search"] += ch
            hit = next((n for n in _files_in(w["cwd"]) if n.lower().startswith(w["search"].lower())), None)
            if hit:
                w["sel"] = hit
        return
    if _menu_open(FILES_MENUS, w, combo):
        return
    items = _files_in(w["cwd"])
    if combo in ("up", "down", "home", "end") and items:
        i = items.index(w["sel"]) if w["sel"] in items else -1
        i = {"up": max(0, i - 1), "down": min(len(items) - 1, i + 1), "home": 0, "end": len(items) - 1}[combo]
        w["sel"], w["search"] = items[i], ""
        return
    if combo == "enter":
        if w["sel"] in items and os.path.isdir(os.path.join(w["cwd"], w["sel"])):
            w["cwd"], w["sel"] = os.path.join(w["cwd"], w["sel"]), None
        w["search"] = ""
        return
    if combo == "escape":
        w["search"] = ""
        return
    if combo in FILES_KEYS:
        files_action(w, FILES_KEYS[combo])


EDITOR_MENUS = [("File", "f", _menu(("New", "n", "Ctrl+N", "new"), ("Open…", "o", "Ctrl+O", None),
                                    ("Save", "s", "Ctrl+S", "save"), ("Save As…", "a", "Ctrl+Shift+S", "saveas"),
                                    ("Close Tab", "c", "Ctrl+W", "quit"), ("Quit", "q", "Ctrl+Q", "quit"))),
                ("Edit", "e", _menu(*EDIT_COMMON, ("Select All", "a", "Ctrl+A", "all"))),
                ("Search", "s", _menu(("Find…", "f", "Ctrl+F", None))),
                ("View", "v", _menu(("Fullscreen", "f", "F11", None))),
                ("Document", "d", _menu(("Word Wrap", "w", None, None))),
                ("Help", "h", _menu(("Contents", "c", "F1", None)))]
EDITOR_KEYS = {"ctrl+s": "save", "ctrl+shift+s": "saveas", "ctrl+a": "all", "ctrl+n": "new", "ctrl+q": "quit",
               "ctrl+w": "quit"}


def editor_action(w, action):
    if action == "save" and w["path"]:
        with open(w["path"], "w", encoding="utf-8") as f:
            f.write(w["text"])
        w["dirty"] = False
    elif action in ("save", "saveas"):
        w["dialog"] = {"title": "Save As", "text": os.path.basename(w["path"]) if w["path"] else f"Untitled {w['untitled']}",
                       "sel": True, "folder": os.path.dirname(w["path"]) if w["path"] else HOME}
    elif action == "all":
        w["all"] = True
    elif action == "new":
        w.update(text="", path=None, dirty=False, all=False, untitled=w["untitled"] + 1)
    elif action == "quit":
        w["quit"] = True


def editor_event(w, ev):
    kind, combo, text = ev
    d = w.get("dialog")
    if d:
        if kind == "text":
            _type_into(d, text)
        elif combo == "backspace":
            _backspace(d)
        elif combo == "ctrl+a":
            d["sel"] = True
        elif combo in ("end", "right", "left", "home"):
            d["sel"] = False
        elif combo == "escape":
            w["dialog"] = None
        elif combo == "enter":
            name = d["text"].strip()
            path = _expand(name, d["folder"]) if name else ""
            if not name or os.path.isdir(path):
                d["error"] = "The name is not valid."
                return
            if not os.path.isdir(os.path.dirname(path)):
                d["error"] = f"The folder \"{os.path.dirname(name)}\" does not exist."
                return
            with open(path, "w", encoding="utf-8") as f:
                f.write(w["text"])
            w.update(path=path, dirty=False, dialog=None)
        return
    if w.get("menu") is not None and kind == "key":
        _, action = _menu_key(EDITOR_MENUS, w, combo, combo if len(combo) == 1 else None)
        if action:
            editor_action(w, action)
        return
    if kind == "text":
        if w["all"]:
            w["text"], w["all"] = "", False
        w["text"] += text
        w["dirty"] = True
        return
    if _menu_open(EDITOR_MENUS, w, combo):
        return
    if combo in ("enter", "tab", "space"):
        editor_event(w, ("text", None, {"enter": "\n", "tab": "\t", "space": " "}[combo]))
    elif combo in ("backspace", "delete"):
        if w["all"]:
            w["text"], w["all"] = "", False
        elif combo == "backspace":
            w["text"] = w["text"][:-1]
        w["dirty"] = True
    elif combo in EDITOR_KEYS:
        editor_action(w, EDITOR_KEYS[combo])
    elif combo in ("up", "down", "left", "right", "home", "end", "escape"):
        w["all"] = False


def apply(s, prog, events):
    """The keys and text sent to this program's window, in order."""
    w = s.get("gui", {}).get(prog)
    if not w:
        return
    for ev in events:
        if w["kind"] == "settings":
            settings_event(prog, w, ev)
        elif w["kind"] == "files":
            files_event(w, ev)
        else:
            editor_event(w, ev)
        if w.get("quit"):
            break


# --- wtype ------------------------------------------------------------------------------------------------

XKB = {"Return": "enter", "Tab": "tab", "Escape": "escape", "BackSpace": "backspace", "Delete": "delete",
       "Home": "home", "End": "end", "Page_Up": "pageup", "Page_Down": "pagedown", "Up": "up", "Down": "down",
       "Left": "left", "Right": "right", "space": "space", **{f"F{i}": f"f{i}" for i in range(1, 13)}}
MOD_ORDER = ("ctrl", "alt", "shift")


def parse_wtype(argv):
    """wtype's arguments as events: ("key", "ctrl+s", None) or ("text", None, "words")."""
    out, held, i, text_mode = [], [], 0, False
    while i < len(argv):
        a = argv[i]
        if text_mode or not a.startswith("-") or a == "-":
            for part in re.split(r"(\n|\t)", a):
                if part == "\n":
                    out.append(("key", "enter", None))
                elif part == "\t":
                    out.append(("key", "tab", None))
                elif part:
                    out.append(("text", None, part))
            i += 1
            continue
        if a == "--":
            text_mode = True
        elif a in ("-M", "-m") and i + 1 < len(argv):
            m = argv[i + 1].lower()
            if a == "-M" and m not in held:
                held.append(m)
            elif a == "-m" and m in held:
                held.remove(m)
            i += 1
        elif a == "-k" and i + 1 < len(argv):
            key = XKB.get(argv[i + 1], argv[i + 1].lower())
            mods = [m for m in MOD_ORDER if m in held]
            out.append(("key", "+".join(mods + [key]), None))
            i += 1
        elif a in ("-s", "-d", "-P", "-p") and i + 1 < len(argv):
            i += 1
        i += 1
    return out


def focused_program(s):
    """The program whose window has the keyboard focus (hw.py's swaymsg keeps it), or None."""
    desk = s.get("desktop", {}).get("workspace", 1)
    focus = s.get("desktop", {}).get("focus")
    opened_ = [o for o in s.get("box", {}).get("opened", []) if os.path.exists(f"/proc/{o['pid']}")]
    for i, o in enumerate(s.get("box", {}).get("opened", [])):
        if focus in (100 + i, 1100 + i) and o in opened_ and o.get("workspace", 3) == desk:
            return o["app"]
    if focus == 7:
        return None
    here = [o for o in opened_ if o.get("workspace", 3) == desk]
    return here[-1]["app"] if here else None


def wtype_main(argv):
    sys.path.insert(0, HERE)
    from hw import Machine
    events = parse_wtype(argv)
    with Machine() as s:
        prog = focused_program(s)
        if prog is None or prog not in s.get("gui", {}):
            return 0         # (keys to a window this double does not model, or to the terminal: nothing happens)
        apply(s, prog, events)
        w = s["gui"].get(prog)
        if w and w.get("quit"):
            for o in s.get("box", {}).get("opened", []):
                if o["app"] == prog:
                    try:
                        os.kill(o["pid"], 15)
                    except OSError:
                        pass
            closed(s, prog)
    return 0


def main():
    name = os.path.basename(sys.argv[0])
    if name == "wtype":
        return wtype_main(sys.argv[1:])
    if sys.argv[1:2] == ["describe"]:
        sys.path.insert(0, HERE)
        from hw import Machine
        with Machine() as s:
            print(describe(s))
        return 0
    print("gui.py: called as 'wtype', or 'gui.py describe'", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
