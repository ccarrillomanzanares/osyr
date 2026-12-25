---
id: when-a-person-is-added
title: What happens when an administrator adds a person
summary: osyr people add from the terminal to the new person's first login: sudo, the account, the encrypted home, the recovery phrase and the other slot.
order: 360
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py
pieces: [people-and-homes, osyr-cli, updates]
commit: acf38471
---

This journey follows one command, `osyr people add ana`, typed by an administrator on an **installed** OSYR, until
Ana logs in for the first time. (On the USB stick the command is refused: the stick keeps one person.) The names in
bold are the programs that act at each step. What the pieces are, and why a home is encrypted per person, is in
[[people-and-homes]]; this page only follows the order of events.

## Before anything runs {#before}

1. The administrator opens a terminal and types `osyr people add ana` (add `--admin` to make Ana an administrator
   too). **osyr** ([[osyr-cli]]) finds the command in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. It refuses
   to go on without a terminal (`NEEDS_TERMINAL`: the questions are never asked in the chat, and the assistant may
   only run `osyr people list`) and on the stick (`STICK`). It also checks the name already
   (`name_refusal` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}}: lowercase letters, digits, `_` and
   `-`, up to 32 characters, not a system name, not an existing account).
2. **osyr** calls `run_root`, which starts the root helper {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} through
   `sudo`. **sudo** asks for the administrator's **own** password, in this terminal. The rule for the group `wheel`
   is `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`): there is deliberately no rule that skips the password for
   this helper. Anyone who is not an administrator stops here (`NOT_ADMIN`).

## The root helper starts {#root}

3. **osyr-people-root** checks it runs as root, sets its umask to 0077, turns off core files and makes itself "not
   dumpable" (`undumpable`), so that no other program can read its memory while a new password and a [[glossary#recovery-phrase|recovery phrase]]
   are in it. Then `root_main` in `people.py` reads the command and calls `root_add`.
4. `root_add` checks, in order: that this is an installed disk; that the disk can give an encrypted home at all
   (`encryption_problem`: a computer installed before v0.60 has no folder for the home keys, or a `/home` made
   without encryption support, and is told to reinstall); and the name again, now with the real account files.
