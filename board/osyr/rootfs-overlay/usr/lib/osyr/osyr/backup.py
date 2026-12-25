"""osyr backup — encrypted, incremental backups of the whole home folder (docs/BACKUP-PLAN.md).

  osyr backup now <disk|folder> [--wait]      a new snapshot on a USB or external disk (or a folder)
  osyr backup list [<disk>]                   the snapshots there
  osyr backup files <disk> [words]            what a snapshot holds (paths)
  osyr backup status                          a job in progress, the last results
  osyr backup verify <disk> [--snapshot ID]   read every piece back and check it
  osyr backup restore <disk> [--only PATH...] [--snapshot ID] [--to DIR]    asks first; deletes nothing
  osyr backup forget <disk> <snapshot>        delete one old snapshot (asks)
  osyr backup schedule <disk> --at HH:MM [--days ...]   every day/week (osyr schedule; asks)
  osyr backup key show | key enter            the recovery phrase: the person's own, in a terminal

Everything is sealed with AES-256-GCM under keys derived from a 256-bit secret (symmetric only: nothing for a
quantum computer to break). The secret is the recovery phrase. now, verify and restore run in the background and
end with a notice, unless --wait.
"""
import argparse
import errno
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
import zlib

from . import ownfolders
from . import disk, trace
from .result import REPORT, Result, fail

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local/state"), "osyr")
STATE = os.path.join(STATE_DIR, "backup.json")
CACHE_DIR = os.path.join(STATE_DIR, "backup")
KEY_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "osyr", "backup")
KEY_FILE = os.path.join(KEY_DIR, "key.json")
ASIDE = os.path.join(HOME, ".local/share/osyr/backup-aside")
TOP = "OSYR-backup"
FORMAT = 1
PIECE = 4 << 20          # a file is cut in pieces of this size
PACK = 32 << 20          # pieces are written in packs of about this size
# Never in a backup (paths from the top of the home; a folder covers what is inside it): docs/BACKUP-PLAN.md 1
NEVER = (".cache", ".local/share/Trash", ".local/share/containers", ".config/osyr/backup",
         ".local/state/osyr/backup", ".local/state/osyr/backup.json", ".local/share/osyr/sync",
         # the windows of the last session (osyr/restore.py): of this computer and of now
         ".local/state/osyr/session.json", ".local/state/osyr/session.json.prev", ".local/state/osyr/session.json.tmp",
         ".local/state/osyr/session.restoring", ".local/state/osyr/session.missing.json",
         ".local/share/osyr/docsearch.db", ".local/share/osyr/docsearch.lock")
MODEL_EXT = (".gguf", ".ggml", ".safetensors")
# Caches of programs, left out only inside hidden folders (a person's own folder called "cache" is kept)
CACHE_NAMES = {"Cache", "cache", "GPUCache", "CacheStorage", "Code Cache", "WebKitCache", "ShaderCache",
               "__pycache__"}
PACKED = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".mp3", ".ogg", ".opus", ".m4a", ".flac", ".mp4",
          ".mkv", ".webm", ".mov", ".avi", ".zip", ".gz", ".xz", ".bz2", ".zst", ".7z", ".rar", ".odt", ".ods",
          ".odp", ".docx", ".xlsx", ".pptx", ".epub", ".jar", ".age", ".kdbx", ".pdf"}
SNAP_RE = re.compile(r"\d{4}-\d\d-\d\d_\d{6}-[0-9a-f]{4}$")
HEX32 = re.compile(r"[0-9a-f]{32}$")
B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # Crockford: no I, L, O, U
IN_BACKGROUND = "It runs in the background and shows a notice when it finishes. Progress: osyr backup status"


class Bad(Exception):
    def __init__(self, code, hint=None, data=None):
        super().__init__(code)
        self.code, self.hint, self.data = code, hint, data or {}


# --- What the person reads, in seven languages -----------------------------------------------------------------

