---
id: glossary
title: Glossary
summary: The words this guide uses, each explained in a sentence or two, with the chapter where it matters most.
order: 910
kind: reference
files:
  - docs/ARCHITECTURE.md
commit: 981e7eb9
---

Each term has its own anchor, so a chapter can link to it as `[[glossary#term]]`. The terms are in alphabetical order.
A few words mean two things in OSYR (slot, space, manifest, token, guard); their entries say both.

### .osyr-new file {#osyr-new}

A file left beside one the person changed, when an update also changed it: the person's version stays in place and the
new one waits as `<file>.osyr-new` for them to compare. See [[updates#code]].

### Account merge {#account-merge}

Bringing the other system slot's people, passwords and administrators into this slot's account files, so that both
slots know the same people. It runs before any login at the next start, and before an image update writes the other
slot. See [[updates#accounts-merge]].

### Administrator {#administrator}

A person who is also in the group `wheel`. Only an administrator adds and removes people, updates the system and
changes the models. See [[people-and-homes#roles]].

### age {#age}

A small, standard file-encryption format. OSYR's password vault is an age file sealed with the master password, so it
can be opened with the ordinary `age` program on any computer. See [[everyday-tools#passwords]].

### argon2id {#argon2id}

A function that turns a password into a key slowly and with a lot of memory, on purpose, so that guessing passwords
costs time. OSYR uses it for the home keys and the disk. See [[people-and-homes#key-file]].

### Away turn {#away-turn}

A request made while the person was not in the chat's window (push to talk, conversation mode or the floating prompt
over another window). In it, applications change no desktop and no focus unless the person asked to see something,
and questions go to the floating prompt. See [[voice-anywhere#away]].

### Backchannel {#backchannel}

A listener's sound or "go on" word (`mhm`, `uh huh`, `got it`). In conversation mode an utterance made only of such words is let go in silence, unless the assistant has just asked a question. See [[voice#talk]].

### baresip {#baresip}

A small SIP phone program. OSYR's ordinary phone calls (`osyr call` with a provider account) run through it. See
[[calls#sip]].

### bash {#bash}

The shell: the program that reads the commands typed in a terminal and runs them. See [[desktop#editkeys]].

### Bind mount {#bind-mount}

Making the same folder appear at a second path. OSYR uses it to show folders kept on the encrypted `/home` (wifi keys,
Bluetooth pairings) at their usual places under `/var`. See [[boot-and-slots#privstate]].

### The box {#box}

Each person's container with Debian inside, where extra programs are installed with Debian's own tools, since OSYR
itself has no package manager. See [[the-box]].

### Bracketed paste {#bracketed-paste}

The terminal marks where a pasted text begins and ends, so a program can tell it from typing and a line break inside
it does not send or run anything. See [[desktop#editkeys]].

### btusb {#btusb}

The kernel driver for USB Bluetooth adapters. On a computer known to lose its adapter after sleep, OSYR unloads it before sleep and loads it again after, and reloads it as the first step of a recovery. Not yet released. See [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

A tool that compiles a Linux kernel and a chosen set of programs into one disk image. OSYR's whole system is built
with it. See [[build-and-image]].

### cage {#cage}

A minimal graphical display that shows one program full screen. The login screen runs inside it. See
[[login-and-session#terms]].

### Call card {#call-card}

A long-term key of an OSYR that another OSYR keeps, so the two can call each other without sending a link each time.
See [[calls]].

### Capability {#capability}

One thing a Falken application can do ("add a note", "send a mail"), declared with its risk (`read`, `create`,
`modify`, `delete`, `send`, `spend`). The host decides from the risk whether the person is asked. See
[[falken-apps#capabilities]].

### Check code {#check-code}

Four small pictures (emoji) that both screens show during a private call. If the two people see the same four, nobody
is in the middle of the call. See [[calls#handshake]].

### Classifier {#classifier}

The code that reads a shell command the assistant wants to run and sorts it as `pass` (only reads), `confirm` (ask the
person) or `block` (never run). See [[guards#classifier]].

### Clipping {#clipping}

Frames of the microphone that reach the top of the scale, so the sound is cut flat. When too many do, OSYR lowers the microphone's gain one step and measures again. See [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

The speech-to-text model OSYR uses (Cohere Transcribe 2.0 Nano), run on the computer by llama.cpp's server `asr-server`. It does not understand Catalan. See [[voice#pieces]].

### Compositor {#compositor}

The program that places the windows and draws the screen in a Wayland desktop. On OSYR it is sway. See
[[desktop]].

### Confirmation token {#confirmation-token}

A short code a command gives with `CONFIRM_REQUIRED` instead of doing something that deletes, replaces or sends. The
command runs only when called again with `--confirm` and that token, which the chat adds after the person says yes;
the model never sees it. See [[osyr-cli#confirm]].

### Container {#container}

A set of programs that see their own copy of the system's files while sharing the computer's kernel. OSYR uses
containers for the box and for the benchmark's test sessions. See [[the-box]].

### Context {#context}

How much text (counted in tokens) a language model can take in at once: the conversation, the instructions and the
tools must all fit. See [[model-server]] and [[assistant#turn]].

### defconfig {#defconfig}

Buildroot's file of chosen options (`configs/osyr_x86_64_defconfig`): the architecture, the kernel, the packages and
the image layout. See [[build-and-image#defconfig]].

### Desk {#desk}

One of sway's workspaces (Super+1 to Super+5), each shown on one screen. `osyr app move` and `osyr app run --desktop` name a desk by number, by another existing desk or by a screen's name. New in v0.72.0. See [[the-box]].

### Disk note {#disk-note}

A small file in `/run/osyr-disks` that the automounter writes about a stick or disk it opened, owned by root and a group, mode 0640, with a `disk` field. New in v0.72.0. See [[everyday-tools#disk]].

### Doubles {#doubles}

Small programs used by the tests that stand in for the real ones (`iwctl`, `systemctl`, the battery...) and answer in
the same format, so the code can be tested without the hardware. See [[tests-and-bench#doubles]].

### Embedding {#embedding}

A list of numbers that stands for the meaning of a piece of text, so that texts of similar meaning can be found. OSYR
runs a small embedding model for its document search. See [[model-server#others]].

### ESP {#esp}

The EFI system partition: the small FAT partition, first on an installed disk, that holds GRUB, its menu and
`grubenv`. See [[boot-and-slots#layouts]].

### espeak {#espeak}

A small, robotic-sounding speech program, used when a language has no Piper voice and for the fast voice. See
[[voice#pieces]].

### External tree {#external-tree}

Buildroot's way of keeping a project's own packages and settings outside Buildroot (`BR2_EXTERNAL`). This repository is
one. See [[build-and-image]].

### Factory password {#factory-password}

The known password `osyr` that the image ships for its accounts `osyr` and `root`. OSYR asks for it to be changed at the
first start and warns while it is in force. See [[install-and-first-start#factory]].

### faillock {#faillock}

The PAM module that locks an account for a while after too many wrong passwords. See [[login-and-session#pam]].

### Falken application {#falken-application}

One of OSYR's own applications (Notes, Agenda, Mail, the browser...). It has no screen and asks nothing: it only
declares its capabilities, and the host does the asking, checking and showing. Falken is a separate open project that
OSYR carries a copy of. See [[falken-apps]].

### Family {#family}

In the benchmark, one situation the assistant must handle, written as a TOML file: the starting state, what the person
says (in several wordings and languages) and what must be true afterwards. See [[tests-and-bench#family]].

### File error {#file-error}

The result code `FILE_ERROR`: an operating-system error about the person's own file or folder, told in plain words. A missing program or a missing file of OSYR itself stays `INTERNAL_ERROR` (`persons_file_error` decides). New in v0.72.0. See [[osyr-cli]].

### File-by-file update {#file-by-file}

An image update that builds the new system from the files the computer already has and downloads only those that
changed, all checked against a signed list. See [[updates#file-by-file]].

### Floating prompt {#floating-prompt}

The small window Super+A opens over any other one, where the person types to the assistant and reads its answers, for
when they cannot speak or hear. It is the chat's own conversation, and the bar shows `● ASK` while it is up. See
[[voice-anywhere#prompt]].

### foot {#foot}

A terminal program. OSYR uses it for its terminal, for the login screen's text and for Falken views. See
[[login-and-session#terms]].

### Front-window freeze {#front-window-freeze}

The window in front is read once when a request starts and passed on in `OSYR_FRONT_WINDOW`, so that a program opened meanwhile cannot be taken for it. New in v0.72.0. See [[voice-anywhere]].

### fscrypt {#fscrypt}

The Linux kernel's own encryption of single folders. Each person's home is an fscrypt folder with its own key. See
[[people-and-homes#two-layers]].

### genimage {#genimage}

The tool that puts the built partitions together into one disk image, following `board/osyr/genimage.cfg`. See
[[build-and-image]].

### GGUF {#gguf}

The file format of the language models that llama-server loads (`.gguf` files). See [[model-server]].

### greetd {#greetd}

A small program that runs a login screen and starts the session of the person who logged in. OSYR's login screen runs
under it. See [[when-you-log-in]].

### Greeter {#greeter}

The login screen program itself, which asks greetd to log a person in. OSYR's is `osyr-greeter`. See
[[login-and-session#greeter]].

### GRUB {#grub}

The boot loader: the first program the computer runs from the disk. It chooses which system slot to start and loads
its kernel. See [[boot-and-slots#grub]].

### grubenv {#grubenv}

A 1,024-byte file next to GRUB's menu where GRUB keeps settings between starts. OSYR keeps two there: `slot`, the good
system, and `try`, a system to start once on trial. See [[boot-and-slots#grub]].

### Guard {#guard}

Fixed code that the model cannot skip. In the assistant, the guards decide whether a tool call runs, asks the person
or is refused ([[guards]]). The **model guard**, `osyr-llama-guard`, is the only door to the local model's server
([[model-server#guard]]).

### Held-out family {#held-out}

A benchmark family whose conversations are never used to train a model (`split = "heldout"`), so a score on it
measures what the model can do, not what it remembers. See [[tests-and-bench#family]].

### Hint {#hint}

The one-line suggested next step in every `osyr` answer. The model follows it, so hints are written with care. See
[[osyr-cli#result]].

### Hop refusal {#hop-refusal}

The assistant's refusal to open one more application while an application already opened for this message has had none of its tools called. The result is `APP_NOT_OPENED`, naming the open application. Not yet released. See [[assistant#hops]].

### Host {#host}

In Falken, the part of the operating system that starts the applications and does everything around a capability:
asking, checking afterwards, logging, showing views and undoing. See [[falken-apps#host]].

### ICE {#ice}

The part of WebRTC that finds a network path between two computers, trying direct addresses first and a relay last.
See [[calls#who]].

### initramfs {#initramfs}

A small first system that many Linux versions start before the real one, to find and unlock the disk. OSYR has none:
its kernel finds the root partition by itself. See [[boot-and-slots]].

### Installed disk {#installed-disk}

A computer where `osyr-install` has put OSYR on its own disk, with two system slots and `/home`. Only an installed disk
has image updates and encrypted homes. Compare [[glossary#stick]]. See [[install-and-first-start]].

### Invite code {#invite-code}

A short code, valid for a few minutes, that lets a new device join a person's sync. See [[sync-and-sharing#pairing]].

### Key file {#key-file}

A small JSON file per person, kept by root on the encrypted `/home` volume, that holds the person's home key sealed
by the password and by the recovery phrase. See [[people-and-homes#key-file]].

### Kernel fragment {#kernel-fragment}

The short file `board/osyr/kernel/osyr.fragment` that lists only the kernel options OSYR changes, with a reason beside
each. See [[build-and-image#kernel]].

### KVM {#kvm}

The kernel's support for running a virtual machine at nearly full speed. The build server's QEMU has none, so the image
tests there are slow. See [[tests-and-bench#qemu]].

### Layer surface {#layer-surface}

A Wayland surface that is not an ordinary window: a program places it over or beside the windows, as a bar or a list in
the middle of the screen. See [[desktop#switcher]].

### Linger {#linger}

A systemd setting that keeps a person's own services running after they log out. OSYR removes it at every start, since
it would keep a home open. See [[people-and-homes]].

### llama-server {#llama-server}

The program from the llama.cpp project that runs a language model and answers over HTTP. OSYR's local model runs in
it, behind the model guard. See [[model-server]].

### Local model {#local-model}

The language model that runs on the computer's own processor, so nothing leaves the computer. The other kind of provider
is a remote one. See [[assistant#providers]].

### logind {#logind}

The part of systemd that knows who is logged in, on which screen, and gives the active person the keyboard, sound
and graphics card.

### LUKS {#luks}

The standard Linux format for an encrypted disk partition (OSYR uses version 2, LUKS2). An installed OSYR can put
`/home` in one, opened with the start-up passphrase or the recovery key. See [[install-and-first-start#diskcrypt]].

### mako {#mako}

The program that shows notifications on the desktop. See [[desktop#notify]].

### Manifest {#manifest}

Two things in OSYR. The **image manifest** is the small signed text file that describes a published version (its
commit, sizes, hashes and expiry date); see [[updates#image-trust]]. A **Falken manifest** is the `.json` file that
installs an application (its name, description and command); see [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol: a standard way for a program to offer tools to an assistant. Every Falken application is an
MCP server talking over its standard input and output. See [[falken-apps#mcp]].

### Measure-only family {#measure-only}

A benchmark family used only to measure, never to train, whatever any other file says (the French, Catalan, German,
Italian and Portuguese ones). It is always held out. See [[tests-and-bench#family]].

### Media helper {#media-helper}

`osyr-call-rtc`, the C++ program that carries a private call's voice and video with WebRTC and seals every frame.
See [[calls#helper]].

### micpick {#micpick}

The module `micpick.py`: the one place that decides which microphone every OSYR listening records from (a chosen one, else a Bluetooth headset, else the default), pinned for the whole session. New in v0.72.0. See [[everyday-tools]].

### MTP {#mtp}

The file-transfer mode of phones and cameras connected by cable. OSYR does not support it: a phone in that mode is not opened as a disk, and `osyr disk list` says so and points to `osyr share` or a USB stick. See [[everyday-tools#disk]].

### must_change {#must-change}

A flag in a person's key file, set when an administrator chose the password (`osyr people add`, `osyr people
password`). At the next login the person must choose a different password and gets a new recovery phrase; the same
write clears the flag. See [[people-and-homes#must-change]].

### nftables {#nftables}

Linux's packet filter. OSYR's firewall is an nftables rule set that lets out everything and in only replies. See
[[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

OSYR's web browser: OSYR's own build of Firefox's code, shipped inside the system (app id `osyr-browser`) and updated
only with an image update. See [[falken-apps#firefox]] and [[the-box#other-browser]].

### Overlay {#overlay}

The folder `board/osyr/rootfs-overlay/`: OSYR's own files (scripts, settings, units, the `osyr` code) copied as they
are on top of the built system. Code updates replace these files. See [[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules: the Linux library that login programs use to check a password and open a session,
following a list of steps written in `/etc/pam.d/`. See [[when-you-log-in#pam]].

### PARTUUID {#partuuid}

A partition's name made of the disk's signature and the partition's number. The kernel is told to find its root by it
(`root=PARTUUID=...-02` for slot A). See [[boot-and-slots#grub]].

### Person {#person}

An account of the computer in the group `osyr-people`, with a home only they can open. See
[[people-and-homes#roles]].

### Place {#place}

The field of an application's result that says where its window really is (its desk and screen), read from sway's tree and never assumed. New in v0.72.0. See [[the-box]].

### Piper {#piper}

The natural-sounding voices OSYR speaks with, run by the program sherpa-onnx. See [[voice#pieces]].

### PipeWire {#pipewire}

The sound server: every recording and playing goes through it. See [[voice#pieces]].

### PKCS#11 {#pkcs11}

A standard interface through which a program uses a key held by something else. OSYR Browser signs in with a personal
certificate through a PKCS#11 module of OSYR's, while the key stays in the password vault. See
[[everyday-tools#passwords]].

### PL1 {#pl1}

Intel's name for a processor's sustained power limit: how many watts it may draw for a long time. Many laptops ship with it lower than the processor allows; `osyr sys power limit` can raise it. See [[diagnostics#power-limit]].

### podman {#podman}

The program that runs containers as the person, without root. The box uses it. See [[the-box]].

### powercap and RAPL {#powercap}

The kernel's interface (`/sys/class/powercap`, with Intel's RAPL domains) for reading and setting a processor's power limits. OSYR writes only the long-term limit there; a computer without it (a virtual machine, an AMD processor) answers `POWER_LIMIT_UNSUPPORTED`. See [[diagnostics#power-limit]].

### Private call {#private-call}

A call between OSYRs, or with anyone who opens a link in a browser, with no phone number and no account. It is
end-to-end encrypted: the call server only introduces the two sides. See [[calls]].

### Privstate {#privstate}

The system's personal folders (wifi keys, Bluetooth pairings, crontabs, the journal, the model's saved prompts) kept
in a store on the encrypted `/home` and bind-mounted into place at every start. See [[boot-and-slots#privstate]].

### Problem report {#problem-report}

The bundle of logs and test results that `osyr-diag` packs and, after the person says yes, sends to the project's
receiver. It leaves out keys and wifi passwords, and from the applications it takes only counts, never a note or a
mail. See [[diagnostics#diag]].

### Prompt head {#prompt-head}

The start of the chat's fixed prompt, up to the first application tool, saved as its own state (`head-u<uid>-<hash>.bin`) beside the whole prompt. New in v0.72.0. See [[assistant#saved-states]].

### Protector {#protector}

The home's key sealed with one secret (the password or the recovery phrase). A key file holds one of each. See
[[people-and-homes#key-file]].

### Provider {#provider}

A server that answers the assistant's chat requests: the local model, or a remote server the person added. See
[[assistant#providers]].

### QEMU {#qemu}

A program that pretends to be a whole computer. OSYR's image tests start the image in it. See
[[tests-and-bench#qemu]].

### Quiet call {#quiet-call}

A call of an application's tool that only reads and gives the same answer each time, and reads neither the open world nor the screen. It is not counted as a change, and when repeated unchanged the model is told "Same as before". Not yet released. See [[assistant#same-as-before]].

### readline {#readline}

The library with which bash and other programs read a typed line: moving in it, history, undo. See
[[desktop#editkeys]].

### Recovery key {#recovery-key}

The second key of the encrypted `/home` volume, shown once by the installer. It opens the disk at start-up when the
start-up passphrase is lost. Not the same as a person's recovery phrase. See [[install-and-first-start]].

### Recovery phrase {#recovery-phrase}

Fourteen groups of four characters, shown once when a person is made, that open the person's home when the password
is forgotten. The phrase an administrator sees when adding or resetting a person is temporary: at the person's first
login it is replaced by a new phrase of their own and stops working. See [[people-and-homes#recovery]] and
[[people-and-homes#must-change]].

### Result code {#result-code}

The stable English word every `osyr` command answers with, such as `OK`, `NET_NO_LINK` or `CONFIRM_REQUIRED`. Scripts and
the model act on it, not on the wording. See [[osyr-cli#result]].

### Rollback {#rollback}

Going back to the system in the other slot after an image update (`osyr update image rollback`), or putting back the
files of the last code update (`osyr update code rollback`). See [[updates#trial]].

### Rootless {#rootless}

Said of containers that run as an ordinary person, not as root. They need ranges of spare user ids, kept in
`/etc/subuid` and `/etc/subgid`. See [[the-box]].

### Screen layout {#screen-layout}

What OSYR remembers about a set of connected screens: which are on, their mode, scale, rotation and position, and which
desktops are on which. It is put back at login and when a screen is plugged in or removed. See [[desktop#screens]].

### Sealed {#sealed}

Encrypted so that only the holder of a key can open it, and so that any change is noticed. Sync items, call
signalling and home keys are sealed. See [[sync-and-sharing#keys]].

### seccomp {#seccomp}

A kernel filter that limits which system calls a program may make. The benchmark's sessions and the login screen use
one. See [[tests-and-bench#run]].

### Saved prompt {#saved-prompt}

The saved state of the chat's fixed prompt: a `prefix-u<uid>-<hash>.bin` file that llama-server writes and reads back, so that a start does not read the whole prompt again. See [[model-server#saved-prompts]].

### Second model {#second-model}

A larger model the local model may hand a whole task to (the `ask_server` tool), after the person agrees. See
[[assistant#providers]].

### Security context {#security-context}

A Wayland protocol with which a compositor such as sway marks the programs that connect through one socket as
sandboxed, and hides from them the protocols that act on the whole desktop (typing for the person, copying the screen,
the clipboard without the focus). The box's programs get such a socket. See [[the-box#view]].

### Sender keys {#sender-keys}

In a group call, the keys each member seals their own voice with. They change when someone joins or leaves. See
[[calls#group]].

### setuid {#setuid}

A mark on a program that makes it run with its owner's rights (usually root) whoever starts it; setgid does the same
for the group. OSYR keeps a short, closed list of them. See [[security-hardening#setuid]].

### Setup code {#setup-code}

A one-time code the sync server's administrator makes for a person's space; the person's first device joins with it.
See [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective forwarding unit: a server that receives each member's sealed media in a group call and passes it on to the
others, without any key. OSYR's is `osyr-sfu`. See [[calls#group]].

### SIP {#sip}

The standard protocol of Internet phone providers. OSYR's ordinary phone calls use it. See [[calls#sip]].

### Slash command {#slash-command}

A line typed in the chat that starts with `/` (`/update`, `/report`, `/voice`). The chat handles it itself, without the
model. See [[assistant#slash]].

### Slot {#slot}

Most often, one of the two copies of the system on an installed disk, A and B: one runs, an update is written into the
other ([[boot-and-slots#slots]]). Also used for a conversation that llama-server keeps in memory ([[model-server]]),
and for a key place of a LUKS volume ([[install-and-first-start]]).

### Space {#space}

Two things in OSYR. The first word after `osyr`, a group of related commands such as `osyr net` or `osyr people`
([[osyr-cli]]). And one person's store on the sync server, with a size limit ([[sync-and-sharing#server]]).

### Stale mark {#stale-mark}

The file `/var/lib/osyr/accounts-stale` in a system slot: it says the other slot has newer accounts, so the next start
of this slot merges them first. See [[updates#accounts-merge]].

### Start-up passphrase {#start-up-passphrase}

The passphrase of the encrypted `/home` volume, typed at every start of an installed disk. It is the household's lock;
each person still has their own password. See [[install-and-first-start]].

### Stick {#stick}

OSYR running from the USB stick it was written to: one system, one person called `osyr` logged in automatically, no
image updates. Compare [[glossary#installed-disk]]. See [[boot-and-slots]].

### STUN {#stun}

A small service that tells a computer its public network address, so a call can try a direct path. See [[calls#who]].

### sudo {#sudo}

The program that runs a command as root. On OSYR an administrator uses it with their own password; a few exact
commands may run without one. See [[security-hardening#sudo]].

### sway {#sway}

The program that draws the desktop and its windows (a Wayland compositor). See [[desktop]].

### swayidle and swaylock {#swaylock}

swayidle runs commands after the computer has been idle; swaylock is the screen lock it starts. See
[[login-and-session#lock]].

### Sweep {#sweep}

`osyr-homekey sweep`: removes from the kernel the home key of every person who is not logged in. See
[[people-and-homes#sweep]].

### sysctl {#sysctl}

A setting of the running kernel, such as `kernel.kptr_restrict`. OSYR sets a list of them at every start. See
[[security-hardening#sysctl]].

### Tainted turn {#tainted-turn}

A turn in which the assistant has read text that someone else may have written (a mail, a web page). In a tainted turn
some actions ask the person again even if they said "always" before. See [[when-you-ask]].

### Three-way merge {#three-way-merge}

Comparing a file's old shipped version, its new version and the copy on disk, to tell what the release changed from
what the person changed. Code updates and image updates use it for settings. See [[updates#code]].

### Token {#token}

Two things in OSYR. A piece of a word, the unit in which a language model reads and writes text and in which its
context is counted ([[model-server]]). And a confirmation token ([[glossary#confirmation-token]]).

### Tool, tool call {#tool}

A tool is something the model may ask to run: the `osyr` command, the shell, a Falken application's capability. A tool
call is the model's request to run one; a guard decides whether it runs. See [[assistant#tools]].

### Trace {#trace}

The one line every OSYR tool writes about each run in `~/.local/state/osyr/tools.log`: what ran, how it ended, how long
it took, never what the person typed. See [[diagnostics#trace]].

### Trial {#trial}

The first start of a newly installed system version. It is kept only if someone logs in and the desktop and the model
work; otherwise the next start goes back to the previous version. See [[updates#trial]].

### TURN {#turn-relay}

A relay of last resort that passes a call's sealed media when the two sides cannot reach each other directly. See
[[calls#turn]].

### Turn {#turn}

Everything from one question of the person to the assistant's final answer, with all the tool calls in between. See
[[assistant#turn]].

### tty1 {#tty1}

The first text console of the computer. On OSYR the login is shown there, even when the picture is graphical. See
[[login-and-session#terms]].

### uaccess {#uaccess}

A tag on a device (sound, camera, graphics) that gives access only to the person whose session is active on the
screen. See [[security-hardening#devices]].

### Variant {#variant}

One concrete conversation drawn from a benchmark family. Variant *n* is always the same draw, so two models are
compared on the same conversations. See [[tests-and-bench#family]].

### Verifier {#verifier}

`bench/verify.py`, which judges a benchmark conversation from the machine's state before and after it and the saved
conversation, never from what the assistant claims. See [[tests-and-bench#verify]].

### Version vector {#version-vector}

A small table "device: how many changes it made", kept with each synced item to tell which of two versions is newer
or whether they conflict. See [[sync-and-sharing#cycle]].

### View {#view}

A window that shows a Falken application's document or list to the person and refreshes itself; the assistant gets only
a short summary. See [[falken-apps#views]].

### Wayland {#wayland}

The protocol between programs and the screen on OSYR's desktop. See [[desktop]].

### WebRTC {#webrtc}

The standard way browsers send voice and video directly between two computers. OSYR's private calls use it. See
[[calls#who]].

### Window in front {#window-in-front}

The window the person had in front of them when a request started, recorded by the chat from sway's own focus events,
never named by the model. The `front` tool reads only that one. See [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

The program that chooses the sound devices and keeps their volumes for PipeWire. It starts with the person's manager; OSYR mends its state folder at login, and a WirePlumber script keeps the box away from the microphone. See [[login-and-session#user-units]].

### X-Wing {#x-wing}

A key exchange that combines the classic X25519 with the post-quantum ML-KEM-768, so that recorded traffic stays safe
even against a future quantum computer. Private calls and sync pairing use it. See [[calls#handshake]].

### zone {#zone}

In the guards, the kind of place a path is in (for example a hidden place, a login file, a system file), which decides
whether the assistant may read or write it. See [[guards#zones]].

### zram {#zram}

Swap space that lives in memory, compressed, so a computer without a swap partition can squeeze little-used memory
instead of freezing. See [[boot-and-slots#zram]].
