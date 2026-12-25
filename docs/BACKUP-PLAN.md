# Encrypted backups — plan (11 Dec 2026)

Status (12 Dec 2026): **built, in v0.57.0 (13 Dec 2026)**: `osyr backup now|list|files|status|verify|restore|forget|schedule|key`, with the independent review's fixes (commit 9df5e88). Not built: backups to the person's space on the server. Not tested yet: a real laptop with a real USB disk.

Approved by the owner on 11 Dec 2026: "back up everything", encrypted, to a USB or external disk, or to the
person's space on the server. This replaces the plain rsync copy of `osyr backup run` (MILESTONE-0, improvement 15),
which had to leave out every key and password because the disk held ordinary files.

## 1. What is saved, and what never is

**Everything in the person's folder (`~`)**, including what the old copy left out because it was not encrypted:
notes (`~/Notes`), the agenda and contacts (`~/Contacts`, the Falken applications' files), documents, pictures,
music, videos, mail (`~/Mail` and the account in `~/.config/osyr/mail`), the conversations and what OSYR remembers
(`~/.local/share/osyr`: chats, memory, routines, reminders), the password vault (`~/.local/share/osyr/passwords`, already
sealed with the master password, so sealed twice), the call identity and contacts' trust (`~/.config/osyr/call`),
SSH and GnuPG keys, the AI provider keys (`~/.config/osyr/ai.json`), settings and shell history.

**Never** (`osyr/backup.py`, `NEVER` and `MODEL_EXT`; listed in each snapshot):

- Model files: `/home/.osyr/models` is outside `~`, and any `*.gguf`, `*.ggml`, `*.safetensors` file inside it
  (gigabytes, downloaded again with `osyr ai local get`).
- `~/.cache`, the trash, the box (`~/.local/share/containers`: programs, installed again with `osyr box install`;
  the list of what was installed is in `~/.local/share/osyr/box`, which is saved), web caches inside the
  applications' folders (folders named `Cache`, `GPUCache`, `CacheStorage`...), the documents' search index
  (rebuilt from the files).
- The backup key itself (`~/.config/osyr/backup`): the phrase opens the backup; a copy of the key inside it is
  useless.
- The sync's device identity (`~/.local/share/osyr/sync`): restored on a second computer it would make two devices
  with one id. After a restore the person joins the sync again (`osyr sync join`).
- The windows of the last session (`~/.local/state/osyr/session.json`, its copy, `session.missing.json` and the marker): of this computer and
  of this moment.
- Other file systems mounted inside `~`, the target folder if it is inside `~`, sockets and devices.

## 2. Encryption — post-quantum like the rest of OSYR

Sync and calls use **AES-256-GCM** for data and **X-Wing (ML-KEM-768 + X25519)** only where a key has to travel to
another device. A backup has no other device to send a key to: the key is the person's, carried on paper. So a
backup uses **only symmetric cryptography**: AES-256-GCM (`osyr/sync/crypto.py`, OpenSSL through ctypes),
HKDF-SHA256 and HMAC-SHA256, all with 256-bit keys. There is no public-key step for a quantum computer to break;
Grover's search halves a 256-bit key to 128 bits of work, the same margin the sync keeps.

- **The secret**: 32 random bytes, made on the first backup. From it (HKDF): the data key, the name key (for
  dedup, below) and the repository's folder name.
- **The recovery phrase**: the same 32 bytes and a 3-byte checksum, written as 56 letters and digits in 14 groups
  of 4 (Crockford base32: no I, L, O or U; a mistyped group is caught by the checksum). It is the secret itself,
  not a password: there is nothing weaker to guess, and nothing about the key is stored on the disk or server.
  Letters and digits, not words: the same for the seven languages.
- **Key handling**: the secret is kept in `~/.config/osyr/backup/key.json` (0600, folder 0700; a zone the assistant
  never reads), so scheduled backups need nobody. `osyr backup key show` prints the phrase, only in a terminal the
  person types into; `osyr backup key enter` takes it on a new install. Both are the person's own commands: the
  chat refuses them (`USER_ONLY`) and the assistant never sees the phrase. Until the phrase was shown once, every
  backup's answer and `osyr backup status` remind the person to write it down.
- **Lost phrase and lost computer** = the backup cannot be opened by anyone. Said plainly when the key is made.
- What the disk or server can still see: the number and sizes of the packs, the snapshots' dates (in their names),
  and when they change. It can delete or roll back whole snapshots, never change or read one (every piece is
  authenticated and bound to its name).

## 3. Format: incremental, deduplicated

`<disk>/OSYR-backup/osyr-<16 hex>/` (the name comes from the key, so a new install finds its backup from the phrase):

- `repo.json`: the format version and a sealed check value (a wrong key is told apart from a damaged disk).
- `data/<2 hex>/<32 hex>`: packs of up to 32 MiB, each the concatenation of sealed chunks.
- `index/<32 hex>`: per pack, sealed: where each chunk is in it.
- `snapshots/<date>_<time>-<4 hex>` and `.sum`: sealed, compressed: every file's path, kind, mode, time, size and
  chunk list; the `.sum` has only the totals, for `list`.

Files are cut in pieces of 4 MiB; a piece's id is HMAC(name key, content), so the disk never learns a file's hash.
A piece already in the repository is not stored again: the second backup stores only what changed, and two
copies of one photo take the room of one. A local cache (`~/.local/state/osyr/backup/`) of each file's size, time
and pieces avoids reading unchanged files at all. Pieces are compressed (zlib) unless already compressed
(photos, videos, archives). Packs and snapshots are written to a temporary name, flushed and renamed: an
interrupted backup leaves no half snapshot, and its finished packs are reused by the next one. One writer at a
time (`lock` in the repository).

## 4. Verify after write, and `verify`

After each backup, every pack written by it is read back from the disk (the page cache dropped first with
`posix_fadvise`), every piece opened and its id checked; then the snapshot is read back. Only then is the backup
reported as done. `osyr backup verify <disk>` reads every piece of a snapshot (all of them, also the ones written by
earlier backups) and reports any that does not open.

## 5. Restore, also to a new install

`osyr backup restore <disk> [--only <path>...] [--snapshot <id|date>] [--to <folder>]`. On a new install: `osyr backup
key enter` (the phrase), then `restore`. A file that is identical is skipped; one that is different on the computer
is moved aside first, to `~/.local/share/osyr/backup-aside/<date>/` (nothing is lost or deleted); then the saved
one is written (to a temporary name, renamed), with its mode and time. `osyr backup files <disk> [words]` finds
what a snapshot holds ("bring back the note about the dentist").

## 6. Schedule

`osyr backup schedule <disk> --at HH:MM [--days daily|weekly|mon,thu]` sets up `osyr backup now <disk> --wait
--scheduled` with `osyr schedule` (a systemd user timer; asked like every schedule). If the disk is not plugged in
at that time, a notice says so and nothing fails. (Routines are not used: they run the assistant, which only
reads; a backup needs no model.)

## 7. The assistant's permissions

- `backup status`, `list`, `files`: read only, never asked.
- `backup now`, `verify`: asked like any command (an "always" is allowed): the person's request starts a backup.
- `backup restore`: always its own question with what will happen (snapshot, number of files, how many replaced
  and kept aside), never an "always".
- `backup forget <disk> <snapshot>`: deleting an old backup is only done with its own question, never "always",
  and the assistant never proposes it on its own (the hint says so); a full disk ends with `BACKUP_DISK_FULL` and
  the advice to ask the person.
- `backup key ...`: the person's own, in a terminal. Refused in the chat.

## 8. The server (osyr-sync space): plan only

The sync server stores items of up to 64 MiB under 32-hex names, and every device reads every item in the change
list. Backup packs put there would be downloaded by each device at its next sync, and 2 GB of quota would not hold
a folder with mail and photos. So backups to ccmai.org need a change on the server: a separate store per space
(`/v1/backup/<name>`: put, get, list, delete; not in the change list), its own quota, and the same format as the
disk (the backup code only needs "put file, get file, list, delete" from its target). That is a change to a public
service, which the owner decides; until then backups go to a disk or a folder.

## 9. Pieces

1. `osyr/backup.py`: format, `now|list|files|status|verify|restore|forget|schedule|key show|key enter`
   (`run` stays as another name for `now`). Every command and the background job leave their line in
   `tools.log`.
2. osyr-chat: the command list, `READ_ONLY`, `UNASKED` (restore, forget, schedule: their own question),
   `NO_ALWAYS`, `USER_ONLY` for `key`.
3. Help (`help.md`), `tests/backup_cases.py` (format, tampering, wrong key, dedup, a full restore round trip in a
   temporary home), the vm check, bench families (now, restore one file, list, schedule, the phrase; es and en
   trained, fr, ca, de, it and pt measure-only) and the bench's `backup <label> ...` checks.