TEXTS = {
    "en": {"damaged": "{n} files could not be brought back (damaged in the backup); what this computer has of them was left as it was: {files}.",
           "done": "Backup finished", "failed": "Backup failed", "rdone": "Restore finished",
           "rfailed": "Restore failed", "vdone": "Backup checked", "vfailed": "Backup check failed",
           "saved": "{files} files saved to {disk} ({new} new or changed), encrypted.",
           "eject": " Eject it before unplugging: osyr disk eject {disk}",
           "restored": "{files} files are back from {disk}.", "aside": " Files that were different are kept in {aside}.",
           "checked": "Every piece of the backup of {snap} on {disk} opens.",
           "skipped": "Backup skipped: {disk} is not connected.",
           "ask_restore": "Bring back {files} files from the backup of {date} on {disk}{only}, into {to}? {replace} "
                          "files that are different here will be kept aside in {aside}; nothing is deleted.",
           "ask_forget": "Delete the backup of {date} from {disk}? Files only in it cannot be brought back any more.",
           "phrase": "Write down your backup's recovery phrase now: in a terminal, run 'osyr backup key show'. "
                     "Without it, the backup cannot be opened on another computer."},
    "es": {"damaged": "{n} archivos no se han podido recuperar (dañados en la copia); lo que este ordenador tenía de ellos se ha dejado igual: {files}.",
           "done": "Copia de seguridad terminada", "failed": "La copia de seguridad ha fallado",
           "rdone": "Restauración terminada", "rfailed": "La restauración ha fallado",
           "vdone": "Copia comprobada", "vfailed": "La comprobación de la copia ha fallado",
           "saved": "{files} archivos guardados en {disk} ({new} nuevos o cambiados), cifrados.",
           "eject": " Expúlsalo antes de desenchufarlo: osyr disk eject {disk}",
           "restored": "{files} archivos recuperados de {disk}.",
           "aside": " Los que eran distintos están guardados en {aside}.",
           "checked": "Todas las piezas de la copia del {snap} en {disk} se abren bien.",
           "skipped": "Copia no hecha: {disk} no está conectado.",
           "ask_restore": "¿Recuperar {files} archivos de la copia del {date} en {disk}{only}, en {to}? {replace} "
                          "archivos que aquí son distintos se guardarán aparte en {aside}; no se borra nada.",
           "ask_forget": "¿Borrar la copia del {date} de {disk}? Lo que solo esté en ella ya no se podrá recuperar.",
           "phrase": "Apunta ahora la frase de recuperación de tu copia: en un terminal, 'osyr backup key show'. "
                     "Sin ella, la copia no se puede abrir en otro ordenador."},
    "fr": {"damaged": "{n} fichiers n'ont pas pu être récupérés (abîmés dans la sauvegarde) ; ce que cet ordinateur en avait est resté tel quel : {files}.",
           "done": "Sauvegarde terminée", "failed": "La sauvegarde a échoué", "rdone": "Restauration terminée",
           "rfailed": "La restauration a échoué", "vdone": "Sauvegarde vérifiée",
           "vfailed": "La vérification de la sauvegarde a échoué",
           "saved": "{files} fichiers sauvegardés sur {disk} ({new} nouveaux ou modifiés), chiffrés.",
           "eject": " Éjectez-le avant de le débrancher : osyr disk eject {disk}",
           "restored": "{files} fichiers récupérés de {disk}.",
           "aside": " Les fichiers différents sont gardés dans {aside}.",
           "checked": "Toutes les pièces de la sauvegarde du {snap} sur {disk} s'ouvrent.",
           "skipped": "Sauvegarde non faite : {disk} n'est pas branché.",
           "ask_restore": "Récupérer {files} fichiers de la sauvegarde du {date} sur {disk}{only}, dans {to} ? "
                          "{replace} fichiers différents ici seront mis de côté dans {aside} ; rien n'est supprimé.",
           "ask_forget": "Supprimer la sauvegarde du {date} de {disk} ? Ce qui n'est que dans celle-ci ne pourra "
                         "plus être récupéré.",
           "phrase": "Notez maintenant la phrase de récupération de votre sauvegarde : dans un terminal, "
                     "'osyr backup key show'. Sans elle, la sauvegarde ne s'ouvre pas sur un autre ordinateur."},
    "ca": {"damaged": "{n} fitxers no s'han pogut recuperar (malmesos a la còpia); el que aquest ordinador en tenia s'ha deixat igual: {files}.",
           "done": "Còpia de seguretat acabada", "failed": "La còpia de seguretat ha fallat",
           "rdone": "Restauració acabada", "rfailed": "La restauració ha fallat", "vdone": "Còpia comprovada",
           "vfailed": "La comprovació de la còpia ha fallat",
           "saved": "{files} fitxers desats a {disk} ({new} nous o canviats), xifrats.",
           "eject": " Expulsa'l abans de desendollar-lo: osyr disk eject {disk}",
           "restored": "{files} fitxers recuperats de {disk}.",
           "aside": " Els que eren diferents són a {aside}.",
           "checked": "Totes les peces de la còpia del {snap} a {disk} s'obren bé.",
           "skipped": "Còpia no feta: {disk} no està connectat.",
           "ask_restore": "Recuperar {files} fitxers de la còpia del {date} a {disk}{only}, a {to}? {replace} "
                          "fitxers que aquí són diferents es desaran a part a {aside}; no s'esborra res.",
           "ask_forget": "Esborrar la còpia del {date} de {disk}? El que només sigui en aquesta ja no es podrà "
                         "recuperar.",
           "phrase": "Apunta ara la frase de recuperació de la teva còpia: en un terminal, 'osyr backup key show'. "
                     "Sense ella, la còpia no es pot obrir en un altre ordinador."},
    "de": {"damaged": "{n} Dateien ließen sich nicht zurückholen (in der Sicherung beschädigt); was dieser Computer davon hat, blieb unverändert: {files}.",
           "done": "Sicherung fertig", "failed": "Sicherung fehlgeschlagen", "rdone": "Wiederherstellung fertig",
           "rfailed": "Wiederherstellung fehlgeschlagen", "vdone": "Sicherung geprüft",
           "vfailed": "Prüfung der Sicherung fehlgeschlagen",
           "saved": "{files} Dateien verschlüsselt auf {disk} gesichert ({new} neu oder geändert).",
           "eject": " Vor dem Abziehen auswerfen: osyr disk eject {disk}",
           "restored": "{files} Dateien von {disk} zurückgeholt.",
           "aside": " Abweichende Dateien liegen in {aside}.",
           "checked": "Alle Teile der Sicherung vom {snap} auf {disk} lassen sich öffnen.",
           "skipped": "Keine Sicherung: {disk} ist nicht angeschlossen.",
           "ask_restore": "{files} Dateien aus der Sicherung vom {date} auf {disk}{only} nach {to} zurückholen? "
                          "{replace} hier abweichende Dateien werden in {aside} aufbewahrt; nichts wird gelöscht.",
           "ask_forget": "Die Sicherung vom {date} von {disk} löschen? Was nur in ihr ist, lässt sich dann nicht "
                         "mehr zurückholen.",
           "phrase": "Schreiben Sie jetzt den Wiederherstellungssatz Ihrer Sicherung auf: im Terminal "
                     "'osyr backup key show'. Ohne ihn lässt sich die Sicherung auf keinem anderen Computer öffnen."},
    "it": {"damaged": "{n} file non si sono potuti recuperare (danneggiati nel backup); quello che questo computer ne aveva è rimasto com'era: {files}.",
           "done": "Backup completato", "failed": "Backup non riuscito", "rdone": "Ripristino completato",
           "rfailed": "Ripristino non riuscito", "vdone": "Backup verificato",
           "vfailed": "Verifica del backup non riuscita",
           "saved": "{files} file salvati su {disk} ({new} nuovi o modificati), cifrati.",
           "eject": " Espellilo prima di scollegarlo: osyr disk eject {disk}",
           "restored": "{files} file recuperati da {disk}.",
           "aside": " Quelli diversi sono conservati in {aside}.",
           "checked": "Tutti i pezzi del backup del {snap} su {disk} si aprono.",
           "skipped": "Backup non fatto: {disk} non è collegato.",
           "ask_restore": "Recuperare {files} file dal backup del {date} su {disk}{only}, in {to}? {replace} file "
                          "diversi qui saranno messi da parte in {aside}; non si cancella nulla.",
           "ask_forget": "Cancellare il backup del {date} da {disk}? Ciò che è solo in esso non si potrà più "
                         "recuperare.",
           "phrase": "Annota ora la frase di recupero del tuo backup: in un terminale, 'osyr backup key show'. "
                     "Senza di essa il backup non si apre su un altro computer."},
    "pt": {"damaged": "{n} ficheiros não puderam ser recuperados (danificados na cópia); o que este computador tinha deles ficou igual: {files}.",
           "done": "Cópia de segurança concluída", "failed": "A cópia de segurança falhou",
           "rdone": "Restauro concluído", "rfailed": "O restauro falhou", "vdone": "Cópia verificada",
           "vfailed": "A verificação da cópia falhou",
           "saved": "{files} ficheiros guardados em {disk} ({new} novos ou alterados), cifrados.",
           "eject": " Ejete-o antes de o desligar: osyr disk eject {disk}",
           "restored": "{files} ficheiros recuperados de {disk}.",
           "aside": " Os que eram diferentes estão em {aside}.",
           "checked": "Todas as peças da cópia de {snap} em {disk} abrem bem.",
           "skipped": "Cópia não feita: {disk} não está ligado.",
           "ask_restore": "Recuperar {files} ficheiros da cópia de {date} em {disk}{only}, para {to}? {replace} "
                          "ficheiros que aqui são diferentes ficam guardados à parte em {aside}; nada é apagado.",
           "ask_forget": "Apagar a cópia de {date} de {disk}? O que só estiver nela deixa de poder ser recuperado.",
           "phrase": "Aponte agora a frase de recuperação da sua cópia: num terminal, 'osyr backup key show'. "
                     "Sem ela, a cópia não abre noutro computador."},
}


