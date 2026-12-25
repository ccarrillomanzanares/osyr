---
id: people-and-homes
title: People, encrypted homes and recovery
short: People & homes
summary: How one computer serves several people: accounts and administrators, a home folder encrypted with each person's own key, how the login opens it, the recovery phrase, and how both system slots keep the same people.
order: 50
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root
  - package/osyr-pam-home/
  - board/osyr/rootfs-overlay/etc/pam.d/osyr-recover
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service
  - board/osyr/rootfs-overlay/usr/bin/passwd
  - board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey
  - board/osyr/rootfs-overlay/etc/subuid
  - board/osyr/rootfs-overlay/etc/subgid
  - board/osyr/users.txt
commands: [people]
commit: acf38471
---

## Why this piece exists {#why}

Until version 0.60, OSYR had one account, called `osyr`, and everything was written for it. A household often
shares one computer, so since v0.60.0 an installed OSYR can have several **people**. Each one has a name, a password
and a home folder that the others cannot read.

Two ideas shape the code:

- **A home opens only with its person's password.** The files in `/home/<name>` are encrypted with a key that is
  stored only in a sealed form. The login password unseals it. Nobody else has a copy, not even an administrator.
- **The assistant never manages people.** Adding a person, removing one or resetting a password is done by a person,
  in a terminal, with an administrator's password. The assistant may only list who uses the computer.

The USB stick does not change: it still has one person, `osyr`, a plain (not encrypted) home and an automatic login.
Several people need OSYR installed on a disk ([[install-and-first-start]]).

## People and administrators {#roles}

