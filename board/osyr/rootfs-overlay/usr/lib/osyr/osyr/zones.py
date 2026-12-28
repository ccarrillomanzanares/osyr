"""osyr zones — the places the assistant, and the programs it starts, leave alone.

One list, read by everything that has to decide about a path: the shell classifier
(osyr/shellguard.py), the write tool (osyr/edits.py), 'osyr files' (osyr/files.py)
and the box (osyr/box.py). Before, each kept its own and they did not agree.

Three sets:

  HIDDEN  never read and never changed by the assistant, and covered in the box:
          keys and passwords, and what OSYR keeps for itself (its settings, the
          conversations, its records) or keeps for Falken applications.
  LOGIN   read freely, but a change there acts later and out of sight: it runs
          at the next login, or changes what the keys type. A write to one is
          never done without a question.
  SYSTEM  files of the system nobody edits by hand: a mistake locks the person
          out or stops the computer from starting.

hidden(), login() and system() answer for one absolute path; hidden_inside()
answers for a folder that a program is going to walk.
"""
import os
import re
import stat

# --- HIDDEN -------------------------------------------------------------------------------
# Folders of the home that are hidden whole. The box covers each with an empty one.
# (osyr-keys: where a release key was kept before, sign-release.sh; the box does not cover it, box.HIDDEN)
KEY_DIRS = (".ssh", ".gnupg", ".password-store", ".local/share/keyrings", "osyr-keys")
OWN_DIRS = (".config/osyr", ".local/share/osyr", ".local/state/osyr",   # settings, conversations, logs
            ".local/share/falken", ".local/state/falken",              # Falken's log and pending confirmations
            ".cache/falken/browser",                                   # (WebKit's cache, where the Falken browser kept it before 7 Dec)
            ".osyr-browser",                                           # (the browser's own user folder: only if started without the launcher; hidden in boxes made from now on, box.LAYOUT not raised for it)
            ".local/share/containers",                                 # the box itself
            ".config/containers")                                      # podman's settings: the box's next mounts and hooks (osyr/box.py PODMAN_ENV)
# Where Mozilla's Firefox (the other browser, docs/SECURITY.md 17) looks, per person, for programs and settings it
# runs or loads outside any box: native messaging hosts (programs an extension may start), PKCS#11 modules (libraries),
# managed storage (extensions' settings) and side-loaded extensions; in ~/.mozilla and, newer, ~/.config/mozilla
# (read from its 153.9 omni.ja: NativeManifests.sys.mjs, XPIProvider.sys.mjs). Nobody but the person may write
# there: the box covers them, and the assistant's tools and shell never read or write them. Its profiles
# (~/.mozilla/firefox, the box's Firefox's own) stay as they were.
BROWSER_CODE_DIRS = tuple(f"{root}/{d}" for root in (".mozilla", ".config/mozilla")
                          for d in ("native-messaging-hosts", "pkcs11-modules", "managed-storage", "extensions"))
OWN_DIRS = OWN_DIRS + BROWSER_CODE_DIRS
HIDDEN_DIRS = KEY_DIRS + OWN_DIRS
# Single files of the home with passwords in them, or with what was typed before
HIDDEN_FILES = (".netrc", ".git-credentials", ".aws/credentials", ".lesshst", ".bash_history", ".zsh_history",
                ".python_history", ".mysql_history", ".psql_history", ".node_repl_history")
# Folders of the session's folder ($XDG_RUNTIME_DIR)
HIDDEN_RUNTIME = ("osyr", "falken", "bus")
# The ones the box covered with a folder of its own up to its layout 3 ('bus' is a socket, not a folder: the box
# could not cover it that way). From layout 4 the box sees none of the session's folder but a folder of its own
# (box.VIEW): these are still made, the user's, before the box starts (box.own_runtime_folders)
BOX_RUNTIME = ("osyr", "falken")
# Places of the system. The second group can only be read by the administrator: a program
# that walks /etc as the user is stopped there by the system itself.
HIDDEN_SYSTEM = ("/proc/1/environ",)
HIDDEN_SYSTEM_ROOT = ("/etc/shadow", "/etc/gshadow", "/etc/ssh", "/var/lib/iwd",
                      "/etc/NetworkManager/system-connections",
                      "/home/.osyr-state")   # the system's state on the encrypted /home: wifi keys, journal (privstate.py)

# Inside a hidden folder, what the assistant may still read: the public half of the keys,
# and the two things OSYR itself tells it to read (the whole output of a trimmed command
# and the log of the graphical session). The box covers the folder whole all the same.
OPEN = re.compile(r"(\.pub|/known_hosts|/config|/authorized_keys|/sshd?_config|/moduli"
                  r"|/profiles\.ini|/gpg\.conf|/prefs\.js)$")