def lang():
    from . import voice
    code = voice.lang_code()[:2]
    return code if code in TEXTS else "en"


def said(key, lg=None, **kw):
    return (TEXTS.get(lg or lang()) or TEXTS["en"])[key].format(**kw)


# --- The secret and the recovery phrase ---------------------------------------------------------------------

def _check3(secret):
    return hashlib.sha256(b"osyr-backup phrase" + bytes(secret)).digest()[:3]


def phrase_of(secret):
    """56 characters in 14 groups of 4: the 32 bytes and 3 of checksum, Crockford base32."""
    n = int.from_bytes(bytes(secret) + _check3(secret), "big")
    chars = "".join(B32[(n >> (5 * i)) & 31] for i in reversed(range(56)))
    return "-".join(chars[i:i + 4] for i in range(0, 56, 4))


def secret_of(phrase):
    """The 32 bytes of a phrase; Bad if it is not one (a mistyped character is caught by the checksum)."""
    s = re.sub(r"[\s\-_.]", "", str(phrase)).upper().translate(str.maketrans("OIL", "011"))
    if len(s) != 56 or any(c not in B32 for c in s):
        raise Bad("BACKUP_BAD_PHRASE", "The phrase has 56 letters and digits, in 14 groups of 4.")
    n = 0
    for c in s:
        n = (n << 5) | B32.index(c)
    raw = n.to_bytes(35, "big")
    if not hmac.compare_digest(raw[32:], _check3(raw[:32])):
        raise Bad("BACKUP_BAD_PHRASE", "That phrase has a mistake: check each group of 4.")
    return raw[:32]


class Keys:
    """The keys of one secret: data (AES-256-GCM), name (the pieces' ids) and the repository's folder name."""

    def __init__(self, secret):
        from .sync import crypto
        self.crypto = crypto
        self.data = crypto.hkdf(secret, b"osyr-backup data v1")
        self.name = crypto.hkdf(secret, b"osyr-backup id v1")
        self.repo = "osyr-" + crypto.hkdf(secret, b"osyr-backup repo v1", 8).hex()

    def piece_id(self, data):
        return hmac.new(self.name, data, hashlib.sha256).hexdigest()[:32]

    def seal(self, plain, aad):
        return self.crypto.seal(self.data, plain, aad)

    def open(self, blob, aad):
        try:
            return self.crypto.open_sealed(self.data, blob, aad)
        except self.crypto.BadData:
            raise Bad("BACKUP_DAMAGED", "A part of the backup does not open: it was changed or damaged.")


def load_key():
    try:
        with open(KEY_FILE) as f:
            k = json.load(f)
        secret = bytes.fromhex(k["secret"])
        if len(secret) != 32:
            raise ValueError
        return secret, k
    except FileNotFoundError:
        return None, {}
    except (OSError, ValueError, KeyError, TypeError):
        raise Bad("BACKUP_KEY_DAMAGED", "The backup key file is damaged. The user types the recovery phrase in a "
                                        "terminal: osyr backup key enter")


def save_key(secret, shown):
    os.makedirs(KEY_DIR, mode=0o700, exist_ok=True)
    os.chmod(KEY_DIR, 0o700)
    tmp = KEY_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"secret": secret.hex(), "made": time.strftime("%Y-%m-%d %H:%M"), "shown": shown}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, KEY_FILE)


def keys(make=False):
    """(Keys, made_now, phrase_shown)."""
    secret, info = load_key()
    if secret is None:
        if not make:
            raise Bad("BACKUP_NO_KEY", "There is no backup key on this computer. On a new install, the user types "
                                       "the recovery phrase in a terminal: osyr backup key enter (never in the chat).")
        secret = secrets.token_bytes(32)
        save_key(secret, False)
        return Keys(secret), True, False
    return Keys(secret), False, bool(info.get("shown"))


# --- Where the backup goes ------------------------------------------------------------------------------------

def target(where):
    """(path of OSYR-backup, label, fs). A disk by its name (osyr disk list), or an absolute folder."""
    if where.startswith(("/", "~")):
        path = os.path.realpath(os.path.expanduser(where))
        if not os.path.isdir(path):
            raise Bad("BACKUP_NO_FOLDER", "That folder does not exist.", {"folder": where})
        return os.path.join(path, TOP), where, ""
    d = next((d for d in disk.mounted() if d["name"] == where), None)
    if not d:
        raise Bad("DISK_NOT_CONNECTED", "Run: osyr disk list", {"name": where})
    return os.path.join(d["path"], TOP), where, d.get("fs", "")


def write_file(path, data):
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_file(path, cold=False):
    with open(path, "rb") as f:
        if cold:   # from the disk itself, not from what the computer still remembers of it
            try:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            except (OSError, AttributeError):
                pass
        return f.read()


def snap_date(name):
    return f"{name[:10]} {name[11:13]}:{name[13:15]}"


def unpiece(plain):
    return zlib.decompress(plain[1:]) if plain[:1] == b"z" else plain[1:]


class Repo:
    """<top>/osyr-<16 hex>/: repo.json, data/<2>/<pack>, index/<pack>, snapshots/<name>[.sum] (BACKUP-PLAN 3)."""

    def __init__(self, top, k):
        self.k = k
        self.path = os.path.join(top, k.repo)

    def exists(self):
        return os.path.isfile(os.path.join(self.path, "repo.json"))

    def p(self, *parts):
        return os.path.join(self.path, *parts)

    def create(self):
        for d in ("data", "index", "snapshots"):
            os.makedirs(self.p(d), exist_ok=True)
        if not self.exists():
            write_file(self.p("repo.json"), json.dumps(
                {"format": "osyr-backup", "version": FORMAT,
                 "check": self.k.seal(b"osyr-backup", b"check").hex()}).encode())

    def check(self):
        try:
            with open(self.p("repo.json")) as f:
                info = json.load(f)
            if info.get("version", 0) > FORMAT:
                raise Bad("BACKUP_NEWER", "This backup was made by a newer OSYR: update this computer first.")
            self.k.open(bytes.fromhex(info["check"]), b"check")
        except Bad as e:
            if e.code == "BACKUP_DAMAGED":
                raise Bad("BACKUP_WRONG_KEY", "This backup was made with another key.")
            raise
        except (OSError, ValueError, KeyError, TypeError):
            raise Bad("BACKUP_DAMAGED", "The backup's description (repo.json) is damaged.")

    def index(self):
        """{piece id: (pack, offset, length)} of every finished pack."""
        out = {}
        d = self.p("index")
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else ():
            if not HEX32.match(name) or not os.path.exists(self.pack_path(name)):
                continue           # (an index without its pack: those pieces are stored again)
            blob = read_file(os.path.join(d, name))
            for pid, (off, ln) in json.loads(self.k.open(blob, b"index:" + name.encode())).items():
                out[pid] = (name, off, ln)
        return out

    def pack_path(self, name):
        return self.p("data", name[:2], name)

    def snapshots(self):
        d = self.p("snapshots")
        return sorted(n for n in os.listdir(d) if SNAP_RE.match(n)) if os.path.isdir(d) else []

    def summary(self, name):
        try:
            return json.loads(self.k.open(read_file(self.p("snapshots", name + ".sum")), b"sum:" + name.encode()))
        except FileNotFoundError:
            return {}

    def snapshot(self, name, cold=False):
        blob = read_file(self.p("snapshots", name), cold)
        try:
            return json.loads(zlib.decompress(self.k.open(blob, b"snap:" + name.encode())))
        except (zlib.error, ValueError):
            raise Bad("BACKUP_DAMAGED", "The list of files of this backup is damaged.")

    def piece(self, idx, pid):
        if pid not in idx:
            raise Bad("BACKUP_DAMAGED", "A piece of the backup is missing.")
        pack, off, ln = idx[pid]
        with open(self.pack_path(pack), "rb") as f:
            f.seek(off)
            blob = f.read(ln)
        try:
            data = unpiece(self.k.open(blob, b"piece:" + pid.encode()))
        except zlib.error:
            raise Bad("BACKUP_DAMAGED", "A piece of the backup is damaged.")
        if not hmac.compare_digest(self.k.piece_id(data), pid):
            raise Bad("BACKUP_DAMAGED", "A piece of the backup is not what it should be.")
        return data

    def find(self, which):
        """A snapshot by its name, 'latest', or a date prefix ('2026-12-10': the last of that day)."""
        snaps = self.snapshots()
        if not snaps:
            raise Bad("BACKUP_EMPTY", "There is no backup on this disk yet.")
        if not which or which in ("latest", "last", "newest"):
            return snaps[-1]
        w = str(which).strip().replace(" ", "_").replace(":", "")
        hits = [s for s in snaps if s.startswith(w)]
        if not hits:
            raise Bad("BACKUP_NO_SNAPSHOT", "Run: osyr backup list <disk>", {"snapshot": which})
        return hits[-1]