A **person** is an ordinary Linux account that is a member of the group `osyr-people`, with a user number (uid)
between 1000 and 59999 and a home of mode 0700 (only its owner may enter). An **administrator** is a person who is
also in the group `wheel`. These rules are written once, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}}
(`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), and every other program reads them from there. The function
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}} lists the people straight from
`/etc/passwd` and `/etc/group`; it never looks inside a home. The group's fixed number is in
{{file:board/osyr/users.txt}}.

Only an administrator can add or remove people, update the system and change the models. There is always at least one
administrator: removing or demoting the last one is refused.

The command for all this is `osyr people`, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}}:

| Command | Who | What it does |
| --- | --- | --- |
| `osyr people list` | everyone, the assistant too | names and who administers; nothing else |
| `osyr people add NAME [--admin]` | an administrator, in a terminal | a new person with an encrypted home |
| `osyr people remove NAME` | an administrator | asks each time: keep the encrypted home aside, or delete it |
| `osyr people admin NAME on\|off` | an administrator | makes a person an administrator or not |
| `osyr people password NAME` | an administrator | a reset for someone who lost both password and phrase (their old files stay locked) |
| `osyr people recovery` | the person | a new recovery phrase for yourself |

### Two halves: the front end and the root helper {#root-helper}

`osyr people` itself runs as the person who typed it. For every change it starts the root helper
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} through `sudo`, and `sudo` asks the
administrator's **own** password (there is deliberately no rule that skips it). The helper's code lives in the same
file, `people.py` (`root_main`, `root_add`, `root_remove`...), so the installer and the command run the very same
steps.

:::why
A root helper called with `sudo` keeps the dangerous part small and checked: it is the only code that runs
`useradd` and `userdel`, it checks every name with
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (lowercase, not a system name, not
starting with a dot), and secrets reach other programs only on their standard input, never on a command line where
other programs could see them. The helper also makes itself "not dumpable" (`undumpable` in `osyr-people-root`), so
no other program can read its memory while a password is in it.
:::

The assistant cannot reach any of this. `osyr-chat` refuses every `osyr people` command except `list` before it
runs (look for `words[:1] == ["people"]` in {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}), and tells the
model to give the person the command to type instead. See [[guards]] for the general rule.

## Two layers of encryption {#two-layers}

An installed disk with encryption has two locks, one inside the other:

1. **The `/home` volume** ([[glossary#luks|LUKS2]], made by `osyr-install`). Everyone who starts the computer types its start-up
   passphrase. It protects what belongs to the machine: wifi keys, Bluetooth pairings, the system journal, the
   model's saved prompts (kept only on a computer with one person, named for that person's number: `prefix-u<uid>-...` and, in v0.72.0, `head-u<uid>-...`, see `slot_file_ok` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} and [[model-server#saved-prompts]]), and the people's sealed keys. It is the household's lock, not a person's.
2. **Each person's home**, `/home/<name>`. It is a folder encrypted by the Linux kernel itself (*[[glossary#fscrypt|fscrypt]]*, policy
   version 2: AES-256-XTS for the contents, AES-256-CTS for file names) with its own random 64-byte key. Without
   that key, the files and even their names are unreadable, to another person, to an administrator while the person
   is logged out, or to someone who has the [[glossary#start-up-passphrase|start-up passphrase]] and boots another system.

This chapter is about the second layer. The first is in [[install-and-first-start]].

## The key file {#key-file}

The home's key is never stored as it is. It is kept in a **key file**, one per person, in
`/home/.osyr-state/homekeys/` (folder of root, mode 0700; files 0600). That folder is on the encrypted `/home`
volume, so both system slots see the same [[glossary#key-file|key files]] ([[boot-and-slots]]).

A key file is a small JSON document (`validate_keyfile` in `multiuser.py` checks its exact shape). It holds the
person's uid, name and home, a random home id (which is also the file's name), the kernel's identifier of the key
(`key_id`), and a list of **protectors**. A [[glossary#protector|protector]] is the home's key sealed with one secret:

- a `password` protector, sealed with the login password;
- a `recovery` protector, sealed with the person's [[glossary#recovery-phrase|recovery phrase]].

To seal, the helper turns the secret into a 32-byte wrapping key with **argon2id** (a deliberately slow function,
so that guessing passwords offline costs time and memory), then encrypts the home key with **ChaCha20-Poly1305**.
The parameters are constants in `multiuser.py`: `KDF_T = 2`, `KDF_M_KIB = 327680` (320 MiB of memory), `KDF_P = 1`,
measured at about 2 seconds per try on the slowest test laptop. A key file below the floors in `FLOORS` is refused as
too weak (`PARAMS_TOO_WEAK`).

Every seal also authenticates a label, built by {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}}
from the version, uid, name, home id, key id, kind and [[glossary#argon2id|argon2id]] parameters. A protector copied into another person's
file, turned into another kind, or given weaker parameters therefore fails to open.

:::note
Writing a key file is atomic (`write_keyfile` in `homekey.py`): a temporary file, `fsync`, rename, then `fsync` of
the folder, all under a lock (`flock` on `homekeys/.lock`). A power cut leaves either the old file or the new one,
never half of each.
:::

## osyr-homekey: the only program that touches keys {#helper}

All key work is done by one root program, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, whose code
is {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}. Its commands are listed in its own header:
`create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` and `status`.

Its rules, from the top of `homekey.py`:

- it hardens itself first (`harden()`: no core dump, not dumpable), before it reads any secret;
- secrets come only on standard input, one per line, and a new recovery phrase goes out only on file descriptor 3;
  they are kept in `bytearray` buffers and wiped after use;
- the key goes to the kernel by an `ioctl` call from this very process (`Kernel.add_key`), so no other program ever
  sees it;
- the person it works for comes from the [[glossary#pam|PAM]] environment (`PAM_USER`) or, through `sudo`, from `SUDO_UID`, never from
  a name on the command line for those commands;
- it answers with one JSON line, `{"ok": ..., "code": ...}`, like the `osyr` command does ([[osyr-cli]]).

Everything that touches the system goes through one class, `System`, so the tests can replace the kernel and the
programs with stand-ins (`tests/doubles/fscrypt_fake.py`) and run all of it without root.

### Making a home {#create}

`osyr people add` asks the new password twice and checks it (`password_problem` in `people.py`: at least 12
characters, not the user name, not a common or factory password, the rule in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Then `create_account`:

1. runs `useradd -M` (no home yet) with a user number never given before (`next_uid`) and the groups
   `osyr-people` and, for an administrator, `wheel`. The account cannot log in yet;
2. calls `osyr-homekey create`, whose `make_home` makes the empty folder, creates a random key, adds it to the
   kernel, sets the encryption policy on the empty folder, writes the key file with both protectors, copies
   `/etc/skel` into the home **while the key is loaded**, removes the key again, and only then gives the folder to
   the person (no process of that uid can get in while the key is loaded) and sets the password with `chpasswd` (on
   its standard input). `osyr people add` calls it as
   `osyr-homekey create NAME --must-change` (`create_account(..., must_change=True)` in `_add`), so the key file is
   marked `must_change`: the password is the administrator's, not the person's (see "Passwords" below). The
   installer's first person typed their own password, so the installer leaves the flag off;
3. sets the password once more through `chpasswd` and clears every password-ageing field with `chage`, because a
   forced change in OSYR is only ever the key file's `must_change`, never the shadow file's expiry.

The recovery phrase is shown once in the terminal (14 groups of 4 characters, `phrase_of` in `multiuser.py`), and
the administrator must type two of its groups back (`confirm_phrase`). If that fails, everything is undone
(`undo_create`): no account without a working home and a written-down phrase is ever left behind. For `add` and for
a reset, `confirm_phrase(..., temporary=True)` says the phrase is **temporary**: the administrator gives it to the
person with the password, and both stop opening the home at the person's first login, which makes a phrase of their
own (see "Passwords" below).

## Opening the home at login {#login-open}

The login programs (the graphical login screen and the text `login`) use PAM, the standard Linux library that runs a
list of checks, the *stack*, written in `/etc/pam.d/greetd` and `/etc/pam.d/login`. OSYR adds its own small PAM
module, `pam_osyr_home.so`, written in C in {{file:package/osyr-pam-home/src/pam_osyr_home.c}}. It holds no
cryptography: it only keeps the password for a moment and runs `osyr-homekey`.

| PAM step | Line | What happens |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | after the password was accepted, a copy is kept in memory (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check`: is the key file there and valid? A missing, damaged or too weak key file still lets the login through: the session then opens locked and says so |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` gets the password on its standard input; the copy is wiped |
| end of session | (the same line) | `osyr-homekey close`: if this was the person's last session, it ends their programs and removes the key ([[people-and-homes#sweep]]) |

`cmd_open` in `homekey.py` checks the account again (not locked or expired in `/etc/shadow`), unseals the key with
the password, checks that the key's identifier is the one in the key file **and** the one the home's own policy
names (`give_key`), and only then gives it to the kernel. The whole sequence, step by step, is the journey
[[when-you-log-in]].

If the home cannot be opened (a missing key file, a mismatch), the login still succeeds, but the module puts
`OSYR_HOME_LOCKED=1` in the session's environment. `osyr-session` then shows "your home could not be opened" and
offers to log out, and never runs anything from the locked home ([[login-and-session]]).

:::why
The home opens in the `session` step, not in `auth`, so it opens only for a login that PAM fully accepted: the
account checks (`account`) come first. Doing it in that order means nothing must be repaired afterwards. And the
module itself stays small and free of crypto; all the delicate code is in one Python helper with native tests.
:::

### Locking homes again {#sweep}

`close` runs when a session ends, called by the PAM module inside the login program that is ending, and locks the home
there and then, unless the person has another session open. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} decides
that from logind's files in `/run/systemd/sessions`. Three kinds of session do not count:

- one that logind already marks as closing;
- the session of the person's own service manager (`systemd --user`; the classes in `NOT_THE_PERSON`), which stays
  "active" about 10 seconds after the last logout;
- for `close`, the very session being closed. logind's file still says "active" until the login program ends, so
  `close` recognises it by its leader: the process that called the helper.

Every other class of session, an unknown one included, keeps the home open. Until v0.74.0 the last two did count, so
`close` left the home open, and only the next minute's sweep locked it.

As a second line of defence, `osyr-homekey sweep` removes the key of every person who has **no** logind session. It
runs every minute ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), and `osyr-getty` runs it each
time the login screen appears.

Before a key is removed the person's remaining programs are ended, because the kernel cannot fully forget a key while
files are open with it. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}} does it in two steps (new in v0.75.0): first SIGTERM,
the signal that asks a program to finish, then, after at most 5 seconds (`KILL_GRACE`, one limit for the whole run,
however many people a sweep locks), SIGKILL for whatever is left. It goes on as soon as they have all ended. If the
person logs in again during that wait, `close` and `sweep` kill nothing more and leave the home open. When the key is
still in use after that, `lock_key` waits 2 seconds and tries once more, this time with SIGKILL at once; if that fails
too the answer is `BUSY`, and the next sweep tries again.

:::why
`close` does not ask logind to end the person's sessions (`loginctl terminate-user`): the helper and the login program
run inside the session being closed, and systemd ended them with it before the key was removed. Only the commands
`lock` and `reset`, which are run from outside, ask logind first, and they give it at most 10 seconds (`LOGINCTL_WAIT`).
:::

At every start, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} removes any
"linger" setting of a person (lingering would keep their programs running after logout, and so their home open).

## Passwords {#passwords}

A person's password is now also the key to their files. So it can change only through `osyr-homekey`, which keeps
the key file and the account in step:

- `passwd` is OSYR's own small program ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), not the usual setuid one.
  It calls `sudo osyr-homekey passwd`; the rule in {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}}
  lets every person run exactly that without a password (and `recovery` and `status`, also only for themselves), and
  the helper checks the old password itself.
- The PAM stacks deny every other way to change a person's password (`pam_deny.so` for members of `osyr-people`).
- `change_password` adds the new protector first, then runs `chpasswd`, then drops the old protector. A crash between
  any two steps leaves a password that still opens the home; the next login tidies up (`heal`).
- Wrong old passwords are counted per person and per command (`tries_allowed`): 5 in 15 minutes, then one try a
  minute (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` in `multiuser.py`).

