# osyr

**OSYR** is an operating system with its own AI assistant that runs on the computer itself, even without Internet, on ordinary 16 GB machines (it also runs on 8 GB, slower). This repository is its base: a Buildroot `BR2_EXTERNAL` tree for x86_64 that builds a bootable image (USB, BIOS and UEFI), a VirtualBox appliance and an experimental Hyper-V disk (VHDX).

Website and downloads: [ccmai.org/osyr](https://ccmai.org/osyr/) · Help and keyboard shortcuts: [ccmai.org/osyr/help.html](https://ccmai.org/osyr/help.html)

## What it does

- **Local AI**: Qwen3.5-4B (with vision), fine-tuned on OSYR's own tasks since v0.58.0 (a trial: [docs/TRAINING-LOG.md](docs/TRAINING-LOG.md)), on the CPU through llama.cpp, which picks the fastest code for each processor. The context size adapts to the RAM. It is loaded only when needed and freed again a few minutes after its last use (never loaded while an outside provider is chosen).
- **The assistant** runs the system through the `osyr` command line (JSON output): wifi, sound, screens, Bluetooth, brightness, temperature, power, reminders, disks, backups, files, the browser and updates. It asks before changing anything.
- **Applications for the assistant (Falken)**: Notes, Agenda, Music, Photos, Mail, Contacts, Documents, Sheets, Slides, Diagrams (drawn from what you say, and opened in draw.io, offline, when you want to retouch one by hand), News, Weather, Maps, Videos and a Browser (tabs, new tab, tab sleep, selecting and copying with the mouse, the desktop's clipboard, a file chooser that asks before anything is sent). A second browser, OSYR Browser (Super+Shift+B; OSYR's own build of Mozilla's Firefox ESR source, not associated with Mozilla; new in v0.77.0, not released yet: up to v0.76.0 it was Mozilla's own Firefox, downloaded at first use), is part of the image and updated only with it; it gets uBlock Origin from Mozilla's store and has no developer tools, DRM or Google's lists of dangerous sites. It is the browser for what you open yourself; the assistant does not drive it unless you turn that on (`osyr browser engine firefox on`). There is no program to open: you ask in your own words ("add eggs to the shopping list", "put the dentist on Tuesday at five", "will it rain tomorrow?") and the assistant uses the application's own actions. Deleting asks first, "undo that" takes back the last change, and a window opens only when you ask to see something. Your data stays in standard files (Markdown notes in `~/Notes`, one iCalendar file in `~/Calendar`, LibreOffice files in `~/Documents`, vCards in `~/Contacts`). [Falken](https://github.com/AI-CCMAI/falken) is the open project these applications are built with. What each one does: [help](board/osyr/rootfs-overlay/usr/share/osyr/help.md); how they are planned: [docs/APPS-PLAN.md](docs/APPS-PLAN.md).
- **Also by asking**: finding a document by what it says (an index of your documents that stays on the computer), routines that do a request by themselves at set times (they only read; anything that would change something waits as a draft for your yes), notes from a meeting or a call (recorded with Super+Alt+M, written down and summarised on the computer), filling in PDF forms (a new copy; never signed or sent), "why is my computer slow?" (`osyr sys diagnose`, with fixes that ask first), zip and other archives, printing and scanning (printers that need no driver), photos with the webcam, screen recording, calls over the internet (SIP), private calls by a link anyone opens in a browser (no phone number or account; voice encrypted end to end, post-quantum) with video and screen sharing (only you turn your camera on or start a share; the assistant cannot), group calls of up to 8 people through ccmai.org's forwarder (OSYR is voice-only in a group for now; people in a browser can show their camera), calls that come back by themselves after a network change, encrypted backups of your whole folder to a USB or external disk (`osyr backup`, with a recovery phrase), a morning brief of your day (agenda, important mail, weather, headlines: `osyr brief`), a computer that rings like a phone for a private call invitation in your mail from a verified contact (`osyr call mailring`, off until you turn it on), running a script at set times (`osyr schedule`), translation with no Internet (seven languages), sending files to a phone over the home wifi (QR code), a password vault, and a history of the last 30 copies (Super+V). The assistant keeps working in a queue when you write while it is busy.
- **Accessibility**: reading the screen aloud (Super+R), zoom, a bigger font and high contrast. See [docs/ACCESSIBILITY-PLAN.md](docs/ACCESSIBILITY-PLAN.md).
- **Shell with protections**: for what the `osyr` commands do not cover, the assistant runs shell commands. The system, not the model, decides: what only reads runs without asking; what changes something shows the command and asks (yes, always or no); what is destructive is blocked. Design: [docs/SHELL-DESIGN.md](docs/SHELL-DESIGN.md).
- **Security**: see [Security](#security) below, and [docs/SECURITY.md](docs/SECURITY.md) for every layer and the limits it has by design today.
- **Installing programs**: `osyr box install <program>` puts them in a Debian container, the box, without touching the system; `osyr app` opens and closes them. See [Installing software](#installing-software-the-box).
- **Voice**: hold Super+Space and speak (Cohere Transcribe 2.0 Nano, run with llama.cpp; it listens in Spanish, English, French, German, Italian and Portuguese, not yet Catalan); a hands-free conversation (Super+Alt+Space); natural spoken answers with Piper voices (sherpa-onnx) in seven languages, with a choice of speaker; dictation into any window; optionally each sentence understood and answered in the language it is spoken in (`osyr audio voice detect on`). OSYR still speaks and translates Catalan. On a slow computer the conversation works without the echo canceller and does not listen while it speaks (`osyr audio voice echo auto|on|off`). Voice works from any window, and the assistant looks at the window in front only when you mean it ("what is this mail about?"), with a visible line for every look; Super+A opens a small window over any window to write to it, for when you cannot speak or hear ([docs/VOICE-ANYWHERE.md](docs/VOICE-ANYWHERE.md)).
- **Screen and clipboard**: `/look` shows the screen to the model; it can summarise or translate what you copied, or paste an earlier copy. Copy, paste, undo and redo use the same keys everywhere, terminals included; Print Screen saves and copies the screen, Super+Shift+S a rectangle.
- **Where the AI runs**: the small model on this computer by default; a large model on this computer for 32 GB machines (`osyr ai local get large`); or an optional remote provider (your own llama.cpp or other server, OpenAI, Anthropic's Claude through its own API, Gemini, Ollama Cloud, OpenRouter, any OpenAI-compatible API). `/pair` adds one: its key is entered on your phone through an encrypted pairing page, never typed on screen. `/ai` lists them and `/ai <name>` switches (`/ai rename <old> <new>` gives one another name; a server `/pair` does not know is named after its address), or ask the assistant to switch ("use Claude"): moving to a remote provider asks first, since what you write then leaves the computer. If the server stops answering, the chat stops waiting and says so; `osyr ai advise` says which choice suits this computer, and the local model can hand a hard task to a provider you added, after asking (`osyr ai second`).
- **Desktop**: sway + foot (JetBrains Mono), a dark, light, high-contrast or classic WarGames look with an accent colour (`osyr ui theme`, [docs/LOOK-PLAN.md](docs/LOOK-PLAN.md)); the chat opens with your day at a glance (agenda, mail, and this computer: the assistant, the network, the battery) or another start screen you choose (`osyr ui welcome`), PipeWire sound, Bluetooth, Alt+Tab across desktops, windows that open again at login (`osyr ui restore`), several screens (the arrangement of each set of screens is remembered, `osyr screen layout`), screen lock, notifications. When memory runs out, programs are ended in a fixed order (browser tabs not on show first, the session last; `systemd-oomd` ends one tab before the kernel has to) and the tab stays in the bar.
- **Install to disk**: `sudo osyr-install` (erases the disk): it copies the system and its wifi networks, not the USB stick's account and files, and makes the first person from a user name; system A and B, `/home` optionally encrypted with LUKS2 (AES-XTS 512-bit, Argon2id, a passphrase of 12 characters or more and a recovery key shown once), mounted `nosuid,nodev`; when encrypted, wifi and Bluetooth keys, the journal, crontabs and the local model's cache live on the encrypted volume too. `osyr update image` puts a new signed image in the other slot, boots it on trial and goes back by itself if it does not start.
- **Several people on one computer** (v0.60.0, on a disk install): each person has their own name, password and files, one at a time on the screen; each home is encrypted with its own key opened by the login password (a recovery phrase on paper opens it if the password is forgotten); administrators add and remove people (`osyr people`), update the system and choose the models; one local model behind a guard for everyone. An administrator can read the files of a person who is logged in; see [docs/SECURITY.md](docs/SECURITY.md), layer 16, and [docs/MULTIUSER-PLAN.md](docs/MULTIUSER-PLAN.md).
- **Signed updates**: `osyr update code` follows signed `v*` tags (most of them apply without rebooting), checks daily, notifies once per version and never installs on its own; exact rollback.
- **Support**: `osyr sys selftest` checks the hardware; `osyr-diag` shows you the logs and the self-test it would send and asks first (your conversations only if you ask for it with `/report chats`).

## Status

Early test build, **v0.77.0** in preparation, not released (the published version is v0.76.0, 26 Dec 2026). It boots in QEMU (BIOS and UEFI) and earlier versions have been tested on two HP laptops (2019 and 2014), installed to disk on the older one. Calls, printing, scanning, the camera and screen recording of v0.47.0 have not yet been tried on real hardware, only with stand-ins in the tests. Private calls (v0.54.0) were tested between OSYR and a browser on the server and between a browser and a phone on wifi, not yet with a laptop's own microphone. When two sides cannot reach each other directly (mobile data), the call goes through ccmai.org's relay, which carries only sealed voice; that path has been tried with a phone on mobile data, which connected directly, not yet with a call that really needs the relay. Group calls (v0.55.0) were tested only by the test suite (headless browsers and OSYR's helper on the server) and by 5 test members joining ccmai.org's forwarder from a home network, not yet by people on real devices; since v0.56.0 every group on ccmai.org goes through that forwarder (up to 8 people). Calls made by OSYR itself were broken in v0.54.0 and v0.55.0 (the call helper was damaged by the image build) and work again in v0.56.0. Video and screen sharing (v0.57.0) were tested by the test suite (OSYR's helper and headless browsers, both ways, and in groups through the forwarder) and, on 13 Dec 2026, in a real call between the 2014 laptop's own camera and a browser through call.ccmai.org (v0.58.0 fixes the black whole-screen share found there); the same for calls coming back after a network change. Encrypted backups were tested with full restore round trips, not yet on a real USB disk of a user. The host hardening of v0.59.0 (kernel settings, build protections, ping from iputils, ICMP limits, `osyr security status`) was tested by the test suite and in QEMU (the full runs of v0.60.0's image, which includes it, pass its checks), and v0.59.0 runs on the owner's laptop since 14 Dec 2026. The several people and per-person home encryption of v0.60.0 were tested by the test suite (the helper, the login module and the accounts with stand-ins for the kernel) and in QEMU on 15 and 16 Dec 2026: the full run of the USB system passed except one known check of voice timing (without KVM, speech takes more than 30 s to start), and the full run of an installed, encrypted disk with two people (login screen, updates and rollbacks, account changes carried after a hard reset) passed once the faults of the test itself were fixed and its update part run again; not yet tried on real hardware. Roadmap and decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); work log: [docs/MILESTONE-0.md](docs/MILESTONE-0.md); the applications: [docs/APPS-PLAN.md](docs/APPS-PLAN.md); the assistant's benchmark and training: [docs/TRAINING-PLAN.md](docs/TRAINING-PLAN.md), [docs/TRAINING-LOG.md](docs/TRAINING-LOG.md) and the progress page [ccmai.org/osyr/results.html](https://ccmai.org/osyr/results.html). The Hyper-V disk (v0.61.0) has not been tried on Hyper-V yet. Full list of changes: [changelog](https://ccmai.org/osyr/changelog.html), or `osyr doc changes` on the system itself.

### Recent versions

- **v0.77.0** (in preparation, not released): the second browser is now OSYR Browser, built by us from Mozilla's Firefox ESR source and part of the image, with extension signatures required again (breaking: it is no longer downloaded, `osyr update other-browser now|rollback` are gone, and it arrives only with an image update); no image with it has been built or booted yet. Fixes: an encrypted installation hides every private folder from the clear part of the disk, also one made during the copy (in earlier versions the model's cache could end up there if the chat was opened while installing from a new USB stick); installing no longer stops with "No such file or directory" when a service removes a temporary folder during the copy; a private call that ends before the other side's call card is proven says so; a key held since just before a yes-or-no question no longer answers it; the browser answers within the assistant's 30 s on slow computers in most cases. Known issue since v0.62.0: a call invitation answered from the mail ring does not connect (open the link in a browser). Tested by the test suite only; the installer changes not yet with a real installation.
- **v0.76.0** (26 Dec 2026): once installed, the second browser (Firefox) is the browser: "open the browser", Super+O, Super+T, terminal links and other programs' web links go to it, on workspace 2, also as a new tab of the one already running, and it opens again at login if it was open; without it the built-in browser, as before, and the assistant's pages stay there unless `osyr browser engine firefox on`; security: questions at first start, in the hardware test, at password prompts and in call windows are answered only by keys pressed after they are shown; the assistant asks before more button presses and links in web pages (also giving a permission, stopping or resetting), and much more once it uses Firefox; it no longer reads `~/osyr-keys` or gets your SSH key agent, and its file tools refuse private keys; maintainers sign a version with `osyr release sign`. Tested by the test suite only, not yet on a real desktop.
- **v0.75.0** (25 Dec 2026): breaking: in terminals Ctrl+Shift+C and Ctrl+Shift+V do nothing, copy and paste are Ctrl+C (only with a selection, else it stops the program) and Ctrl+V; Ctrl+Z and Ctrl+Y undo and redo at the shell, chat and launcher; a drag selects also in programs that take the mouse; Alt+Tab across desktops with a list; Print Screen also copies, Shift+Print Screen and Super+Shift+S take a rectangle; terminals and the assistant's windows open again at login (`osyr ui restore`); Firefox is closed in order at log-out, restart and power-off so its own restore works; security: pasted line breaks no longer run by themselves and a paste or earlier typing cannot answer a question; an encrypted home is locked at the log-out itself, not up to a minute later; patches to foot, wmenu and bash. Tested by the test suite only; the keys, the mouse, the window list and the restore have not yet been tried on a real desktop.
- **v0.74.0** (24 Dec 2026): links in a terminal without the mouse: Ctrl+Shift+Y labels every link on the screen with the address it really goes to and copies the one you pick; Ctrl+Shift+O opens it in OSYR's browser after a prompt that shows the site and the whole address (`/usr/lib/osyr/osyr-term-open-link`: only http(s)); two small patches to foot (the labels always carry the address, and move left when the window's edge would cut them). Tested by the test suite only; the keys have not yet been pressed on a real terminal.
- **v0.73.0** (23 Dec 2026): the processor's power limit (`osyr sys power limit [watts|default]`: shown to everyone, set by administrators, applied at start, on wake and on plugging in, only while plugged in); a Bluetooth adapter that vanishes after sleep comes back by itself, and `osyr bt reset` does it by hand (`BT_ADAPTER_LOST`, `BT_RESET_FAILED`, `BT_BUSY`); `osyr sys keyboard swap-alt-win on|off` for one keyboard; sound fixes (a too-hot microphone is lowered, an "I cannot hear you well" notice, the voice engine verdict measured again when conditions change, `osyr audio voice` says the engine and why); the local model's read-ahead in stages from the replies' real speed; the assistant no longer hops between applications or repeats a read nothing changed; agenda reminders on a timer set for the next due one instead of every minute; `sway.log` capped by `osyr-logcap`; `osyr box term --camera --microphone`; clearer unplug and eject texts, with a note that a phone on a cable is not a disk; the vault names saved entries of another address of the same site to the person; the self-test and the model list no longer load the local model when a remote provider is chosen; `/gpu` waits for the restarted model. Tested by the test suite only, not yet on real hardware.
- **v0.72.0** (22 Dec 2026): open or move a program to the desktop you name, also by voice (`osyr app run --desktop`, `app move`, `app where`; results say the real desktop and screen); the local model re-reads less (its saved prompt head and prefix restored when an application opens or a conversation starts); talk mode uses the headset's microphone and keeps it until you change it (`osyr audio mic list|use`), a lost microphone stops and says so; a Windows (NTFS) disk left dirty opens read-only and `osyr disk list` shows it; `osyr passwords export` checks the place first; the vault fills the other browser with the vault locked; `osyr ai pair|add` check the address and say what to do per error; the microphone for one program of the box (`osyr box microphone allow|forget`, `osyr box term --microphone`); every screen change verified. Tested by the test suite only, not yet on real hardware.
- **v0.71.0** (22 Dec 2026): voice from any window, the window in front read only when you mean it (`[looked at: …]` for every look), Super+A to write to the assistant over any window, yes/no questions where you are; the password vault fills sign-in pages in the other browser; the assistant may ask to use the other browser (only your yes turns it on); `osyr screen list|off|on|move` and a second try for a monitor that stays dark; Bluetooth connect that finds the device itself and checks the sound; Tab completion for `osyr`; `osyr box shell`, `osyr box term` and the camera for one program of the box; security: up to v0.70.0 a malicious program in the box could act outside it as you (now closed; the microphone is closed to the box's programs too, and this version has no way to open it for one: planned per program, like the camera; [docs/SECURITY.md](docs/SECURITY.md) section 4); fixes: a private Firefox window in front made the assistant act on the tab behind it. Tested by the test suite only, not yet on real hardware.
- **v0.70.0** (21 Dec 2026): the assistant can use the other browser (Firefox) when you turn it on (`osyr browser engine firefox on`; off by default, yours alone to change; it works on the browser you looked at last and never switches browser by itself when something fails; no password-vault fill there yet, private windows not seen), with OSYR's own extension installed into it from the image; "open Firefox" opens the Other browser and `osyr app list` says whether it is installed and running; a chat command typed at a yes/no question counts as a no and then runs. Not yet tried on real hardware
- **v0.69.0** (21 Dec 2026): breaking: the Debian box is remade by itself at its first use (your programs are kept); memory: programs are ended in a fixed order, one browser tab before the whole computer is in trouble; browser: new tab (Super+T, Ctrl+T, +), tabs that sleep, mouse selection, the desktop's clipboard, file choosing; the other browser (Firefox ESR on Super+Shift+B, with uBlock Origin); the local model loads only when needed; a slow outside provider is announced after 10, 45 and 120 seconds; a declined send is reported truthfully; the problem report asks desktop by desktop; your screen arrangement is remembered per set of monitors (`osyr screen layout`); `osyr box install firefox` finds `firefox-esr`; fixes: windows opened late no longer move you to another desktop, call history keeps every line
- **v0.68.0** (20 Dec 2026): the browser has its own tab bar (site, icon and title on every tab; tabs can be pinned and come back at the next session, loaded only when chosen; Super+Shift+O shows the address line); fixes: a title that named another site, a page left on screen after changing site on real graphics cards, a system update undone by turning the computer off soon after its first start.
- **v0.67.0** (20 Dec 2026): the browser: sign-in windows a site opens ("Continue with Google") work, the title bar names the site and the page, Ctrl+L shows and opens the address, WOFF2 fonts, AVIF and JPEG XL pictures; your personal digital certificate (`osyr passwords certificate import`), kept in the password vault and sent to a site only after your yes; in a conversation by voice, noise with hardly any voice, and texts in alphabets of no project language, are dropped. Not in the browser: video calls and camera or microphone in pages, spell checking, reading pages aloud.
- **v0.66.0** (19 Dec 2026): the assistant answers in the language of your latest message (before, in the computer's language); Agenda no longer changes or deletes another appointment when the one you named does not exist; a day said with the title is read as the day; Mail search says when it stopped at the newest 3,000 mails of a folder, and the list says how many mails of the whole folder are unread.
- **v0.65.0** (19 Dec 2026): breaking: the assistant's shell commands are fenced (no programs that make a terminal of their own such as `tmux` or `screen`; changing people or passwords through the shell is refused and points to `osyr people`; a command that starts something outside the chat's fence always asks) and its administrator commands leave nothing running behind. Also: the assistant's coloured dot means the same in the top bar and under the prompt (amber when your conversations can go to an outside server), the assistant finds settings it could not before, plain-box diagrams (Internet, Firewall, DMZ...) come out as infrastructure diagrams, and the website has a results page of the 18 Dec exam of the 4B against a 35B.
- **v0.64.0** (18 Dec 2026): the chat's start screen always shows its three cards, also on a new computer; `.tar.xz`, `.tar.bz2` and `.tar.zst` archives open and can be made (they could not since v0.47.0), and archives are read in a separate, limited process so a crafted one cannot exhaust the memory; the website and this README present OSYR for 16 GB computers (8 GB still runs, slower).
- **v0.63.0** (17 Dec 2026): speech recognition is Cohere Transcribe 2.0 Nano instead of whisper (far fewer wrong words in Spanish, English, French, German, Italian and Portuguese; not Catalan, which OSYR says plainly), a start screen of your day in the chat (`osyr ui welcome`), more recorded when a computer is slow to find its wifi, ring-mode commands the assistant knows, and the services you turned on yourself start again at login (they did not since v0.60.0).
- **v0.62.0** (17 Dec 2026): the computer can ring like a phone for a private call invitation from a verified contact in your mail (`osyr call mailring`, off until you turn it on); installing to disk keeps the answers of the first start (language, keyboard, look, AI providers); a computer that does not find its known wifi after a start looks again by itself.
- **v0.61.0** (17 Dec 2026): `osyr ui suspend now`; an experimental Hyper-V disk (`osyr.vhdx.zip`, not yet tried on Hyper-V); the login screen follows people added or removed with `osyr people`.
- **v0.60.0** (16 Dec 2026): breaking: several people can use one computer; each person's files are encrypted with their own key, opened by their password (a recovery phrase on paper opens them if it is forgotten); an installed computer never logs in by itself, and its first person is named at install (a computer updated from before keeps its single account and plain home); administrators add and remove people (`osyr people`), update the system and choose the models, and the assistant never runs those commands itself. Also: the disk's encryption is stronger (AES-XTS 512-bit, Argon2id, a 12-character passphrase and a recovery key), and the wifi, Bluetooth, logs and the AI's saved prompts are kept on the encrypted part.
- **v0.59.0** (14 Dec 2026): `osyr security status` says which of OSYR's 42 safe settings hold on this computer (a score by category, what fails and what to do; it only reads), the system's own settings are tighter (kernel, firewall ICMP limits, build protections, ping from iputils instead of a setuid BusyBox, seven setuid programs without the bit, no empty ssh passwords, OSYR's own folders private), and `osyr ai temperature` shows or sets how varied the assistant's answers are (0 to 2, default 0).
- **v0.58.1** (13 Dec 2026): an AI provider that refuses the temperature setting no longer ends a question with an error; the chat asks again without it and says so once.
- **v0.58.0** (13 Dec 2026): the local model is the Qwen3.5-4B fine-tuned on OSYR's own tasks (a trial; see [docs/TRAINING-LOG.md](docs/TRAINING-LOG.md)) and the chat answers at temperature 0 (`OSYR_TEMPERATURE` changes it), the browser downloads files into Downloads (asks when a page suggested it; exactly the address shown), whole-screen sharing in calls really shows the screen (black only for the password vault or a shown password, a red band above full-screen windows, notifications held back), the diagrams editor opens on a real computer, and no secret on another program's command line.
- **v0.57.0** (13 Dec 2026): video and screen sharing in private calls (only the person turns them on; OSYR voice-only in groups for now), calls that survive a network change, encrypted backups with a recovery phrase, the morning brief, voice that follows the language you speak, browser bookmarks and history, JetBrains Mono in the terminals, a chat that stops waiting for a server that stopped answering, and many fixes found by proving every benchmark family.
- **v0.56.0**: calls from OSYR work again (the v0.54.0/v0.55.0 images had a broken call helper); every group call goes through ccmai.org's forwarder (up to 8 people), and a call where no voice gets through ends and says so; status words in the language you write; the battery command named as it is; a mail invitation never sent twice.
- **v0.55.0**: private group calls (ring contacts or share a group link, the host lets each person in, one group check code, nobody sees anyone's address; 4 people on ccmai.org until its forwarder for 5 to 8 is installed); diagrams copied with their own command; the assistant told when a service it started died; News found by more words; the embedding server patient with a busy processor.
- **v0.54.0**: private calls with no phone number or account (a plain-text invitation by mail, voice encrypted end to end with post-quantum keys, a 4-picture check code that is also read aloud, a relay on ccmai.org for mobile data and strict networks, verified contacts with `osyr call verify`, your own call link with `osyr call mylink` for people without OSYR); `osyr schedule` to run a program or script at set times; post-quantum sync between your devices; no wifi drops on the RTL8723BE card; and no keyboard-only programs offered to the assistant.
- **v0.53.0**: a login screen in your look (the ccmai logo in your accent, the text login as fallback) with a lock screen to match and a wait after 10 wrong passwords, photos in their real colours, voice conversations that ignore noise, document search that really works, and fixes from the v0.52.0 laptop test.
- **v0.52.0**: a new look (dark by default, light, high contrast or the classic green one, an accent colour, a thin bar on top, the Inter font), the chat waits for the network after a start instead of falling back at once, the AI's saved state kept across updates, wifi firmware for the RTL8723BE, and a plain answer on computers without a battery.
- **v0.51.0**: finding a document by what it says, routines the assistant runs by itself at set times, notes from a meeting or a call, filling in PDF forms, "why is my computer slow?", more of OSYR in French, Catalan, German, Italian and Portuguese, and the wifi found sooner.
- **v0.50.0**: `osyr version`; a slow answer says why; with a remote provider, opening an application no longer re-reads the conversation.
- **v0.49.0**: a lock screen that says what to do, settings by asking (screen off, sleep, lid, clock, time zone), sleep after 30 minutes by default, a new version not kept is announced (`/update keep`), and fixes from a day on the laptop.
- **v0.48.0**: one browser, the Falken one, also for Super+O (the old `osyr web` is gone); voice conversation on slow computers without echo cancellation, and `osyr audio voice echo auto`.
- **v0.47.0**: clipboard history, a queue for what you say while the assistant works, files to and from your phone, accessibility keys, the webcam, archives, printing and scanning, Weather, Maps, Videos and Contacts, a password vault, screen recording, SIP calls and translation with no Internet.
- **v0.46.0**: the microphone adjusts itself (`osyr audio mic`), a choice of voice engine, photo captions in colour.
- **v0.45.0**: News, Diagrams and photo editing; presentations shown as real slides.
- **v0.44.0**: voice conversation and push to talk much faster on slow computers; the disk grows to fill a USB stick on the first start.
- **v0.43.0**: every tool leaves a trace for the problem report ([docs/TRACES.md](docs/TRACES.md)).
- **v0.42.0**: the Falken browser, Mail, and Documents, Sheets and Slides.
- **v0.41.0**: the Agenda; the first version signed with the release key that is kept off the build server.
- **v0.37.0 to v0.40.0**: a security review of the whole system, file by file (the plan, public: [docs/SECURITY-PLAN.md](docs/SECURITY-PLAN.md)); Notes, the first Falken application; voice in your own language.

## Security

The assistant can be wrong, and it can be fooled by what it reads. So the assistant never decides what may run: a fixed program reads every command first, and for anything that matters you answer, with a yes or with your password. The full account, layer by layer, and what is **not** protected today: [docs/SECURITY.md](docs/SECURITY.md).

### A command the assistant asks for

```mermaid
flowchart TB
    ask["<b>The assistant asks for a command</b><br/>shell, file tools, osyr commands, typing into a window"]
    guard{"<b>Classifier</b> (lib/shellguard.py)<br/>fixed code; the model takes no part"}
    zones["<b>Protected places</b> (lib/zones.py)<br/>keys, passwords, the system,<br/>the assistant's own settings and logs"]
    pass["<b>pass</b><br/>it only reads: it runs"]
    askyou["<b>ask</b><br/>you see the exact command<br/>yes · always · no"]
    block["<b>block</b><br/>never runs: wiping disks, reading keys,<br/>an administrator shell, code from the network"]
    sudo["<b>Administrator command</b><br/>always shown, never 'always';<br/>you type the password to sudo,<br/>the model never sees it"]
    run["Runs with your own rights,<br/>in a session with no terminal of its own"]
    ask --> guard
    guard -. "checks every path against" .-> zones
    guard --> pass
    guard --> askyou
    guard --> block
    askyou -- "yes, as administrator" --> sudo
    askyou -- "yes" --> run
    pass --> run
    sudo --> run
```

What you answer "always" is saved as program, subcommand and folder, never for an administrator command or for a folder that holds keys. The classifier reads text and a list of patterns can be dodged: it is a guard against mistakes, not a wall. The wall, every command of the assistant in a box of its own, is the next step of the security plan.

### What protects what on the computer

```mermaid
flowchart LR
    subgraph outside["From outside"]
        web["Web pages, files, program output<br/><i>text that may carry an instruction</i>"]
        net["The network"]
        remote["A remote AI provider<br/>(optional)"]
    end
    subgraph laptop["The computer"]
        chat["<b>The assistant</b><br/>runs with your rights"]
        guard["<b>Classifier and questions</b>"]
        box["<b>The box</b><br/>programs you install: a Debian container,<br/>no root; key folders covered"]
        model["<b>Local model</b><br/>an account of its own, read-only system,<br/>no view of your files, 127.0.0.1 only"]
        apps["<b>Falken applications</b><br/>Notes, Agenda, Mail...: deleting asks,<br/>every change can be undone"]
        home["<b>Your files</b><br/>/home, LUKS2 encrypted if you choose it"]
        fw["<b>Firewall</b><br/>nothing comes in<br/>that the computer did not open"]
    end
    web --> chat
    chat --> guard
    guard --> home
    chat --> apps
    apps --> home
    chat <--> model
    chat -- "asks before a file, the screen,<br/>the clipboard or a task is sent" --> remote
    box -- "sees documents, not keys" --> home
    net -. "dropped" .-> fw
```

### Updates: who signs what

Since v0.41.0 the release key is not on the build server. A version is published only after it is signed on the maintainer's own computer, and every computer checks the signature against the keys it already trusts.

```mermaid
sequenceDiagram
    participant S as Build server
    participant G as GitHub
    participant C as Maintainer's computer<br/>(release key)
    participant W as ccmai.org
    participant L as Your computer
    S->>S: build the image, test it in QEMU
    S->>G: push the commit
    S->>S: write the manifest unsigned<br/>(version, commit, sha256 of every download)
    C->>G: fetch the commit and show it
    C->>S: fetch the manifest, check its sha256
    C->>C: sign the tag and the manifest<br/>(checked against that commit's update-signers)
    C->>S: send the tag and the signature
    S->>S: verify both again
    S->>W: publish the image, the manifest and its signature
    S->>G: push the signed tag
    L->>W: osyr update image (or code)
    L->>L: signature by a key in update-signers,<br/>not in update-revoked, not expired (90 days)
    L->>L: sha256 of every file, then the new copy (A/B)<br/>started once on trial, back to the old one if it fails
```

The public keys are in [`update-signers`](board/osyr/rootfs-overlay/etc/osyr/update-signers) (the release key and an offline spare); a withdrawn key goes to [`update-revoked`](board/osyr/rootfs-overlay/etc/osyr/update-revoked) and nothing it signed is taken. The fingerprints, to compare by another way, are in [docs/SECURITY.md](docs/SECURITY.md#6-updates-and-their-signature).

To report a security problem: [docs/SECURITY.md](docs/SECURITY.md#reporting-a-security-problem).

## Installing software: the box

The base system is a read-only image that only changes as a whole (A/B update), so programs are not installed into it. They go into one container per user, created the first time something is installed.

```mermaid
flowchart TB
    user["<b>You or the assistant</b><br/><i>install VLC</i> · osyr box install vlc · osyr app run vlc"]
    cli["<b>osyr box · osyr app</b><br/>Asks before installing or removing<br/>Opens the program on a free workspace"]
    subgraph box["The box: container osyr-box (podman without root, crun, pasta)"]
        deb["<b>Debian stable</b><br/>apt and the installed programs<br/>Same user inside as outside"]
    end
    home["<b>Your home folder</b><br/>documents, downloads, settings"]
    session["<b>Session</b><br/>a sandboxed Wayland socket (own windows only),<br/>a sound server of its own, /dev/dri"]
    hidden["<b>Hidden from the box</b><br/>.ssh · .gnupg · keyrings · password store<br/>the assistant's settings, conversations and logs<br/>the session's bus, sway's socket, the voice files"]
    base["<b>Base system (Buildroot image)</b><br/>not touched by anything installed in the box"]
    user --> cli
    cli -- "podman" --> box
    box -- "sees" --> home
    box -- "window and sound" --> session
    box -. "covered by empty folders" .-> hidden
    box -- "runs on top of, cannot change" --> base
```

- Everything the box holds lives in your home folder (`~/.local/share/containers`), so it survives system updates; `osyr box reset` empties it.
- It needs the Internet and free disk space (it refuses below 500 MB): if OSYR runs from the USB stick, install it to disk first.
- Programs without a window run with `osyr box run <command>`. In a terminal, `osyr box shell` and `osyr box term <program>` are yours alone; `osyr box term --camera <program>` gives the camera to one program you allowed (`osyr box camera allow`); `osyr box term --microphone <program>` does the same for the microphone, which is closed to every other program (`osyr box microphone allow`).
- Since v0.71.0 the box sees none of the session's runtime folder but a sound server of its own and a Wayland socket that cannot type into, read or capture other windows, and the files the session runs from the home (shell files, the desktop's settings) are read-only in it. What a program of the box can still do: [docs/SECURITY.md](docs/SECURITY.md), section 4 and "Limits by design".

## Requirements

- To run it: a 64-bit PC with 16 GB of RAM recommended (it also runs on 8 GB, slower) and a 16 GB USB stick, or VirtualBox (or Hyper-V: experimental, not tested yet). Without AVX2 the local model is very slow: use a server model. Starting from a USB stick can be slow: on a 2019 laptop (Core i5-1035G1, 16 GB, v0.60.0, a stick already set up) the first answer came about 10 minutes after turning it on, and later answers took 7 to 14 seconds. Other computers were not measured.
- To build it: Linux, ~60 GB of disk, and patience (about 1 h 20 min from scratch with 16 cores; much less with ccache).

## Build and test

```bash
git clone https://github.com/ccarrillomanzanares/osyr && cd osyr
make model        # base Qwen3.5-4B Q4_K_M + vision projector, the speech-recognition model (Cohere Transcribe), voices and the document-search model into models/
                  # (not the fine-tuned model: see below)
make              # clones Buildroot 2026.08.1 into build/buildroot the first time
make qemu         # or 'make qemu-uefi'; QEMU_DISPLAY=vnc=:1 on a headless server
make test         # native (image binaries on the host), vm (QEMU) and install (disk installer)
```

A build tree made before v0.77.0 cannot be reused: the old browser engine (cog, WPE WebKit and what only they needed) left the configuration, and Buildroot does not uninstall the files of a package taken out. Build from a clean target: `make clean` (deletes `build/output`; the downloads, `models/` and ccache stay), then `make`. `post-build.sh` stops a build whose target still holds the engine.

A build tree made before v0.51.0 needs SQLite rebuilt with FTS5 (document search; set in `external.mk`), and `sqlite-dirclean` alone is not enough: with per-package directories every package that depends on sqlite keeps the old library in its own `build/output/per-package/<package>/target`, and the final target takes it from the last of them in alphabetical order (v0.51.0 and v0.52.0 shipped without FTS5 so; `post-build.sh` now stops such a build with "has no full-text search (FTS5)"). The clean way is `make sqlite-dirclean` plus `<package>-dirclean` for each package that holds a copy (hours), or a full rebuild. The quick way, the same library put in every per-package target:

```sh
B="make -C build/buildroot O=$PWD/build/output BR2_EXTERNAL=$PWD"
$B sqlite-dirclean sqlite
NEW=$(find build/output/per-package/sqlite/target/usr/lib -maxdepth 1 -name 'libsqlite3.so.*' -type f)
find build/output/per-package -path '*/target/usr/lib/libsqlite3.so.*' -type f ! -path '*/per-package/sqlite/*' \
     -exec cp --remove-destination "$NEW" {} \;
make          # target-finalize copies the per-package targets again; post-build checks for FTS5
```

(`--remove-destination` breaks the hard links between per-package folders instead of writing through them. The library is the same version with one more module, so the packages built against the old one need no rebuild.)
The same holds for any package rebuilt with a changed option: systemd with ACL (`BR2_PACKAGE_ACL`, v0.60.0: logind's uaccess, the only way people reach the sound card, camera and GPU) stayed in its own folder while the image got 59 dependents' copies without it. `scripts/per-package-stale.py` lists every file a dependent holds old (a file only one package installed that differs from that package's own), `--fix` puts the rebuilt package's file in its place (a new file, not through the hard link), then `make`; `post-build.sh` runs the check on every build and stops it on old copies, and also stops a target whose systemd lacks ACL or the uaccess rule. Like the sqlite quick way, it is right for an option that keeps the library's interface, not for a new version (then `<package>-dirclean` for each dependent, or a full rebuild).
A build tree made before v0.52.0 needs `make -C build/buildroot O=$PWD/build/output BR2_EXTERNAL=$PWD linux-firmware-rebuild` once (the RTL8723BE's `rtl8723befw_36.bin`, added in `external.mk`); the new Inter font package (`package/inter-font`) is built by itself, since the changed defconfig is applied again.
A build tree made before v0.53.0 needs nothing by hand for the login screen: the new packages greetd (`package/greetd`, Rust, its crates downloaded once) and Buildroot's cage are built by themselves, since the changed defconfig is applied again; the FTS5 note above also applies to a tree that built v0.51.0 or v0.52.0 on top of an older one (post-build stops it).
A build tree made before v0.57.0 needs nothing by hand for video calls and the terminal font: the new packages osyr-call-capture, osyr-call-view (source in the tree) and jetbrains-mono-font (`package/`), and Buildroot's libvpx, are built by themselves, since the changed defconfig is applied again; osyr-call-rtc is rebuilt with VP8 because its version changed (0.4.0).
A build tree made before v0.54.0 needs nothing by hand for private calls: the new packages libdatachannel (`package/libdatachannel`, a git download with its submodules, so the build machine needs `git`) and osyr-call-rtc (`package/osyr-call-rtc`, source in the tree) are built by themselves, since the changed defconfig is applied again.

The image ships the one model that `board/osyr/rootfs-overlay/etc/osyr/llama.conf` names (`MODEL=`, `MMPROJ=`): since v0.58.0 the fine-tuned `Qwen3.5-4B-osyr-p5-Q4_K_M.gguf`. `make model` downloads only the base model, so the fine-tuned file has to be put in `models/` by hand; without it `post-build.sh` warns and copies what is in `models/` (the base model), and the image runs the base model. To go back to the base model for good, set `MODEL=Qwen3.5-4B-Q4_K_M.gguf` in `llama.conf`.

The image is written to `build/output/images/osyr.img`. Write it to a USB stick with `dd`, balenaEtcher or Rufus.

Publishing (maintainers): `OSYR_FILE_UPDATE=1 scripts/publish.sh img vX.Y.Z` writes the manifest unsigned and prints the command to run on the computer that holds the release key (`osyr release sign` on an OSYR computer, whose image carries the script; `sh sign-release.sh` elsewhere. Either one, alone, asks the server which version waits, shows the commit from GitHub and, with a yes, signs the tag and the manifest and sends them back; the key is looked for in `~/.ssh` (`OSYR_KEY` chooses another path); give it a passphrase, which is what protects it, and do not load it into a key agent); the same `publish.sh` command again checks the signatures and publishes. Then `scripts/publish.sh vbox` makes the VirtualBox appliance and `scripts/publish.sh hyperv` the experimental Hyper-V disk (`osyr.vhdx.zip`: a dynamic VHDX from the published image, booted in QEMU before publishing). All regenerate the website from `web/`. With no new version in 90 days, `scripts/renew-manifest.sh` renews the published manifest the same way.

The weekly build (maintainers, [docs/WEEKLY-BUILD.md](docs/WEEKLY-BUILD.md)): `scripts/weekly-review.py` lists every package of the image with its newest version and known CVEs. On Sunday nights `scripts/weekly-build.py` builds main with the safe base updates in the same build folder: a signed Buildroot point release of the same branch, or the kernel's patch level with its signed sha256. It then boots the image in QEMU and mails the result. It never publishes, and it builds the folder back if anything fails.

## Layout

| Path | Contents |
|---|---|
| `configs/osyr_x86_64_defconfig` | Buildroot configuration |
| `board/osyr/` | kernel fragment, GRUB, image layout, post-build and post-image scripts |
| `board/osyr/rootfs-overlay/` | everything OSYR adds: the `osyr` CLI (`usr/lib/osyr`), the chat and agent, session, services, themes, help |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | the Falken applications (Notes, Agenda, Mail, the browser and the others), synced from their repository by `scripts/falken-sync.sh` |
| `bench/` | the assistant's benchmark: task families, wordings, the runner and the verifier |
| `browser-build/` | the recipe that builds OSYR Browser from Mozilla's Firefox ESR source (run apart from Buildroot) |
| `package/` | extra packages (llama-cpp-asr for speech recognition, grim, swaylock, wl-clipboard...) |
| `tests/` | `make test` |
| `web/` | website templates for ccmai.org/osyr |
| `scripts/` | publishing, release signing, model download, diagnostics receiver |
| `sandbox/` | the benchmark's disposable session and model gate (the try-it page at ccmai.org/osyr/try that it also served was removed on 8 Dec 2026) |

## License

MIT