# --- Locks and the background job -------------------------------------------------------------------------------

def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def store_state(state):
    ownfolders.makedirs(STATE_DIR)
    with open(STATE + ".tmp", "w") as f:
        json.dump(state, f, indent=1)
    os.replace(STATE + ".tmp", STATE)


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def running(state=None):
    job = (state if state is not None else load_state()).get("running")
    return job if job and alive(job.get("pid")) else None


class Lock:
    """One writer per repository: <repo>/lock, taken over when its process is gone or it is 12 hours old."""

    def __init__(self, repo):
        self.path = repo.p("lock")

    def __enter__(self):
        me = json.dumps({"host": socket.gethostname(), "pid": os.getpid(), "t": time.time()})
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                with os.fdopen(fd, "w") as f:
                    f.write(me)
                return self
            except FileExistsError:
                try:
                    with open(self.path) as f:
                        old = json.load(f)
                except (OSError, ValueError):
                    old = {}
                stale = (old.get("host") == socket.gethostname() and not alive(old.get("pid"))) or \
                    time.time() - float(old.get("t", 0) or 0) > 12 * 3600
                if not stale:
                    break
                os.unlink(self.path)
        raise Bad("BACKUP_BUSY", "Another backup is writing to this disk now.")

    def __exit__(self, *a):
        try:
            os.unlink(self.path)
        except OSError:
            pass


# --- Making a snapshot ----------------------------------------------------------------------------------------

def left_out(rel, name, is_dir):
    if any(rel == n or rel.startswith(n + "/") for n in NEVER):
        return True
    if not is_dir and name.lower().endswith(MODEL_EXT):
        return True
    return is_dir and name in CACHE_NAMES and rel.startswith(".") and "/" in rel


