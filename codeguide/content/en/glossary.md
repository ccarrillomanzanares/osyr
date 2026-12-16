---
id: glossary
title: Glossary
summary: The words this guide uses, each explained in a sentence or two, with the chapter where it matters most.
order: 910
kind: reference
files:
  - docs/ARCHITECTURE.md
commit: 1bdfbf54
---

Each term has its own anchor, so a chapter can link to it as `[[glossary#term]]`. Writers add the terms their
chapters introduce, in alphabetical order.

### Administrator {#administrator}

A person who is also in the group `wheel`. Only an administrator adds and removes people, updates the system and
changes the models. See [[people-and-homes#roles]].

### argon2id {#argon2id}

A function that turns a password into a key slowly and with a lot of memory, on purpose, so that guessing passwords
costs time. OSYR uses it for the home keys and the disk. See [[people-and-homes#key-file]].

### Buildroot {#buildroot}

A tool that compiles a Linux kernel and a chosen set of programs into one disk image. OSYR's whole system is built
with it. See [[build-and-image]].

### fscrypt {#fscrypt}

The Linux kernel's own encryption of single folders. Each person's home is an fscrypt folder with its own key. See
[[people-and-homes#two-layers]].

### greetd {#greetd}

A small program that runs a login screen and starts the session of the person who logged in. OSYR's login screen runs
under it. See [[when-you-log-in]].

### Key file {#key-file}

A small JSON file per person, kept by root on the encrypted `/home` volume, that holds the person's home key sealed
by the password and by the recovery phrase. See [[people-and-homes#key-file]].

### logind {#logind}

The part of systemd that knows who is logged in, on which screen, and gives the active person the keyboard, sound
and graphics card.

### LUKS {#luks}

The standard Linux format for an encrypted disk partition. An installed OSYR can put `/home` in one. See
[[install-and-first-start]].

### PAM {#pam}

Pluggable Authentication Modules: the Linux library that login programs use to check a password and open a session,
following a list of steps written in `/etc/pam.d/`. See [[when-you-log-in#pam]].

### Person {#person}

An account of the computer in the group `osyr-people`, with a home only they can open. See
[[people-and-homes#roles]].

### Protector {#protector}

The home's key sealed with one secret (the password or the recovery phrase). A key file holds one of each. See
[[people-and-homes#key-file]].

### Recovery phrase {#recovery-phrase}

Fourteen groups of four characters, shown once when a person is made, that open the person's home when the password
is forgotten. See [[people-and-homes#recovery]].

### Slot {#slot}

One of the two copies of the system on an installed disk, A and B. One runs; an update is written into the other.
See [[boot-and-slots]].

### Space {#space}

The first word after `osyr`: a group of related commands, such as `osyr net` or `osyr people`. See [[osyr-cli]].

### sway {#sway}

The program that draws the desktop and its windows (a Wayland compositor). See [[desktop]].

### Sweep {#sweep}

`osyr-homekey sweep`: removes from the kernel the home key of every person who is not logged in. See
[[people-and-homes#sweep]].
