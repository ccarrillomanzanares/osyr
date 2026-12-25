---
id: when-you-forget-your-password
title: What happens when you forget your password
summary: The login screen's "Forgot your password?", the recovery phrase on a text console, and what an administrator can and cannot do without the phrase.
order: 370
kind: journey
files:
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py
  - board/osyr/rootfs-overlay/etc/pam.d/osyr-recover
pieces: [login-and-session, people-and-homes]
commit: acf38471
---

This journey starts on the login screen of an **installed** OSYR, when a person cannot remember their password. There
are two roads. With the **recovery phrase** (the 14 groups of letters and numbers that were shown, once, when the
account was made) nothing is lost. Without it, an administrator can give the person a new password, but the old files
stay locked. The names in bold are the programs that act at each step. Why the files are locked to the password at
all is explained in [[people-and-homes]].

## Road 1: the person has the phrase {#phrase}

1. On the login screen ([[when-you-log-in]]) the list of names has one more choice at the end, **Forgot your
   password?** (`self.users + [self.w["forgot"]]` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). The person moves down
   to it and presses Enter.
2. **osyr-greeter** writes a small marker file (`recover`) and ends. That ends **greetd**, and so ends the graphical
   screen on purpose.
3. **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) sees that [[glossary#greetd|greetd]] ended and that the marker exists. This is not
   a failure, so it does not fall back to the text login with its "screen not available" message. It stops the
   screen's own user session, switches the first console to text, clears it, and runs the recovery console as root,
   reading and writing that same console.
4. The console is `recover_console` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. It prints a title and
   a short explanation in the login screen's language (the seven languages of OSYR are in `console_words`) and asks the
   **user name**. An empty answer ends it; a name that is not in the list of people is refused (`no_person`).
5. Before it asks for the phrase, the console asks [[glossary#pam|PAM]] whether this account may be recovered at all
   (`recover_account_ok`). The PAM service used is {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, narrow on purpose:
   - `auth` is `pam_deny.so`: **nobody authenticates through it**, the phrase is the proof;
   - `account` asks only that the person is in `osyr-people`, is not locked by `pam_faillock.so`, and is not locked or
     expired in `/etc/shadow` (`pam_unix.so`);
   - `password` and `session` are `pam_deny.so` too: this service cannot change a password through PAM and never opens
     a session, and it never loads `pam_osyr_home.so`.

   If the account is refused, the person sees `ACCOUNT_LOCKED` and may try another name.
6. The console asks the **recovery phrase** (typed hidden). `secret_of` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} first checks its shape: spaces, dashes and case do not
   matter, `O`, `I` and `L` are read as `0`, `1` and `1`, there must be 14 groups of 4, and a small check value inside
   the phrase catches a typing mistake. A phrase with a typo is refused here ("check the 14 groups and type it
   again") and is **not counted** against the rate limit of step 8 (the helper is not even called).
7. It asks for the **new password** twice (`_new_password`; at least 12 characters; the helper then refuses a weak one). The
   console gives up after three rounds (`tries=3`) or after 300 seconds of silence (`timeout`).
8. The console starts **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, code in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) and writes the name, the phrase and the new password to its standard
   input, never on a command line. The helper's `Homekey.cmd_recover`
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}):
   - checks the name is a person and the account is not locked (`account_refusal`) once more;
   - applies the rate limit for this person and this kind of try (`tries_allowed`): 5 wrong tries in 15 minutes, then
     one a minute. Past that the answer is `RATE_LIMITED` and the console stops asking;
   - unseals the **recovery protector** of the [[glossary#key-file|key file]] with the phrase (`unwrap`, [[glossary#argon2id|argon2id]] and ChaCha20-Poly1305,
     about 2 seconds on purpose). A wrong phrase is `BAD_SECRET` and is counted;
   - checks the new password is strong enough, then calls `Homekey.change_password`: it adds a new password [[glossary#protector|protector]]
     sealed with the new password, runs `chpasswd`, and only then drops the old password protector. A power cut in
     between always leaves one password that opens the home. It keeps the key file's `must_change` as it was
     (`clear=False`): the phrase used may be the one an administrator saw, so a person who still had to choose their
     own password and phrase is asked at the next login as before ([[people-and-homes#must-change]]).
9. The home's own key never changes, so **nothing in the home is re-encrypted** and no file is lost. The old password
   simply stops opening it. As for every password change, the change is written down for the other system slot
   before `chpasswd` runs, and carried to that slot afterwards, so it does not keep accepting the old password after a
   restart (`then_stale_other`; see [[updates]]).
10. On success the console clears the person's failed-login count (`reset_faillock`: `faillock --user NAME --reset`).
    Without that, the wrong tries made with the forgotten password could lock the new one out. It says "Your new
    password is ready" and waits for Enter.
11. **osyr-getty** ends and systemd starts it again: the login screen comes back, and the person logs in with the new
    password as in [[when-you-log-in]].

The phrase stays valid. If a person wants a new one, `osyr people recovery` replaces it (this is `cmd_recovery`; after
that the old phrase stops working).

:::why
The recovery runs in a text console, as root, started by `osyr-getty`, and not inside the graphical screen. The
screen has no privilege on purpose: it is an account with no password, no home and no network. A step that needs
root and handles a [[glossary#recovery-phrase|recovery phrase]] does not belong in it. The cost is that the screen ends for a moment; the gain is
that the code on the screen never sees a phrase.
:::

## Road 2: no phrase, an administrator resets {#reset}

If the phrase is lost too, the files cannot be opened by anyone: the key that opens them is sealed only by the
password and the phrase, and there is no administrator copy ([[people-and-homes#recovery]]). What an administrator
can do is start the person again.

1. An administrator, in a terminal, runs `osyr people password NAME` (`password` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). It prints plainly that the person's files are lost to them,
   that they are moved aside **still encrypted**, and that the login screen's "forgot password" is better if the phrase
   exists. It asks `[y/N]`.
2. **osyr** starts **osyr-people-root** with `sudo`; sudo asks the administrator's own password
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). `root_password` refuses to reset **yourself** (`SELF`: use `passwd`)
   and asks the new password twice.
3. Inside the change that is written down for the other slot (`accounts_changing`), the helper
   **osyr-homekey reset** (`Homekey.cmd_reset`) refuses while the person is logged in (`BUSY`), then ends any program of theirs
   and removes the key if it is still in the kernel ([[people-and-homes#sweep]]), and moves the old home **and its key file together** to `/home/.osyr-removed/NAME-DATE-TIME`. If the phrase
   turns up later, that folder can still be opened with it.
4. `cmd_reset` then calls `make_home` as for a new person: a new, empty, encrypted home, a new key file with a new
   recovery phrase, and `must_change=True`, as for a person an administrator adds: the password was chosen by an
   administrator, not by the person.
5. The new phrase is shown and two groups of it are checked (`confirm_phrase`, with `temporary=True`), as in
   [[when-a-person-is-added]]: it is temporary, and **osyr** says so: "At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working."
6. The person logs in with the password the administrator chose. **osyr-homekey open** reports `must_change`, so
   **osyr-session** starts `forced_change_main` before the desktop: the person must choose a password of their own,
   not the same one again (`SAME_PASSWORD`). `osyr-homekey passwd` then replaces the recovery phrase too and clears
   the flag in the same write, and the person sees their own new phrase once and types two groups back. If they leave
   the password empty or fail five times, the session ends.

A person whose home was made before v0.60 (a plain home, no key file) is simpler: only the account's password
changes, nothing is moved, and `osyr people password` says so in its result.

## What an administrator cannot do {#limits}

- An administrator **cannot** read a person's files, or give the old password back: no copy of the key exists outside
  the two sealed protectors.
- An administrator **cannot** reset their own password with the command; they need the phrase, or another
  administrator.
- A person who has neither the password nor the phrase loses their files. The reset keeps the encrypted copy only so
  that a phrase found later still works.

The tests of both roads are in `tests/login_cases.py` (the console) and `tests/homekey_cases.py` (`recover`,
`reset`), run with the fake kernel described in [[tests-and-bench]].