def walk(home, skip_real=()):
    """(rel, kind, lstat, link) of everything saved, folders before what is in them. Other file systems, the
    target, sockets and devices are not entered; kind 'unreadable' for a folder that cannot be listed."""
    home = os.path.realpath(home)
    if home in skip_real:
        return
    root_dev = os.lstat(home).st_dev
    stack = [""]
    while stack:
        rel = stack.pop()
        full = os.path.join(home, rel) if rel else home
        try:
            names = sorted(os.listdir(full))
        except OSError:
            yield rel, "unreadable", None, None
            continue
        subdirs = []
        for n in names:
            r = f"{rel}/{n}" if rel else n
            p = os.path.join(full, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                if left_out(r, n, True) or st.st_dev != root_dev or os.path.realpath(p) in skip_real:
                    continue
                yield r, "d", st, None
                subdirs.append(r)
            elif stat.S_ISREG(st.st_mode):
                if not left_out(r, n, False) and p not in skip_real:
                    yield r, "f", st, None
            elif stat.S_ISLNK(st.st_mode):
                if not left_out(r, n, False):
                    try:
                        yield r, "l", st, os.readlink(p)
                    except OSError:
                        pass
        stack.extend(reversed(subdirs))


class Writer:
    """Pieces into packs; each pack written with its index when it is full."""

    def __init__(self, repo, idx):
        self.repo, self.idx = repo, idx
        self.buf, self.entries, self.written = [], {}, []
        self.size = self.new_bytes = 0

    def add(self, data, ext):
        pid = self.repo.k.piece_id(data)
        if pid in self.idx or pid in self.entries:
            return pid
        plain = b"r" + data
        if ext not in PACKED and len(data) > 64:
            z = zlib.compress(data, 3)
            if len(z) < len(data) * 0.95:
                plain = b"z" + z
        blob = self.repo.k.seal(plain, b"piece:" + pid.encode())
        self.entries[pid] = (self.size, len(blob))
        self.buf.append(blob)
        self.size += len(blob)
        self.new_bytes += len(data)
        if self.size >= PACK:
            self.flush()
        return pid

    def flush(self):
        if not self.buf:
            return
        name = secrets.token_hex(16)
        os.makedirs(os.path.dirname(self.repo.pack_path(name)), exist_ok=True)
        write_file(self.repo.pack_path(name), b"".join(self.buf))
        write_file(self.repo.p("index", name),
                   self.repo.k.seal(json.dumps(self.entries).encode(), b"index:" + name.encode()))
        for pid, (off, ln) in self.entries.items():
            self.idx[pid] = (name, off, ln)
        self.written.append((name, dict(self.entries)))
        self.buf, self.entries, self.size = [], {}, 0

    def verify(self):
        """Every pack written now, read back from the disk: every piece opens and is what it should be."""
        for name, entries in self.written:
            data = read_file(self.repo.pack_path(name), cold=True)
            for pid, (off, ln) in entries.items():
                try:
                    body = unpiece(self.repo.k.open(data[off:off + ln], b"piece:" + pid.encode()))
                except (Bad, zlib.error):
                    body = None
                if body is None or not hmac.compare_digest(self.repo.k.piece_id(body), pid):
                    raise Bad("BACKUP_VERIFY_FAILED", "What was written to the disk does not read back the same: "
                                                      "the disk may be failing. Try another disk.")


def cache_path(repo):
    return os.path.join(CACHE_DIR, repo.k.repo + ".json")


def make_snapshot(repo, home=HOME, skip_real=()):
    """Writes one snapshot (packs, read back, then the snapshot, read back); returns its summary."""
    repo.create()
    repo.check()
    # the key, this module's state and the target, wherever XDG_* put them
    skip_real = set(skip_real) | {os.path.realpath(KEY_DIR), os.path.realpath(CACHE_DIR), os.path.realpath(STATE),
                                  os.path.realpath(STATE) + ".tmp"}
    with Lock(repo):
        idx = repo.index()
        try:
            with open(cache_path(repo)) as f:
                cache = json.load(f)
        except (OSError, ValueError):
            cache = {}
        new_cache, files, w = {}, [], Writer(repo, idx)
        total = unreadable = reused = 0
        for rel, kind, st, link in walk(home, skip_real):
            if kind == "unreadable":
                unreadable += 1
                continue
            e = {"p": rel, "t": kind, "m": stat.S_IMODE(st.st_mode), "mt": st.st_mtime_ns}
            if kind == "l":
                e["l"] = link
            elif kind == "f":
                e["s"] = st.st_size
                key = [st.st_size, st.st_mtime_ns, st.st_ino]
                old = cache.get(rel)
                if old and old[:3] == key and all(pid in idx for pid in old[3]):
                    e["c"] = old[3]
                    reused += 1
                else:
                    ext = os.path.splitext(rel)[1].lower()
                    pids, bad = [], False
                    try:
                        f = open(os.path.join(home, rel), "rb")
                    except OSError:
                        unreadable += 1      # a file of the home that cannot be read: counted, the rest goes on
                        continue
                    with f:
                        while True:
                            try:
                                data = f.read(PIECE)
                            except OSError:
                                bad = True
                                break
                            if not data and pids:
                                break
                            # (an error writing to the target is not caught here: it fails the backup)
                            pids.append(w.add(data, ext))
                            if len(data) < PIECE:
                                break
                    if bad:
                        unreadable += 1
                        continue
                    e["c"] = pids
                new_cache[rel] = key + [e["c"]]
                total += st.st_size
            files.append(e)
        w.flush()
        w.verify()
        name = time.strftime("%Y-%m-%d_%H%M%S") + "-" + secrets.token_hex(2)
        try:
            from . import version as _v
            ver = _v.installed() or ""
        except Exception:
            ver = ""
        nfiles = sum(1 for f in files if f["t"] == "f")
        body = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "host": socket.gethostname(), "osyr": ver,
                "files": files, "left_out": list(NEVER) + ["*" + x for x in MODEL_EXT]}
        summ = {"time": body["time"], "files": nfiles, "bytes": total, "new_bytes": w.new_bytes,
                "new_files": nfiles - reused, "unreadable": unreadable, "host": body["host"]}
        snap = zlib.compress(json.dumps(body, separators=(",", ":")).encode(), 6)
        write_file(repo.p("snapshots", name), repo.k.seal(snap, b"snap:" + name.encode()))
        write_file(repo.p("snapshots", name + ".sum"), repo.k.seal(json.dumps(summ).encode(), b"sum:" + name.encode()))
        if len(repo.snapshot(name, cold=True)["files"]) != len(files):
            raise Bad("BACKUP_VERIFY_FAILED", "The snapshot does not read back the same: the disk may be failing.")
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cache_path(repo) + ".tmp", "w") as f:
            json.dump(new_cache, f)
        os.replace(cache_path(repo) + ".tmp", cache_path(repo))
        summ["name"] = name
        return summ


def verify_snapshot(repo, name):
    """Every piece of a snapshot read and checked. {snapshot, pieces, files, damaged (paths), damaged_count}."""
    repo.check()
    idx = repo.index()
    snap = repo.snapshot(name, cold=True)
    bad, good, pieces = set(), set(), 0
    for e in snap["files"]:
        for pid in e.get("c", []):
            if pid in good:
                continue
            pieces += 1
            try:
                repo.piece(idx, pid)
                good.add(pid)
            except (Bad, OSError):
                bad.add(e["p"])
                break
    return {"snapshot": name, "pieces": pieces, "files": len(snap["files"]), "damaged": sorted(bad)[:50],
            "damaged_count": len(bad)}


# --- Restoring -------------------------------------------------------------------------------------------------

def clean_rel(p):
    p = str(p).strip()
    if p.startswith("~/"):
        p = p[2:]
    elif p.startswith(HOME + "/"):
        p = p[len(HOME) + 1:]
    return os.path.normpath(p).strip("/")


def selected(files, only):
    """The entries under the paths asked for (a file, or a folder and what it holds); a bare name is looked for
    anywhere ('dentist.md'). Folders above what is asked for come too, so that it has somewhere to go."""
    if not only:
        return files
    want = [clean_rel(o) for o in only]
    out = [e for e in files if any(e["p"] == w or e["p"].startswith(w + "/") for w in want)]
    if not out:
        names = [w for w in want if "/" not in w]
        out = [e for e in files if any(os.path.basename(e["p"]) == n for n in names)]
    if not out:
        return []
    parents = set()
    for e in out:
        parts = e["p"].split("/")[:-1]
        parents.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    chosen = {id(e) for e in out}
    # (in the snapshot's order: a folder comes before what it holds)
    return [e for e in files if id(e) in chosen or (e["t"] == "d" and e["p"] in parents)]


def safe(rel):
    return bool(rel) and not rel.startswith("/") and ".." not in rel.split("/")