OPEN_OWN = re.compile(r"(^|/)\.local/state/osyr/(shell/[^/]+\.(out|err)|sway\.log)$")


def _alt(names):
    return "|".join(re.escape(n) for n in names)


# Content that must not reach the conversation, wherever the file is: looked for in resolved
# paths and in the raw text of a command that cannot be analysed
SECRET = re.compile(
    r"/etc/g?shadow-?\b|\.ssh/(id_[A-Za-z0-9_]+|[^/\s]*_key)(?!\.pub)\b|\.ssh/identity\b"
    r"|/var/lib/iwd\b|/home/\.osyr-state\b|/etc/NetworkManager/system-connections|wpa_supplicant[^/\s]*\.conf"
    r"|\.gnupg/(private-keys|secring|openpgp-revocs)|\.config/osyr/(ai|permissions)\.json|\.config/osyr/call/secrets\b|\.git-credentials|\.netrc\b"
    r"|\.mozilla/[^\s]*(logins\.json|key4\.db|cookies\.sqlite)|\.password-store|\.aws/credentials"
    r"|/etc/ssh/ssh_host_[a-z0-9_]+_key(?!\.pub)\b|\.local/share/keyrings|\.kdbx\b"
    r"|/proc/[^/\s]+/environ\b|/proc/kcore\b|/dev/(mem|kmem|port)\b"
    r"|\.(bash|zsh|python|mysql|psql|node_repl)_history\b|\.lesshst\b"
    # Firefox's cache ($XDG_CACHE_HOME/mozilla): pages seen, whoever made it (the other browser of v0.69.0 kept its
    # cache there; the box's Firefox does). The box still sees it: its Firefox needs it.
    r"|/\.cache/mozilla\b|\$\{?XDG_CACHE_HOME\}?/mozilla\b")
# Folders whose files are secret unless they are one of the open ones
SECRET_DIRS = re.compile(r"(^|/)(" + _alt(KEY_DIRS) + r")(/|$)|^/var/lib/iwd(/|$)|^/home/\.osyr-state(/|$)"
                         r"|/\.mozilla/firefox/[^/]+(/|$)|^/etc/ssh(/|$)")
# A folder of keys by its name, wherever it is (a copy of ~/.ssh inside another folder)
KEY_DIR = re.compile(r"(^|/)(" + _alt(KEY_DIRS) + r")(/|$)")
# What OSYR keeps for itself, in the home and in the session's folder
OWN = re.compile(r"(^|/)(" + _alt(OWN_DIRS) + r")(/|$)"
                 r"|(^/run/user/\d+|\$\{?XDG_RUNTIME_DIR\}?)/(" + _alt(HIDDEN_RUNTIME) + r")(/|$)"
                 r"|\$\{?XDG_(CONFIG|DATA|STATE)_HOME\}?/(osyr|falken|containers)(/|$)")

# What a Falken application keeps inside the user's own folders, for its own use (Notes: the
# trash and the kept versions of each note). The notes themselves are the user's files, read and
# changed as any; these are the application's, reached with its tools (notes_restore,
# notes_undo), which also ask a remote provider's question first.
APP_AREA = re.compile(r"(^|/)(Notes|Documents)/\.(trash|versions)(/|$)")

# --- LOGIN --------------------------------------------------------------------------------
# What the shell, the session and the programs of the person read when they start
LOGIN = (".bash_profile", ".bash_login", ".bash_logout", ".bashrc", ".profile", ".zshrc", ".zprofile", ".zshenv",
         ".inputrc", ".editrc", ".pam_environment",
         ".config/sway", ".sway", ".config/i3", ".i3", ".config/swaylock", ".swaylock",
         ".config/mako", ".config/swayidle", ".swayidle", ".config/systemd", ".config/autostart", ".config/environment.d",
         ".local/bin", ".local/share/applications", ".local/lib", ".local/share/systemd", ".local/share/dbus-1",
         ".config/dbus-1", ".gitconfig", ".config/git",
         ".ssh/authorized_keys", ".ssh/config", ".ssh/rc", ".ssh/environment")

# What the session, or a program the person starts outside the box, reads and runs from the home: a change made
# there by a program of the box would act outside it. Read-only in the box (osyr/box.py view_args), and a question
# before the assistant writes there (LOGIN). Each one's reader, and what is not here and why: docs/SECURITY.md 4,
# "What the session runs from the home". Files and folders apart: a missing one is made empty before the box
# starts, as the place for its read-only mount (an empty one reads as a missing one; .bash_profile and .inputrc are
# made with what bash and readline would read without them).
SESSION_FILES = (".bash_profile", ".bash_login", ".bash_logout", ".bashrc", ".profile", ".inputrc",
                 ".pam_environment", ".gitconfig", ".xprofile", ".xinitrc", ".Xresources", ".asoundrc", ".exrc",
                 ".config/mimeapps.list", ".config/user-dirs.dirs", ".config/lesskey")