### The first login after an administrator chose the password {#must-change}

When an administrator chooses a person's password, the key file carries `must_change`: for a person added with
`osyr people add`, and after a reset with `osyr people password` (`cmd_reset` makes the new home with
`must_change=True`). The administrator has then seen both the password and the recovery phrase, so at the next login
the person gets both of their own, before the desktop starts (`forced_change_main` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}}; on a text console the same steps, see
[[login-and-session]]). `cmd_passwd` in `homekey.py`, while `must_change` is set:

1. refuses the same password again (`SAME_PASSWORD`, compared with `hmac.compare_digest`; nothing changes);
2. makes a new recovery secret (`new_phrase_secret`) and seals it **before** anything is written;
3. calls `change_password` with that secret: its last key-file write drops the old password protector, puts the new
   recovery protector in place of the old one **and** clears `must_change`, all in one atomic write. So there is never
   a cleared flag with the administrator's phrase still in force;
4. gives the new phrase once: on file descriptor 3, or, through `sudo` (which closes descriptor 3), as `"phrase"` in
   its JSON answer.

The caller then shows the phrase and asks two groups back (`own_phrase_step` in `people.py`, with
`show_new_phrase`: up to five rounds). Before calling the helper, the caller writes a reminder file in the person's
own home, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), and removes it only once the phrase was
typed back (`phrase_done`). If the phrase was never seen (a power cut, Ctrl+D), the next login finds the reminder and
makes another one with `osyr-homekey recovery` (`phrase_due_main` in `login.py`); this never ends the session. The
reminder is only a reminder, not a lock: the administrator's phrase already stopped working in step 3. What changes
are the protectors that wrap the home's key, not the key itself (see [[people-and-homes#limits]]).