def same_file(path, e):
    """None: nothing there; True: the same (size and time for a file); False: something different."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if e["t"] == "f" and stat.S_ISREG(st.st_mode):
        return st.st_size == e["s"] and st.st_mtime_ns == e["mt"]
    if e["t"] == "d":
        return stat.S_ISDIR(st.st_mode)
    if e["t"] == "l" and stat.S_ISLNK(st.st_mode):
        return os.readlink(path) == e["l"]
    return False


def plan_restore(files, to):
    out = {"new": 0, "replace": 0, "same": 0}
    for e in files:
        if e["t"] != "f":
            continue
        s = same_file(os.path.join(to, e["p"]), e)
        out["new" if s is None else "same" if s else "replace"] += 1
    return out


def do_restore(repo, files, to):
    """Writes the entries under 'to'. A file is first written whole under a temporary name; only then is what is
    different there moved aside (never deleted) and the file put in its place. A file with a damaged piece is skipped
    (what is there stays as it was) and named in 'damaged'; the rest goes on."""
    idx = repo.index()
    aside = os.path.join(ASIDE, time.strftime("%Y-%m-%d_%H%M%S"))
    done = moved = 0
    dirs, damaged = [], []

    def put_aside(dest, rel):
        nonlocal moved
        a = os.path.join(aside, rel)
        os.makedirs(os.path.dirname(a), exist_ok=True)
        shutil.move(dest, a)
        moved += 1

    for e in files:
        rel = e["p"]
        if not safe(rel):
            continue
        dest = os.path.join(to, rel)
        s = same_file(dest, e)
        if s:
            if e["t"] == "d":
                dirs.append(e)
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if e["t"] == "d":
            if s is False:
                put_aside(dest, rel)
            os.makedirs(dest, exist_ok=True)
            dirs.append(e)
        elif e["t"] == "l":
            if s is False:
                put_aside(dest, rel)
            os.symlink(e["l"], dest)
        else:
            tmp = dest + ".osyr-restore"
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    for pid in e.get("c", []):
                        f.write(repo.piece(idx, pid))
                os.chmod(tmp, e["m"])
                os.utime(tmp, ns=(e["mt"], e["mt"]))
            except Bad:
                damaged.append(rel)
                _unlink(tmp)
                continue
            except BaseException:
                _unlink(tmp)
                raise
            if s is False:
                put_aside(dest, rel)
            os.replace(tmp, dest)
            done += 1
    for e in reversed(dirs):
        try:
            os.chmod(os.path.join(to, e["p"]), e["m"])
            os.utime(os.path.join(to, e["p"]), ns=(e["mt"], e["mt"]))
        except OSError:
            pass
    return {"restored": done, "kept_aside": moved, "aside": aside if moved else None, "damaged": damaged[:50],
            "damaged_count": len(damaged)}


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# --- Commands ---------------------------------------------------------------------------------------------------

def failed(e):
    return fail(e.code, e.hint, e.data)


def open_repo(where):
    top, label, _ = target(where)
    k, _, _ = keys(make=False)
    repo = Repo(top, k)
    if not repo.exists():
        names = os.listdir(top) if os.path.isdir(top) else []
        hint = f"Make one first: osyr backup now {label}"
        if any(n.startswith("osyr-") for n in names):
            hint = ("The backup on this disk was made with another key: the user types its recovery phrase in a "
                    "terminal (osyr backup key enter), never in the chat.")
        elif names:
            hint = (f"There is only an older, unencrypted copy ({TOP}/{names[0]}) on this disk: its files can be "
                    "copied back with the Files application.")
        raise Bad("BACKUP_NOT_FOUND", hint, {"disk": label})
    repo.check()
    return repo, label


def start_job(kind, job, args):
    """None when started in the background (a notice at the end); with --wait, run here: its Result."""
    state = load_state()
    if running(state):
        return fail("BACKUP_RUNNING", "Run: osyr backup status", state["running"])
    job = dict(job, kind=kind, started=time.strftime("%Y-%m-%d %H:%M"), lang=lang())
    if getattr(args, "wait", False):
        state["running"] = dict(job, pid=os.getpid())
        store_state(state)
        return finish(job)
    lib = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen([sys.executable, "-I", "-c",
                          f"import sys; sys.path.insert(0, {lib!r}); from osyr import backup; backup.worker()",
                          json.dumps(job)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    state["running"] = dict(job, pid=p.pid)
    store_state(state)
    return None


def worker():
    """The background process."""
    from . import procname
    procname.own("osyr-backup")   # (not python3 in ps and pgrep)
    finish(json.loads(sys.argv[1]), notify_end=True)


def finish(job, notify_end=False):
    """Runs the job, records and announces its end; its Result."""
    t0 = time.monotonic()
    lg = job.get("lang") or "en"
    kind = job["kind"]
    ok, detail = False, ""
    try:
        top, label, _ = target(job["where"])
        if kind == "now":
            k, made, shown = keys(make=True)
            s = make_snapshot(Repo(top, k), skip_real=[os.path.realpath(top)])
            body = said("saved", lg, files=s["files"], new=s["new_files"], disk=label) + (
                "" if job["where"].startswith(("/", "~")) else said("eject", lg, disk=label))
            hint = "Tell the user it is saved and encrypted, and to eject the disk before unplugging it."
            if not shown:
                body += " " + said("phrase", lg)
                hint += (" The recovery phrase was never written down: tell the user to run 'osyr backup key show' "
                         "in a terminal themselves (you never see it).")
            res = Result(True, "OK", dict(s, disk=label, key_made=made, phrase_shown=shown), hint, text=body)
            detail = f"files={s['files']} new={s['new_files']} unreadable={s['unreadable']}"
        elif kind == "verify":
            repo, label = open_repo(job["where"])
            name = repo.find(job.get("snapshot"))
            v = verify_snapshot(repo, name)
            if v["damaged_count"]:
                raise Bad("BACKUP_DAMAGED", f"{v['damaged_count']} files of this backup are damaged; the others "
                                            "can be brought back.", v)
            body = said("checked", lg, snap=snap_date(name), disk=label)
            res = Result(True, "OK", dict(v, disk=label), text=body)
            detail = f"pieces={v['pieces']}"
        else:
            repo, label = open_repo(job["where"])
            name = repo.find(job.get("snapshot"))
            r = do_restore(repo, selected(repo.snapshot(name)["files"], job.get("only")), job["to"])
            body = said("restored", lg, files=r["restored"], disk=label)
            if r["aside"]:
                body += said("aside", lg, aside=r["aside"].replace(HOME, "~", 1))
            detail = f"files={r['restored']} aside={r['kept_aside']} damaged={r['damaged_count']}"
            if r["damaged_count"]:
                body += " " + said("damaged", lg, n=r["damaged_count"], files=", ".join(r["damaged"][:5]))
                raise Bad("BACKUP_DAMAGED", body, dict(r, snapshot=name, disk=label))
            res = Result(True, "OK", dict(r, snapshot=name, disk=label), text=body)
        ok = True
    except Bad as e:
        res = fail(e.code, e.hint, e.data)
    except OSError as e:
        if e.errno == errno.ENOSPC:
            res = fail("BACKUP_DISK_FULL", "The disk is full. Tell the user: a bigger disk, or deleting old backups "
                                           "(osyr backup forget) only if the user asks for it.")
        else:
            res = fail("BACKUP_FAILED", f"{type(e).__name__}: {e.strerror or e}")
        detail = trace.crash(e)
    except Exception as e:   # a fault in OSYR: recorded, never swallowed
        res = fail("BACKUP_FAILED", type(e).__name__ + ". " + REPORT)
        detail = trace.crash(e)
    if not ok:
        body = res.hint or res.code
    state = load_state()
    state.pop("running", None)
    key = {"now": "last", "verify": "last_verify", "restore": "last_restore"}[kind]
    state.setdefault(key, {})[job["where"]] = {"date": time.strftime("%Y-%m-%d %H:%M"), "ok": ok, "code": res.code,
                                                "error": "" if ok else body[:200]}
    store_state(state)
    trace.record(f"backup {kind} job", "ok" if ok else "fail", res.code, time.monotonic() - t0, detail)
    if notify_end or job.get("scheduled"):
        names = {"now": ("done", "failed"), "verify": ("vdone", "vfailed"), "restore": ("rdone", "rfailed")}[kind]
        try:
            from . import notify
            notify.send(said(names[0] if ok else names[1], lg), body, urgency="normal" if ok else "critical",
                        timeout_ms=15000 if ok else 0)
        except Exception:
            pass
    return res


def now(args):
    try:
        top, label, fs = target(args.where)
    except Bad as e:
        if getattr(args, "scheduled", False) and e.code == "DISK_NOT_CONNECTED":
            text = said("skipped", disk=args.where)
            try:
                from . import notify
                notify.send(said("failed"), text, timeout_ms=15000)
            except Exception:
                pass
            return Result(True, "SKIPPED", {"disk": args.where}, text=text)
        return failed(e)
    try:   # a wrong key is told now, not in a notice later
        secret, _ = load_key()
        if secret is not None and Repo(top, Keys(secret)).exists():
            Repo(top, Keys(secret)).check()
    except Bad as e:
        return failed(e)
    r = start_job("now", {"where": args.where, "scheduled": bool(getattr(args, "scheduled", False))}, args)
    if r is not None:
        return r
    warn = f" {label} is FAT: a single file over 4 GB cannot be saved on it." if fs == "vfat" else ""
    return Result(True, "OK", {"disk": label, "path": top, "encrypted": True}, IN_BACKGROUND,
                  text=f"Making an encrypted backup of your folder on {label}.{warn}")


def list_(args):
    wheres = [args.where] if args.where else [d["name"] for d in disk.mounted()]
    if not wheres:
        return Result(True, "OK", {"snapshots": []}, "Plug in the disk with the backup, then: osyr backup list <disk>",
                      text="No USB or external disk connected.")
    out, lines = [], []
    for w in wheres:
        try:
            repo, label = open_repo(w)
        except Bad as e:
            if args.where:
                return failed(e)
            continue
        for n in reversed(repo.snapshots()):
            s = repo.summary(n)
            out.append({"disk": label, "snapshot": n, "date": snap_date(n), "files": s.get("files"),
                        "size": disk.human(s.get("bytes", 0)), "new": disk.human(s.get("new_bytes", 0))})
            lines.append(f"{label}  {n}  {snap_date(n)}  {s.get('files')} files, {disk.human(s.get('bytes', 0))}"
                         f" ({disk.human(s.get('new_bytes', 0))} new)")
    if not out:
        return Result(True, "OK", {"snapshots": []}, "Make one: osyr backup now <disk>",
                      text="No backup found on the connected disks.")
    return Result(True, "OK", {"snapshots": out}, "The newest is first.", text="\n".join(lines))


def files(args):
    try:
        repo, label = open_repo(args.where)
        name = repo.find(args.snapshot)
        entries = repo.snapshot(name)["files"]
    except Bad as e:
        return failed(e)
    words = [w.lower() for w in args.words]
    hits = [e for e in entries if e["t"] == "f" and all(w in e["p"].lower() for w in words)]
    if not any(w.startswith(".") for w in words):   # the person's own files first, OSYR's when nothing else
        hits = [e for e in hits if not e["p"].startswith(".")] or hits
    shown = [{"path": "~/" + e["p"], "size": disk.human(e["s"]),
              "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(e["mt"] / 1e9))} for e in hits[:50]]
    text = "\n".join(f"{s['path']}  {s['size']}  {s['date']}" for s in shown) or "Nothing matches."
    return Result(True, "OK", {"snapshot": name, "date": snap_date(name), "files": shown, "count": len(hits)},
                  "To bring one back: osyr backup restore <disk> --only <path>", text=text)


def status(args):
    state = load_state()
    job = running(state)
    lines = []
    if job:
        lines.append(f"{job['kind']} on {job['where']} since {job['started']}.")
    for key, what in (("last", "backup to"), ("last_verify", "check of"), ("last_restore", "restore from")):
        for name, r in sorted(state.get(key, {}).items()):
            lines.append(f"Last {what} {name}: {r['date']}" + ("" if r["ok"] else f" (failed: {r['error']})"))
    hint = None
    try:
        secret, info = load_key()
    except Bad:
        secret, info = None, {}
    if secret is not None and not info.get("shown"):
        lines.append(said("phrase", "en"))
        hint = "The user runs 'osyr backup key show' in a terminal themselves: you never see the phrase."
    if not lines:
        lines.append("No backup yet. Plug in a USB disk and run: osyr backup now <disk> (see osyr disk list)")
    return Result(True, "OK", {"running": job, "last": state.get("last", {}),
                               "last_verify": state.get("last_verify", {}),
                               "last_restore": state.get("last_restore", {}),
                               "phrase_shown": bool(info.get("shown")) if secret is not None else None},
                  hint, text="\n".join(lines))


def verify(args):
    try:
        repo, label = open_repo(args.where)
        name = repo.find(args.snapshot)
    except Bad as e:
        return failed(e)
    r = start_job("verify", {"where": args.where, "snapshot": name}, args)
    if r is not None:
        return r
    return Result(True, "OK", {"disk": label, "snapshot": name}, IN_BACKGROUND,
                  text=f"Checking the backup of {snap_date(name)} on {label}.")


def restore(args):
    from .routine import asked
    try:
        repo, label = open_repo(args.where)
        name = repo.find(args.snapshot)
        entries = selected(repo.snapshot(name)["files"], args.only)
    except Bad as e:
        return failed(e)
    if not entries:
        return fail("BACKUP_NOTHING_MATCHES", "Find its path first: osyr backup files <disk> <words>",
                    {"only": args.only})
    to = os.path.realpath(os.path.expanduser(args.to)) if args.to else HOME
    p = plan_restore(entries, to)
    nfiles = p["new"] + p["replace"]
    if nfiles == 0:
        return Result(True, "OK", dict(p, snapshot=name, restored=0),
                      text="Everything asked for is already here, the same as in the backup.")
    lg = lang()
    only = (" (" + ", ".join(args.only) + ")") if args.only else ""
    question = said("ask_restore", lg, files=nfiles, date=snap_date(name), disk=label, only=only,
                    to=to.replace(HOME, "~", 1), replace=p["replace"], aside="~/" + os.path.relpath(ASIDE, HOME))
    token = hashlib.sha256(f"restore\0{label}\0{name}\0{to}\0{json.dumps(args.only)}".encode()).hexdigest()[:12]
    refusal = asked(args, token, question, dict(p, snapshot=name, disk=label, files=nfiles))
    if refusal:
        return refusal
    r = start_job("restore", {"where": args.where, "snapshot": name, "only": args.only, "to": to}, args)
    if r is not None:
        return r
    return Result(True, "OK", dict(p, disk=label, snapshot=name), IN_BACKGROUND,
                  text=f"Bringing back {nfiles} files from {label}.")


def forget(args):
    from .routine import asked
    try:
        repo, label = open_repo(args.where)
        name = repo.find(args.snapshot)
    except Bad as e:
        return failed(e)
    if len(repo.snapshots()) == 1:
        return fail("BACKUP_LAST_ONE", "That is the only backup on this disk: it is not deleted.")
    token = hashlib.sha256(f"forget\0{label}\0{name}".encode()).hexdigest()[:12]
    refusal = asked(args, token, said("ask_forget", date=snap_date(name), disk=label), {"snapshot": name, "disk": label})
    if refusal:
        return refusal
    try:
        with Lock(repo):
            os.unlink(repo.p("snapshots", name))
            try:
                os.unlink(repo.p("snapshots", name + ".sum"))
            except OSError:
                pass
            freed = prune(repo)
    except Bad as e:
        return failed(e)
    return Result(True, "OK", {"snapshot": name, "freed": disk.human(freed)},
                  text=f"Deleted the backup of {snap_date(name)}; {disk.human(freed)} freed.")


def prune(repo):
    """Packs none of whose pieces any snapshot uses are deleted, with their index. Bytes freed."""
    used = set()
    for n in repo.snapshots():
        for e in repo.snapshot(n)["files"]:
            used.update(e.get("c", []))
    freed = 0
    for name in os.listdir(repo.p("index")):
        if not HEX32.match(name):
            continue
        entries = json.loads(repo.k.open(read_file(repo.p("index", name)), b"index:" + name.encode()))
        if used.intersection(entries):
            continue
        try:
            freed += os.path.getsize(repo.pack_path(name))
            os.unlink(repo.pack_path(name))
        except OSError:
            pass
        os.unlink(repo.p("index", name))
    # (temporary files of a write that failed: under the lock nobody else is writing)
    for base, _, names in os.walk(repo.path):
        for n in names:
            if n.endswith(".tmp"):
                p = os.path.join(base, n)
                try:
                    freed += os.path.getsize(p)
                    os.unlink(p)
                except OSError:
                    pass
    try:
        os.unlink(cache_path(repo))   # (it may name pieces that are gone)
    except OSError:
        pass
    return freed


def schedule(args):
    from . import schedule as sch
    if not re.fullmatch(r"[\w.+-]{1,64}", args.where):
        return fail("BACKUP_BAD_DISK", "Give the disk's name, as osyr disk list shows it.")
    ns = argparse.Namespace(command=["osyr", "backup", "now", args.where, "--wait", "--scheduled"], at=args.at,
                            days=args.days, name=f"backup-{args.where}", confirm=args.confirm, json=args.json)
    return sch.add(ns)


def key(args):
    from . import yesno
    if os.geteuid() == 0:
        return fail("NOT_AS_ROOT", "Run osyr backup key without sudo: the backup's key belongs to your own user.")
    if args.json or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return fail("USER_ONLY", f"Only the user runs this, in a terminal (Super+Return): osyr backup key {args.what}. "
                                 "You never see the phrase.")
    if args.what == "show":
        try:
            secret, _ = load_key()
        except Bad as e:
            return failed(e)
        if secret is None:
            return fail("BACKUP_NO_KEY", "There is no backup key yet: the first backup makes it.")
        print("Your backups' recovery phrase. Write it on paper and keep it somewhere safe, away from this "
              "computer.\nAnyone with it can open your backups; without it, nobody can (not even OSYR).\n")
        print("    " + phrase_of(secret) + "\n")
        try:
            ans = yesno.typed("Have you written it down? [y/N] ")
        except EOFError:
            ans = ""
        print("\033[2J\033[3J\033[H", end="")   # the phrase off the screen and the scrollback
        if yesno.yes(ans):
            save_key(secret, True)
            return Result(True, "OK", {}, text="Done.")
        return Result(True, "OK", {}, text="It will be asked again.")
    try:
        old, _ = load_key()
    except Bad:
        old = None
    import getpass
    try:
        secret = secret_of(getpass.getpass("Recovery phrase (14 groups of 4; it is not shown): "))
    except Bad as e:
        return failed(e)
    except (EOFError, KeyboardInterrupt):
        return fail("CANCELLED", text="Nothing was changed.")
    if old is not None and old != secret:
        try:
            ans = yesno.typed("This computer already has another backup key. Replace it? Backups made with it can then "
                        "only be opened with its own phrase. [y/N] ")
        except EOFError:
            ans = ""
        if not yesno.yes(ans):
            return fail("CANCELLED", text="Nothing was changed.")
    save_key(secret, True)
    return Result(True, "OK", {}, text="Saved. Now: osyr backup list, then osyr backup restore <disk>")


def register(sub):
    p = sub.add_parser("backup", help="encrypted backups of your folder on a USB or external disk")
    s = p.add_subparsers(dest="action", required=True)
    for name, hlp in (("now", "an encrypted backup of your whole folder on this disk (see osyr disk list)"),
                      ("run", argparse.SUPPRESS)):
        r = s.add_parser(name, help=hlp)
        r.add_argument("where", metavar="disk", help="the disk's name, or a folder (absolute path)")
        r.add_argument("--wait", action="store_true", help="here, not in the background")
        r.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
        r.set_defaults(func=now)
    li = s.add_parser("list", help="the backups on a disk (on every connected disk if none is named)")
    li.add_argument("where", metavar="disk", nargs="?")
    li.set_defaults(func=list_)
    f = s.add_parser("files", help="find files in a backup by words of their path")
    f.add_argument("where", metavar="disk")
    f.add_argument("words", nargs="*")
    f.add_argument("--snapshot", help="its name or date (default: the newest)")
    f.set_defaults(func=files)
    s.add_parser("status", help="a backup in progress, and the last ones").set_defaults(func=status)
    v = s.add_parser("verify", help="read a backup back from the disk and check every piece")
    v.add_argument("where", metavar="disk")
    v.add_argument("--snapshot", help="its name or date (default: the newest)")
    v.add_argument("--wait", action="store_true", help=argparse.SUPPRESS)
    v.set_defaults(func=verify)
    b = s.add_parser("restore", help="bring files back from a backup (asks first; deletes nothing)")
    b.add_argument("where", metavar="disk")
    b.add_argument("--only", nargs="+", help="only these files or folders (paths from your folder, or a file name)")
    b.add_argument("--snapshot", help="its name or date (default: the newest)")
    b.add_argument("--to", help="another folder (default: your folder)")
    b.add_argument("--wait", action="store_true", help=argparse.SUPPRESS)
    b.add_argument("--confirm", help=argparse.SUPPRESS)
    b.set_defaults(func=restore)
    fo = s.add_parser("forget", help="delete one old backup from a disk (asks first)")
    fo.add_argument("where", metavar="disk")
    fo.add_argument("snapshot", help="its name or date, as osyr backup list shows it")
    fo.add_argument("--confirm", help=argparse.SUPPRESS)
    fo.set_defaults(func=forget)
    sc = s.add_parser("schedule", help="a backup on this disk at set times (asks first)")
    sc.add_argument("where", metavar="disk")
    sc.add_argument("--at", required=True, help="HH:MM (24 h)")
    sc.add_argument("--days", help="daily (default), weekly (Mondays), or days: mon,tue,fri")
    sc.add_argument("--confirm", help=argparse.SUPPRESS)
    sc.set_defaults(func=schedule)
    k = s.add_parser("key", help="the recovery phrase: show it, or enter it on a new install (in a terminal)")
    k.add_argument("what", choices=["show", "enter"])
    k.set_defaults(func=key)