SESSION_DIRS = (".config/sway", ".config/swaylock", ".config/swayidle", ".config/mako", ".config/foot",
                ".config/systemd", ".config/environment.d", ".config/autostart", ".config/user-tmpfiles.d",
                ".config/dbus-1", ".config/git", ".config/pipewire", ".config/wireplumber", ".config/pulse",
                ".config/alsa", ".config/gtk-3.0", ".config/gtk-4.0", ".config/fontconfig", ".config/mpv",
                ".local/share/applications", ".local/share/systemd",
                ".local/share/dbus-1", ".local/share/user-tmpfiles.d", ".local/share/wireplumber",
                ".local/state/wireplumber", ".local/share/gstreamer-1.0", ".cache/gstreamer-1.0")
# (~/.local/bin and ~/.local/lib stay writable in the box, by decision: the person's own tools install and update
# themselves there, and nothing of the session runs from them: its PATH is /usr/bin (/etc/profile), OSYR's python
# starts with -I, and the files that could change the PATH are read-only above. The assistant still asks: LOGIN.)
# (foot, mako and swaylock are started with the image's own file, -c: nothing reads those three today, so they are
# read-only in the box all the same, but the assistant may write there without a question)
LOGIN = LOGIN + tuple(p for p in SESSION_FILES + SESSION_DIRS
                      if p not in LOGIN and p not in (".config/foot", ".config/mako", ".config/swaylock"))

# --- SYSTEM -------------------------------------------------------------------------------
SYSTEM = re.compile(
    r"^/etc/(sudoers(\.d(/.*)?)?|shadow-?|gshadow-?|passwd-?|group-?|fstab|crypttab|machine-id"
    r"|osyr/update-signers|osyr/update-revoked|osyr/testing|osyr/update\.conf|pam\.d(/.*)?|security(/.*)?|ld\.so\.(conf|preload).*)$"
    r"|^/(boot|efi)(/.*)?$|^/var/lib/osyr(/.*)?$")


# The first line of a private key: OpenSSH, PEM (RSA, EC, encrypted or not), PGP
PRIVATE_KEY_HEAD = re.compile(rb"(?:\xef\xbb\xbf)?\s*-----BEGIN [A-Z0-9 ]*PRIVATE KEY[A-Z0-9 ]*-----")


def private_key_text(data):
    """Does this file's beginning (bytes) say it is a private key?"""
    return bool(PRIVATE_KEY_HEAD.match(data[:512]))


def holds_private_key(path):
    """Is this a plain file that begins as a private key, wherever it is? (A file that cannot be read says nothing:
    whoever goes on to read it gets the same error.)"""
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
            return stat.S_ISREG(os.fstat(f.fileno()).st_mode) and private_key_text(f.read(512))
    except OSError:
        return False


def under(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def hidden(path):
    """Is this absolute path a hidden place? "keys" (passwords and keys), "own" (what
    OSYR keeps for itself), "app" (what an application keeps in the user's folder) or None."""
    if SECRET.search(path) or (SECRET_DIRS.search(path) and not OPEN.search(path)):
        return "keys"
    if OWN.search(path):
        return None if OPEN_OWN.search(path) else "own"
    if any(under(path, os.path.join(runtime_dir(), d)) for d in HIDDEN_RUNTIME):
        return "own"
    if APP_AREA.search(path):
        return "app"
    return None


def mentions_hidden(text):
    """Does this text (a command that cannot be analysed) name a hidden place?"""
    return bool(SECRET.search(text) or SECRET_DIRS.search(text) or OWN.search(text) or APP_AREA.search(text))


def login(path, home):
    """Is this absolute path one of the places read at login?"""
    return any(under(path, os.path.join(home, d)) for d in LOGIN)


def system(path):
    return bool(SYSTEM.search(path))


def hidden_inside(folder, home, root=False):
    """The first hidden place under this folder (an absolute path), for a program that is
    going to walk it; None when it holds none. root: the program runs as administrator."""
    if re.match(r"^/proc/[^/]+$", folder):
        return folder + "/environ"
    places = [os.path.join(home, d) for d in HIDDEN_DIRS + HIDDEN_FILES + (".mozilla/firefox", ".cache/mozilla")]
    places += [os.path.join(runtime_dir(), d) for d in HIDDEN_RUNTIME]
    places += HIDDEN_SYSTEM + (HIDDEN_SYSTEM_ROOT if root else ())
    return next((p for p in places if under(p, folder)), None)


def login_note(paths, home):
    """The line the person sees above the question when a command writes to a LOGIN place.
    (This is the one place for that warning; its wording is still to be decided.)"""
    short = ", ".join("~" + p[len(home):] if under(p, home) else p for p in paths)
    return f"This changes {short}, which runs or is read every time you log in"