The same first change can also happen in `passwd` (it asks `osyr-homekey status` whether `must_change` is set,
`first_change`; only the caller's own row counts, because an administrator's `status` lists everybody) and in `osyr-firstboot` ([[install-and-first-start]]). The installer's first person chose their own
password, so they are not asked again.

## Recovery {#recovery}

- **Forgotten password, phrase at hand.** The login screen's last choice, "Forgot your password?", ends the screen
  and `osyr-getty` runs a text console (`recover_console` in `login.py`). It asks the name, the phrase and a new
  password, and `osyr-homekey recover` (`cmd_recover`) unseals the key with the phrase and changes the password as
  above, but it keeps `must_change` as it was (`clear=False`): the phrase used may be the one an administrator saw, so
  the first-login change still comes. Its PAM service, {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, is narrow on purpose: it
  authenticates nobody and only asks whether the account may be recovered. See
  [[when-you-forget-your-password]].
- **A new phrase.** `osyr people recovery` asks your password and replaces your recovery protector (`cmd_recovery`):
  the old phrase stops working. Once it is typed back it also removes a `phrase-due` reminder.
- **Neither password nor phrase.** An administrator runs `osyr people password NAME`. `cmd_reset` moves the old home
  **and its key file together** to `/home/.osyr-removed/<name>-<date>-<time>` (still openable if the phrase turns up) and
  makes a new, empty home. There is no administrator copy of anyone's key: that would defeat the point.

`osyr people remove` asks each time whether to keep the home: kept homes go to the same `/home/.osyr-removed/`
folder with their key file beside them (`_remove_files` in `people.py`).

## Both system slots know the same people {#both-slots}

OSYR has two system slots, A and B ([[boot-and-slots]]). The accounts (`/etc/passwd`, `/etc/shadow`, `/etc/group`,
`/etc/subuid`, `/etc/subgid`) live inside each slot, but the homes and key files are shared. If a person were added
on A and the computer later started B, B would not know them, or would still accept an old password.

So every account change is **written down before it is made** (`accounts_changing` in `people.py`, a note in
`/home/.osyr-accounts/pending`), then carried to the other slot (`accounts_carry`). If the power goes in between, the
next start finds the note: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} runs
`osyr update image accounts` before any login and merges the accounts (`merge_accounts` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). The merge rules (who keeps administration when both
sides changed, which password wins) are long and precise; they are in `docs/MULTIUSER-PLAN.md`, section 2.3.5, and in
[[updates]].

## What this protects, and what it does not {#limits}

A person's files are safe from anyone who holds the computer while that person is **logged out**, with or without the
start-up passphrase. They are **not** safe from an administrator while the person is logged in (root can read an
open home), nor from an administrator who changes the system to capture the password at the next login. Suspend keeps
the keys in memory. Until a person added or reset by an administrator has logged in once, the password and the
phrase the administrator saw still open that home. The first change replaces the password and phrase that unwrap the
home's key, not the key itself: an administrator who copied the key file (or the unwrapped key: they knew the password
and are root) before that first login can still open the home afterwards, without changing the system. A new key at
the first change is planned work (`docs/MULTIUSER-PLAN.md`, 3.3). A login by SSH has no home step (`/etc/pam.d/sshd` has no
`pam_osyr_home.so`), so it neither opens the home nor asks the first-login change. The full, honest list is in
`docs/SECURITY.md`, layer 16.

## Where to look next

- The login screen and the session: [[login-and-session]].
- The checks that `osyr security status` runs on homes (policy, recovery protector, no lingering): [[security-hardening]].
- The tests: `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py`
  ([[tests-and-bench]]).