5. It asks for Ana's password, twice (`ask_new_password`, three tries). The rule (`password_problem`): at least
   `PASSWORD_MIN_LEN` (12) characters, and nothing that `factorypw.refusal` rejects (the [[glossary#factory-password|factory password]], the
   name, a keyboard row, a word everyone tries). The reason is strict: this password is also the key to Ana's files.

## The account and the home are made {#create}

6. Before anything changes, `accounts_changing` calls `accounts_note`, which writes a line in the pending file on
   `/home` saying that this slot's accounts are about to change. Both system slots see `/home`, so if the power fails
   half way the other slot still hears of it ([[boot-and-slots]]).
7. `create_account` picks the user number (`next_uid`: above every number a person ever had, so the number of a
   removed person is never given to a new one) and runs `useradd -M -U -u ...` with the groups `osyr-people` (and
   `wheel` for `--admin`). `-M` means "make no home": the helper makes it, encrypted from its first moment.
8. **osyr-homekey create** ([[people-and-homes#create]], code in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) runs.
   The password comes on its standard input; the new recovery phrase comes back on file descriptor 3. In `make_home`
   it makes the empty `/home/ana`, draws a random key, gives the key to the kernel, sets the encryption policy on the
   empty folder, writes the [[glossary#key-file|key file]] with two [[glossary#protector|protectors]] (one sealed by the password, one by the recovery phrase),
   copies `/etc/skel` into the home while the key is loaded, removes the key again, and only then gives the folder
   to Ana and sets her password with `chpasswd`. Because an administrator chose this password, `create_account` calls it as
   `osyr-homekey create ana --must-change`, and the key file is marked `must_change`. Then `people.py` sets the password once more and removes any password ageing (`set_password`).
9. If anything in steps 7 or 8 fails, the account is removed again (`userdel`) and the new home and key file are
   deleted: no account that could log in is left without an encrypted home.

## The recovery phrase {#phrase}

10. **osyr-people-root** shows the phrase once, on the terminal: 14 groups of 4 characters (`phrase_of`). The
    administrator is asked to write it on paper and then to type back **two** groups chosen at random
    (`confirm_phrase`, `CONFIRM_GROUPS = 2`; Enter shows the phrase again, three wrong tries stop it). When it is right
    the screen is cleared. The text says the phrase is **temporary** (`temporary=True`): the administrator gives it
    to Ana with the password, and it opens her files only until her first login (step 16).
11. If the phrase is not confirmed, or the administrator types `cancel`, `undo_create` removes the account and the
    home again, and the result is `PHRASE_NOT_CONFIRMED`: nobody is added. OSYR keeps no copy of the phrase and no
    administrator can open Ana's files without it, so a phrase nobody wrote down would be worse than no account.

For scripted installs there is a second way: `--password-file` and `--phrase-file` together. The phrase is then
written to a new file with mode 0600 (`write_new_file`) instead of being shown.

## The other slot, and the end of the command {#slot}

12. `update_admins_record` updates the line `ADMINS=` of `/etc/osyr/install.conf` so that it follows the group
    `wheel`.
13. When the block of `accounts_changing` ends, `accounts_carry` marks the **other** system slot's root as stale
    (`image.mark_stale`): at that slot's next start, **osyr-accounts-merge** merges the new account in before any
    login (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). A person in
    one slot and not the other is the exact problem this solves; the rules are in [[updates]]. If the note could not
    be written, an addition still goes on (a removal would be refused).
14. **osyr-people-root** prints one JSON line (`{"ok": true, ...}`); **osyr** turns it into "ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files." The administrator's part is over.

## Ana's first login {#first-login}

15. At the next time the login screen appears, **osyr-getty** lists the people again from `/etc/passwd` and
    `/etc/group`, so Ana's name is there. The journey from here is [[when-you-log-in]]: password, [[glossary#pam|PAM]], and
    `osyr-homekey open` unsealing the key.
16. The administrator chose Ana's first password, so her key file carries `must_change`. When `osyr-homekey open`
    unseals her home it says so, and the PAM module puts `OSYR_MUST_CHANGE=1` in her session. **osyr-session --login**
    then asks her, before her desktop starts, for her current password and a new one of her own
    (`forced_change_main` in `login.py`). The same password again is refused (`SAME_PASSWORD`). First it writes the
    reminder `~/.local/state/osyr/phrase-due` in her home (`mark_phrase_due`); then **osyr-homekey passwd** adds the
    new password, and in one last key-file write drops the administrator's password, replaces the recovery protector
    with one of a **new phrase** and clears the mark ([[people-and-homes#must-change]]). The new phrase comes back in
    the helper's answer; Ana sees it once and types two groups back (`own_phrase_step`), and the reminder goes. From
    now on neither the password nor the phrase the administrator saw opens her home (the home's own key stays the same:
    [[people-and-homes#limits]]). If she leaves the password
    empty, the session ends and the question comes back at the next login; if she stops before typing the phrase
    back, her next login makes her another one (`phrase_due_main`). On a text console the same steps run from
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). A reset made by an administrator
    (`osyr people password`) ends the same way; see [[when-you-forget-your-password]].
17. Ana's home has no `firstboot-done` file yet, so **osyr-firstboot** runs once for Ana: the personal questions
    (language, keyboard, look, and an optional assistant of her own). Its password question is skipped, because the
    mark was cleared in step 16. The questions about the machine itself are
    asked only of an administrator and only once per machine. See [[install-and-first-start]].

:::why
The command is split in two on purpose. The front end runs as the administrator and only asks and shows; the root
helper does every dangerous thing, checks every name itself, and receives secrets only on standard input. And the
account is never left half made: every step that can fail is followed by its undo, and the other slot is told
**before** the change, not after, so a power cut loses nothing.
:::

## What can go wrong {#fails}

| What happens | The result code |
| --- | --- |
| a name that is not allowed, or already used | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| the password is too short or too easy | `WEAK_PASSWORD` |
| no password chosen | `NO_PASSWORD` |
| the phrase was not typed back right | `PHRASE_NOT_CONFIRMED` |
| an old installation without home keys | `NO_ENCRYPTION` |
| running from the USB stick | `STICK` |
| at the first login, the administrator's password typed again as the new one | `SAME_PASSWORD` |

The people's commands are tested without root by `tests/people_cases.py`, with the doubles of
[[tests-and-bench]] standing in for the kernel.
